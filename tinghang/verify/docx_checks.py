"""文档版式的独立检查。

文档由 Word 应用程序排版，这里用 python-docx 直接解析文件内容来判定，
读出的是文件里实际记录的字体、字号、对齐、缩进、行距和页边距。
这些属性用读屏软件听不出来，是视障用户最需要"替他看一眼"的地方。

段落分三类，规则写在版式规范里：第一个非空段落是标题；
匹配 heading_pattern 的是小标题；其余是正文。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from docx import Document

Result = tuple[bool, str]
CONDITIONS: dict[str, Callable[[dict[str, Any], Any], Result]] = {}

KIND_LABEL = {"title": "标题", "heading": "小标题", "body": "正文"}
ALIGN_LABEL = {"left": "左对齐", "center": "居中", "right": "右对齐", "justify": "两端对齐"}
JC_TO_ALIGN = {
    None: "left",
    "left": "left",
    "start": "left",
    "center": "center",
    "right": "right",
    "end": "right",
    "both": "justify",
    "distribute": "justify",
}
MAX_SHOWN = 3


def _register(name: str):
    def wrap(func):
        CONDITIONS[name] = func
        return func

    return wrap


def _load(path: Path, env) -> tuple[Any, str]:
    key = f"docx:{path}"
    if key not in env.cache:
        if not path.is_file():
            env.cache[key] = (None, f"文件不存在：{path}")
        else:
            try:
                env.cache[key] = (Document(str(path)), "")
            except Exception as exc:
                env.cache[key] = (None, f"文件无法读取：{type(exc).__name__}: {exc}")
    return env.cache[key]


def _style_chain(paragraph):
    style = paragraph.style
    while style is not None:
        yield style.element
        style = style.base_style


def _first(values) -> str | None:
    return str(values[0]) if values else None


def _run_prop(document, paragraph, run, xpath: str) -> str | None:
    """按 Word 的继承顺序取字符属性：文字自身、段落样式链、文档默认值。"""
    value = _first(run._r.xpath(f"./w:rPr/{xpath}"))
    if value is None:
        for element in _style_chain(paragraph):
            value = _first(element.xpath(f"./w:rPr/{xpath}"))
            if value is not None:
                break
    if value is None:
        value = _first(
            document.styles.element.xpath(f"./w:docDefaults/w:rPrDefault/w:rPr/{xpath}")
        )
    return value


def _para_prop(document, paragraph, xpath: str) -> str | None:
    value = _first(paragraph._p.xpath(f"./w:pPr/{xpath}"))
    if value is None:
        for element in _style_chain(paragraph):
            value = _first(element.xpath(f"./w:pPr/{xpath}"))
            if value is not None:
                break
    if value is None:
        value = _first(
            document.styles.element.xpath(f"./w:docDefaults/w:pPrDefault/w:pPr/{xpath}")
        )
    return value


def _classify(document, spec: dict[str, Any]) -> list[tuple[int, str, Any]]:
    """返回 (段落序号, 类别, 段落)。序号从 1 开始，按非空段落计数，便于向用户播报。"""
    pattern = re.compile(spec["heading_pattern"])
    classified = []
    number = 0
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        number += 1
        if number == 1:
            kind = "title"
        elif pattern.match(text):
            kind = "heading"
        else:
            kind = "body"
        classified.append((number, kind, paragraph))
    return classified


def _where(number: int, paragraph) -> str:
    text = paragraph.text.strip()
    excerpt = text if len(text) <= 8 else text[:8] + "…"
    return f"第 {number} 段（{excerpt}）"


def _num(value: float) -> str:
    return f"{value:g}"


def _paragraph_problems(document, paragraph, rule: dict[str, Any]) -> list[str]:
    problems = []
    fonts, sizes = set(), set()
    for run in paragraph.runs:
        if not run.text.strip():
            continue
        fonts.add(_run_prop(document, paragraph, run, "w:rFonts/@w:eastAsia"))
        size = _run_prop(document, paragraph, run, "w:sz/@w:val")
        sizes.add(int(size) / 2 if size else None)
    wrong_fonts = sorted(f or "未指定" for f in fonts if f != rule["font"])
    if wrong_fonts:
        problems.append(f"字体是{'、'.join(wrong_fonts)}，应为{rule['font']}")
    wrong_sizes = [s for s in sizes if s is None or abs(s - rule["size_pt"]) > 0.01]
    if wrong_sizes:
        shown = "、".join("未指定" if s is None else f"{_num(s)} 磅" for s in wrong_sizes)
        problems.append(f"字号是 {shown}，应为 {_num(rule['size_pt'])} 磅")

    if "align" in rule:
        actual = JC_TO_ALIGN.get(_para_prop(document, paragraph, "w:jc/@w:val"), "left")
        if actual != rule["align"]:
            problems.append(f"对齐方式是{ALIGN_LABEL[actual]}，应为{ALIGN_LABEL[rule['align']]}")

    if "first_line_indent_chars" in rule:
        chars = _para_prop(document, paragraph, "w:ind/@w:firstLineChars")
        if chars is not None:
            actual_chars = int(chars) / 100
        else:
            twips = _para_prop(document, paragraph, "w:ind/@w:firstLine")
            actual_chars = int(twips) / 20 / rule["size_pt"] if twips else 0.0
        if abs(actual_chars - rule["first_line_indent_chars"]) > 0.1:
            problems.append(
                f"首行缩进 {_num(round(actual_chars, 1))} 个字，"
                f"应为 {_num(rule['first_line_indent_chars'])} 个字"
            )

    if "line_spacing" in rule:
        line = _para_prop(document, paragraph, "w:spacing/@w:line")
        line_rule = _para_prop(document, paragraph, "w:spacing/@w:lineRule") or "auto"
        if line is None:
            actual_spacing, shown = 1.0, "单倍"
        elif line_rule == "auto":
            actual_spacing = int(line) / 240
            shown = f" {_num(round(actual_spacing, 2))} 倍"
        else:
            actual_spacing, shown = -1.0, f"固定值 {_num(int(line) / 20)} 磅"
        if abs(actual_spacing - rule["line_spacing"]) > 0.01:
            problems.append(f"行距是{shown}，应为 {_num(rule['line_spacing'])} 倍")
    return problems


@_register("doc_kind_format")
def _doc_kind_format(cond, env) -> Result:
    document, error = _load(env.resolve(cond), env)
    if document is None:
        return False, error
    kind, spec = cond["kind"], cond["spec"]
    label = KIND_LABEL[kind]
    paragraphs = [(n, p) for n, k, p in _classify(document, spec) if k == kind]
    if not paragraphs:
        if kind == "heading":
            return True, "文档中没有小标题"
        return False, f"文档中没有{label}"
    bad = []
    for number, paragraph in paragraphs:
        problems = _paragraph_problems(document, paragraph, spec[kind])
        if problems:
            bad.append(_where(number, paragraph) + "，".join(problems))
    if bad:
        detail = "；".join(bad[:MAX_SHOWN])
        if len(bad) > MAX_SHOWN:
            detail += f"；另有 {len(bad) - MAX_SHOWN} 段也有问题"
        return False, detail
    rule = spec[kind]
    return True, f"{len(paragraphs)} 段{label}均为{rule['font']} {_num(rule['size_pt'])} 磅，格式符合要求"


@_register("doc_margins")
def _doc_margins(cond, env) -> Result:
    document, error = _load(env.resolve(cond), env)
    if document is None:
        return False, error
    expected = cond["spec"]["margins_cm"]
    names = {"top": "上", "bottom": "下", "left": "左", "right": "右"}
    problems = []
    for index, section in enumerate(document.sections, start=1):
        for side, label in names.items():
            margin = getattr(section, f"{side}_margin")
            actual = margin.cm if margin is not None else 0.0
            if abs(actual - expected[side]) > 0.02:
                prefix = f"第 {index} 节" if len(document.sections) > 1 else ""
                problems.append(
                    f"{prefix}{label}边距 {_num(round(actual, 2))} 厘米，应为 {_num(expected[side])} 厘米"
                )
    if problems:
        return False, "；".join(problems)
    return True, (
        f"上下边距 {_num(expected['top'])} 厘米，左右边距 {_num(expected['left'])} 厘米"
    )


@_register("doc_no_empty_paragraphs")
def _doc_no_empty_paragraphs(cond, env) -> Result:
    document, error = _load(env.resolve(cond), env)
    if document is None:
        return False, error
    empty = 0
    for paragraph in document.paragraphs:
        has_object = bool(paragraph._p.xpath(".//w:drawing | .//w:pict | .//w:br[@w:type='page']"))
        if not paragraph.text.strip() and not has_object:
            empty += 1
    if empty:
        return False, f"有 {empty} 个空段落"
    return True, "没有多余的空段落"


def _texts(document) -> list[str]:
    return [p.text.strip() for p in document.paragraphs if p.text.strip()]


@_register("doc_text_equals")
def _doc_text_equals(cond, env) -> Result:
    """排版后的文字内容与原件逐段一致：只改了样子，没有改字。"""
    document, error = _load(env.resolve(cond), env)
    if document is None:
        return False, error
    original, error = _load(env.resolve({"root": cond["root"], "path": cond["original_path"]}), env)
    if original is None:
        return False, "原件" + error
    new_texts, old_texts = _texts(document), _texts(original)
    if new_texts == old_texts:
        return True, f"{len(new_texts)} 段文字与原件逐段一致"
    if len(new_texts) != len(old_texts):
        return False, f"原件有 {len(old_texts)} 段文字，排版后有 {len(new_texts)} 段"
    for number, (new, old) in enumerate(zip(new_texts, old_texts), start=1):
        if new != old:
            return False, f"第 {number} 段的文字与原件不一致"
    return False, "文字与原件不一致"
