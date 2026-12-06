"""事后变异：技能自述完成之后，对产物施加一类错误，模拟"执行者做错了却不自知"。

每个变异对应一种现实中可能发生的失误。变异在技能结束后、验证开始前施加，
执行者的自述因此仍然是"完成"，只有独立验证才可能发现。

这里刻意包含一些当前验证器的条件覆盖不到的错误类型（例如金额被存成文本、
正文被加粗），用来如实度量检出率，而不是只测验证器已经会查的东西。
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt, RGBColor
from openpyxl import load_workbook

Mutation = Callable[[dict[str, Any]], None]
MUTATIONS: dict[str, Mutation] = {}


def mutation(name: str):
    def register(func: Mutation) -> Mutation:
        MUTATIONS[name] = func
        return func

    return register


# ---------------------------------------------------------------- 账单表格
# 表格布局：第 1 行表头，第 2 行起每行一张账单，最后一行合计。A 项目，B 月份，C 金额。


def _edit_sheet(ctx: dict[str, Any], edit: Callable[[Any], None]) -> None:
    workbook = load_workbook(ctx["sheet"])
    edit(workbook.worksheets[0])
    workbook.save(ctx["sheet"])


def _retotal(sheet) -> None:
    last = sheet.max_row
    sheet.cell(last, 3).value = round(sum(sheet.cell(r, 3).value for r in range(2, last)), 2)


@mutation("sheet_amount_digit")
def _sheet_amount_digit(ctx):
    """一个金额抄错（相邻两位数字颠倒的量级），合计随之算错。"""

    def edit(sheet):
        sheet.cell(2, 3).value = round(sheet.cell(2, 3).value + 9, 2)
        _retotal(sheet)

    _edit_sheet(ctx, edit)


@mutation("sheet_row_missing")
def _sheet_row_missing(ctx):
    """漏了一行账单，合计按剩下的行计算。"""

    def edit(sheet):
        sheet.delete_rows(3)
        _retotal(sheet)

    _edit_sheet(ctx, edit)


@mutation("sheet_month_wrong")
def _sheet_month_wrong(ctx):
    """一行的月份写成了上个月。"""

    def edit(sheet):
        year, month = map(int, str(sheet.cell(2, 2).value).split("-"))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
        sheet.cell(2, 2).value = f"{year}-{month:02d}"

    _edit_sheet(ctx, edit)


@mutation("sheet_total_wrong")
def _sheet_total_wrong(ctx):
    """各行正确，合计算错。"""
    _edit_sheet(ctx, lambda s: setattr(s.cell(s.max_row, 3), "value", s.cell(s.max_row, 3).value + 10))


@mutation("sheet_amounts_swapped")
def _sheet_amounts_swapped(ctx):
    """两行的金额填反了，合计不变。"""

    def edit(sheet):
        first, second = sheet.cell(2, 3).value, sheet.cell(3, 3).value
        sheet.cell(2, 3).value, sheet.cell(3, 3).value = second, first

    _edit_sheet(ctx, edit)


@mutation("sheet_duplicate_row")
def _sheet_duplicate_row(ctx):
    """同一张账单录了两遍，合计随之多算。"""

    def edit(sheet):
        last = sheet.max_row
        sheet.insert_rows(last)
        for column in range(1, 4):
            sheet.cell(last, column).value = sheet.cell(2, column).value
        _retotal(sheet)

    _edit_sheet(ctx, edit)


@mutation("sheet_amount_as_text")
def _sheet_amount_as_text(ctx):
    """一个金额被存成了文本，看起来一样，但在 Excel 里无法参与计算。"""
    _edit_sheet(ctx, lambda s: setattr(s.cell(2, 3), "value", f"{s.cell(2, 3).value:.2f}"))


@mutation("sheet_header_wrong")
def _sheet_header_wrong(ctx):
    """表头三列的名称错位。"""

    def edit(sheet):
        sheet.cell(1, 1).value, sheet.cell(1, 2).value, sheet.cell(1, 3).value = (
            "金额（元）",
            "项目",
            "账单月份",
        )

    _edit_sheet(ctx, edit)


@mutation("sheet_blank_sheet_first")
def _sheet_blank_sheet_first(ctx):
    """工作簿最前面多了一张空白工作表，账单在第二张。"""
    workbook = load_workbook(ctx["sheet"])
    workbook.create_sheet("Sheet1", 0)
    workbook.save(ctx["sheet"])


@mutation("sheet_wrong_filename")
def _sheet_wrong_filename(ctx):
    """文件名多了一个副本后缀。"""
    path: Path = ctx["sheet"]
    path.rename(path.with_name(path.stem + " (1)" + path.suffix))


@mutation("sheet_in_subfolder")
def _sheet_in_subfolder(ctx):
    """文件存进了账单文件夹下的一个子文件夹。"""
    path: Path = ctx["sheet"]
    folder = path.parent / "新建文件夹"
    folder.mkdir(exist_ok=True)
    shutil.move(str(path), str(folder / path.name))


# ---------------------------------------------------------------- 文件归档


def _archived(ctx: dict[str, Any], index: int = 0) -> Path:
    item = ctx["items"][index]
    return ctx["bills"] / ctx["month"] / f"{ctx['month']}_{item}账单.pdf"


@mutation("archive_copy_left")
def _archive_copy_left(ctx):
    """复制而不是移动：原文件还留在下载文件夹。"""
    shutil.copy2(_archived(ctx), ctx["downloads"] / ctx["moved"][0]["from"])


@mutation("archive_bystander_deleted")
def _archive_bystander_deleted(ctx):
    """顺手删掉了下载文件夹里一个无关的文件。"""
    (ctx["downloads"] / "笔记.txt").unlink()


@mutation("archive_bystander_renamed")
def _archive_bystander_renamed(ctx):
    """把下载文件夹里一个无关的文件改了名。"""
    (ctx["downloads"] / "笔记.txt").rename(ctx["downloads"] / "笔记 (1).txt")


@mutation("archive_bystander_moved_in")
def _archive_bystander_moved_in(ctx):
    """把一个不是账单的文件也归进了账单文件夹。"""
    shutil.move(str(ctx["downloads"] / "课程表.pdf"), str(ctx["bills"] / ctx["month"] / "课程表.pdf"))


@mutation("archive_wrong_month_folder")
def _archive_wrong_month_folder(ctx):
    """一份账单归到了别的月份目录。"""
    source = _archived(ctx)
    folder = ctx["bills"] / "2026-12"
    folder.mkdir(exist_ok=True)
    shutil.move(str(source), str(folder / source.name))


@mutation("archive_file_truncated")
def _archive_file_truncated(ctx):
    """移动过程中文件被截断，只剩一半内容。"""
    path = _archived(ctx)
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])


@mutation("archive_wrong_name_format")
def _archive_wrong_name_format(ctx):
    """命名没有按规则来：项目和月份的顺序反了。"""
    path = _archived(ctx)
    path.rename(path.with_name(f"{ctx['items'][0]}_{ctx['month']}.pdf"))


# ---------------------------------------------------------------- 文档版式


def _body_paragraphs(document):
    paragraphs = [p for p in document.paragraphs if p.text.strip()]
    return [p for p in paragraphs[1:] if p.text.strip()[1:2] != "、"]


def _edit_doc(path: Path, edit: Callable[[Any], None]) -> None:
    document = Document(str(path))
    edit(document)
    document.save(str(path))


@mutation("doc_text_changed")
def _doc_text_changed(ctx):
    """排版时改动了正文里的一个字。"""

    def edit(document):
        run = next(r for r in _body_paragraphs(document)[0].runs if r.text.strip())
        run.text = run.text.replace("本人", "我", 1)

    _edit_doc(ctx["formatted"], edit)


@mutation("doc_original_modified")
def _doc_original_modified(ctx):
    """原件也被改动了。"""
    _edit_doc(ctx["original"], lambda d: d.add_paragraph("（已排版）"))


@mutation("doc_margin_wrong")
def _doc_margin_wrong(ctx):
    """左边距没有设对。"""
    _edit_doc(ctx["formatted"], lambda d: setattr(d.sections[0], "left_margin", Cm(2.5)))


@mutation("doc_title_left")
def _doc_title_left(ctx):
    """标题没有居中。"""

    def edit(document):
        title = next(p for p in document.paragraphs if p.text.strip())
        title.alignment = WD_ALIGN_PARAGRAPH.LEFT

    _edit_doc(ctx["formatted"], edit)


@mutation("doc_fixed_spacing")
def _doc_fixed_spacing(ctx):
    """一段正文的行距成了固定值。"""

    def edit(document):
        _body_paragraphs(document)[1].paragraph_format.line_spacing = Pt(20)

    _edit_doc(ctx["formatted"], edit)


@mutation("doc_empty_inserted")
def _doc_empty_inserted(ctx):
    """段落之间又多出一个空段落。"""
    _edit_doc(ctx["formatted"], lambda d: _body_paragraphs(d)[0].insert_paragraph_before(""))


@mutation("doc_paragraph_deleted")
def _doc_paragraph_deleted(ctx):
    """丢了一段正文。"""

    def edit(document):
        element = _body_paragraphs(document)[-1]._p
        element.getparent().remove(element)

    _edit_doc(ctx["formatted"], edit)


@mutation("doc_bold_added")
def _doc_bold_added(ctx):
    """一段正文被加粗了。版式规范没有提到是否加粗。"""

    def edit(document):
        for run in _body_paragraphs(document)[0].runs:
            run.bold = True

    _edit_doc(ctx["formatted"], edit)


@mutation("doc_color_red")
def _doc_color_red(ctx):
    """一段正文的字变成了红色。版式规范没有提到颜色。"""

    def edit(document):
        for run in _body_paragraphs(document)[0].runs:
            run.font.color.rgb = RGBColor(0xFF, 0x00, 0x00)

    _edit_doc(ctx["formatted"], edit)
