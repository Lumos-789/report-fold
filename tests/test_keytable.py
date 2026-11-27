"""The headline table: labels wrapped over several lines, figures on their own line, units, blanks."""

from decimal import Decimal

import pytest

from report_fold.extract import extract_from_pages
from report_fold.keytable import ExtractionError, extract_key_table
from report_fold.numbers import unit_factor_from_label

from conftest import LETTERS, load_fixture


def test_wrapped_labels_are_joined_and_every_cell_found(reports):
    rows = reports["A"].key.rows
    assert rows["np_parent"].label == "归属于上市公司股东的净利润（千元）"
    assert rows["np_deduct"].label == "归属于上市公司股东的扣除非经常性损益的净利润（千元）"
    assert [rows["np_parent"].cells[s].raw for s in ("q3", "q3_yoy", "ytd", "ytd_yoy")] == [
        "14,947,334", "25.93%", "41,393,371", "9.27%"]
    assert rows["np_deduct"].cells["ytd"].value == Decimal("28787970")


def test_label_split_over_three_lines_by_the_typesetter(reports):
    row = reports["B"].key.rows["np_deduct"]
    assert row.label == "归属于上市公司股东的扣除非经常性损益的净利润（元）"
    assert row.cells["ytd"].value == Decimal("-82480981.57")
    assert row.cells["ytd_yoy"].value == Decimal("-118.29")


def test_row_whose_figures_sit_on_two_baselines(reports):
    ocf = reports["B"].key.rows["ocf"]
    assert ocf.page == reports["B"].key.header_page + 1, "the cash-flow row is on the page after the header"
    assert ocf.cells["q3"].value is None and ocf.cells["q3_yoy"].value is None
    assert ocf.cells["ytd"].value == Decimal("856778398.71") and ocf.cells["ytd_yoy"].value == Decimal("-36.29")


def test_unit_from_label_or_from_table_heading(reports):
    assert reports["A"].key.unit_factor == 1_000, "this report prints its headline table in thousands"
    assert all(reports[l].key.unit_factor == 1 for l in "BCDEF")
    assert unit_factor_from_label("营业收入（元）") == 1
    assert unit_factor_from_label("营业收入") is None


def test_percent_without_sign_and_blank_words(reports):
    f = reports["F"].key.rows
    assert f["revenue"].cells["ytd_yoy"].raw == "-5.23" and f["revenue"].cells["ytd_yoy"].value == Decimal("-5.23")
    assert f["ocf"].cells["q3"].raw == "不适用" and f["ocf"].cells["q3"].value is None
    assert reports["A"].key.rows["ocf"].cells["q3"].raw == "——"


def test_table_with_an_extra_row_between(reports):
    assert [r for r in ("revenue", "np_parent", "np_deduct", "ocf") if r in reports["F"].key.rows] == [
        "revenue", "np_parent", "np_deduct", "ocf"]


def test_column_count_is_always_four(reports):
    for letter in LETTERS:
        assert set(reports[letter].key.rows) == {"revenue", "np_parent", "np_deduct", "ocf"}
        for row in reports[letter].key.rows.values():
            assert set(row.cells) == {"q3", "q3_yoy", "ytd", "ytd_yoy"}, (letter, row.field)


def test_page_number_is_not_a_column(reports):
    for letter in LETTERS:
        for row in reports[letter].key.rows.values():
            assert all(c.raw not in {"1", "2", "3"} for c in row.cells.values()), (letter, row.field)


def test_a_report_without_the_headline_table_fails_loudly():
    pages, cover = load_fixture("A")
    with pytest.raises(ExtractionError, match="key data table"):
        extract_key_table(pages[-2:])
    with pytest.raises(ExtractionError, match="key data table"):
        extract_from_pages(pages[-2:], cover)
