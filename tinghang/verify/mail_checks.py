"""已发送邮件的独立核对。

验证器不看执行者说自己发了什么，而是直接读取邮箱的"已发送"记录，
核对这次任务里实际发出的邮件：发了几封、发给了谁、附件内容是不是约定的那个文件。
发送无法撤回，所以发错了更要第一时间如实告诉用户。
"""

from __future__ import annotations

from typing import Any, Callable

import httpx

from tinghang.verify import snapshot

Result = tuple[bool, str]
CONDITIONS: dict[str, Callable[[dict[str, Any], Any], Result]] = {}


def _register(name: str):
    def wrap(func):
        CONDITIONS[name] = func
        return func

    return wrap


def _task_mails(cond: dict[str, Any], env) -> tuple[list[dict[str, Any]] | None, str]:
    """本任务开始之后发出的、主题与契约一致的邮件。返回 (邮件列表, 失败原因)。"""
    key = f"mails:{cond['subject']}"
    if key not in env.cache:
        started = snapshot.load(env.evidence_dir, "initial")
        if started is None:
            env.cache[key] = (None, "没有任务开始时的记录，无法确定哪些邮件属于本任务")
        else:
            try:
                response = httpx.get(
                    env.services["mail_url"] + "/api/sent",
                    headers={"X-Audit-Key": env.services["mail_audit_key"]},
                    timeout=15,
                    trust_env=False,
                )
                response.raise_for_status()
                mails = [
                    m
                    for m in response.json()["mails"]
                    if m["sent_at"] >= started["taken_ts"] and m["subject"] == cond["subject"]
                ]
                env.cache[key] = (mails, "")
            except (httpx.HTTPError, KeyError) as exc:
                env.cache[key] = (None, f"无法读取邮箱的已发送记录：{type(exc).__name__}")
    return env.cache[key]


@_register("mail_sent_once")
def _mail_sent_once(cond, env) -> Result:
    mails, error = _task_mails(cond, env)
    if mails is None:
        return False, error
    if not mails:
        return False, f"已发送中没有主题为“{cond['subject']}”的邮件"
    if len(mails) > 1:
        return False, f"主题为“{cond['subject']}”的邮件发了 {len(mails)} 封"
    return True, f"已发送中有 1 封主题为“{cond['subject']}”的邮件，发送时间 {mails[0]['sent_at_text']}"


@_register("mail_recipients_exact")
def _mail_recipients_exact(cond, env) -> Result:
    mails, error = _task_mails(cond, env)
    if mails is None:
        return False, error
    if not mails:
        return False, "没有可核对的邮件"
    expected = [cond["to_email"]]
    wrong = [m for m in mails if m["to"] != expected]
    if wrong:
        actual = "、".join(wrong[0]["to"])
        return False, f"邮件发给了 {actual}，约定的收件人是 {cond['to_email']}"
    return True, f"收件人只有 {cond['to_email']}"


@_register("mail_attachment_matches")
def _mail_attachment_matches(cond, env) -> Result:
    mails, error = _task_mails(cond, env)
    if mails is None:
        return False, error
    if not mails:
        return False, "没有可核对的邮件"
    attachments = mails[-1]["attachments"]
    expected = cond.get("attachment")
    if expected is None:
        if attachments:
            return False, f"约定不带附件，但邮件带了 {attachments[0]['name']}"
        return True, "邮件没有附件，与约定一致"
    path = env.resolve(expected)
    if not path.is_file():
        return False, f"约定的附件文件不存在：{path.name}"
    if len(attachments) != 1:
        return False, f"邮件有 {len(attachments)} 个附件，约定是 1 个"
    attached = attachments[0]
    if attached["sha256"] != snapshot.file_hash(path):
        return False, f"邮件里的附件 {attached['name']} 与约定的文件 {path.name} 内容不一致"
    if attached["name"] != path.name:
        return False, f"附件内容正确，但文件名是 {attached['name']}，不是 {path.name}"
    return True, f"附件 {attached['name']} 与约定的文件内容完全一致"


@_register("mail_body_contains")
def _mail_body_contains(cond, env) -> Result:
    mails, error = _task_mails(cond, env)
    if mails is None:
        return False, error
    if not mails:
        return False, "没有可核对的邮件"
    body = mails[-1]["body"]
    missing = [text for text in cond["texts"] if text not in body]
    if missing:
        return False, "正文中没有提到：" + "、".join(missing)
    return True, "正文中提到了：" + "、".join(cond["texts"])
