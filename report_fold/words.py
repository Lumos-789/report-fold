"""Word geometry shared by every extractor: pages of words, text lines, column clusters."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import pdfplumber

AMOUNT_RE = re.compile(r"^[-－−—–]?\(?-?\d[\d,]*(?:\.\d+)?\)?%?$")
HEADER_SHARE = 0.069
FOOTER_SHARE = 0.0475
PAGE_NO_ZONE_SHARE = 0.113
PAGE_NO_RE = re.compile(r"[-—–]?(?:第)?\d{1,4}(?:/\d{1,4})?(?:页)?(?:共\d{1,4}页)?[-—–]?")


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    page: int

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass(slots=True)
class Page:
    no: int
    width: float
    height: float
    words: list[Word]

    @property
    def header_cut(self) -> float:
        """Where the body starts, as a share of the page height so A4 margins scale to any page size."""
        return self.height * HEADER_SHARE

    @property
    def body_words(self) -> list[Word]:
        """Words outside the running header (company name) and the page number line."""
        body = [w for w in self.words if self.header_cut <= w.top <= self.height * (1 - FOOTER_SHARE)]
        for line in make_lines(body)[-2:]:
            if line.top > self.height * (1 - PAGE_NO_ZONE_SHARE) and PAGE_NO_RE.fullmatch(squash(line.text)):
                body = [w for w in body if w not in line.words]
        return body


@dataclass(slots=True)
class Line:
    words: list[Word]
    page: int

    @property
    def top(self) -> float:
        return min(w.top for w in self.words)

    @property
    def bottom(self) -> float:
        return max(w.bottom for w in self.words)

    @property
    def cy(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def text(self) -> str:
        return "".join(w.text for w in self.words)



@dataclass(slots=True)
class Column:
    right: float
    x_min: float
    x_max: float
    count: int

    @property
    def cx(self) -> float:
        return (self.x_min + self.x_max) / 2

    def holds(self, x: float, slack: float = 0.0) -> bool:
        return self.x_min - slack <= x <= self.x_max + slack


def is_amount_like(text: str) -> bool:
    return bool(AMOUNT_RE.match(text.strip()))


def sha256_of(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_pages(pdf_path) -> tuple[list[Page], str]:
    """Return pages of positioned words (Word.page is 1-based) and the file sha256."""
    pages: list[Page] = []
    with pdfplumber.open(pdf_path) as pdf:
        for no, page in enumerate(pdf.pages, start=1):
            words = [
                Word(w["text"], w["x0"], w["x1"], w["top"], w["bottom"], no)
                for w in page.extract_words(x_tolerance=1.5, y_tolerance=2, keep_blank_chars=False)
            ]
            pages.append(Page(no, page.width, page.height, words))
    return pages, sha256_of(pdf_path)


def dump_pages(pages: list[Page]) -> list[dict]:
    """Positions and text only: fixtures, and reading a report back without its PDF."""
    return [{"no": p.no, "width": p.width, "height": p.height,
             "words": [[w.text, round(w.x0, 2), round(w.x1, 2), round(w.top, 2), round(w.bottom, 2)] for w in p.words]}
            for p in pages]


def load_pages_dump(dump: list[dict]) -> list[Page]:
    return [Page(d["no"], d["width"], d["height"],
                 [Word(t, x0, x1, top, bottom, d["no"]) for t, x0, x1, top, bottom in d["words"]]) for d in dump]


def page_text(pdf_path, page_no: int) -> str:
    with pdfplumber.open(pdf_path) as pdf:
        return pdf.pages[page_no - 1].extract_text() or ""


def make_lines(words: list[Word], tol: float = 3.5) -> list[Line]:
    """Group words into text lines by vertical centre; rows whose numbers sit a few
    points off the label baseline must still land on one line."""
    ordered = sorted(words, key=lambda w: (w.cy, w.x0))
    groups: list[list[Word]] = []
    for word in ordered:
        if groups and word.cy - groups[-1][-1].cy <= tol:
            groups[-1].append(word)
        else:
            groups.append([word])
    return [Line(sorted(g, key=lambda w: w.x0), g[0].page) for g in groups]


def cluster_columns(words: list[Word], tol: float = 4.0, min_count: int = 1) -> list[Column]:
    """Right-aligned figures share a right edge; cluster on x1, left to right."""
    edges = sorted(((w.x1, w) for w in words if is_amount_like(w.text)), key=lambda t: t[0])
    groups: list[list[tuple[float, Word]]] = []
    for edge, word in edges:
        if groups and edge - groups[-1][-1][0] <= tol:
            groups[-1].append((edge, word))
        else:
            groups.append([(edge, word)])
    cols = []
    for g in groups:
        if len(g) >= min_count:
            rights = sorted(e for e, _ in g)
            cols.append(Column(rights[len(rights) // 2], min(w.x0 for _, w in g), max(w.x1 for _, w in g), len(g)))
    return cols


def nearest_column(word: Word, cols: list[Column]) -> Column:
    return min(cols, key=lambda c: abs(word.cx - c.cx))


def squash(text: str) -> str:
    return re.sub(r"\s+", "", text)
