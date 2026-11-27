"""Excel export of folded reports: one comparable table, the checks behind it, and every figure's origin."""

from __future__ import annotations

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

MONEY, SIGN = "#,##0.00", "+0.00;-0.00;0.00"
HEAD_FILL = PatternFill("solid", fgColor="1F4E79")
HEAD_FONT = Font(color="FFFFFF", bold=True)
TOTAL_FILL = PatternFill("solid", fgColor="D6E4F0")
COLUMNS = (
    ("代码", "code", None), ("简称", "name", None),
    ("营业总收入（亿元）", "total_rev.yi", MONEY), ("同比（%）", "total_rev.yoy_pct", SIGN),
    ("归母净利润（亿元）", "np_parent.yi", MONEY), ("同比（%）", "np_parent.yoy_pct", SIGN),
    ("扣非归母净利润（亿元）", "np_deduct.yi", MONEY), ("同比（%）", "np_deduct.yoy_pct", SIGN),
    ("经营活动现金流量净额（亿元）", "ocf.yi", MONEY), ("同比（%）", "ocf.yoy_pct", SIGN),
    ("毛利率（%，仅披露值）", "gross_margin_pct", "0.0"),
    ("主要报表单位", "key_table_unit", None), ("核对", None, None),
)


def _get(row: dict, path: str | None):
    if path is None:
        passed = sum(1 for c in row["checks"] if c["ok"])
        return f"{passed}/{len(row['checks'])}" + ("" if row["ok"] else " 未通过")
    value = row
    for part in path.split("."):
        value = value[part]
    return value


def _header(ws, titles: list[str]) -> None:
    for col, title in enumerate(titles, start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "C2"


def _widths(ws, widths: list[int]) -> None:
    for col, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col)].width = width


def _sheet_table(ws, rows: list[dict], totals: dict) -> None:
    _header(ws, [c[0] for c in COLUMNS])
    for i, row in enumerate(rows, start=2):
        for col, (_, path, fmt) in enumerate(COLUMNS, start=1):
            cell = ws.cell(row=i, column=col, value=_get(row, path))
            if fmt:
                cell.number_format = fmt
            if path and path.endswith("yoy_pct") and isinstance(cell.value, (int, float)):
                cell.font = Font(color="1B7D46" if cell.value >= 0 else "C0392B", bold=True)
            cell.alignment = Alignment(horizontal="right" if fmt else "left", vertical="center")
        ws.cell(row=i, column=1).number_format = "@"
    n = len(rows) + 2
    ws.cell(row=n, column=2, value="合计（按精确金额汇总后保留两位）")
    for col, (_, path, fmt) in enumerate(COLUMNS, start=1):
        if path and path.endswith(".yi"):
            ws.cell(row=n, column=col, value=totals[path[:-3]]).number_format = fmt
        ws.cell(row=n, column=col).fill = TOTAL_FILL
        ws.cell(row=n, column=col).font = Font(bold=True)
    _widths(ws, [10, 14, 18, 12, 18, 12, 22, 12, 28, 12, 18, 14, 16])


def _sheet_checks(ws, rows: list[dict]) -> None:
    _header(ws, ["代码", "简称", "核对项", "结果", "说明"])
    r = 2
    for row in rows:
        for check in row["checks"]:
            for col, value in enumerate((row["code"], row["name"], check["name"], "通过" if check["ok"] else "未通过",
                                         check["detail"]), start=1):
                ws.cell(row=r, column=col, value=value)
            ws.cell(row=r, column=1).number_format = "@"
            if not check["ok"]:
                ws.cell(row=r, column=4).font = Font(color="C0392B", bold=True)
            r += 1
    _widths(ws, [10, 14, 24, 10, 78])


def _sheet_sources(ws, records: list[dict]) -> None:
    _header(ws, ["代码", "简称", "指标", "出处", "页码", "行标签", "原文数字", "单位", "折合元"])
    r = 2
    for record in records:
        for s in record.get("sources", []):
            yuan = float(s["yuan"]) if s.get("yuan") is not None else None
            for col, value in enumerate((record["row"]["code"], record["row"]["name"], s["field"], s["table"], s["page"],
                                         s["label"], s["raw"], s["unit"], yuan), start=1):
                cell = ws.cell(row=r, column=col, value=value)
                if col == 9 and yuan is not None:
                    cell.number_format = MONEY
            ws.cell(row=r, column=1).number_format = "@"
            r += 1
    _widths(ws, [10, 14, 28, 40, 8, 44, 22, 8, 20])


def build_workbook(records: list[dict], summary: dict) -> Workbook:
    """records: [{"row": folded company row, "sources": [...]}, ...]; summary: output of fold.summarize."""
    wb = Workbook()
    rows = summary["rows"]
    by_code = {rec["row"]["code"]: rec for rec in records}
    table = wb.active
    table.title = "总表"
    _sheet_table(table, rows, summary["totals_yi"])
    _sheet_checks(wb.create_sheet("核对"), rows)
    _sheet_sources(wb.create_sheet("出处"), [by_code.get(r["code"], {"row": r}) for r in rows])
    wb.properties.creator = "report-fold"
    return wb
