"""主要会计数据和财务指标: the headline rows, read by label band and right-edge columns.

Labels wrap over two to four lines while the figures sit on one vertically centred line, so a
line-based read puts the label in one row and its percentages in another. A row here is the band
between one row's first label line and the next row's, on the page where the band starts; the
header's column labels and the right edges shared by the figures fix which column is which.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from .numbers import is_blank, parse_amount, parse_percent, unit_factor_from_heading, unit_factor_from_label
from .words import Column, Line, Page, Word, is_amount_like, make_lines, nearest_column, squash

ROW_START = re.compile(
    r"^(营业收入|营业总收入|利润总额|归属于|经营活动|基本每股收益|稀释每股收益|加权平均|总资产|项目|研发投入|其他)"
)
STOP_RE = re.compile(r"^(（[一二三四五六七八九十]+）|非经常性损益|[√□]?适用)")
FIELDS = ("revenue", "np_parent", "np_deduct", "ocf")
SLOTS = ("q3", "q3_yoy", "ytd", "ytd_yoy")


class ExtractionError(ValueError):
    pass


@dataclass(slots=True)
class Cell:
    raw: str
    value: Decimal | None
    page: int


@dataclass(slots=True)
class KeyRow:
    field: str
    label: str
    page: int
    cells: dict[str, Cell]


@dataclass(slots=True)
class KeyTable:
    rows: dict[str, KeyRow]
    unit_factor: int
    header_page: int


@dataclass(slots=True)
class _Anchor:
    page: int
    header_bottom: float
    label_left: float
    q3_cx: float
    ytd_cx: float


@dataclass(slots=True)
class _RowStart:
    page: int
    top: float
    text: str


def classify(label: str) -> str | None:
    if "扣除非经常性损益" in label and "净利" in label and "归属于" in label:
        return "np_deduct"
    if label.startswith("归属于上市公司股东") and "净利" in label:
        return "np_parent"
    if label.startswith("营业收入"):
        return "revenue"
    if label.startswith("经营活动"):
        return "ocf"
    return None


def _label_run(line: Line, label_left: float) -> str:
    """Text from the first word at the label column's left edge up to the first wide gap."""
    words = sorted(line.words, key=lambda w: w.x0)
    for i, word in enumerate(words):
        if abs(word.x0 - label_left) > 8:
            continue
        parts = [word.text]
        for nxt in words[i + 1:]:
            if nxt.x0 - words[i + len(parts) - 1].x1 > 4:
                break
            parts.append(nxt.text)
        return squash("".join(parts))
    return ""


def _find_anchor(pages: list[Page]) -> _Anchor:
    best = None
    for page in pages:
        lines = make_lines(page.words)
        for line in lines:
            qs = [w for w in line.words if w.text.startswith("本报告期") and not w.text.startswith("本报告期末")]
            ys = [w for w in line.words if w.text.startswith("年初至报告期末")]
            if not qs or not ys or qs[0].x1 >= ys[0].x0:
                continue
            below = [ln for ln in lines if line.bottom < ln.top < line.bottom + 200]
            revenue = [ln for ln in below if _label_run(ln, ln.words[0].x0).startswith("营业收入")]
            if not revenue:
                continue
            score = len(qs[0].text) + len(ys[0].text)
            if best is None or score < best[0]:
                best = (score, _Anchor(line.page, line.bottom, revenue[0].words[0].x0, qs[0].cx, ys[0].cx))
    if best is None:
        raise ExtractionError("key data table header (本报告期 / 年初至报告期末) not found")
    return best[1]


def _row_bands(pages: list[Page], anchor: _Anchor):
    """Yield (start, end) for successive rows until a stop marker closes the wanted rows."""
    starts: list[_RowStart] = []
    for page_no in (anchor.page, anchor.page + 1):
        if page_no > len(pages):
            break
        y_min = anchor.header_bottom + 6 if page_no == anchor.page else pages[page_no - 1].header_cut
        for line in make_lines(pages[page_no - 1].words):
            if line.top < y_min:
                continue
            run = _label_run(line, anchor.label_left)
            if not run:
                continue
            if STOP_RE.match(run):
                return
            if not ROW_START.match(run):
                continue
            new = _RowStart(page_no, line.top, run)
            if starts:
                yield starts[-1], new
            starts.append(new)
    if starts:
        yield starts[-1], None


def _band_words(pages: list[Page], start: _RowStart, end: _RowStart | None) -> list[Word]:
    taken = [w for w in pages[start.page - 1].body_words if w.top >= start.top - 3]
    if end is None or end.page == start.page:
        limit = float("inf") if end is None else end.top - 3
        return [w for w in taken if w.top < limit]
    return taken + [w for w in pages[start.page].body_words if w.top < end.top - 3]


def _row_label(words: list[Word]) -> str:
    return squash("".join(w.text for w in sorted(words, key=lambda w: (w.page, w.top, w.x0))
                          if not is_amount_like(w.text) and not is_blank(w.text)))


def _columns(rows: dict, anchor: _Anchor) -> list[Column]:
    """Right edges shared by the figures of rows that lie wholly on the header page."""
    tokens = [w for start, _, words in rows.values() if start.page == anchor.page
              for w in words if is_amount_like(w.text)]
    groups: list[list[Word]] = []
    for word in sorted(tokens, key=lambda w: w.x1):
        if groups and word.x1 - groups[-1][-1].x1 <= 4:
            groups[-1].append(word)
        else:
            groups.append([word])
    cols = [Column(g[len(g) // 2].x1, min(w.x0 for w in g), max(w.x1 for w in g), len(g)) for g in groups]
    if len(cols) != 4:
        raise ExtractionError(f"key data table: expected 4 figure columns, found {len(cols)} "
                              f"(right edges {[round(c.right, 1) for c in cols]})")
    if not (cols[0].holds(anchor.q3_cx, 20) and cols[2].holds(anchor.ytd_cx, 20)):
        raise ExtractionError("key data table: header labels do not sit over the 1st and 3rd figure columns")
    return cols


def extract_key_table(pages: list[Page]) -> KeyTable:
    anchor = _find_anchor(pages)
    rows: dict[str, tuple[_RowStart, str, list[Word]]] = {}
    for start, end in _row_bands(pages, anchor):
        words = _band_words(pages, start, end)
        field = classify(_row_label(words))
        if not field:
            continue
        if field in rows:
            raise ExtractionError(f"key data table: row {field} appears twice")
        rows[field] = (start, _row_label(words), words)
        if len(rows) == len(FIELDS):
            break
    missing = sorted(set(FIELDS) - set(rows))
    if missing:
        raise ExtractionError(f"key data table: missing rows {missing}")
    cols = _columns(rows, anchor)

    table_unit = next((unit_factor_from_heading(squash(ln.text)) for ln in make_lines(pages[anchor.page - 1].words)
                       if anchor.header_bottom - 90 <= ln.top <= anchor.header_bottom and "单位" in ln.text
                       and unit_factor_from_heading(squash(ln.text))), None)

    table: dict[str, KeyRow] = {}
    factor = None
    for field, (start, label, words) in rows.items():
        row_unit = unit_factor_from_label(label) or table_unit
        if not row_unit:
            raise ExtractionError(f"key data table: no unit for row {label!r}")
        if factor is not None and row_unit != factor:
            raise ExtractionError(f"key data table: mixed units {factor} and {row_unit}")
        factor = row_unit
        cells: dict[str, Cell] = {}
        for word in sorted((w for w in words if is_amount_like(w.text) or is_blank(w.text)), key=lambda w: w.x0):
            slot = SLOTS[cols.index(nearest_column(word, cols))]
            if slot in cells:
                raise ExtractionError(f"key data table: two figures in column {slot} of row {label!r}")
            cells[slot] = Cell(word.text, None, word.page)
        if set(cells) != set(SLOTS):
            raise ExtractionError(f"key data table: row {label!r} lacks columns {sorted(set(SLOTS) - set(cells))}")
        for slot in ("q3", "ytd"):
            cells[slot].value = parse_amount(cells[slot].raw)
        for slot in ("q3_yoy", "ytd_yoy"):
            cells[slot].value = parse_percent(cells[slot].raw)
        table[field] = KeyRow(field, label, start.page, cells)
    return KeyTable(table, factor, anchor.page)
