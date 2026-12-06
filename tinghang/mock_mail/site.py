"""模拟网页邮箱。全部为模拟数据，邮件不会真正发出。

启动：uv run python -m tinghang.mock_mail.site
页面：/login          登录（模拟账号见 config）
      /compose        写邮件
      /sent           已发送列表
      /sent/{编号}     已发送邮件详情
接口：/api/sent       已发送邮件记录（JSON）。需要审计密钥，供验证器独立核对，
                      相当于真实邮箱里直接查看"已发送"文件夹。
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import re
import threading
import time

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from tinghang import config

SESSION = hmac.new(
    config.MOCK_PASSWORD.encode(), ("mail|" + config.MOCK_USER).encode(), hashlib.sha256
).hexdigest()
ADDRESS = f"{config.MOCK_USER}@example.test"
ADDRESS_RE = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")

_lock = threading.Lock()
_store_file = config.state_dir() / "mock_mail.json"


def _load() -> list[dict]:
    if _store_file.exists():
        return json.loads(_store_file.read_text(encoding="utf-8"))
    return []


def _save(mails: list[dict]) -> None:
    _store_file.write_text(json.dumps(mails, ensure_ascii=False, indent=1), encoding="utf-8")


PAGE = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{title}</title></head>
<body>
<nav><a id="nav-compose" href="/compose">写邮件</a> <a id="nav-sent" href="/sent">已发送</a></nav>
<main>
<h1>{title}</h1>
{body}
</main>
</body>
</html>"""


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(title=title, body=body), status_code=status)


def logged_in(request: Request) -> bool:
    return hmac.compare_digest(request.cookies.get("mail_session", ""), SESSION)


LOGIN_FORM = """{notice}
<form method="post" action="/login">
<p><label for="username">账号</label> <input id="username" name="username" autocomplete="off"></p>
<p><label for="password">密码</label> <input id="password" name="password" type="password"></p>
<p><button type="submit" id="login-button">登录</button></p>
</form>"""

COMPOSE_FORM = """{notice}
<form method="post" action="/compose" enctype="multipart/form-data">
<p><label for="to">收件人</label> <input id="to" name="to" size="50" value="{to}"></p>
<p><label for="subject">主题</label> <input id="subject" name="subject" size="50" value="{subject}"></p>
<p><label for="body">正文</label><br><textarea id="body" name="body" rows="8" cols="60">{body}</textarea></p>
<p><label for="attachment">附件</label> <input id="attachment" name="attachment" type="file"></p>
<p><button type="submit" id="send-button">发送</button></p>
</form>"""


async def login(request: Request) -> Response:
    if request.method == "GET":
        return page("模拟邮箱登录", LOGIN_FORM.format(notice=""))
    form = await request.form()
    ok = hmac.compare_digest(str(form.get("username", "")), config.MOCK_USER) and hmac.compare_digest(
        str(form.get("password", "")), config.MOCK_PASSWORD
    )
    if not ok:
        notice = '<p role="alert" id="login-error">账号或密码不正确。</p>'
        return page("模拟邮箱登录", LOGIN_FORM.format(notice=notice), 401)
    response = RedirectResponse("/compose", status_code=303)
    response.set_cookie("mail_session", SESSION, httponly=True, samesite="lax")
    return response


async def index(request: Request) -> Response:
    return RedirectResponse("/compose" if logged_in(request) else "/login", status_code=303)


async def compose(request: Request) -> Response:
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    if request.method == "GET":
        return page("写邮件", COMPOSE_FORM.format(notice="", to="", subject="", body=""))
    form = await request.form()
    to = [a.strip() for a in re.split(r"[,;，；\s]+", str(form.get("to", ""))) if a.strip()]
    subject = str(form.get("subject", "")).strip()
    body = str(form.get("body", ""))
    problems = []
    if not to:
        problems.append("请填写收件人。")
    problems += [f"收件人地址 {a} 的格式不正确。" for a in to if not ADDRESS_RE.match(a)]
    if not subject:
        problems.append("请填写主题。")
    if problems:
        notice = '<p role="alert" id="compose-error">' + " ".join(problems) + "</p>"
        return page(
            "写邮件",
            COMPOSE_FORM.format(
                notice=notice,
                to=html.escape(", ".join(to)),
                subject=html.escape(subject),
                body=html.escape(body),
            ),
            400,
        )
    attachments = []
    upload = form.get("attachment")
    if upload is not None and getattr(upload, "filename", ""):
        data = await upload.read()
        attachments.append(
            {
                "name": upload.filename,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    with _lock:
        mails = _load()
        mail = {
            "id": len(mails) + 1,
            "from": ADDRESS,
            "to": to,
            "subject": subject,
            "body": body,
            "attachments": attachments,
            "sent_at": time.time(),
            "sent_at_text": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        mails.append(mail)
        _save(mails)
    return RedirectResponse(f"/sent/{mail['id']}?just=1", status_code=303)


async def sent_list(request: Request) -> Response:
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    with _lock:
        mails = _load()
    rows = "".join(
        f'<li><a class="sent-link" href="/sent/{m["id"]}">{html.escape(m["subject"])}'
        f'，发给 {html.escape("、".join(m["to"]))}，{m["sent_at_text"]}</a></li>'
        for m in reversed(mails)
    )
    return page("已发送", f'<ul id="sent-list">{rows}</ul>' if rows else "<p>还没有已发送的邮件。</p>")


async def sent_detail(request: Request) -> Response:
    if not logged_in(request):
        return RedirectResponse("/login", status_code=303)
    with _lock:
        mails = {m["id"]: m for m in _load()}
    mail = mails.get(int(request.path_params["mail_id"]))
    if mail is None:
        return page("未找到邮件", "<p>没有这封邮件。</p>", 404)
    notice = (
        f'<p role="status" id="send-ok" data-mail-id="{mail["id"]}">发送成功。</p>'
        if request.query_params.get("just")
        else ""
    )
    attachments = "、".join(html.escape(a["name"]) for a in mail["attachments"]) or "无"
    body = (
        f"{notice}<dl>"
        f'<dt>收件人</dt><dd id="mail-to">{html.escape("、".join(mail["to"]))}</dd>'
        f'<dt>主题</dt><dd id="mail-subject">{html.escape(mail["subject"])}</dd>'
        f'<dt>附件</dt><dd id="mail-attachments">{attachments}</dd>'
        f'<dt>发送时间</dt><dd id="mail-time">{mail["sent_at_text"]}</dd>'
        f'</dl><pre id="mail-body">{html.escape(mail["body"])}</pre>'
    )
    return page("邮件详情", body)


async def api_sent(request: Request) -> Response:
    given = request.headers.get("x-audit-key", "")
    if not hmac.compare_digest(given, config.MOCK_MAIL_AUDIT_KEY):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    with _lock:
        return JSONResponse({"mails": _load()})


app = Starlette(
    routes=[
        Route("/", index),
        Route("/login", login, methods=["GET", "POST"]),
        Route("/compose", compose, methods=["GET", "POST"]),
        Route("/sent", sent_list),
        Route("/sent/{mail_id:int}", sent_detail),
        Route("/api/sent", api_sent),
    ]
)


def main() -> None:
    uvicorn.run(app, host="127.0.0.1", port=config.MOCK_MAIL_PORT, log_level="warning")


if __name__ == "__main__":
    main()
