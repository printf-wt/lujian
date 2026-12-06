"""把 SVG 图标渲染成 PNG。用本机的 Chrome 渲染，不需要额外安装图形库。

运行：uv run python scripts/render_icon.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "agentarts" / "图标"
SIZES = (512, 128)


def main() -> None:
    names = sys.argv[1:] or [p.stem for p in FOLDER.glob("*.svg")]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        for name in names:
            svg = (FOLDER / f"{name}.svg").read_text(encoding="utf-8")
            for size in SIZES:
                page = browser.new_page(viewport={"width": size, "height": size})
                page.set_content(
                    f"<style>html,body{{margin:0;background:transparent}}"
                    f"svg{{display:block;width:{size}px;height:{size}px}}</style>{svg}"
                )
                target = FOLDER / f"{name}-{size}.png"
                page.screenshot(path=str(target), omit_background=True)
                page.close()
                print(f"{target.name}  {target.stat().st_size / 1024:.1f} KB")
        browser.close()


if __name__ == "__main__":
    main()
