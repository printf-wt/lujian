"""把 clips/ 下的录屏片段 + cards/ 下的卡片按脚本顺序拼成粗剪版（无配音）。
用法：python assemble.py  → ../路鉴_演示视频_粗剪.mp4
每段：(素材, 起点秒, 终点秒, 倍速, 字幕叠加层)；素材为 card_* 时，起止参数换成时长。
"""
import pathlib, subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
CL, CA, SEG = ROOT / "clips", ROOT / "cards", ROOT / "segments"
SEG.mkdir(exist_ok=True)

TIMELINE = [
    # 第一幕：痛点
    ("card_title", 5), ("card_pain", 12), ("card_claim", 7),
    # 第二幕：平台构建
    ("card_act2", 2.5),
    ("p1_知识库", 0, 40, 2, "cap_kb"),
    ("p1_知识库", 44, 50, 1, "cap_hit"),
    ("p1_知识库", 109, 121, 1, "cap_hit"),
    ("p2_工作流画布", 0, 49.8, 1.25, "cap_wf"),
    ("p3_条款核对代码", 0, 12, 1, "cap_code"),
    ("p3_条款核对代码", 12, 58, 4, "cap_code"),
    ("p4_智能体配置", 0, 36, 1.5, "cap_agent"),
    # 第三幕：实际运行
    ("card_act3", 2.5),
    ("c1_完整报告", 0, 3, 1, "cap_c1"),
    ("c1_完整报告", 3, 24, 6, "cap_c1"),
    ("c1_报告浏览", 0, 62, 1, "cap_c1b"),
    ("c2_定向追问", 0, 2, 1, "cap_c2"),
    ("c2_定向追问", 2, 8, 4, "cap_c2"),
    ("c2_定向追问", 8, 19, 1, "cap_c2"),
    ("c2_定向追问", 19, 40, 6, "cap_c2b"),
    ("c2_定向追问", 49, 72, 1, "cap_c2b"),
    ("c3_安全前置", 0, 4.5, 1, "cap_c3"),
    ("c3_安全前置", 4.5, 14, 4, "cap_c3"),
    ("c3_安全前置", 14, 25.6, 1, "cap_c3"),
    ("c4_上传图片_b", 0, 5, 1, "cap_c4"),
    ("c4_上传图片_b", 5, 31, 6, "cap_c4"),
    ("c4_上传图片_b", 41, 60.9, 1, "cap_c4"),
    # 第四幕：效果与总结
    ("card_data", 14), ("card_end", 8),
]

ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", "30",
       "-c:a", "aac", "-ar", "48000", "-ac", "2", "-shortest"]
SIL = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]

def run(args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)

files = []
for i, item in enumerate(TIMELINE):
    out = SEG / f"{i:02d}.mp4"
    if item[0].startswith("card_"):
        name, dur = item
        fade = f"fade=in:st=0:d=0.5,fade=out:st={dur - 0.5}:d=0.5"
        run(["-loop", "1", "-t", str(dur), "-i", str(CA / f"{name}.png"), *SIL,
             "-vf", f"scale=1920:1080,{fade}", "-t", str(dur), *ENC, str(out)])
    else:
        name, a, b, spd, cap = item
        inputs = ["-ss", str(a), "-t", str(b - a), "-i", str(CL / f"{name}.mp4"), "-i", str(CA / f"{cap}.png")]
        fc = f"[0:v]setpts=(PTS-STARTPTS)/{spd},fps=30[v];[v][1:v]overlay[o]"
        last = "[o]"
        if spd != 1:
            inputs += ["-i", str(CA / f"spd_{spd:g}.png")]
            fc += ";[o][2:v]overlay[o2]"
            last = "[o2]"
        run([*inputs, *SIL, "-filter_complex", fc, "-map", last, "-map", f"{inputs.count('-i')}:a",
             "-t", f"{(b - a) / spd:.3f}", *ENC, str(out)])
    files.append(out)
    print(i, item[0], "ok")

lst = SEG / "list.txt"
lst.write_text("".join(f"file '{f.as_posix()}'\n" for f in files), encoding="utf-8")
final = ROOT / "路鉴_演示视频_粗剪.mp4"
run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(final)])
print("->", final)
