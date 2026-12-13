"""生成视频用的卡片（1920x1080 PNG）和字幕叠加层（透明 PNG）。
用法：python make_cards.py  → 输出到 ../cards/
"""
import pathlib, subprocess, html

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "视频素材" / "cards"
OUT.mkdir(exist_ok=True)
LOGO = (ROOT / "图" / "logo" / "logo_横版_透明.png").as_uri()
ICON = (ROOT / "图" / "logo" / "logo_icon_256.png").as_uri()
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

BASE = """<html><head><meta charset="utf-8"><style>
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:1920px;height:1080px;overflow:hidden;font-family:"Microsoft YaHei","PingFang SC",sans-serif}
body.card{background:#fff;color:#0f2a4a;display:flex;flex-direction:column;align-items:center;justify-content:center}
body.ov{background:transparent}
.navy{color:#0f2a4a}.muted{color:#64748b}.red{color:#b4233a}.green{color:#15803d}
</style></head><body class="%s">%s</body></html>"""

CARDS = {
 "card_title": ("card", f"""
  <img src="{LOGO}" style="height:230px">
  <div style="font-size:62px;font-weight:bold;margin-top:40px">路鉴——可核验的交通事故责任研判助手</div>
  <div class="muted" style="font-size:32px;margin-top:28px">基于华为云 AgentArts 智能体开发平台</div>
  <div class="muted" style="font-size:28px;margin-top:70px">中南林业科技大学 · 爱莉希雅</div>"""),
 "card_pain": ("card", """
  <div style="font-size:44px;font-weight:bold;margin-bottom:60px">遇上剐蹭、追尾，第一反应往往是：</div>
  <div style="display:grid;grid-template-columns:1fr 1fr;gap:36px 60px">
   <div style="font-size:52px;border-left:10px solid #b4233a;padding:18px 34px;background:#fdf2f4">报不报警？</div>
   <div style="font-size:52px;border-left:10px solid #b4233a;padding:18px 34px;background:#fdf2f4">能不能挪车？</div>
   <div style="font-size:52px;border-left:10px solid #b4233a;padding:18px 34px;background:#fdf2f4">该拍哪些照片？</div>
   <div style="font-size:52px;border-left:10px solid #b4233a;padding:18px 34px;background:#fdf2f4">签不签对方递来的协议？</div>
  </div>
  <div style="font-size:34px;margin-top:70px">全国机动车驾驶人已达 <b class="red">5.59 亿</b></div>
  <div class="muted" style="font-size:22px;margin-top:18px">数据来源：公安部，2026 年 1 月</div>"""),
 "card_claim": ("card", """
  <div style="font-size:46px;color:#94a3b8;text-decoration:line-through;text-decoration-color:#b4233a;text-decoration-thickness:6px">通用聊天机器人：可能编造不存在的法条</div>
  <div style="font-size:78px;font-weight:bold;margin-top:90px;letter-spacing:6px">依据可查 · 日期可算 · 材料可用</div>"""),
 "card_act2": ("card", """
  <div class="muted" style="font-size:36px">第二幕</div>
  <div style="font-size:72px;font-weight:bold;margin-top:24px">在 AgentArts 上构建</div>"""),
 "card_act3": ("card", """
  <div class="muted" style="font-size:36px">第三幕</div>
  <div style="font-size:72px;font-weight:bold;margin-top:24px">在网页应用中实际运行</div>"""),
 "card_data": ("card", """
  <div style="font-size:46px;font-weight:bold;margin-bottom:56px">24 条评测集 · 网页应用实测两轮</div>
  <div style="display:grid;grid-template-columns:repeat(5,300px);gap:28px">
   %s
  </div>
  <div class="muted" style="font-size:24px;margin-top:56px">评测用例与期望由开发者自拟，样本量小，数字仅说明在这 24 种说法下的表现</div>""" % "".join(
     f'<div style="border:3px solid #dbe3ee;border-radius:18px;padding:34px 10px;text-align:center"><div style="font-size:64px;font-weight:bold;color:#1d4ed8">{v}</div><div style="font-size:28px;margin-top:16px">{k}</div></div>'
     for v, k in [("21/21", "法规引用核实"), ("8/8", "缺失信息追问"), ("11/11", "责任分类一致"), ("5/5", "安全提示置顶"), ("28 秒", "研判耗时中位数")])),
 "card_end": ("card", f"""
  <img src="{LOGO}" style="height:200px">
  <div style="font-size:40px;margin-top:50px">事故发生后最慌乱的几分钟里，让驾驶员心里有底、手里有据</div>
  <div class="muted" style="font-size:26px;margin-top:40px">路鉴给出的是非官方初步意见，正式责任以交警出具的事故认定书为准</div>
  <div class="muted" style="font-size:28px;margin-top:60px">中南林业科技大学 · 爱莉希雅</div>"""),
}

# 字幕叠加层：画面上方居中的深色标签
CAPTIONS = {
 "cap_kb": "3 部法规 · 353 条官方全文 · 一条法规一个分段",
 "cap_hit": "命中测试：混合检索 + 精排，口语提问也能命中",
 "cap_wf": "工作流“事故研判”：29 个节点（6 大模型 · 8 代码 · 7 提问器）",
 "cap_code": "⑪ 条款核对：引用的条款必须出现在本次检索原文中（代码完成）",
 "cap_agent": "智能体“路鉴”：挂载工作流 + 处置指引库，发布为网页应用",
 "cap_c1": "案例一：信息完整 → 完整研判报告",
 "cap_c1b": "依据可查 · 截止日期算到具体某一天 · 协议书草稿直接可用",
 "cap_c2": "案例二：缺什么只问什么（只追问双方动作）",
 "cap_c2b": "补全后继续分析：转弯车让直行车（实施条例第五十二条）",
 "cap_c3": "案例三：逃逸 → 第一行先提示报警（安全前置）",
 "cap_c4": "案例四：上传行车记录仪截图，看图识别事故要素",
}

def ov(text, speed=None):
    chip = f'<div style="position:absolute;bottom:22px;left:50%;transform:translateX(-50%);background:rgba(15,42,74,.92);color:#fff;font-size:34px;padding:14px 34px;border-radius:12px;white-space:nowrap">{html.escape(text)}</div>' if text else ""
    sp = f'<div style="position:absolute;right:40px;bottom:110px;background:rgba(180,35,58,.92);color:#fff;font-size:30px;padding:10px 24px;border-radius:10px">已加速 ×{speed}</div>' if speed else ""
    return chip + sp

def render(name, cls, body):
    f = OUT / f"{name}.html"
    f.write_text(BASE % (cls, body), encoding="utf-8")
    args = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
            "--window-size=1920,1080", f"--screenshot={OUT / (name + '.png')}", f.as_uri()]
    if cls == "ov":
        args.insert(3, "--default-background-color=00000000")
    subprocess.run(args, check=True, capture_output=True)
    f.unlink()

for n, (c, b) in CARDS.items():
    render(n, c, b)
for n, t in CAPTIONS.items():
    render(n, "ov", ov(t))
for s in (1.25, 1.5, 2, 4, 6):
    render(f"spd_{s:g}", "ov", ov("", f"{s:g}"))
print(sorted(p.name for p in OUT.glob("*.png")))
