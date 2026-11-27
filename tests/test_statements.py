"""The statements behind the headline table: title variants, wrapped rows, rows that start on the next page."""

import re
from decimal import Decimal

import pytest

from report_fold import statements as st
from report_fold.extract import extract_from_pages
from report_fold.statements import StatementError, find_row, find_statement

from conftest import LETTERS, load_fixture

TITLES = {"A": "合并及公司利润表", "B": "2、合并年初到报告期末利润表", "C": "2.合并年初到报告期末利润表",
          "D": "2、合并年初到报告期末利润表", "E": "2、合并年初到报告期末利润表", "F": "合并利润表"}
INTEREST = re.compile(r"^利息收入")


def _title_line(pages, kind: str) -> str:
    title = st._title_pages(pages, kind)
    return next(ln for ln in st.make_lines(pages[title.page - 1].words) if ln.top == title.top).text


@pytest.mark.parametrize("letter", list(LETTERS))
def test_every_title_variant_is_found(letter):
    pages, _ = load_fixture(letter)
    assert _title_line(pages, "income") == TITLES[letter]
    assert "现金流量表" in _title_line(pages, "cashflow")


def test_group_columns_come_before_parent_columns(reports):
    assert [round(c.right, 1) for c in reports["A"].income.cols] == [319.1, 392.6], "first two of four columns"
    assert reports["A"].total_rev.current == Decimal("369087029")
    assert reports["A"].total_rev.previous == Decimal("364716076")


def test_row_whose_label_wraps_onto_a_second_line(reports):
    row = reports["C"].np_parent
    assert row.current == Decimal("17273815437.66") and row.previous == Decimal("21461336806.54")
    assert row.current_raw == "17,273,815,437.66"


def test_statement_that_starts_at_the_bottom_of_a_page(reports):
    cash = reports["B"].cashflow
    assert reports["B"].ocf.page == cash.title_page + 1, "title on one page, figures on the next"
    assert reports["B"].ocf.current == Decimal("856778398.71")


def test_unit_under_the_title(reports):
    assert reports["A"].income.unit_factor == reports["A"].cashflow.unit_factor == 1_000
    assert all(reports[l].income.unit_factor == 1 for l in "BCDEF")


def test_optional_row_may_be_blank_but_a_required_one_may_not(reports):
    assert reports["A"].interest.current == Decimal("1721806")
    assert reports["F"].interest.current is None, "four of the six reports leave this row empty"
    pages, _ = load_fixture("F")
    with pytest.raises(StatementError, match="no figures"):
        find_row(pages, reports["F"].income, INTEREST)


def test_gross_margin_only_where_a_number_is_disclosed(reports):
    assert reports["F"].gross_margin_pct == Decimal("27.2")
    assert all(reports[l].gross_margin_pct is None for l in "ABCDE")


def test_missing_statement_is_an_error():
    pages, cover = load_fixture("A")
    with pytest.raises(StatementError, match="title not found"):
        find_statement(pages[:1], "income", 2026)
    with pytest.raises(StatementError, match="title not found"):
        extract_from_pages(pages[:1], cover)
