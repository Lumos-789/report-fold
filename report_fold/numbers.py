"""Figure parsing (amounts, percentages, units) and year-on-year arithmetic."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

UNIT_FACTORS = {"元": 1, "千元": 1_000, "万元": 10_000, "亿元": 100_000_000}
UNIT_RE = re.compile(r"[（(]\s*(?:人民币)?\s*(元|千元|万元|亿元)\s*[）)]")
TABLE_UNIT_RE = re.compile(r"单位\s*[:：]\s*(?:人民币)?\s*(元|千元|万元|亿元)")
DASH_CHARS = set("—－–-−_. ")
BLANK_WORDS = {"不适用", "N/A", "n/a", "NA", "/"}


class ParseError(ValueError):
    pass


def _normalize_signs(text: str) -> str:
    return text.replace("－", "-").replace("−", "-").replace("—", "-").replace("–", "-")


def is_blank(text: str) -> bool:
    t = text.strip()
    return not t or t in BLANK_WORDS or (len(t) <= 3 and set(t) <= DASH_CHARS)


def parse_amount(text: str) -> Decimal | None:
    """Thousands separators, brackets and leading minus all mean negative; dashes mean blank."""
    t = _normalize_signs(text.strip())
    if is_blank(t):
        return None
    negative = False
    if t.startswith("(") and t.endswith(")"):
        negative, t = True, t[1:-1]
    if t.startswith("-"):
        negative, t = True, t[1:]
    t = t.replace(",", "").rstrip(".")
    if not re.fullmatch(r"\d+(?:\.\d+)?", t or "x"):
        raise ParseError(f"not an amount: {text!r}")
    value = Decimal(t)
    return -value if negative else value


def parse_percent(text: str) -> Decimal | None:
    """Percentages with or without a % sign; Chinese reports print both."""
    t = _normalize_signs(text.strip())
    if is_blank(t):
        return None
    if t.endswith("%"):
        t = t[:-1]
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", t):
        raise ParseError(f"not a percentage: {text!r}")
    return Decimal(t)


def unit_factor_from_label(label: str) -> int | None:
    found = UNIT_RE.search(label)
    return UNIT_FACTORS[found.group(1)] if found else None


def unit_factor_from_heading(text: str) -> int | None:
    found = TABLE_UNIT_RE.search(text)
    return UNIT_FACTORS[found.group(1)] if found else None


def to_yuan(value: Decimal | None, factor: int) -> Decimal | None:
    return None if value is None else value * factor


def q2(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def yoy_pct(current: Decimal | None, previous: Decimal | None) -> Decimal | None:
    """Change over the same period last year, in percent, on the absolute base so a
    loss-making base keeps its sign meaning. None when either side is missing or the base is zero."""
    if current is None or previous is None or previous == 0:
        return None
    try:
        return q2((current - previous) / abs(previous) * 100)
    except InvalidOperation:
        return None


