"""把三张卡片做成带解说的视频片段：第 1 段开场、第 2 段架构、第 9 段结尾。

运行：uv run python scripts/render_card_videos.py
      uv run python scripts/render_card_videos.py --silent   只出无声版，留给真人配音

解说用 Windows 自带的语音合成，文字取自演示视频脚本。输出到 项目/材料素材/视频素材/。
每段的时长等于解说时长加上首尾的停顿；无声版用同样的时长，方便后期直接替换音轨。
"""

from __future__ import annotations

import argparse
import subprocess
import wave
from pathlib import Path

import win32com.client

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT.parent / "材料素材" / "视频素材"
HEAD, TAIL, FADE = 0.8, 1.2, 0.5

SEGMENTS = [
    (
        "第1段-开场",
        "卡片1-开场标题.png",
        "现在的电脑操作智能体，默认你在看着屏幕。它做错了，你一眼就能发现。"
        "可是看不见屏幕的人呢？智能体说，已经保存好了，他没有办法确认这句话是真的。"
        "听行想解决的就是这件事：把电脑上的事交出去之后，不看屏幕，也能知道它做成了没有。",
    ),
    (
        "第2段-思路和架构",
        "卡片2-架构图.png",
        "我们的做法是先约定、后核对。"
        "开始之前，把口头的目标变成一组程序能检查的完成条件，念给用户确认。"
        "做完之后，执行者不能自己说完成。结果由独立的验证程序逐条检查，"
        "再由一个看不到执行过程的验证智能体告诉用户。"
        "智能体搭在华为云 Agent Arts 上，通过自定义的 M C P 服务连到用户的电脑。",
    ),
    (
        "第9段-结尾",
        "卡片3-结果与范围.png",
        "这些是实测的结果，以及各自的适用范围。"
        "在平台上六次注入错误，全部被拦截。对照实验里四十六个错误检出四十一个，漏掉的五类我们都列了出来。"
        "听行还没有经过视障用户的试用，目前只能用在我们自建的模拟网站上。这是我们接下来要做的事。",
    ),
]


def speak_to_wav(text: str, target: Path) -> float:
    voice = win32com.client.Dispatch("SAPI.SpVoice")
    for candidate in voice.GetVoices():
        if "Chinese" in candidate.GetDescription() or "中文" in candidate.GetDescription():
            voice.Voice = candidate
            break
    stream = win32com.client.Dispatch("SAPI.SpFileStream")
    stream.Format.Type = 39  # 48kHz 16 位 单声道
    stream.Open(str(target), 3)
    voice.AudioOutputStream = stream
    voice.Speak(text)
    stream.Close()
    with wave.open(str(target), "rb") as handle:
        return handle.getnframes() / handle.getframerate()


def render(name: str, image: str, text: str, silent: bool) -> None:
    wav = OUT / f"{name}-解说.wav"
    spoken = speak_to_wav(text, wav)
    total = HEAD + spoken + TAIL
    fade = f"fade=t=in:st=0:d={FADE},fade=t=out:st={total - FADE:.2f}:d={FADE},format=yuv420p"
    target = OUT / (f"{name}-无声.mp4" if silent else f"{name}.mp4")
    command = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", "30", "-i", str(OUT / image)]
    if silent:
        command += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-vf", fade]
    else:
        command += ["-i", str(wav), "-vf", fade, "-af", f"adelay={int(HEAD * 1000)}:all=1,apad"]
    command += ["-t", f"{total:.2f}", "-c:v", "libx264", "-crf", "18", "-c:a", "aac", "-b:a", "192k", str(target)]
    subprocess.run(command, check=True)
    print(f"{target.name}  {total:.1f} 秒  {target.stat().st_size / 1024:.0f} KB")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--silent", action="store_true", help="只出无声版")
    args = parser.parse_args()
    for name, image, text in SEGMENTS:
        render(name, image, text, args.silent)


if __name__ == "__main__":
    main()
