"""合并利润表 and 合并现金流量表 rows used to tie back to the headline table.

The first two figure columns of a consolidated statement are always the current and the prior
period of the group; parent-company columns, when printed side by side, come after them. Titles
differ by exchange format (合并利润表, 合并及公司利润表, 2.合并年初到报告期末利润表).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from .numbers import is_blank, parse_amount, unit_factor_from_heading
from .words import Column, Line, Page, Word, cluster_columns, make_lines, squash

STMT_PREFIX = r"^(?:\d+[.、])?(?:合并|母公司)(?:及公司)?(?:年初到报告期末)?"
TITLES = {
    "income": re.compile(STMT_PREFIX + "利润表"),
    "cashflow": re.compile(STMT_PREFIX + "现金流量表"),
}
ANY_TITLE = re.compile(STMT_PREFIX + ".*(?:利润表|资产负债表|现金流量表|所有者权益变动表|股东权益变动表)$")
ROW_START = re.compile(
    r"^(?:[一二三四五六七八九十]+[、：:.]|[（(][一二三四五六七八九十]+[）)]|\d+[.、]|[①-⑳]|其中|减[：:]|加[：:]|"
    r"归属于|少数股东|持续经营|终止经营|项目|营业收入|营业成本|税金|销售费用|管理费用|研发费用|开发费用|财务费用|"
    r"手续费|利息|投资|公允价值|信用减值|资产减值|资产处置|其他收益|营业外|所得税|净利润|综合收益|流动资产|"
    r"非流动资产|资产总计|流动负债|非流动负债|负债合计|所有者权益|股东权益|实收资本|股本|资本公积|库存股|"
    r"盈余公积|未分配利润|专项储备|其他权益工具|优先股|永续债|货币资金|应收|预付|预收|其他应收|存货|持有|长期|"
    r"固定|在建|无形|商誉|递延|短期借款|应付|合同|职工薪酬|应交|其他应付|一年内|长期借款|应付债券|租赁|预计负债|"
    r"收回|取得|处置|购建|吸收|分配|偿付|支付|收到|销售商品|购买商品|客户|向中央银行|存放|同业|买入返售|卖出回购|"
    r"发放贷款|汇率变动|现金及现金|期初|期末)"
)
FIGURE_HEAD = "0123456789-－−—–("
GROSS_MARGIN = re.compile(r"(?:前三季度|年初至报告期末|报告期内)毛利率(?:达到|为|约|是|[:：])?(\d+(?:\.\d+)?)%")


class StatementError(ValueError):
    pass


@dataclass(slots=True)
class StmtRow:
    label: str
    page: int
    current: Decimal | None
    previous: Decimal | None
    current_raw: str = ""
    previous_raw: str = ""


@dataclass(slots=True)
class Statement:
    kind: str
    title_page: int
    title_top: float
    unit_factor: int
    cols: list[Column]
    lines: list[Line]

    @property
    def label_right(self) -> float:
        return self.cols[0].x_min - 6

    def label(self, line: Line) -> str:
        return squash("".join(w.text for w in line.words if w.x1 < self.label_right))

    def column_of(self, word: Word) -> Column | None:
        if not word.text or word.text[0] not in FIGURE_HEAD:
            return None
        return next((c for c in self.cols if abs(word.x1 - c.right) <= 5), None)


def _title_pages(pages: list[Page], kind: str) -> Line:
    titled = []
    for page in pages:
        for line in make_lines(page.words):
            text = squash(line.text)
            if TITLES[kind].match(text) and "母公司" not in text:
                titled.append((len(text), line))
    if not titled:
        raise StatementError(f"{kind} statement title not found")
    return min(titled, key=lambda t: t[0])[1]


def _statement_lines(pages: list[Page], title: Line) -> list[Line]:
    """Lines from just under the title to the next statement's title, at most three pages."""
    out: list[Line] = []
    for page_no in range(title.page, min(title.page + 3, len(pages)) + 1):
        for line in make_lines(pages[page_no - 1].body_words):
            if page_no == title.page and line.top <= title.top:
                continue
            if out and ANY_TITLE.match(squash(line.text)):
                return out
            out.append(line)
    return out


def _unit_factor(title_page_lines: list[Line], title: Line) -> int:
    for line in title_page_lines:
        if title.top < line.top < title.top + 150 and "单位" in line.text:
            factor = unit_factor_from_heading(squash(line.text))
            if factor:
                return factor
    raise StatementError(f"unit line (单位：元) not found under the statement title {title.text!r}")


def _check_header(stmt: Statement, page_words: list[Word], year: int) -> None:
    first = next((ln for ln in stmt.lines if any(stmt.column_of(w) for w in ln.words)), None)
    if first is None:
        raise StatementError(f"{stmt.kind} statement: no figures under the title")
    limit = first.top if first.page == stmt.title_page else float("inf")
    header = [w.text for w in page_words if stmt.title_top < w.top < limit]
    patterns = (re.compile(r"本期|%d" % year), re.compile(r"上期|%d" % (year - 1)))
    for col, pattern in zip(stmt.cols, patterns):
        near = [t for t, w in zip(header, [w for w in page_words if stmt.title_top < w.top < limit]) if col.holds(w.cx, 40)]
        if not any(pattern.search(t) for t in near):
            raise StatementError(
                f"{stmt.kind} statement: no current/prior period label over the column at x={col.right:.0f} "
                f"(nearby words {near[:8]})")


def find_statement(pages: list[Page], kind: str, year: int) -> Statement:
    title = _title_pages(pages, kind)
    title_page_lines = make_lines(pages[title.page - 1].words)
    stmt = Statement(kind, title.page, title.top, _unit_factor(title_page_lines, title),
                     cluster_columns([w for ln in _statement_lines(pages, title) for w in ln.words], min_count=4)[:2],
                     _statement_lines(pages, title))
    if len(stmt.cols) < 2:
        raise StatementError(f"{kind} statement: need at least 2 figure columns, found {len(stmt.cols)}")
    _check_header(stmt, pages[title.page - 1].words, year)
    return stmt


def find_row(pages: list[Page], stmt: Statement, pattern: re.Pattern, required: bool = True) -> StmtRow | None:
    hit = next((i for i, ln in enumerate(stmt.lines) if pattern.search(stmt.label(ln))), None)
    if hit is None:
        if required:
            raise StatementError(f"{stmt.kind} statement: row {pattern.pattern!r} not found")
        return None
    first = stmt.lines[hit]
    end = next((ln.top for ln in stmt.lines[hit + 1:] if ln.page == first.page and ln.top > first.top + 3
                and ROW_START.match(stmt.label(ln))), float("inf"))
    band = [w for w in pages[first.page - 1].words if first.top - 4 <= w.top < end - 4
            and (w.x1 < stmt.label_right or stmt.column_of(w) is not None)]
    values = []
    for col in stmt.cols:
        picked = [w for w in band if stmt.column_of(w) is col]
        if picked and max(w.cy for w in picked) - min(w.cy for w in picked) > 6:
            raise StatementError(f"{stmt.kind} statement: two figure lines inside row {stmt.label(first)!r}")
        values.append(picked[0].text if picked else "")
    if not any(values) and required:
        raise StatementError(f"{stmt.kind} statement: no figures for row {stmt.label(first)!r}")
    return StmtRow(stmt.label(first), first.page, _parse(values[0]), _parse(values[1]), values[0], values[1])


def _parse(text: str) -> Decimal | None:
    return None if is_blank(text) else parse_amount(text)


def find_gross_margin(pages: list[Page]) -> tuple[Decimal, int, str] | None:
    for page in pages:
        for line in make_lines(page.words):
            found = GROSS_MARGIN.search(squash(line.text))
            if found:
                return Decimal(found.group(1)), line.page, line.text
    return None
