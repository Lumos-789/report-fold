"""Folding reports into one table and exporting it to Excel."""

import io
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from report_fold import __version__
from report_fold.excel import build_workbook
from report_fold.fold import company_row, fold, source_rows, summarize
from report_fold.numbers import is_blank, parse_amount, parse_percent, q2, yoy_pct
from report_fold.words import Word, cluster_columns, is_amount_like, make_lines


def test_amounts_brackets_and_blanks():
    assert parse_amount("(333,855,206)") == Decimal("-333855206")
    assert parse_amount("-82,480,981.57") == Decimal("-82480981.57")
    assert parse_amount("－12") == Decimal("-12")
    assert parse_amount("——") is None and parse_amount("—") is None
    assert is_blank("不适用") and is_blank("/") and not is_blank("0")
    assert parse_percent("-10.13") == Decimal("-10.13") and parse_percent("-4.12%") == Decimal("-4.12")


def test_yoy_keeps_sign_meaning_on_a_negative_base():
    assert yoy_pct(Decimal("150"), Decimal("100")) == Decimal("50.00")
    assert yoy_pct(Decimal("-50"), Decimal("100")) == Decimal("-150.00")
    assert yoy_pct(Decimal("50"), Decimal("-100")) == Decimal("150.00")
    assert yoy_pct(Decimal("5"), Decimal("0")) is None and q2(None) is None


def test_lines_and_columns():
    words = [Word("label", 60, 120, 100, 110, 1), Word("—", 200, 210, 103, 112, 1), Word("856,778,398.71", 170, 244, 105, 114, 1),
             Word("-36.29%", 300, 341, 105, 114, 1), Word("next", 60, 100, 130, 140, 1)]
    lines = make_lines(words)
    assert [ln.text for ln in lines] == ["label856,778,398.71—-36.29%", "next"], "figures a few points off share a line"
    cols = cluster_columns(words[1:4])
    assert len(cols) == 2 and cols[0].right == 244 and cols[1].count == 1
    assert is_amount_like("1,234.56") and is_amount_like("7.89%") and not is_amount_like("—") and not is_amount_like("基本")


def test_six_reports_fold_into_verified_totals(reports):
    result = fold(list(reports.values()))
    assert result["n"] == 6 and result["checks_total"] == 42 and result["checks_failed"] == 0
    assert result["totals_yi"] == {"total_rev": 8225.38, "rev": 8203.47, "np_parent": 762.99, "np_deduct": 600.06, "ocf": 843.13}
    assert [r["name"] for r in result["rows"]] == ["示例公司A", "示例公司F", "示例公司C", "示例公司D", "示例公司B", "示例公司E"]
    assert sum(1 for r in result["rows"] if not r["total_rev_equals_rev"]) == 2


def test_a_report_that_does_not_tie_is_counted_not_hidden(reports):
    rows = [company_row(r) for r in reports.values()]
    next(c for c in rows[0]["checks"] if c["name"] == "np_parent_tie")["ok"] = False
    result = summarize(rows)
    assert result["checks_failed"] == 1 and not result["all_checks_ok"]
    flagged = [r for r in result["rows"] if not r["ok"]]
    assert [r["name"] for r in flagged] == ["示例公司A"], "the row whose check failed is the one marked"
    assert [c["name"] for c in flagged[0]["checks"] if not c["ok"]] == ["np_parent_tie"]


def test_excel_has_table_checks_and_origins(reports):
    records = [{"row": company_row(r), "sources": source_rows(r)} for r in reports.values()]
    result = fold(list(reports.values()))
    buffer = io.BytesIO()
    workbook = build_workbook(records, result)
    assert workbook.properties.creator == "report-fold"
    workbook.save(buffer)
    book = load_workbook(buffer)
    assert book.sheetnames == ["总表", "核对", "出处"]
    table = book["总表"]
    assert table["A1"].value == "代码" and table["C1"].value == "营业总收入（亿元）"
    assert [table.cell(row=r, column=1).value for r in range(2, 8)] == [r["code"] for r in result["rows"]]
    assert abs(table["C8"].value - 8225.38) < 0.005 and table["C2"].value == 3690.87
    assert table["M2"].value == "7/7"
    assert book["核对"].max_row == 1 + 42
    assert book["出处"].max_row == 1 + 97
    assert book["出处"]["G2"].value == "367,364,936"


def test_version_is_a_release_tag():
    assert __version__ == "0.1.0"
