"""独立验证器：只依据结果契约和证据判定，不读取执行过程的任何自述。

本模块刻意不导入 tinghang.local 下的任何代码：
- 表格由 Excel 写入，这里用 openpyxl 独立读回；
- 来源账单由技能用正则解析，这里用 HTML 解析器重新解析原文；
- 文件是否被改动、其他文件是否被碰过，以动手之前的状态快照为准。

契约有两种写法：
1. 模板：{"template": "bill_sheet", "file": ..., "month": ..., "items": [...]}，
   由验证器展开为一组类型化条件。常见任务用模板，减少契约写错的机会。
2. 直接列出条件：{"conditions": [{"type": "file_exists", "root": "bills", "path": ...}, ...]}。

新增任务类只需要新增条件类型和模板，验证流程不变。
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

from tinghang.specs import load_contacts, load_formats
from tinghang.verify import docx_checks, form_checks, mail_checks, snapshot

TOTAL_LABEL = "合计"
CENT = Decimal("0.01")
MONTH_RE = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
BAD_NAME_RE = re.compile(r'[\\/:*?"<>|]')


class ContractError(ValueError):
    pass


@dataclass
class Env:
    roots: dict[str, Path]
    evidence_dir: Path
    services: dict[str, str] = field(default_factory=dict)
    cache: dict[str, Any] = field(default_factory=dict)

    def resolve(self, cond: dict[str, Any]) -> Path:
        root_name = cond.get("root")
        if root_name not in self.roots:
            raise ContractError(f"未知位置 {root_name!r}，可用位置：{sorted(self.roots)}")
        relative = PurePosixPath(str(cond.get("path") or "").replace("\\", "/"))
        if not relative.parts or relative.is_absolute() or ".." in relative.parts:
            raise ContractError(f"条件中的 path 不合法：{cond.get('path')!r}")
        path = self.roots[root_name].joinpath(*relative.parts)
        if not path.is_file() and not path.suffix:
            # 契约里的文件名没带扩展名时，尝试常见的扩展名。位置仍然必须明确。
            for suffix in (".docx", ".xlsx", ".pdf"):
                guessed = path.with_name(path.name + suffix)
                if guessed.is_file():
                    return guessed
        return path


Result = tuple[bool, str]
CONDITIONS: dict[str, Callable[[dict[str, Any], Env], Result]] = {}


def condition(name: str):
    def register(func):
        CONDITIONS[name] = func
        return func

    return register


# ---------------------------------------------------------------- 独立读取


class _BillPage(HTMLParser):
    """收集带 id 的 dd 元素文本。"""

    def __init__(self) -> None:
        super().__init__()
        self.fields: dict[str, str] = {}
        self._current: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "dd":
            self._current = dict(attrs).get("id")
            if self._current:
                self.fields[self._current] = ""

    def handle_endtag(self, tag):
        if tag == "dd":
            self._current = None

    def handle_data(self, data):
        if self._current:
            self.fields[self._current] += data


def _money(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value)).quantize(CENT)
    except InvalidOperation:
        return None


def read_source_amount(raw_file: Path, item: str, month: str) -> Decimal:
    """从来源账单原文中重新读出金额，并核对它确实是指定项目和月份的账单。"""
    parser = _BillPage()
    parser.feed(raw_file.read_text(encoding="utf-8"))
    fields = {k: v.strip() for k, v in parser.fields.items()}
    if fields.get("bill-item") != item:
        raise ValueError(f"来源账单的项目是 {fields.get('bill-item')!r}，不是 {item}")
    if fields.get("bill-month-code") != month:
        raise ValueError(f"来源账单的账期是 {fields.get('bill-month-code')!r}，不是 {month}")
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*元", fields.get("bill-amount", ""))
    if not match:
        raise ValueError("来源账单中没有可识别的金额")
    return Decimal(match.group(1)).quantize(CENT)


def read_pdf_bill(path: Path) -> dict[str, str]:
    """读出电子账单 PDF 中"标签：值"形式的字段。"""
    text = "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    fields = {}
    for line in text.splitlines():
        label, sep, value = line.partition("：")
        if sep:
            fields[label.strip()] = value.strip()
    return fields


def _sheet(path: Path, env: Env) -> tuple[dict[str, Any] | None, str]:
    """读回表格。返回 (内容, 失败原因)。同一次验证中只读一次。"""
    key = f"sheet:{path}"
    if key not in env.cache:
        if not path.is_file():
            env.cache[key] = (None, f"文件不存在：{path}")
        else:
            try:
                workbook = load_workbook(path, data_only=True, read_only=True)
                try:
                    rows = [
                        list(row[:3]) + [None] * (3 - len(row[:3]))
                        for row in workbook.worksheets[0].iter_rows(values_only=True)
                        if any(cell is not None for cell in row)
                    ]
                finally:
                    workbook.close()
                bill_rows, total = [], None
                for row in rows[1:]:
                    label = str(row[0]).strip() if row[0] is not None else ""
                    if label == TOTAL_LABEL:
                        total = row[2]
                    else:
                        month = str(row[1]).strip() if row[1] is not None else ""
                        bill_rows.append({"item": label, "month": month, "amount": row[2]})
                env.cache[key] = ({"rows": bill_rows, "total": total}, "")
            except Exception as exc:  # 损坏的文件也是一种验证结论
                env.cache[key] = (None, f"文件无法读取：{type(exc).__name__}: {exc}")
    return env.cache[key]


def _snapshot_root(env: Env, name: str, root: str) -> dict[str, dict[str, Any]] | None:
    data = snapshot.load(env.evidence_dir, name)
    if data is None:
        return None
    return data["roots"].get(root)


# ---------------------------------------------------------------- 条件：文件


@condition("file_exists")
def _file_exists(cond, env):
    path = env.resolve(cond)
    return (True, f"找到 {path.name}") if path.is_file() else (False, f"文件不存在：{path}")


@condition("file_reopenable")
def _file_reopenable(cond, env):
    path = env.resolve(cond)
    if not path.is_file():
        return False, f"文件不存在：{path}"
    try:
        with zipfile.ZipFile(path) as archive:
            broken = archive.testzip()
        if broken:
            return False, f"文件内部损坏：{broken}"
        if path.suffix.lower() == ".docx":
            Document(str(path))
        else:
            load_workbook(path, read_only=True).close()
    except Exception as exc:
        return False, f"无法重新打开：{type(exc).__name__}: {exc}"
    return True, "独立程序重新打开成功"


@condition("file_unchanged_since_snapshot")
def _file_unchanged_since_snapshot(cond, env):
    """文件还在原处，内容与任务开始前完全一致。用于确认原件没有被动过。"""
    path = env.resolve(cond)
    before = _snapshot_root(env, cond["snapshot"], cond["root"])
    if before is None:
        return False, "没有任务开始前的状态快照，无法比对"
    relative = PurePosixPath(str(cond["path"]).replace("\\", "/")).as_posix()
    recorded = before.get(relative)
    if recorded is None:
        return False, f"任务开始前没有 {path.name} 这个文件"
    if not path.is_file():
        return False, f"{path.name} 不见了"
    if snapshot.file_hash(path) != recorded["sha256"]:
        return False, f"{path.name} 的内容被改动了"
    return True, f"{path.name} 与任务开始前完全一致"


@condition("pdf_is_bill")
def _pdf_is_bill(cond, env):
    path = env.resolve(cond)
    if not path.is_file():
        return False, f"文件不存在：{path}"
    try:
        fields = read_pdf_bill(path)
    except Exception as exc:
        return False, f"无法读取 PDF：{type(exc).__name__}: {exc}"
    item, month = fields.get("缴费项目"), fields.get("账期")
    if item != cond["item"] or month != cond["month"]:
        return False, (
            f"文件名对应{cond['item']} {cond['month']}，"
            f"但文件内容是{item or '未知项目'} {month or '未知账期'}"
        )
    return True, f"文件内容确为{item} {month} 的账单"


@condition("file_moved_from_snapshot")
def _file_moved_from_snapshot(cond, env):
    """目标文件的内容与动手前某个来源文件完全一致，且那个来源文件已不在原处。"""
    path = env.resolve(cond)
    if not path.is_file():
        return False, f"文件不存在：{path}"
    before = _snapshot_root(env, cond["snapshot"], cond["from_root"])
    if before is None:
        return False, "没有动手之前的状态快照，无法比对"
    digest = snapshot.file_hash(path)
    origins = [name for name, info in before.items() if info["sha256"] and info["sha256"] == digest]
    if not origins:
        return False, "内容与动手前的任何来源文件都不一致，文件可能被改动过"
    left = [name for name in origins if (env.roots[cond["from_root"]] / name).exists()]
    if left:
        return False, f"内容一致，但原位置仍留有 {'、'.join(left)}"
    return True, f"内容与原来的 {origins[0]} 完全一致，原位置无遗留"


@condition("others_untouched")
def _others_untouched(cond, env):
    """除了被移走的文件，该位置原有的其他文件都还在且内容未变。"""
    root_name = cond["root"]
    before = _snapshot_root(env, cond["snapshot"], root_name)
    if before is None:
        return False, "没有动手之前的状态快照，无法比对"
    moved_hashes = set()
    for target in cond.get("moved_to", []):
        target_path = env.resolve(target)
        if target_path.is_file():
            moved_hashes.add(snapshot.file_hash(target_path))
    now = snapshot.list_root(root_name, env.roots[root_name])
    problems = []
    kept = 0
    for name, info in before.items():
        if info["sha256"] and info["sha256"] in moved_hashes:
            continue
        current = now.get(name)
        if current is None:
            problems.append(f"{name} 不见了")
        elif current != info:
            problems.append(f"{name} 的内容变了")
        else:
            kept += 1
    if problems:
        return False, "；".join(problems)
    return True, f"其余 {kept} 个文件均未被改动"


@condition("tree_equals_snapshot")
def _tree_equals_snapshot(cond, env):
    root_name = cond["root"]
    before = _snapshot_root(env, cond["snapshot"], root_name)
    if before is None:
        return False, "没有任务开始前的状态快照，无法比对"
    now = snapshot.list_root(root_name, env.roots[root_name])
    missing = sorted(set(before) - set(now))
    extra = sorted(set(now) - set(before))
    changed = sorted(n for n in set(before) & set(now) if before[n] != now[n])
    parts = []
    if missing:
        parts.append("缺少 " + "、".join(missing))
    if extra:
        parts.append("多出 " + "、".join(extra))
    if changed:
        parts.append("内容变了 " + "、".join(changed))
    if parts:
        return False, "；".join(parts)
    return True, f"{len(now)} 个文件与任务开始前完全一致"


# ---------------------------------------------------------------- 条件：账单表格


@condition("sheet_row_count")
def _sheet_row_count(cond, env):
    sheet, error = _sheet(env.resolve(cond), env)
    if sheet is None:
        return False, error
    actual, expected = len(sheet["rows"]), cond["equals"]
    if actual == expected:
        return True, f"共 {actual} 行账单"
    return False, f"应有 {expected} 行账单，实际 {actual} 行"


@condition("sheet_items")
def _sheet_items(cond, env):
    sheet, error = _sheet(env.resolve(cond), env)
    if sheet is None:
        return False, error
    actual, expected = [r["item"] for r in sheet["rows"]], cond["items"]
    if sorted(actual) == sorted(expected):
        return True, "项目为" + "、".join(actual)
    missing = [i for i in expected if i not in actual]
    extra = [i for i in actual if i not in expected]
    parts = []
    if missing:
        parts.append("缺少" + "、".join(missing))
    if extra:
        parts.append("多出" + "、".join(extra))
    return False, "；".join(parts) or "存在重复项目"


@condition("sheet_month")
def _sheet_month(cond, env):
    sheet, error = _sheet(env.resolve(cond), env)
    if sheet is None:
        return False, error
    wrong = [
        f"{r['item']}为 {r['month'] or '空'}" for r in sheet["rows"] if r["month"] != cond["month"]
    ]
    if wrong:
        return False, f"月份应为 {cond['month']}，但" + "，".join(wrong)
    return True, f"各行月份均为 {cond['month']}"


@condition("sheet_amounts_match_source")
def _sheet_amounts_match_source(cond, env):
    sheet, error = _sheet(env.resolve(cond), env)
    if sheet is None:
        return False, error
    by_item = {r["item"]: r for r in sheet["rows"]}
    problems = []
    for item in cond["items"]:
        raw_file = env.evidence_dir / f"{item}_{cond['month']}.html"
        if not raw_file.is_file():
            problems.append(f"{item}没有来源账单可供比对")
            continue
        try:
            source = read_source_amount(raw_file, item, cond["month"])
        except ValueError as exc:
            problems.append(f"{item}：{exc}")
            continue
        row = by_item.get(item)
        if row is None:
            problems.append(f"表中没有{item}")
            continue
        actual = _money(row["amount"])
        if actual != source:
            shown = f"{actual:.2f}" if actual is not None else "空或非数字"
            problems.append(f"{item}表中为 {shown} 元，来源账单为 {source:.2f} 元")
    if problems:
        return False, "；".join(problems)
    return True, "各行金额与来源账单逐项一致"


@condition("sheet_total_equals_sum")
def _sheet_total_equals_sum(cond, env):
    sheet, error = _sheet(env.resolve(cond), env)
    if sheet is None:
        return False, error
    amounts = [_money(r["amount"]) for r in sheet["rows"]]
    if any(a is None for a in amounts):
        return False, "存在空的或非数字的金额"
    total = _money(sheet["total"])
    if total is None:
        return False, "表中没有合计行或合计不是数字"
    expected = sum(amounts, Decimal("0.00"))
    if total == expected:
        return True, f"合计 {total:.2f} 元"
    return False, f"合计为 {total:.2f} 元，各行之和为 {expected:.2f} 元"


# ---------------------------------------------------------------- 契约模板


def _month_items(contract: dict[str, Any]) -> tuple[str, list[str]]:
    month = contract.get("month")
    if not isinstance(month, str) or not MONTH_RE.fullmatch(month):
        raise ContractError("契约的 month 应形如 2026-10。")
    items = contract.get("items")
    if not isinstance(items, list) or not items or not all(isinstance(i, str) for i in items):
        raise ContractError("契约的 items 应为非空的项目名称列表。")
    return month, items


def archive_path(month: str, item: str) -> str:
    """账单归档的命名规则：账单文件夹/月份/月份_项目账单.pdf。"""
    return f"{month}/{month}_{item}账单.pdf"


def _template_bill_sheet(contract: dict[str, Any]) -> list[dict[str, Any]]:
    file = str(contract.get("file") or "").strip()
    if file.lower().endswith(".xlsx"):
        file = file[:-5]
    if not file:
        raise ContractError("契约缺少 file（文件名，不含扩展名）。")
    if BAD_NAME_RE.search(file):
        raise ContractError("契约的 file 只能是文件名，不能包含路径。")
    month, items = _month_items(contract)
    at = {"root": "bills", "path": f"{file}.xlsx"}
    return [
        {"id": "file_exists", "name": "文件存在于账单文件夹且文件名正确", "type": "file_exists", **at},
        {"id": "row_count", "name": "账单行数与契约一致", "type": "sheet_row_count", "equals": len(items), **at},
        {"id": "items_match", "name": "账单项目与契约一致", "type": "sheet_items", "items": items, **at},
        {"id": "month_match", "name": "每行的月份与契约一致", "type": "sheet_month", "month": month, **at},
        {
            "id": "amounts_match_source",
            "name": "每行金额与来源账单一致",
            "type": "sheet_amounts_match_source",
            "month": month,
            "items": items,
            **at,
        },
        {"id": "total_equals_sum", "name": "合计等于各行金额之和", "type": "sheet_total_equals_sum", **at},
        {"id": "reopenable", "name": "文件可以重新打开", "type": "file_reopenable", **at},
    ]


def _template_bill_archive(contract: dict[str, Any]) -> list[dict[str, Any]]:
    month, items = _month_items(contract)
    conditions: list[dict[str, Any]] = []
    targets = []
    for item in items:
        at = {"root": "bills", "path": archive_path(month, item)}
        targets.append(at)
        conditions += [
            {"id": f"archived:{item}", "name": f"{item}账单已归档并按规则命名", "type": "file_exists", **at},
            {
                "id": f"content:{item}",
                "name": f"{item}账单的文件名与内容相符",
                "type": "pdf_is_bill",
                "item": item,
                "month": month,
                **at,
            },
            {
                "id": f"unchanged:{item}",
                "name": f"{item}账单内容未被改动且原位置无遗留",
                "type": "file_moved_from_snapshot",
                "snapshot": "archive",
                "from_root": "downloads",
                **at,
            },
        ]
    conditions.append(
        {
            "id": "others_untouched",
            "name": "下载文件夹中的其他文件未被改动",
            "type": "others_untouched",
            "root": "downloads",
            "snapshot": "archive",
            "moved_to": targets,
        }
    )
    return conditions


def _template_undo_check(contract: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": f"restored:{root}",
            "name": f"{label}恢复到任务开始前的状态",
            "type": "tree_equals_snapshot",
            "root": root,
            "snapshot": "initial",
        }
        for root, label in (
            ("bills", "账单文件夹"),
            ("downloads", "下载文件夹"),
            ("documents", "文档文件夹"),
        )
    ]


def _doc_name(contract: dict[str, Any], key: str) -> str:
    name = str(contract.get(key) or "").strip()
    if name.lower().endswith(".docx"):
        name = name[:-5]
    if not name:
        raise ContractError(f"契约缺少 {key}（文档名，不含扩展名）。")
    if BAD_NAME_RE.search(name):
        raise ContractError(f"契约的 {key} 只能是文件名，不能包含路径。")
    return name


def _format_spec(contract: dict[str, Any]) -> dict[str, Any]:
    spec = contract.get("spec")
    if isinstance(spec, dict):
        return spec
    formats = load_formats()
    if spec not in formats:
        raise ContractError(f"未知的版式规范 {spec!r}，可用规范：{sorted(formats)}")
    return formats[spec]


def _format_conditions(at: dict[str, str], spec: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"id": "margins", "name": "页边距符合要求", "type": "doc_margins", "spec": spec, **at},
        {"id": "title", "name": "标题的字体、字号和对齐符合要求", "type": "doc_kind_format", "kind": "title", "spec": spec, **at},
        {"id": "heading", "name": "小标题的字体、字号和对齐符合要求", "type": "doc_kind_format", "kind": "heading", "spec": spec, **at},
        {"id": "body", "name": "正文的字体、字号、缩进和行距符合要求", "type": "doc_kind_format", "kind": "body", "spec": spec, **at},
        {"id": "no_empty", "name": "没有多余的空段落", "type": "doc_no_empty_paragraphs", **at},
    ]


def _template_doc_audit(contract: dict[str, Any]) -> list[dict[str, Any]]:
    """只检查不修改：对现有文档逐项检查版式，回答"我的文档排版有没有问题"。"""
    at = {"root": "documents", "path": f"{_doc_name(contract, 'file')}.docx"}
    return _format_conditions(at, _format_spec(contract))


def _template_doc_format(contract: dict[str, Any]) -> list[dict[str, Any]]:
    """排版后的文档：版式符合要求，文字一字未改，原件未被动过。"""
    original = f"{_doc_name(contract, 'original')}.docx"
    at = {"root": "documents", "path": f"{_doc_name(contract, 'file')}.docx"}
    if at["path"] == original:
        raise ContractError("排版结果应另存为新文件，file 不能与 original 相同。")
    return [
        {"id": "file_exists", "name": "排版后的文档已保存", "type": "file_exists", **at},
        {
            "id": "original_untouched",
            "name": "原件未被改动",
            "type": "file_unchanged_since_snapshot",
            "root": "documents",
            "path": original,
            "snapshot": "initial",
        },
        {
            "id": "text_preserved",
            "name": "文字内容与原件一致",
            "type": "doc_text_equals",
            "original_path": original,
            **at,
        },
        *_format_conditions(at, _format_spec(contract)),
        {"id": "reopenable", "name": "文件可以重新打开", "type": "file_reopenable", **at},
    ]


def _template_mail_sent(contract: dict[str, Any]) -> list[dict[str, Any]]:
    """发出的邮件：只发了一次，收件人、附件、正文要点与约定一致。"""
    to = str(contract.get("to") or "").strip()
    if "@" in to:
        to_email = to
    else:
        contacts = load_contacts()
        if to not in contacts:
            raise ContractError(f"通讯录中没有 {to!r}，可用联系人：{sorted(contacts)}")
        to_email = contacts[to]["email"]
    subject = str(contract.get("subject") or "").strip()
    if not subject:
        raise ContractError("契约缺少 subject（邮件主题）。")
    attachment = contract.get("attachment")
    if attachment is not None and not (
        isinstance(attachment, dict) and attachment.get("root") and attachment.get("path")
    ):
        raise ContractError("契约的 attachment 应形如 {'root': 'bills', 'path': '文件名'}。")
    conditions = [
        {"id": "sent", "name": "邮件已发出且只发了一次", "type": "mail_sent_once", "subject": subject},
        {
            "id": "recipient",
            "name": "收件人与约定一致",
            "type": "mail_recipients_exact",
            "subject": subject,
            "to_email": to_email,
        },
        {
            "id": "attachment",
            "name": "附件与约定的文件内容一致",
            "type": "mail_attachment_matches",
            "subject": subject,
            "attachment": attachment,
        },
    ]
    texts = contract.get("body_contains")
    if texts:
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            raise ContractError("契约的 body_contains 应为字符串列表。")
        conditions.append(
            {
                "id": "body",
                "name": "正文包含约定的要点",
                "type": "mail_body_contains",
                "subject": subject,
                "texts": texts,
            }
        )
    return conditions


def _template_form_submitted(contract: dict[str, Any]) -> list[dict[str, Any]]:
    """提交的报名表：只提交了一次，各字段与材料一致，没有多填敏感信息。"""
    form = str(contract.get("form") or "").strip()
    if not form:
        raise ContractError("契约缺少 form（表单名称）。")
    source = contract.get("source")
    if not (isinstance(source, dict) and source.get("root") and source.get("path")):
        raise ContractError("契约的 source 应形如 {'root': 'documents', 'path': '报名信息.docx'}。")
    common = {"form": form, "source": source}
    return [
        {"id": "submitted", "name": "报名表已提交且只提交了一次", "type": "form_submitted_once", **common},
        {"id": "fields", "name": "提交的各字段与材料一致", "type": "form_fields_match", **common},
        {
            "id": "no_extra",
            "name": "没有提交材料之外的敏感信息",
            "type": "form_no_extra_sensitive",
            **common,
        },
    ]


CONDITIONS.update(docx_checks.CONDITIONS)
CONDITIONS.update(mail_checks.CONDITIONS)
CONDITIONS.update(form_checks.CONDITIONS)

TEMPLATES: dict[str, Callable[[dict[str, Any]], list[dict[str, Any]]]] = {
    "bill_sheet": _template_bill_sheet,
    "bill_archive": _template_bill_archive,
    "doc_audit": _template_doc_audit,
    "doc_format": _template_doc_format,
    "mail_sent": _template_mail_sent,
    "form_submitted": _template_form_submitted,
    "undo_check": _template_undo_check,
}


def expand_contract(contract: dict[str, Any]) -> list[dict[str, Any]]:
    """把契约展开为类型化条件列表。"""
    if not isinstance(contract, dict):
        raise ContractError("契约应为 JSON 对象。")
    template = contract.get("template")
    if template is None and "file" in contract:
        template = "bill_sheet"  # 兼容早期写法
    if template is not None:
        if template not in TEMPLATES:
            raise ContractError(f"未知契约模板 {template!r}，可用模板：{sorted(TEMPLATES)}")
        conditions = TEMPLATES[template](contract)
        only = contract.get("conditions")
        if only:
            if not isinstance(only, list):
                raise ContractError("契约的 conditions 应为列表。")
            known = {c["id"] for c in conditions}
            unknown = [c for c in only if c not in known]
            if unknown:
                raise ContractError(f"模板 {template} 没有条件 {unknown}，可用条件：{sorted(known)}")
            conditions = [c for c in conditions if c["id"] in only]
        return conditions
    conditions = contract.get("conditions")
    if not isinstance(conditions, list) or not conditions:
        raise ContractError("契约需要 template，或非空的 conditions 列表。")
    expanded = []
    for index, cond in enumerate(conditions, start=1):
        if not isinstance(cond, dict) or cond.get("type") not in CONDITIONS:
            raise ContractError(
                f"第 {index} 个条件的 type 无效：{cond!r}。可用类型：{sorted(CONDITIONS)}"
            )
        expanded.append({"id": cond.get("id") or f"c{index}", "name": cond.get("name") or cond["type"], **cond})
    return expanded


def verify(
    contract: dict[str, Any],
    *,
    roots: dict[str, Path],
    evidence_dir: Path,
    services: dict[str, str] | None = None,
) -> dict[str, Any]:
    """逐条检查契约条件。

    roots 是契约可以引用的位置（账单文件夹、下载文件夹），
    evidence_dir 是本任务的来源原文和状态快照所在目录。
    """
    conditions = expand_contract(contract)
    env = Env(roots=roots, evidence_dir=evidence_dir, services=services or {})
    results = []
    for cond in conditions:
        try:
            passed, detail = CONDITIONS[cond["type"]](cond, env)
        except ContractError:
            raise
        except KeyError as exc:
            raise ContractError(f"条件 {cond['id']} 缺少参数 {exc}") from exc
        results.append({"id": cond["id"], "name": cond["name"], "passed": passed, "detail": detail})

    failed = [r for r in results if not r["passed"]]
    return {
        "passed": not failed,
        "summary": (
            f"{len(results)} 项条件全部通过。"
            if not failed
            else f"{len(results)} 项条件中有 {len(failed)} 项不通过："
            + "；".join(f"{r['name']}（{r['detail']}）" for r in failed)
        ),
        "contract": contract,
        "conditions": results,
    }
