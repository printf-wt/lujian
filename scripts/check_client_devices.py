"""检查本机的语音合成和全局快捷键是否可用。不出声：语音合成到文件。

运行：uv run python scripts/check_client_devices.py
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tinghang import config  # noqa: E402
from tinghang.local import hotkeys  # noqa: E402


def check_speech() -> bool:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    voice = win32com.client.Dispatch("SAPI.SpVoice")
    chinese = [t for t in voice.GetVoices() if "Chinese" in t.GetDescription()]
    if not chinese:
        print("语音：没有找到中文发音人。")
        return False
    voice.Voice = chinese[0]
    target = config.state_dir() / "speech_check.wav"
    stream = win32com.client.Dispatch("SAPI.SpFileStream")
    stream.Open(str(target), 3)  # SSFMCreateForWrite
    voice.AudioOutputStream = stream
    voice.Speak("已保存十月生活账单，三项共 336 元。")
    stream.Close()
    size = target.stat().st_size
    print(f"语音：发音人 {chinese[0].GetDescription()}，合成音频 {size} 字节。")
    return size > 10_000


def check_hotkeys() -> bool:
    pressed = threading.Event()
    names = ["暂停", "同意", "拒绝", "重复"]
    keys = hotkeys.listen(
        [
            (["P", "K", "J", "U"], pressed.set),
            (["Y", "T", "G"], lambda: None),
            (["N", "B", "M"], lambda: None),
            (["R", "E", "W"], lambda: None),
        ]
    )
    for name, key in zip(names, keys):
        print(f"快捷键：{name} → {'Ctrl+Alt+' + key if key else '全部候选键都被占用'}")
    pause_key = keys[0]
    if pause_key is None:
        return False
    # 模拟按一次暂停键。已注册的全局快捷键会被系统截获，不会传给当前窗口。
    user32 = ctypes.windll.user32
    for key in (0x11, 0x12, ord(pause_key)):
        user32.keybd_event(key, 0, 0, 0)
    for key in (ord(pause_key), 0x12, 0x11):
        user32.keybd_event(key, 0, 2, 0)
    triggered = pressed.wait(3)
    print(f"快捷键：模拟按下 Ctrl+Alt+{pause_key}，{'已触发' if triggered else '没有触发'}。")
    time.sleep(0.2)
    return triggered and all(keys)


if __name__ == "__main__":
    ok_speech = check_speech()
    ok_keys = check_hotkeys()
    sys.exit(0 if ok_speech and ok_keys else 1)
