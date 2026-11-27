"""One quarterly report PDF in, one verified CompanyReport out.

Every figure is read twice where the format allows it (headline table and the statement it
summarises) and the two readings must agree; a disagreement is reported, never smoothed over.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from decimal import Decimal

from .keytable import KeyTable, extract_key_table
from .numbers import q2, to_yuan, yoy_pct
from .statements import StmtRow, Statement, find_gross_margin, find_row, find_statement
from .words import Page, load_pages, page_text

CODE_RE = re.compile(r"证券代码\s*[:：]\s*(\d{6})")
NAME_RE = re.compile(r"证券简称\s*[:：]\s*([^\s、，,]+)")
YEAR_RE = re.compile(r"(20\d\d)\s*年\s*(?:第)?三季度报告")
TOTAL_REV = re.compile(r"^一、营业总收入")
REV = re.compile(r"^其中[:：]营业收入")
INTEREST = re.compile(r"^利息收入")
FEE = re.compile(r"^手续费及佣金收入")
NP_PARENT = re.compile(r"归属于母公司(?:股东|所有者)的净利")
OCF = re.compile(r"^经营活动产生的现金流量净额")


@dataclass(slots=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass(slots=True)
class CompanyReport:
    file: str
    sha256: str
    pages: int
    code: str
    short_name: str
    year: int
    key: KeyTable
    income: Statement
    cashflow: Statement
    total_rev: StmtRow
    rev: StmtRow
    np_parent: StmtRow
    ocf: StmtRow
    interest: StmtRow | None
    fee: StmtRow | None
    gross_margin_pct: Decimal | None
    gross_margin_page: int | None
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    @property
    def total_rev_equals_rev(self) -> bool:
        return self.total_rev.current == self.rev.current

    def headline(self) -> dict:
        """Year-to-date figures in yuan and percent, with the page each one was read from."""
        k = self.key
        return {
            "total_rev_yuan": to_yuan(self.total_rev.current, self.income.unit_factor),
            "total_rev_prev_yuan": to_yuan(self.total_rev.previous, self.income.unit_factor),
            "total_rev_yoy_pct": yoy_pct(self.total_rev.current, self.total_rev.previous),
            "total_rev_page": self.total_rev.page,
            "rev_yuan": to_yuan(self.rev.current, self.income.unit_factor),
            "rev_yoy_disclosed_pct": k.rows["revenue"].cells["ytd_yoy"].value,
            "np_parent_yuan": to_yuan(k.rows["np_parent"].cells["ytd"].value, k.unit_factor),
            "np_parent_yoy_disclosed_pct": k.rows["np_parent"].cells["ytd_yoy"].value,
            "np_parent_page": k.rows["np_parent"].page,
            "np_deduct_yuan": to_yuan(k.rows["np_deduct"].cells["ytd"].value, k.unit_factor),
            "np_deduct_yoy_disclosed_pct": k.rows["np_deduct"].cells["ytd_yoy"].value,
            "np_deduct_page": k.rows["np_deduct"].page,
            "ocf_yuan": to_yuan(k.rows["ocf"].cells["ytd"].value, k.unit_factor),
            "ocf_yoy_disclosed_pct": k.rows["ocf"].cells["ytd_yoy"].value,
            "ocf_page": k.rows["ocf"].page,
            "gross_margin_pct": self.gross_margin_pct,
            "gross_margin_page": self.gross_margin_page,
        }


def _cover(text: str) -> tuple[str, str, int]:
    code, name, year = CODE_RE.search(text), NAME_RE.search(text), YEAR_RE.search(text)
    missing = [label for label, hit in (("证券代码", code), ("证券简称", name), ("年度", year)) if not hit]
    if missing:
        raise ValueError(f"cover page lacks {missing}")
    return code.group(1), name.group(1), int(year.group(1))


def _decimals(value: Decimal | None) -> int:
    return max(0, -value.as_tuple().exponent) if value is not None else 2


def extract_report(pdf_path: str) -> CompanyReport:
    """Read one quarterly report PDF from disk."""
    pages, sha = load_pages(pdf_path)
    return extract_from_pages(pages, page_text(pdf_path, 1), os.path.basename(pdf_path), sha)


def extract_from_pages(pages: list[Page], cover_text: str, file: str = "", sha256: str = "") -> CompanyReport:
    """Extract from pages that are already loaded (words with positions) plus the cover text."""
    code, short_name, year = _cover(cover_text)
    key = extract_key_table(pages)
    income = find_statement(pages, "income", year)
    cashflow = find_statement(pages, "cashflow", year)
    total_rev = find_row(pages, income, TOTAL_REV)
    rev = find_row(pages, income, REV)
    np_parent = find_row(pages, income, NP_PARENT)
    ocf = find_row(pages, cashflow, OCF)
    interest = find_row(pages, income, INTEREST, required=False)
    fee = find_row(pages, income, FEE, required=False)
    margin = find_gross_margin(pages)
    report = CompanyReport(
        file=file, sha256=sha256, pages=len(pages), code=code, short_name=short_name,
        year=year, key=key, income=income, cashflow=cashflow, total_rev=total_rev, rev=rev,
        np_parent=np_parent, ocf=ocf, interest=interest, fee=fee, gross_margin_pct=margin[0] if margin else None,
        gross_margin_page=margin[1] if margin else None,
    )
    _tie(report)
    return report


def _tie(report: CompanyReport) -> None:
    k, inc, cf = report.key, report.income, report.cashflow
    if report.total_rev.current is not None and report.rev.current is not None:
        gap = report.total_rev.current - report.rev.current
        parts = sum((r.current for r in (report.interest, report.fee) if r is not None and r.current is not None),
                    Decimal(0))
        report.checks.append(Check("total_rev_gap_explained", gap == parts,
                                   f"营业总收入减营业收入 {gap} vs 利息收入加手续费及佣金收入 {parts}"))
    pairs = (
        ("revenue_tie", "营业收入", to_yuan(k.rows["revenue"].cells["ytd"].value, k.unit_factor),
         to_yuan(report.rev.current, inc.unit_factor)),
        ("np_parent_tie", "归母净利润", to_yuan(k.rows["np_parent"].cells["ytd"].value, k.unit_factor),
         to_yuan(report.np_parent.current, inc.unit_factor)),
        ("ocf_tie", "经营活动现金流量净额", to_yuan(k.rows["ocf"].cells["ytd"].value, k.unit_factor),
         to_yuan(report.ocf.current, cf.unit_factor)),
    )
    for name, label, from_key, from_stmt in pairs:
        same = from_key is not None and from_key == from_stmt
        report.checks.append(Check(name, same, f"{label}: 主要报表 {from_key} vs 合并报表 {from_stmt}"))
    for name, label, row, disclosed in (
        ("revenue_yoy_recalc", "营业收入同比", report.rev, k.rows["revenue"].cells["ytd_yoy"].value),
        ("np_parent_yoy_recalc", "归母净利润同比", report.np_parent, k.rows["np_parent"].cells["ytd_yoy"].value),
        ("ocf_yoy_recalc", "经营现金流同比", report.ocf, k.rows["ocf"].cells["ytd_yoy"].value),
    ):
        calc = yoy_pct(row.current, row.previous)
        tol = Decimal(1).scaleb(-_decimals(disclosed)) / 2 + Decimal("0.005")
        close = calc is not None and disclosed is not None and abs(calc - disclosed) <= tol
        report.checks.append(Check(name, close, f"{label}: 披露 {disclosed}% vs 按两期倒算 {calc}%"))
