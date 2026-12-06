"""无障碍交互客户端：语音播报、提示音、全局快捷键。

它是用户在本机的非视觉通道，做三件事：
- 播报：执行端每开始和完成一个动作，用一句话念出来；需要确认时念出预览。
- 确认：不可逆动作只能在这里同意或拒绝（智能体没有办法替用户确认）。
- 暂停：随时按键停下正在执行的任务，先在本机生效，再通知云端。

快捷键是 Ctrl+Alt 加一个字母，避开读屏软件常用的 Insert 和 CapsLock 组合。
同一个组合键只能被一个程序占用，所以每个功能有一组候选键，依次尝试，
启动时把实际生效的键念给用户。首选键可在 .env 中修改：
    暂停正在执行的任务   P，备选 K、J、U
    同意待确认的动作     Y，备选 T、G
    拒绝待确认的动作     N，备选 B、M
    重复上一句播报       R，备选 E、W

启动：uv run python -m tinghang.local.client
也可以在启动它的终端里输入 pause、yes、no、repeat、quit 代替按键。
"""

from __future__ import annotations

import json
import queue
import sys
import threading
import time
from typing import Any, Callable

from tinghang import config
from tinghang.local import control

SPEECH_ON = (config.get("TINGHANG_SPEECH", "1") or "1") == "1"
SOUND_ON = (config.get("TINGHANG_SOUND", "1") or "1") == "1"
HOTKEYS_ON = (config.get("TINGHANG_HOTKEYS", "1") or "1") == "1"
SPEECH_RATE = int(config.get("TINGHANG_SPEECH_RATE", "2") or "2")  # SAPI 语速，-10 到 10

JOB_LABEL = {
    "bills_fetch": "获取账单",
    "sheet_write": "写入表格",
    "files_archive": "归档账单",
    "doc_format": "文档排版",
    "mail_send": "发送邮件",
    "form_fill": "填写报名表",
    "artifact_verify": "核对结果",
    "task_undo": "撤销",
}

# 提示音：(频率赫兹, 时长毫秒) 的序列。不同事件用不同的音型，不看屏幕也能分辨。
EARCONS = {
    "start": [(660, 70)],
    "done": [(660, 70), (880, 110)],
    "confirm": [(880, 90), (880, 90), (1175, 160)],
    "error": [(330, 220)],
    "paused": [(880, 80), (440, 180)],
}

SVSF_ASYNC = 1
SVSF_PURGE = 2


class Speaker:
    """语音和提示音。SAPI 对象只在自己的线程里使用。"""

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[str, Any, bool]] = queue.Queue()
        self.last = ""
        threading.Thread(target=self._run, daemon=True).start()

    def say(self, text: str, interrupt: bool = False) -> None:
        self.last = text
        print(f"[播报] {text}", flush=True)
        self._queue.put(("say", text, interrupt))

    def earcon(self, name: str) -> None:
        print(f"[提示音] {name}", flush=True)
        self._queue.put(("tone", name, False))

    def _run(self) -> None:
        voice = None
        if SPEECH_ON:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            voice = win32com.client.Dispatch("SAPI.SpVoice")
            voice.Rate = SPEECH_RATE
            for token in voice.GetVoices():
                if "Chinese" in token.GetDescription():
                    voice.Voice = token
                    break
        while True:
            kind, payload, interrupt = self._queue.get()
            if kind == "tone":
                if SOUND_ON:
                    import winsound

                    for frequency, duration in EARCONS[payload]:
                        winsound.Beep(frequency, duration)
            elif voice is not None:
                voice.Speak(payload, SVSF_ASYNC | (SVSF_PURGE if interrupt else 0))


class Client:
    def __init__(self) -> None:
        self.speaker = Speaker()
        self.waiting: dict[str, Any] | None = None  # 当前等待确认的动作
        self._announced: set[str] = set()
        self._paused_tasks: set[str] = set()  # 用户在本机按过暂停的任务
        self._stop = threading.Event()
        self.keys: dict[str, str | None] = {"pause": None, "yes": None, "no": None, "repeat": None}

    # ---------------------------------------------------------------- 用户动作

    def pause(self) -> None:
        result = control.pause_current()
        if not result["paused"]:
            self.speaker.say(result["message"], interrupt=True)
            return
        self._paused_tasks.add(result["task_id"])
        self.speaker.earcon("paused")
        label = JOB_LABEL.get(result["name"], result["name"])
        self.speaker.say(f"已暂停。正在停下{label}，停稳后会告诉你。", interrupt=True)

    def approve(self) -> None:
        self._decide(True)

    def reject(self) -> None:
        self._decide(False)

    def _decide(self, approve: bool) -> None:
        if self.waiting is None:
            self.speaker.say("现在没有需要确认的动作。", interrupt=True)
            return
        job, self.waiting = self.waiting, None
        decided = control.decide(job["job_id"], approve)
        if decided is None:
            self.speaker.say("这个动作已经作废，不会执行。", interrupt=True)
        elif approve:
            self.speaker.say("已同意，开始执行。", interrupt=True)
        else:
            self.speaker.say("已拒绝，不会执行。", interrupt=True)

    def repeat(self) -> None:
        self.speaker.say(self.speaker.last or "还没有播报过内容。", interrupt=True)

    def quit(self) -> None:
        self._stop.set()

    # ---------------------------------------------------------------- 后台轮询

    def _watch_confirmations(self) -> None:
        while not self._stop.is_set():
            try:
                pending = control.pending()
            except Exception:
                pending = []
            ids = {job["job_id"] for job in pending}
            if self.waiting and self.waiting["job_id"] not in ids:
                self.waiting = None
            for job in pending:
                if job["job_id"] in self._announced:
                    continue
                self._announced.add(job["job_id"])
                self.waiting = job
                self.speaker.earcon("confirm")
                self.speaker.say(job["result"]["preview_text"] + self._how_to_decide())
            self._stop.wait(1.0)

    def _watch_executor(self) -> None:
        """跟随执行端日志，播报每个动作的开始和结果。只播报启动之后的新记录。"""
        log_file = config.state_dir() / "executor.log.jsonl"
        position = log_file.stat().st_size if log_file.exists() else 0
        while not self._stop.is_set():
            if log_file.exists() and log_file.stat().st_size > position:
                with log_file.open("r", encoding="utf-8") as handle:
                    handle.seek(position)
                    lines = handle.readlines()
                    position = handle.tell()
                for line in lines:
                    try:
                        self._announce(json.loads(line))
                    except ValueError:
                        continue
            self._stop.wait(0.3)

    def _announce(self, record: dict[str, Any]) -> None:
        name = record.get("name")
        if name in (None, "ping"):
            return
        label = JOB_LABEL.get(name, name)
        if record["event"] == "start":
            self.speaker.earcon("start")
            self.speaker.say(f"开始{label}。")
        elif record["event"] == "finish":
            status = record.get("status")
            message = record.get("message") or ""
            if status == "done" and record.get("task_id") in self._paused_tasks:
                # 按下暂停时这一步已经快做完了，没有可以停的地方。要说清楚：
                # 这一步做完了，但后面的不会再做，免得用户以为暂停没有生效。
                self._paused_tasks.discard(record["task_id"])
                self.speaker.earcon("paused")
                self.speaker.say(
                    f"按下暂停时，{label}这一步已经快做完了，所以它做完了。{message}"
                    "后面的动作不会再执行，任务已经暂停。"
                )
            elif status == "done":
                self.speaker.earcon("done")
                self.speaker.say(message or f"{label}完成。")
            elif status == "awaiting_confirmation":
                pass  # 由确认轮询播报预览
            elif status == "cancelled":
                self._paused_tasks.discard(record.get("task_id"))
                self.speaker.earcon("paused")
                self.speaker.say(f"{label}已停下。")
            else:
                self.speaker.earcon("error")
                self.speaker.say(message or f"{label}没有完成。")

    # ---------------------------------------------------------------- 按键说明

    @staticmethod
    def _spoken(key: str) -> str:
        return f"Control 加 Alt 加 {key}"

    def _how_to_decide(self) -> str:
        yes, no = self.keys["yes"], self.keys["no"]
        if yes and no:
            return f"同意请按 {self._spoken(yes)}，拒绝请按 {self._spoken(no)}。"
        return "快捷键没有启用，请在运行听行的窗口里输入 yes 同意，或输入 no 拒绝。"

    def _key_summary(self) -> str:
        names = {"pause": "暂停", "yes": "同意", "no": "拒绝", "repeat": "重复上一句"}
        working = [f"{names[a]}按 {self._spoken(k)}" for a, k in self.keys.items() if k]
        failed = [names[a] for a, k in self.keys.items() if not k]
        text = "，".join(working) + "。" if working else ""
        if failed and HOTKEYS_ON:
            text += f"{'、'.join(failed)}的快捷键被别的程序占用，没有注册成功。"
        return text

    # ---------------------------------------------------------------- 输入

    def actions(self) -> dict[str, Callable[[], None]]:
        return {
            "pause": self.pause,
            "yes": self.approve,
            "no": self.reject,
            "repeat": self.repeat,
            "quit": self.quit,
        }

    def _read_commands(self) -> None:
        actions = self.actions()
        for line in sys.stdin:
            action = actions.get(line.strip().lower())
            if action:
                action()
            if self._stop.is_set():
                return

    def run(self) -> None:
        for target in (self._watch_confirmations, self._watch_executor, self._read_commands):
            threading.Thread(target=target, daemon=True).start()
        if HOTKEYS_ON:
            from tinghang.local import hotkeys

            plan = [
                ("pause", "TINGHANG_KEY_PAUSE", ["P", "K", "J", "U"], self.pause),
                ("yes", "TINGHANG_KEY_YES", ["Y", "T", "G"], self.approve),
                ("no", "TINGHANG_KEY_NO", ["N", "B", "M"], self.reject),
                ("repeat", "TINGHANG_KEY_REPEAT", ["R", "E", "W"], self.repeat),
            ]
            chosen = hotkeys.listen(
                [
                    ([k for k in [config.get(env), *defaults] if k], handler)
                    for _, env, defaults, handler in plan
                ]
            )
            for (action, *_), key in zip(plan, chosen):
                self.keys[action] = key
        shown = "、".join(f"{a}=Ctrl+Alt+{k}" for a, k in self.keys.items() if k) or "未启用"
        print(f"[就绪] 快捷键：{shown}", flush=True)
        self.speaker.say("听行已就绪。" + self._key_summary())
        try:
            while not self._stop.is_set():
                time.sleep(0.2)
        except KeyboardInterrupt:
            pass


def main() -> None:
    Client().run()


if __name__ == "__main__":
    main()
