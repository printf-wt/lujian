"""通过 Microsoft Word 应用程序按版式规范排版文档。

原件以只读方式打开并另存为新文件，所有修改都落在新文件上。
排版结果由验证器用独立的文件解析库检查，两条路径不共用代码。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from tinghang import config

WD_FORMAT_DOCX = 16
WD_LINE_SPACE_MULTIPLE = 5
WD_ALIGN = {"left": 0, "center": 1, "right": 2, "justify": 3}
POINTS_PER_CM = 72 / 2.54
BLANK = "\r\n\x07\x0b\x0c \t　"


def format_document(
    source: Path, target: Path, spec: dict[str, Any], skip_body: int | None = None
) -> dict[str, int]:
    """按规范排版并另存。skip_body 是测试钩子：跳过第几段正文不排版。

    返回各类段落的数量和删除的空段落数。
    """
    import pythoncom
    import win32com.client

    visible = (config.get("TINGHANG_WORD_VISIBLE", "0") or "0") == "1"
    heading = re.compile(spec["heading_pattern"])
    counts = {"title": 0, "heading": 0, "body": 0, "removed_empty": 0}

    pythoncom.CoInitialize()
    word = None
    document = None
    try:
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = visible
        word.DisplayAlerts = 0
        document = word.Documents.Open(str(source), ReadOnly=True, AddToRecentFiles=False)
        document.SaveAs2(str(target), FileFormat=WD_FORMAT_DOCX)

        setup = document.PageSetup
        margins = spec["margins_cm"]
        setup.TopMargin = margins["top"] * POINTS_PER_CM
        setup.BottomMargin = margins["bottom"] * POINTS_PER_CM
        setup.LeftMargin = margins["left"] * POINTS_PER_CM
        setup.RightMargin = margins["right"] * POINTS_PER_CM

        # 从后往前删除空段落，避免序号错位。文档的最后一个段落标记不能删除。
        for index in range(document.Paragraphs.Count, 0, -1):
            paragraph = document.Paragraphs(index)
            if not paragraph.Range.Text.strip(BLANK) and index < document.Paragraphs.Count:
                paragraph.Range.Delete()
                counts["removed_empty"] += 1

        seen_title = False
        for index in range(1, document.Paragraphs.Count + 1):
            paragraph = document.Paragraphs(index)
            text = paragraph.Range.Text.strip(BLANK)
            if not text:
                continue
            if not seen_title:
                kind, seen_title = "title", True
            elif heading.match(text):
                kind = "heading"
            else:
                kind = "body"
            counts[kind] += 1
            if kind == "body" and skip_body == counts["body"]:
                continue
            rule = spec[kind]
            font = paragraph.Range.Font
            font.NameFarEast = rule["font"]
            font.NameAscii = rule["font"]
            font.NameOther = rule["font"]
            font.Size = rule["size_pt"]
            layout = paragraph.Format
            layout.Alignment = WD_ALIGN[rule.get("align", "left")]
            indent = rule.get("first_line_indent_chars", 0)
            if indent:
                layout.CharacterUnitFirstLineIndent = indent
            else:
                layout.CharacterUnitFirstLineIndent = 0
                layout.FirstLineIndent = 0
            if "line_spacing" in rule:
                layout.LineSpacingRule = WD_LINE_SPACE_MULTIPLE
                layout.LineSpacing = 12 * rule["line_spacing"]

        document.Save()
    finally:
        if document is not None:
            document.Close(SaveChanges=False)
        if word is not None:
            word.Quit()
        pythoncom.CoUninitialize()
    return counts
