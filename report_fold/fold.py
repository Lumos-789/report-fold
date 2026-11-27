"""Fold verified company reports into one comparable table (JSON-safe rows)."""

from __future__ import annotations

from decimal import Decimal

from .extract import CompanyReport
from .numbers import q2, yoy_pct

YI = Decimal(100_000_000)
UNIT_NAMES = {1: "元", 1_000: "千元", 10_000: "万元", 100_000_000: "亿元"}


def _num(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _amount(yuan: Decimal | None, factor: int, page: int, previous_yuan: Decimal | None = None, **extra) -> dict:
    row = {"yuan": None if yuan is None else str(yuan), "yi": _num(q2(yuan / YI)) if yuan is not None else None,
           "previous_yi": _num(q2(previous_yuan / YI)) if previous_yuan is not None else None,
           "unit": UNIT_NAMES[factor], "page": page}
    row.update(extra)
    return row


def _source_row(field: str, table: str, page: int, label: str, raw: str, factor: int, yuan: Decimal | None) -> dict:
    return {"field": field, "table": table, "page": page, "label": label, "raw": raw,
            "unit": UNIT_NAMES[factor], "yuan": None if yuan is None else str(yuan)}


def company_row(report: CompanyReport, source: dict | None = None) -> dict:
    k, inc, cf = report.key, report.income, report.cashflow
    rev, np_, de, ocf = (k.rows[f] for f in ("revenue", "np_parent", "np_deduct", "ocf"))
    total_yuan = report.total_rev.current * inc.unit_factor if report.total_rev.current is not None else None
    rev_yuan = rev.cells["ytd"].value * k.unit_factor if rev.cells["ytd"].value is not None else None
    gap = None if total_yuan is None or rev_yuan is None else total_yuan - rev_yuan
    row = {
        "code": report.code,
        "name": report.short_name,
        "year": report.year,
        "file": report.file,
        "sha256": report.sha256,
        "pages": report.pages,
        "source": source or {},
        "key_table_unit": UNIT_NAMES[k.unit_factor],
        "statement_unit": UNIT_NAMES[inc.unit_factor],
        "total_rev": _amount(
            total_yuan, inc.unit_factor, report.total_rev.page,
            yoy_pct=_num(yoy_pct(report.total_rev.current, report.total_rev.previous)),
            yoy_source="按合并利润表本期与上期金额倒算",
            raw=report.total_rev.current_raw, previous_raw=report.total_rev.previous_raw,
            previous_yuan=report.total_rev.previous * inc.unit_factor if report.total_rev.previous is not None else None),
        "rev": _amount(rev_yuan, k.unit_factor, rev.page, yoy_pct=_num(rev.cells["ytd_yoy"].value),
                       yoy_source="主要报表披露", raw=rev.cells["ytd"].raw),
        "np_parent": _amount(np_.cells["ytd"].value * k.unit_factor if np_.cells["ytd"].value is not None else None,
                             k.unit_factor, np_.page, yoy_pct=_num(np_.cells["ytd_yoy"].value),
                             yoy_source="主要报表披露", raw=np_.cells["ytd"].raw,
                             previous_yuan=report.np_parent.previous * inc.unit_factor
                             if report.np_parent.previous is not None else None),
        "np_deduct": _amount(de.cells["ytd"].value * k.unit_factor if de.cells["ytd"].value is not None else None,
                             k.unit_factor, de.page, yoy_pct=_num(de.cells["ytd_yoy"].value),
                             yoy_source="主要报表披露", raw=de.cells["ytd"].raw),
        "ocf": _amount(ocf.cells["ytd"].value * k.unit_factor if ocf.cells["ytd"].value is not None else None,
                       k.unit_factor, ocf.page, yoy_pct=_num(ocf.cells["ytd_yoy"].value),
                       yoy_source="主要报表披露", raw=ocf.cells["ytd"].raw,
                       previous_yuan=report.ocf.previous * cf.unit_factor if report.ocf.previous is not None else None),
        "gross_margin_pct": _num(report.gross_margin_pct),
        "gross_margin_page": report.gross_margin_page,
        "total_rev_equals_rev": gap == 0,
        "total_rev_minus_rev_yi": _num(q2(gap / YI)) if gap is not None else None,
        "gap_explained": all(c.ok for c in report.checks if c.name == "total_rev_gap_explained"),
        "yoy_recalc_pct": {
            "rev": _num(yoy_pct(report.rev.current, report.rev.previous)),
            "np_parent": _num(yoy_pct(report.np_parent.current, report.np_parent.previous)),
            "ocf": _num(yoy_pct(report.ocf.current, report.ocf.previous)),
        },
        "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in report.checks],
    }
    return row


def source_rows(report: CompanyReport) -> list[dict]:
    """Every figure with the table, page, label and printed text it was read from."""
    k, inc, cf = report.key, report.income, report.cashflow
    out = []
    for field, name in (("revenue", "营业收入"), ("np_parent", "归母净利润"), ("np_deduct", "扣非归母净利润"),
                        ("ocf", "经营活动现金流量净额")):
        r = k.rows[field]
        yuan = r.cells["ytd"].value * k.unit_factor if r.cells["ytd"].value is not None else None
        out.append(_source_row(name, "主要会计数据和财务指标（年初至报告期末）", r.page, r.label, r.cells["ytd"].raw,
                               k.unit_factor, yuan))
        out.append({"field": f"{name}同比", "table": "主要会计数据和财务指标（年初至报告期末比上年同期增减）",
                    "page": r.cells["ytd_yoy"].page, "label": r.label, "raw": r.cells["ytd_yoy"].raw,
                    "unit": "%", "yuan": None})
    for field, name, r, stmt in (("total_rev", "营业总收入", report.total_rev, inc), ("rev", "营业收入", report.rev, inc),
                                 ("np_parent", "归母净利润", report.np_parent, inc), ("ocf", "经营活动现金流量净额",
                                                                                          report.ocf, cf)):
        title = {"income": "合并利润表", "cashflow": "合并现金流量表"}[stmt.kind]
        out.append(_source_row(f"{name}（{title}，本期）", title, r.page, r.label, r.current_raw, stmt.unit_factor,
                               r.current * stmt.unit_factor if r.current is not None else None))
        out.append(_source_row(f"{name}（{title}，上期）", title, r.page, r.label, r.previous_raw, stmt.unit_factor,
                               r.previous * stmt.unit_factor if r.previous is not None else None))
    if report.gross_margin_page:
        out.append({"field": "毛利率", "table": "管理层讨论与分析", "page": report.gross_margin_page, "label": "前三季度毛利率",
                    "raw": f"{report.gross_margin_pct}%", "unit": "%", "yuan": None})
    return out


FIELDS = ("total_rev", "rev", "np_parent", "np_deduct", "ocf")


def summarize(rows: list[dict]) -> dict:
    """Totals and check counts over folded rows, largest revenue first. A row passes only if all its checks do."""
    rows = [dict(row, ok=all(c["ok"] for c in row["checks"])) for row in rows]
    rows.sort(key=lambda r: -r["total_rev"]["yi"])
    checks = [c for row in rows for c in row["checks"]]

    def total(field: str) -> float | None:
        vals = [Decimal(row[field]["yuan"]) for row in rows if row[field]["yuan"] is not None]
        return _num(q2(sum(vals, Decimal(0)) / YI)) if vals else None

    return {
        "n": len(rows),
        "rows": rows,
        "totals_yi": {f: total(f) for f in FIELDS},
        "checks_total": len(checks),
        "checks_failed": sum(1 for c in checks if not c["ok"]),
        "all_checks_ok": all(c["ok"] for c in checks),
    }


def fold(reports: list[CompanyReport], sources: dict[str, dict] | None = None) -> dict:
    return summarize([company_row(r, (sources or {}).get(r.code)) for r in reports])
