"""生成演示视频用的三张图：开场标题、架构图、结尾数据。1920x1080 的 PNG。

运行：uv run python scripts/render_cards.py
用本机的 Chrome 渲染，输出到 项目/材料素材/视频素材/。
结尾数据来自 experiments/results 下的对照实验记录和 材料素材 下的评估记录。
"""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT.parent / "材料素材" / "视频素材"
ICON = (ROOT / "agentarts" / "图标" / "听行图标.svg").read_text(encoding="utf-8")

BASE = """
<style>
  html, body { margin: 0; width: 1920px; height: 1080px; background: #14213D; color: #FFFFFF;
               font-family: "Microsoft YaHei", "微软雅黑", sans-serif; overflow: hidden; }
  .accent { color: #FCA311; }
  .muted { color: #B8C1D6; }
</style>
"""

TITLE = BASE + """
<style>
  .wrap { display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100%; }
  .icon svg { width: 220px; height: 220px; }
  h1 { font-size: 150px; margin: 36px 0 12px; letter-spacing: 12px; font-weight: 700; }
  .sub { font-size: 50px; margin: 0 0 70px; }
  .line { font-size: 44px; line-height: 1.7; text-align: center; }
  .foot { position: absolute; bottom: 60px; width: 100%; text-align: center; font-size: 30px; }
</style>
<div class="wrap">
  <div class="icon">ICON</div>
  <h1>听行</h1>
  <p class="sub muted">面向视障用户的可核对电脑代办智能体</p>
  <p class="line">把电脑上的事交给智能体之后<br><span class="accent">不看屏幕，也能知道它做成了没有</span></p>
</div>
<div class="foot muted">第十一届华为 ICT 大赛 · 创新赛 · 赛题 2 &nbsp;|&nbsp; 基于华为云 AgentArts 智能体开发平台</div>
"""

ARCH = BASE + """
<style>
  h2 { font-size: 60px; margin: 56px 0 6px 90px; }
  .tip { font-size: 30px; margin: 0 0 30px 90px; }
  .cols { display: flex; gap: 46px; padding: 0 90px; align-items: stretch; }
  .col { flex: 1; border: 3px solid #3A4A6B; border-radius: 26px; padding: 26px 30px 30px; background: #1B2A4A; }
  .col h3 { font-size: 40px; margin: 0 0 4px; }
  .where { font-size: 26px; margin: 0 0 22px; }
  .box { background: #24365C; border-radius: 16px; padding: 18px 22px; margin-bottom: 16px; }
  .box b { font-size: 32px; display: block; margin-bottom: 6px; }
  .box span { font-size: 25px; line-height: 1.45; display: block; }
  .key { border: 3px solid #FCA311; }
  .flow { display: flex; padding: 26px 90px 0; gap: 18px; align-items: center; font-size: 30px; }
  .step { background: #24365C; border-radius: 40px; padding: 14px 30px; white-space: nowrap; }
  .step.k { background: #FCA311; color: #14213D; font-weight: 700; }
  .arrow { color: #FCA311; font-size: 36px; }
</style>
<h2>三层架构</h2>
<p class="tip muted">AgentArts 负责理解、规划和判断；用户的电脑负责操作和取证；中间由自定义 MCP 服务连接</p>
<div class="cols">
  <div class="col">
    <h3 class="accent">AgentArts 平台</h3><p class="where muted">华为云</p>
    <div class="box"><b>主智能体</b><span>理解目标，把契约念给用户，调用技能执行，不通过就重做</span></div>
    <div class="box key"><b>“结果核对”工作流</b><span>独立验证 + 取证据 + 验证智能体。只看契约和证据，看不到对话</span></div>
    <div class="box"><b>知识库</b><span>契约模板、播报规范、异常处理手册</span></div>
  </div>
  <div class="col">
    <h3 class="accent">MCP 适配服务</h3><p class="where muted">华为云服务器</p>
    <div class="box"><b>7 个工具</b><span>启动技能、查询状态、暂停、恢复、独立验证、撤销、取证据</span></div>
    <div class="box"><b>任务队列与版本协议</b><span>暂停或改目标后版本号加一，旧版本的动作一律作废</span></div>
    <div class="box key"><b>确认只能来自本机</b><span>智能体没有“确认”这个工具，也没有对应的密钥</span></div>
  </div>
  <div class="col">
    <h3 class="accent">用户的电脑</h3><p class="where muted">Windows</p>
    <div class="box"><b>本地执行端</b><span>驱动浏览器、Excel、Word 完成操作，记录日志以便撤销</span></div>
    <div class="box key"><b>独立验证程序</b><span>用另一套代码读回结果，逐条对照契约，不引用执行端的代码</span></div>
    <div class="box"><b>交互客户端</b><span>语音播报、提示音、全局快捷键：暂停、同意、拒绝</span></div>
  </div>
</div>
<div class="flow">
  <span class="step">约定：念契约，用户同意</span><span class="arrow">→</span>
  <span class="step">执行：任务级技能</span><span class="arrow">→</span>
  <span class="step">检查：不通过就重做</span><span class="arrow">→</span>
  <span class="step k">宣告：只能由验证智能体来说</span>
</div>
"""

RESULT = BASE + """
<style>
  h2 { font-size: 60px; margin: 60px 0 34px 100px; }
  .grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 40px; padding: 0 100px; }
  .card { background: #1B2A4A; border: 3px solid #3A4A6B; border-radius: 26px; padding: 34px 38px; }
  .num { font-size: 120px; font-weight: 700; line-height: 1; }
  .unit { font-size: 44px; }
  .what { font-size: 36px; margin: 18px 0 14px; }
  .scope { font-size: 26px; line-height: 1.5; }
  .known { margin: 44px 100px 0; font-size: 31px; line-height: 1.75; }
  .known b { font-size: 36px; }
</style>
<h2>实测结果与适用范围</h2>
<div class="grid">
  <div class="card">
    <div class="num accent">6<span class="unit"> / 6</span></div>
    <p class="what">平台上注入的错误全部被拦截</p>
    <p class="scope muted">在 AgentArts 上 6 次让写表写错金额，执行者都自述完成，没有一次向用户错报。每种情形只运行了一到两轮</p>
  </div>
  <div class="card">
    <div class="num accent">41<span class="unit"> / 46</span></div>
    <p class="what">对照实验中检出的错误</p>
    <p class="scope muted">64 个案例，18 个无错误的案例误报为 0。实验不含大模型，错误类型由开发者设计，漏检的 5 类已列出</p>
  </div>
  <div class="card">
    <div class="num accent">18<span class="unit"> / 20</span></div>
    <p class="what">契约确认，人工逐条核对合格</p>
    <p class="scope muted">AgentArts 离线评估，两个评估器的平均分均为 0.95。样本由开发者自拟，只评第一句回复</p>
  </div>
</div>
<div class="known">
  <b class="accent">还没有做到的</b><br>
  尚未有视障用户试用 &nbsp;·&nbsp; 技能目前只能用于自建的模拟网站和固定格式的文档 &nbsp;·&nbsp; 模型偶尔会把内部思考当作回复输出
</div>
"""

CARDS = {
    "卡片1-开场标题": TITLE.replace("ICON", ICON),
    "卡片2-架构图": ARCH,
    "卡片3-结果与范围": RESULT,
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        for name, html in CARDS.items():
            page.set_content("<meta charset='utf-8'>" + html)
            target = OUT / f"{name}.png"
            page.screenshot(path=str(target))
            print(f"{target.name}  {target.stat().st_size / 1024:.0f} KB")
        browser.close()


if __name__ == "__main__":
    main()
