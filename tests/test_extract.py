"""End to end on the six captured reports, plus the reader that failed on them before."""

import re
from decimal import Decimal

import pytest

from conftest import LETTERS, load_fixture
from report_fold.extract import extract_from_pages
from report_fold.words import make_lines

# The first attempt read the table line by line: it matched only the revenue line, because
# that is the only row whose label and figures share a line.
LINE_RE = re.compile(
    r"^(营业收入|归属于上市公司股东的净利润|归属于上市公司股东的扣除非经常性损益的净利润|经营活动产生的现金流量净额)"
    r"[（(][^）)]*[）)]\s+(-?[\d,]+\.\d{2}|-?[\d,]+|[—-]+)\s+(-?[\d.]+%?)"
)


def _naive_fields(pages) -> set:
    found = set()
    for page in pages:
        for line in make_lines(page.words):
            hit = LINE_RE.match(line.text.strip())
            if hit:
                found.add(hit.group(1))
    return found


@pytest.mark.parametrize("letter", list(LETTERS))
def test_line_reader_finds_at_most_one_of_four_rows(letter):
    pages, _ = load_fixture(letter)
    assert len(_naive_fields(pages)) <= 1


@pytest.mark.parametrize("letter", list(LETTERS))
def test_same_pages_yield_every_field_and_all_checks_pass(reports, golden, letter):
    report = reports[letter]
    expected = golden[letter]
    head = report.headline()
    assert report.short_name == f"示例公司{letter}" and report.code == f"90000{LETTERS.index(letter) + 1}"
    assert str(head["total_rev_yuan"]) == expected["total_rev_yuan"]
    assert str(head["np_parent_yuan"]) == expected["np_parent_yuan"]
    assert str(head["np_deduct_yuan"]) == expected["np_deduct_yuan"]
    assert str(head["ocf_yuan"]) == expected["ocf_yuan"]
    assert float(head["total_rev_yoy_pct"]) == expected["total_rev_yoy_pct"]
    assert float(head["np_parent_yoy_disclosed_pct"]) == expected["np_parent_yoy_pct"]
    assert float(head["np_deduct_yoy_disclosed_pct"]) == expected["np_deduct_yoy_pct"]
    assert float(head["ocf_yoy_disclosed_pct"]) == expected["ocf_yoy_pct"]
    margin = None if head["gross_margin_pct"] is None else float(head["gross_margin_pct"])
    assert margin == expected["gross_margin_pct"]
    assert report.ok and len(report.checks) == 7, [c.detail for c in report.checks if not c.ok]
    assert report.total_rev_equals_rev == expected["total_rev_equals_rev"]


def test_revenue_gap_is_interest_income(reports):
    assert reports["A"].total_rev.current - reports["A"].rev.current == Decimal("1722093")
    assert reports["A"].interest.current + reports["A"].fee.current == Decimal("1722093")
    assert reports["C"].total_rev.current - reports["C"].rev.current == Decimal("469373691.63")


def test_tampered_figure_turns_its_check_red(reports):
    pages, cover = load_fixture("A")
    needle = next(w for page in pages for w in page.words if w.text == "41,393,371")
    tampered = [type(page)(page.no, page.width, page.height,
                           [w if w is not needle else type(w)("41,393,372", w.x0, w.x1, w.top, w.bottom, w.page)
                            for w in page.words]) for page in pages]
    report = extract_from_pages(tampered, cover)
    failed = [c.name for c in report.checks if not c.ok]
    assert failed == ["np_parent_tie"] and not report.ok
