"""模拟账单网站。全部为模拟数据，不含真实个人信息。

启动：uv run python -m tinghang.mock_bills.site
页面：/login                         登录（模拟账号见 config）
      /bills?month=2026-10           账单列表
      /bills/{项目}/{月份}            单张账单详情，可选 delay=秒数 模拟加载延迟
      /download/{项目}/{月份}         下载电子账单（PDF）
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import io
import re

import uvicorn
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from tinghang import config

ITEMS = {
    "电费": {"company": "示例市供电公司", "account": "3301 0042 7781", "base": 80, "span": 90},
    "水费": {"company": "示例市自来水公司", "account": "5512 0090 3364", "base": 60, "span": 60},
    "燃气费": {"company": "示例市燃气公司", "account": "7720 0015 9052", "base": 70, "span": 110},
}

# 演示案例使用的固定金额（参赛方案）。
FIXED = {
    ("电费", "2026-10"): "112.50",
    ("水费", "2026-10"): "98.30",
    ("燃气费", "2026-10"): "125.20",
}

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
SESSION = hmac.new(
    config.MOCK_PASSWORD.encode(), config.MOCK_USER.encode(), hashlib.sha256
).hexdigest()

pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))


def amount_for(item: str, month: str) -> str:
    """返回账单金额（两位小数的字符串）。未固定的月份按哈希生成，结果稳定可复现。"""
    if (item, month) in FIXED:
        return FIXED[(item, month)]
    info = ITEMS[item]
    digest = hashlib.sha256(f"{item}|{month}".encode()).digest()
    cents = info["base"] * 100 + int.from_bytes(digest[:4], "big") % (info["span"] * 100)
    cents -= cents % 10
    return f"{cents / 100:.2f}"


def month_text(month: str) -> str:
    year, mon = month.split("-")
    return f"{year} 年 {int(mon)} 月"


def download_name(item: str, month: str) -> str:
    """电子账单的下载文件名。刻意不含项目和月份，模拟真实网站的流水号命名。"""
    serial = int.from_bytes(hashlib.sha256(f"dl|{item}|{month}".encode()).digest()[:4], "big")
    return f"ebill_{serial % 10**8:08d}.pdf"


def bill_fields(item: str, month: str) -> list[tuple[str, str, str]]:
    info = ITEMS[item]
    return [
        ("bill-item", "缴费项目", item),
        ("bill-month", "账单月份", month_text(month)),
        ("bill-month-code", "账期", month),
        ("bill-company", "收费单位", info["company"]),
        ("bill-account", "户号", info["account"]),
        ("bill-amount", "应缴金额", f"{amount_for(item, month)} 元"),
    ]


def bill_pdf(item: str, month: str) -> bytes:
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, invariant=1)
    page.setTitle(f"{item}电子账单 {month}")
    page.setFont("STSong-Light", 18)
    page.drawString(72, 770, f"{item}电子账单")
    page.setFont("STSong-Light", 12)
    for index, (_, label, value) in enumerate(bill_fields(item, month)):
        page.drawString(72, 730 - 24 * index, f"{label}：{value}")
    page.drawString(72, 730 - 24 * 7, "本账单为演示用模拟数据。")
    page.save()
    return buffer.getvalue()


PAGE = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{title}</title></head>
<body>
<main>
<h1>{title}</h1>
{body}
</main>
</body>
</html>"""


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(title=title, body=body), status_code=status)


def logged_in(request: Request) -> bool:
    return hmac.compare_digest(request.cookies.get("session", ""), SESSION)


LOGIN_FORM = """{notice}
<form method="post" action="/login">
<p><label for="username">账号</label> <input id="username" name="username" autocomplete="off"></p>
<p><label for="password">密码</label> <input id="password" name="password" type="password"></p>
<p><button type="submit" id="login-button">登录</button></p>
</form>"""


async def login(request: Request) -> Response:
    if request.method == "GET":
        return page("生活缴费账单查询（模拟）登录", LOGIN_FORM.format(notice=""))
    form = await request.form()
    ok = hmac.compare_digest(str(form.get("username", "")), config.MOCK_USER) and hmac.compare_digest(
        str(form.get("password", "")), config.MOCK_PASSWORD
    )
    if not ok:
        notice = '<p role="alert" id="login-error">账号或密码不正确。</p>'
        return page("生活缴费账单查询（模拟）登录", LOGIN_FORM.format(notice=notice), 401)
    response = RedirectResponse("/bills", status_code=303)
    response.set_cookie("session", SESSION, httponly=True, samesite="lax")
    return response


async def index(request: Request) -> Response:
    return RedirectResponse("/bills" if logged_in(request) else "/login", status_code=303)


async def bill_list(request: Request) -> Response:
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    month = request.query_params.get("month", "2026-10")
    if not MONTH_RE.match(month):
        return page("账单列表", '<p role="alert">月份格式不正确，应形如 2026-10。</p>', 400)
    links = "".join(
        f'<li><a class="bill-link" data-item="{item}" href="/bills/{item}/{month}">'
        f"{item} {month_text(month)}</a></li>"
        for item in ITEMS
    )
    form = (
        '<form method="get" action="/bills">'
        f'<label for="month">账期</label> <input id="month" name="month" value="{month}">'
        ' <button type="submit" id="query-button">查询</button></form>'
    )
    return page(f"账单列表 {month_text(month)}", f'{form}<ul id="bill-list">{links}</ul>')


async def bill(request: Request) -> Response:
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    item = request.path_params["item"]
    month = request.path_params["month"]
    if item not in ITEMS or not MONTH_RE.match(month):
        return page("未找到账单", "<p>没有这张账单。</p>", 404)
    # 页面延迟：网址里的 delay 参数，或者环境变量设置的慢速模式，取较大者。
    delay = min(max(float(request.query_params.get("delay", 0)), config.MOCK_BILL_DELAY), 30)
    if delay > 0:
        await asyncio.sleep(delay)
    rows = "".join(
        f'<dt>{label}</dt><dd id="{fid}">{html.escape(value)}</dd>'
        for fid, label, value in bill_fields(item, month)
    )
    links = (
        f'<p><a id="download-link" href="/download/{item}/{month}">下载电子账单</a></p>'
        f'<p><a id="back-link" href="/bills?month={month}">返回账单列表</a></p>'
    )
    return page(f"{item}账单 {month_text(month)}", f"<dl>{rows}</dl>{links}")


async def download(request: Request) -> Response:
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    item = request.path_params["item"]
    month = request.path_params["month"]
    if item not in ITEMS or not MONTH_RE.match(month):
        return page("未找到账单", "<p>没有这张账单。</p>", 404)
    return Response(
        bill_pdf(item, month),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{download_name(item, month)}"'},
    )


app = Starlette(
    routes=[
        Route("/", index),
        Route("/login", login, methods=["GET", "POST"]),
        Route("/bills", bill_list),
        Route("/bills/{item}/{month}", bill),
        Route("/download/{item}/{month}", download),
    ]
)


def main() -> None:
    uvicorn.run(app, host="127.0.0.1", port=config.MOCK_BILLS_PORT, log_level="warning")


if __name__ == "__main__":
    main()
