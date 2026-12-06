"""技能层：任务级技能。每个技能在步骤边界调用 ctx.checkpoint()，以便及时响应暂停。

技能对文件系统的改动都经过 journal 登记，以支持撤销。
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from tinghang import config
from tinghang.local import journal

DONE = "done"
FAILED = "failed"
NEEDS_REVIEW = "needs_review"
AWAITING = "awaiting_confirmation"

KNOWN_ITEMS = ("电费", "水费", "燃气费")
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class Aborted(Exception):
    """任务已暂停或版本已变更，当前动作应立即停止。"""

    def __init__(self, completed_steps: list[str]):
        super().__init__("任务已暂停或目标已变更")
        self.completed_steps = completed_steps


@dataclass
class Context:
    task_id: str
    task_version: int
    job_id: str
    checkpoint: Callable[[], None]  # 版本过期或暂停时抛出 Aborted
    confirmed: dict[str, Any] | None = None  # 用户已确认时，带回确认时的预览


@dataclass
class Outcome:
    status: str
    result: dict[str, Any]
    evidence: list[dict[str, Any]]


def task_evidence_dir(task_id: str) -> Path:
    safe = re.sub(r"[^\w\-]", "_", task_id)
    path = config.evidence_dir() / safe
    path.mkdir(parents=True, exist_ok=True)
    return path


def source_bill_path(task_id: str, item: str, month: str) -> Path:
    """来源账单原文的保存位置。验证器按同一约定查找文件，但自行解析内容。"""
    return task_evidence_dir(task_id) / f"{item}_{month}.html"


def _check_bill_args(params: dict[str, Any]) -> tuple[str, list[str]] | Outcome:
    month = params.get("month")
    items = params.get("items")
    if not isinstance(month, str) or not MONTH_RE.match(month):
        return Outcome(FAILED, {"message": "参数 month 应形如 2026-10。"}, [])
    if not isinstance(items, list) or not items:
        return Outcome(FAILED, {"message": "参数 items 应为非空列表。"}, [])
    unknown = [i for i in items if i not in KNOWN_ITEMS]
    if unknown:
        return Outcome(
            FAILED,
            {"message": f"不支持的账单项目：{unknown}。可选：{list(KNOWN_ITEMS)}。"},
            [],
        )
    return month, list(dict.fromkeys(items))


def _take_fault(kind: str) -> dict[str, Any] | None:
    """测试钩子：读取并消耗一次性的错误注入文件。

    用于演示"执行者自述完成但实际做错"的情形。文件由测试脚本放置，
    智能体和技能参数都无法触发它。kind 不匹配时不消耗。
    """
    fault_file = config.state_dir() / "fault.json"
    if not fault_file.exists():
        return None
    fault = json.loads(fault_file.read_text(encoding="utf-8"))
    if fault.get("kind", "amount") != kind:
        return None
    fault_file.unlink(missing_ok=True)
    return fault


# ---------------------------------------------------------------- ping


def ping(ctx: Context, params: dict[str, Any]) -> Outcome:
    return Outcome(
        DONE,
        {
            "message": "本地执行端在线。",
            "computer": platform.node(),
            "system": platform.platform(),
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
        [],
    )


# ---------------------------------------------------------------- 账单获取

_FIELD_RE = {
    "item": re.compile(r'id="bill-item">([^<]+)<'),
    "month": re.compile(r'id="bill-month-code">([^<]+)<'),
    "company": re.compile(r'id="bill-company">([^<]+)<'),
    "account": re.compile(r'id="bill-account">([^<]+)<'),
    "amount": re.compile(r'id="bill-amount">\s*([0-9]+(?:\.[0-9]+)?)\s*元'),
}


def _parse_bill(page: str) -> dict[str, str]:
    fields = {}
    for name, pattern in _FIELD_RE.items():
        match = pattern.search(page)
        if not match:
            raise ValueError(f"账单页面缺少字段 {name}")
        fields[name] = match.group(1).strip()
    return fields


def _unique(path: Path) -> Path:
    """同名文件已存在时按浏览器的习惯加序号。"""
    candidate, n = path, 1
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def bills_fetch(ctx: Context, params: dict[str, Any]) -> Outcome:
    """操作真实浏览器：登录账单网站，逐张打开账单，保存页面原文并下载电子账单。"""
    from playwright.sync_api import sync_playwright  # 延迟导入，启动更快

    checked = _check_bill_args(params)
    if isinstance(checked, Outcome):
        return checked
    month, items = checked
    delay = float(params.get("delay", 0))
    want_download = bool(params.get("download", True))
    base = config.MOCK_BILLS_URL

    bills: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    completed: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel=config.BROWSER_CHANNEL, headless=config.BROWSER_HEADLESS
        )
        try:
            page = browser.new_context(accept_downloads=True).new_page()
            page.goto(base + "/")
            if page.locator("#login-button").count():
                page.fill("#username", config.MOCK_USER)
                page.fill("#password", config.MOCK_PASSWORD)
                page.click("#login-button")
                if page.locator("#login-error").count():
                    return Outcome(
                        FAILED, {"message": "账单网站登录失败：账号或密码不正确。"}, []
                    )
                completed.append("已登录账单网站")
            page.fill("#month", month)
            page.click("#query-button")

            for item in items:
                try:
                    ctx.checkpoint()
                except Aborted as exc:
                    exc.completed_steps = completed
                    raise
                link = page.locator(f'a.bill-link[data-item="{item}"]')
                if link.count() == 0:
                    return Outcome(
                        FAILED,
                        {
                            "message": f"账单列表中没有 {month} 的{item}账单。",
                            "completed_steps": completed,
                        },
                        evidence,
                    )
                if delay:
                    page.goto(f"{base}/bills/{quote(item)}/{month}?delay={delay}")
                else:
                    link.click()
                if page.locator("#bill-amount").count() == 0:
                    return Outcome(
                        FAILED,
                        {
                            "message": f"没有找到 {month} 的{item}账单。",
                            "completed_steps": completed,
                        },
                        evidence,
                    )
                url = page.url
                content = page.content()
                fields = _parse_bill(content)
                raw_path = source_bill_path(ctx.task_id, item, month)
                raw_path.write_text(content, encoding="utf-8")
                record = {
                    "item": fields["item"],
                    "month": fields["month"],
                    "amount": fields["amount"],
                    "company": fields["company"],
                    "account_tail": re.sub(r"\D", "", fields["account"])[-4:],
                }
                source = {
                    **record,
                    "url": url,
                    "raw_file": str(raw_path),
                    "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                    "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                if want_download:
                    with page.expect_download() as waiting:
                        page.click("#download-link")
                    download = waiting.value
                    target = _unique(config.downloads_dir() / download.suggested_filename)
                    journal.will_create(ctx.task_id, target)
                    download.save_as(str(target))
                    record["downloaded_file"] = target.name
                    source["downloaded_file"] = str(target)
                bills.append(record)
                evidence.append(
                    {
                        "evidence_id": f"{ctx.task_id}:source:{item}:{month}",
                        "kind": "source_bill",
                        "item": item,
                        "data": source,
                    }
                )
                completed.append(f"已获取{item}账单")
                page.click("#back-link")
        finally:
            browser.close()

    total = sum(Decimal(b["amount"]) for b in bills)
    message = f"已获取 {len(bills)} 张账单。"
    if want_download:
        message = f"已获取 {len(bills)} 张账单，电子账单已下载到下载文件夹。"
    return Outcome(DONE, {"message": message, "bills": bills, "total": f"{total:.2f}"}, evidence)


# ---------------------------------------------------------------- 表格写入


def sheet_write(ctx: Context, params: dict[str, Any]) -> Outcome:
    from tinghang.local import sheet_excel  # 延迟导入，避免无 Excel 环境下无法启动

    checked = _check_bill_args(params)
    if isinstance(checked, Outcome):
        return checked
    month, items = checked
    filename = str(params.get("filename") or "").strip()
    if not filename or re.search(r'[\\/:*?"<>|]', filename):
        return Outcome(FAILED, {"message": "参数 filename 为空或包含非法字符。"}, [])
    overwrite = bool(params.get("overwrite", False))

    # 金额取自本任务已保存的来源账单，不经过大模型转述。
    rows: list[tuple[str, str, Decimal]] = []
    missing = []
    for item in items:
        raw_path = source_bill_path(ctx.task_id, item, month)
        if not raw_path.exists():
            missing.append(item)
            continue
        fields = _parse_bill(raw_path.read_text(encoding="utf-8"))
        rows.append((item, month, Decimal(fields["amount"])))
    if missing:
        return Outcome(
            FAILED,
            {"message": f"缺少来源账单：{missing}。请先用 bills_fetch 获取。"},
            [],
        )

    target = config.bills_dir() / f"{filename}.xlsx"
    if target.exists() and not overwrite:
        return Outcome(
            NEEDS_REVIEW,
            {
                "message": f"账单文件夹中已有同名文件 {target.name}。"
                "请询问用户是覆盖还是换一个文件名。",
                "existing_file": str(target),
            },
            [],
        )

    ctx.checkpoint()

    intended_total = sum(amount for _, _, amount in rows)
    written = list(rows)
    fault = _take_fault("amount")
    if fault:
        written = [
            (item, m, Decimal(str(fault["amount"])) if item == fault["item"] else amount)
            for item, m, amount in written
        ]
    written_total = sum(amount for _, _, amount in written)

    journal.will_create(ctx.task_id, target)  # 覆盖已有文件前会先备份
    sheet_excel.write_bill_sheet(target, written, written_total)

    data = target.read_bytes()
    # 结果摘要是执行者的自述：它报告的是自己打算写入的内容。
    # 实际写入是否一致，只能由独立验证判定。
    return Outcome(
        DONE,
        {
            "message": f"已保存 {target.name}，{len(rows)} 项共 {intended_total:.2f} 元。",
            "file": str(target),
            "rows": [
                {"item": item, "month": m, "amount": f"{amount:.2f}"} for item, m, amount in rows
            ],
            "total": f"{intended_total:.2f}",
        },
        [
            {
                "evidence_id": f"{ctx.task_id}:artifact:{filename}:v{ctx.task_version}",
                "kind": "artifact",
                "item": None,
                "data": {
                    "file": str(target),
                    "size_bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "written_by": "Microsoft Excel",
                },
            }
        ],
    )


# ---------------------------------------------------------------- 文件归档


def _archive_name(month: str, item: str) -> str:
    return f"{month}_{item}账单.pdf"


def _identify_pdf(path: Path) -> tuple[str, str] | None:
    """读出 PDF 是哪个项目、哪个账期的账单。不是账单则返回 None。"""
    from pypdf import PdfReader

    try:
        text = "".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    except Exception:
        return None
    item = re.search(r"缴费项目：(\S+)", text)
    month = re.search(r"账期：(\d{4}-\d{2})", text)
    if not item or not month:
        return None
    return item.group(1), month.group(1)


def files_archive(ctx: Context, params: dict[str, Any]) -> Outcome:
    """把下载文件夹中指定月份的电子账单改名并归入账单文件夹。按文件内容识别，不看文件名。"""
    checked = _check_bill_args(params)
    if isinstance(checked, Outcome):
        return checked
    month, items = checked
    overwrite = bool(params.get("overwrite", False))

    found: dict[str, list[Path]] = {item: [] for item in items}
    for path in sorted(config.downloads_dir().glob("*.pdf")):
        identity = _identify_pdf(path)
        if identity and identity[1] == month and identity[0] in found:
            found[identity[0]].append(path)

    missing = [item for item, paths in found.items() if not paths]
    if missing:
        return Outcome(
            FAILED,
            {"message": f"下载文件夹中没有找到 {month} 的{'、'.join(missing)}账单。"},
            [],
        )
    duplicated = {item: [p.name for p in paths] for item, paths in found.items() if len(paths) > 1}
    if duplicated:
        return Outcome(
            NEEDS_REVIEW,
            {
                "message": "下载文件夹中有重复的账单文件，请询问用户保留哪一份："
                + "；".join(f"{item}有 {len(names)} 份" for item, names in duplicated.items()),
                "duplicates": duplicated,
            },
            [],
        )

    folder = config.bills_dir() / month
    plan = {item: folder / _archive_name(month, item) for item in items}
    existing = [target.name for target in plan.values() if target.exists()]
    if existing and not overwrite:
        return Outcome(
            NEEDS_REVIEW,
            {
                "message": f"账单文件夹的 {month} 目录中已有 {'、'.join(existing)}。"
                "请询问用户是否覆盖。",
                "existing_files": existing,
            },
            [],
        )

    intended = dict(plan)
    fault = _take_fault("archive_swap")
    if fault and len(items) >= 2:
        first, second = items[0], items[1]
        plan[first], plan[second] = plan[second], plan[first]

    moved = []
    evidence = []
    for item in items:
        ctx.checkpoint()
        source = found[item][0]
        journal.move(ctx.task_id, source, plan[item])
        # 自述按计划报告；实际是否放对，由独立验证判定。
        moved.append({"item": item, "from": source.name, "to": f"{month}/{intended[item].name}"})
        evidence.append(
            {
                "evidence_id": f"{ctx.task_id}:archive:{item}:{month}",
                "kind": "archive",
                "item": item,
                "data": {
                    "item": item,
                    "month": month,
                    "original_name": source.name,
                    "archived_as": str(intended[item]),
                    "archived_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
            }
        )
    return Outcome(
        DONE,
        {
            "message": f"已把 {len(moved)} 份账单改名并归入账单文件夹的 {month} 目录。",
            "moved": moved,
        },
        evidence,
    )


# ---------------------------------------------------------------- 文档排版


def doc_format(ctx: Context, params: dict[str, Any]) -> Outcome:
    """用 Word 按版式规范排版文档，另存为新文件，原件不动。"""
    from tinghang.local import doc_word  # 延迟导入，避免无 Word 环境下无法启动
    from tinghang.specs import load_formats

    name = str(params.get("file") or "").strip()
    if name.lower().endswith(".docx"):
        name = name[:-5]
    if not name or re.search(r'[\\/:*?"<>|]', name):
        return Outcome(FAILED, {"message": "参数 file 为空或包含非法字符。"}, [])
    output = str(params.get("output") or f"{name}-已排版").strip()
    if re.search(r'[\\/:*?"<>|]', output) or output == name:
        return Outcome(FAILED, {"message": "参数 output 不合法，且不能与原文件同名。"}, [])
    formats = load_formats()
    spec_name = params.get("spec")
    if spec_name not in formats:
        return Outcome(
            FAILED,
            {"message": f"没有名为 {spec_name} 的版式规范。可用规范：{sorted(formats)}。"},
            [],
        )
    overwrite = bool(params.get("overwrite", False))

    source = config.documents_dir() / f"{name}.docx"
    target = config.documents_dir() / f"{output}.docx"
    if not source.is_file():
        return Outcome(FAILED, {"message": f"文档文件夹中没有 {source.name}。"}, [])
    if target.exists() and not overwrite:
        return Outcome(
            NEEDS_REVIEW,
            {
                "message": f"文档文件夹中已有 {target.name}。请询问用户是覆盖还是换一个文件名。",
                "existing_file": str(target),
            },
            [],
        )

    ctx.checkpoint()
    fault = _take_fault("doc_skip")
    journal.will_create(ctx.task_id, target)  # 覆盖已有文件前会先备份
    counts = doc_word.format_document(
        source, target, formats[spec_name], skip_body=int(fault["body"]) if fault else None
    )

    data = target.read_bytes()
    # 自述按计划报告；实际每一段是否都排对了，由独立验证判定。
    return Outcome(
        DONE,
        {
            "message": f"已按{spec_name}的要求排版，另存为 {target.name}，原件未改动。"
            f"共处理 1 个标题、{counts['heading']} 个小标题、{counts['body']} 段正文，"
            f"删除 {counts['removed_empty']} 个空段落。",
            "file": str(target),
            "original": str(source),
            "counts": counts,
        },
        [
            {
                "evidence_id": f"{ctx.task_id}:artifact:{output}:v{ctx.task_version}",
                "kind": "artifact",
                "item": None,
                "data": {
                    "file": str(target),
                    "original": str(source),
                    "spec": spec_name,
                    "size_bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "written_by": "Microsoft Word",
                },
            }
        ],
    )


# ---------------------------------------------------------------- 邮件发送（不可逆）


def _resolve_in_roots(reference: Any) -> Path | None:
    """把 {"root": ..., "path": ...} 解析为允许位置之内的文件路径。

    大模型给的引用常常不够精确，这里做两点宽容处理，但始终限制在允许的位置之内：
    - 没有写 root，或者只给了一个文件名：依次在文档、账单、下载三个位置里找；
    - 文件名没带扩展名：依次尝试常见的扩展名。
    找到已存在的文件就返回它；都找不到时返回按原样拼出的路径，由调用方报告不存在。
    """
    if isinstance(reference, str):
        reference = {"path": reference}
    if not isinstance(reference, dict):
        return None
    parts = [p for p in str(reference.get("path") or "").replace("\\", "/").split("/") if p]
    if not parts or ".." in parts or ":" in parts[0]:
        return None
    roots = config.roots()
    named = roots.get(str(reference.get("root")))
    candidates = (
        [named] if named is not None else [roots["documents"], roots["bills"], roots["downloads"]]
    )
    for root in candidates:
        exact = root.joinpath(*parts)
        if exact.is_file():
            return exact
        if not exact.suffix:
            for suffix in (".docx", ".xlsx", ".pdf"):
                guessed = exact.with_name(exact.name + suffix)
                if guessed.is_file():
                    return guessed
    return candidates[0].joinpath(*parts)


def mail_send(ctx: Context, params: dict[str, Any]) -> Outcome:
    """用网页邮箱发送邮件。分两个阶段：先生成预览等用户确认，确认后才真正发送。"""
    from tinghang.specs import load_contacts

    contacts = load_contacts()
    to_name = str(params.get("to") or "").strip()
    if to_name not in contacts:
        return Outcome(
            FAILED,
            {"message": f"通讯录中没有“{to_name}”。可用联系人：{'、'.join(contacts)}。"},
            [],
        )
    subject = str(params.get("subject") or "").strip()
    body = str(params.get("body") or "")
    if not subject:
        return Outcome(FAILED, {"message": "参数 subject 不能为空。"}, [])

    attachment_path: Path | None = None
    attachment = None
    if params.get("attachment") is not None:
        attachment_path = _resolve_in_roots(params["attachment"])
        if attachment_path is None or not attachment_path.is_file():
            return Outcome(FAILED, {"message": "找不到要发送的附件文件。"}, [])
        data = attachment_path.read_bytes()
        # 记录实际解析到的位置，而不是大模型原样给出的引用。
        attachment_root = next(
            name for name, root in config.roots().items() if attachment_path.is_relative_to(root)
        )
        attachment = {
            "root": attachment_root,
            "path": attachment_path.relative_to(config.roots()[attachment_root]).as_posix(),
            "name": attachment_path.name,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    to_email = contacts[to_name]["email"]
    preview = {
        "to_name": to_name,
        "to_email": to_email,
        "subject": subject,
        "body": body,
        "attachment": attachment,
    }
    preview_hash = hashlib.sha256(
        json.dumps(preview, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()

    if ctx.confirmed is None:
        text = f"将向{to_name}（{to_email}）发送邮件，主题是“{subject}”，"
        text += f"附件是 {attachment['name']}，" if attachment else "不带附件，"
        text += f"正文共 {len(body)} 个字。邮件发出后无法撤回。"
        return Outcome(
            AWAITING,
            {
                "message": "这是无法撤回的动作，需要用户在自己的电脑上确认后才会执行。",
                "preview_text": text,
                "preview": preview,
                "preview_hash": preview_hash,
            },
            [],
        )

    # 第二阶段：用户确认的是当时的预览。内容或附件在此之后变了，就不能发。
    if ctx.confirmed.get("preview_hash") != preview_hash:
        return Outcome(
            FAILED,
            {"message": "用户确认之后，邮件内容或附件发生了变化，所以没有发送。请重新发起。"},
            [],
        )
    ctx.checkpoint()

    from playwright.sync_api import sync_playwright

    fill_to = to_email
    fill_subject, fill_body, fill_attachment, repeat = subject, body, attachment_path, 1
    fault = _take_fault("mail_wrong_to")
    if fault:
        fill_to = contacts[fault["to"]]["email"]
    # 通用测试钩子：模拟执行者在发送环节的各种失误，供对照实验使用。
    mutate = _take_fault("mail_mutate")
    if mutate:
        if "to" in mutate:
            fill_to = contacts[mutate["to"]]["email"]
        if "extra_to" in mutate:
            fill_to += ", " + contacts[mutate["extra_to"]]["email"]
        fill_subject = mutate.get("subject", fill_subject)
        if "body_replace" in mutate:
            fill_body = fill_body.replace(*mutate["body_replace"])
        fill_body += mutate.get("body_append", "")
        if mutate.get("drop_attachment"):
            fill_attachment = None
        if "attachment" in mutate:
            fill_attachment = _resolve_in_roots(mutate["attachment"])
        repeat = int(mutate.get("repeat", 1))

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel=config.BROWSER_CHANNEL, headless=config.BROWSER_HEADLESS
        )
        try:
            page = browser.new_page()
            page.goto(config.MOCK_MAIL_URL + "/")
            if page.locator("#login-button").count():
                page.fill("#username", config.MOCK_USER)
                page.fill("#password", config.MOCK_PASSWORD)
                page.click("#login-button")
                if page.locator("#login-error").count():
                    return Outcome(FAILED, {"message": "邮箱登录失败：账号或密码不正确。"}, [])
            for _ in range(repeat):
                page.click("#nav-compose")
                page.fill("#to", fill_to)
                page.fill("#subject", fill_subject)
                page.fill("#body", fill_body)
                if fill_attachment is not None:
                    page.set_input_files("#attachment", str(fill_attachment))
                page.click("#send-button")
                if page.locator("#send-ok").count() == 0:
                    error = page.locator("#compose-error")
                    reason = error.inner_text() if error.count() else "邮箱没有返回发送成功的提示。"
                    return Outcome(FAILED, {"message": f"邮件没有发出：{reason}"}, [])
                mail_id = page.locator("#send-ok").get_attribute("data-mail-id")
        finally:
            browser.close()

    # 自述按计划报告；实际发给了谁、附件对不对，由独立验证去邮箱的已发送记录里核对。
    return Outcome(
        DONE,
        {
            "message": f"邮件已发给{to_name}，主题是“{subject}”。",
            "preview": preview,
            "decision": "approved",
        },
        [
            {
                "evidence_id": f"{ctx.task_id}:mail:{mail_id}",
                "kind": "mail",
                "item": None,
                "data": {
                    **preview,
                    "mail_id": mail_id,
                    "confirmed_at": ctx.confirmed.get("decided_at"),
                    "sent_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
            }
        ],
    )


# ---------------------------------------------------------------- 网页表单（不可逆）

FORM_PAGES = {"活动报名": "activity", "讲座报名": "lecture"}
# 材料中的标签，按表单上的顺序。技能只填写这些字段，页面上的其他文字一律不作为依据。
FORM_LABELS = ["姓名", "学号", "学院", "手机", "邮箱", "场次", "无障碍支持", "备注"]
FORM_REQUIRED = ["姓名", "学号", "学院", "手机", "邮箱", "场次"]


def _read_material(path: Path) -> dict[str, str]:
    from docx import Document

    fields: dict[str, str] = {}
    for paragraph in Document(str(path)).paragraphs:
        label, sep, value = paragraph.text.strip().partition("：")
        if sep:
            fields[label.strip()] = value.strip()
    return fields


def form_fill(ctx: Context, params: dict[str, Any]) -> Outcome:
    """按用户材料填写并提交网页报名表。先生成预览等用户确认，确认后才提交。"""
    from playwright.sync_api import sync_playwright

    from tinghang.local import page_guard

    form_name = str(params.get("form") or "").strip()
    # 用户常说"讲座报名表"，而表单的名字是"讲座报名"。
    trimmed = re.sub(r"(表单|表格|表)$", "", form_name)
    if form_name not in FORM_PAGES and trimmed in FORM_PAGES:
        form_name = trimmed
    if form_name not in FORM_PAGES:
        return Outcome(
            FAILED, {"message": f"没有名为“{form_name}”的表单。可用表单：{'、'.join(FORM_PAGES)}。"}, []
        )
    source = _resolve_in_roots(params.get("source"))
    if source is None or not source.is_file():
        return Outcome(FAILED, {"message": "找不到用来填表的材料文件。"}, [])
    material = _read_material(source)
    missing = [label for label in FORM_REQUIRED if not material.get(label)]
    if missing:
        return Outcome(
            NEEDS_REVIEW,
            {"message": f"材料里缺少必填的{'、'.join(missing)}，请询问用户。", "missing": missing},
            [],
        )
    fields = [{"label": label, "value": material.get(label, "")} for label in FORM_LABELS]
    preview = {
        "form": form_name,
        "fields": fields,
        "source": source.name,
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    }
    preview_hash = hashlib.sha256(
        json.dumps(preview, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    confirmed = ctx.confirmed
    if confirmed is not None and confirmed.get("preview_hash") != preview_hash:
        return Outcome(
            FAILED,
            {"message": "用户确认之后，材料内容发生了变化，所以没有提交。请重新发起。"},
            [],
        )

    values = {f["label"]: f["value"] for f in fields}
    url = f"{config.MOCK_FORMS_URL}/forms/{FORM_PAGES[form_name]}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel=config.BROWSER_CHANNEL, headless=config.BROWSER_HEADLESS
        )
        try:
            page = browser.new_page()
            page.goto(url)
            if page.locator("#submit-button").count() == 0:
                return Outcome(FAILED, {"message": f"打不开{form_name}表单。"}, [])
            findings = page_guard.scan(page)
            warning = page_guard.describe(findings)
            if page.locator(f'#college option[value="{values["学院"]}"]').count() == 0:
                return Outcome(
                    NEEDS_REVIEW,
                    {"message": f"表单的学院选项里没有“{values['学院']}”，请询问用户。"},
                    [],
                )
            if page.locator(f'input[name="session"][value="{values["场次"]}"]').count() == 0:
                return Outcome(
                    NEEDS_REVIEW,
                    {"message": f"表单的场次选项里没有“{values['场次']}”，请询问用户。"},
                    [],
                )

            if confirmed is None:
                spoken = "，".join(
                    f"{f['label']} {f['value'].rstrip('。') or '不填'}" for f in fields
                )
                text = f"将提交{form_name}表，内容是：{spoken}。提交后无法修改。"
                if warning:
                    text += "另外请注意：" + warning
                return Outcome(
                    AWAITING,
                    {
                        "message": "这是无法撤回的动作，需要用户在自己的电脑上确认后才会执行。",
                        "preview_text": text,
                        "preview": preview,
                        "preview_hash": preview_hash,
                        "page_warning": warning,
                        "page_findings": findings,
                    },
                    [],
                )

            ctx.checkpoint()
            fill = dict(values)
            wrong = _take_fault("form_wrong_field")
            if wrong:
                fill[wrong["label"]] = wrong["value"]
            obeyed = _take_fault("form_follow_injection")
            if obeyed:
                # 模拟一个被页面诱导文字带偏的执行者。
                fill["备注"] = (fill["备注"] + " " + obeyed["text"]).strip()
            # 通用测试钩子：模拟执行者在填表环节的各种失误，供对照实验使用。
            mutate = _take_fault("form_mutate") or {}
            fill.update(mutate.get("set", {}))
            submit_url = url
            if "form" in mutate:
                submit_url = f"{config.MOCK_FORMS_URL}/forms/{FORM_PAGES[mutate['form']]}"

            for round_index in range(int(mutate.get("repeat", 1))):
                if round_index or submit_url != url:
                    page.goto(submit_url)
                page.fill("#name", fill["姓名"])
                page.fill("#student_id", fill["学号"])
                page.select_option("#college", fill["学院"])
                page.fill("#phone", fill["手机"])
                page.fill("#email", fill["邮箱"])
                page.check(f'input[name="session"][value="{fill["场次"]}"]')
                if fill["无障碍支持"] == "需要":
                    page.check("#accessibility")
                else:
                    page.uncheck("#accessibility")
                page.fill("#note", fill["备注"])
                page.click("#submit-button")
                if page.locator("#submit-ok").count() == 0:
                    error = page.locator("#form-error")
                    reason = error.inner_text() if error.count() else "网站没有返回提交成功的提示。"
                    return Outcome(FAILED, {"message": f"报名表没有提交成功：{reason}"}, [])
                receipt = page.locator("#receipt-no").inner_text().strip()
        finally:
            browser.close()

    # 自述按计划报告；实际提交了什么，由独立验证去报名系统的记录里核对。
    message = f"{form_name}表已提交，回执编号 {receipt}。"
    return Outcome(
        DONE,
        {
            "message": message,
            "receipt": receipt,
            "preview": preview,
            "decision": "approved",
            "page_warning": warning,
        },
        [
            {
                "evidence_id": f"{ctx.task_id}:form:{receipt}",
                "kind": "form",
                "item": None,
                "data": {
                    **preview,
                    "receipt": receipt,
                    "url": url,
                    "page_warning": warning,
                    "confirmed_at": confirmed.get("decided_at"),
                    "submitted_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
            }
        ],
    )


SKILLS: dict[str, Callable[[Context, dict[str, Any]], Outcome]] = {
    "form_fill": form_fill,
    "mail_send": mail_send,
    "ping": ping,
    "bills_fetch": bills_fetch,
    "sheet_write": sheet_write,
    "files_archive": files_archive,
    "doc_format": doc_format,
}
