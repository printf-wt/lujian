"""通过 Microsoft Excel 应用程序写入账单表格。

写入路径用 Excel 自身（COM 自动化），读回验证用独立的文件解析库，
两条路径不共用代码。
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from tinghang import config

XL_OPENXML_WORKBOOK = 51  # .xlsx

HEADER = ("项目", "账单月份", "金额（元）")
TOTAL_LABEL = "合计"


def write_bill_sheet(
    target: Path, rows: list[tuple[str, str, Decimal]], total: Decimal
) -> None:
    import pythoncom
    import win32com.client

    visible = (config.get("TINGHANG_EXCEL_VISIBLE", "0") or "0") == "1"
    pythoncom.CoInitialize()
    excel = None
    workbook = None
    try:
        excel = win32com.client.DispatchEx("Excel.Application")
        excel.Visible = visible
        excel.DisplayAlerts = False
        workbook = excel.Workbooks.Add()
        sheet = workbook.Worksheets(1)
        sheet.Name = "账单"

        # 月份列设为文本，防止 2026-10 被自动转成日期。
        sheet.Columns(2).NumberFormat = "@"
        sheet.Columns(3).NumberFormat = "0.00"

        for col, title in enumerate(HEADER, start=1):
            sheet.Cells(1, col).Value = title
        for index, (item, month, amount) in enumerate(rows, start=2):
            sheet.Cells(index, 1).Value = item
            sheet.Cells(index, 2).Value = month
            sheet.Cells(index, 3).Value = float(amount)
        total_row = len(rows) + 2
        sheet.Cells(total_row, 1).Value = TOTAL_LABEL
        sheet.Cells(total_row, 3).Value = float(total)
        sheet.Columns("A:C").AutoFit()

        workbook.SaveAs(str(target), FileFormat=XL_OPENXML_WORKBOOK)
    finally:
        if workbook is not None:
            workbook.Close(SaveChanges=False)
        if excel is not None:
            excel.Quit()
        pythoncom.CoUninitialize()
