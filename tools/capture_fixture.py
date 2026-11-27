"""Capture a regression fixture from a real quarterly report PDF.

Only what the extractor reads is kept: the headline table rows, the statement rows and a line
that discloses the gross margin. The cover is replaced by a synthetic one, the issuer named in
and ``编制单位`` lines by placeholders, so the fixture carries the real positions and figures
of the report, plus its page numbers, but no names. The tool
refuses to write a fixture whose
extraction differs from the extraction of the PDF itself.

usage: capture_fixture.py <report.pdf> <fixture.json.gz> <cover_code> <cover_name>
"""

import gzip
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from report_fold.extract import extract_from_pages, extract_report  # noqa: E402
from report_fold.keytable import FIELDS, _band_words, _find_anchor, _row_bands, _row_label, classify  # noqa: E402
from report_fold.statements import ANY_TITLE, find_gross_margin  # noqa: E402
from report_fold.words import PAGE_NO_RE, Page, Word, dump_pages, load_pages, make_lines, squash  # noqa: E402

SIGNATURE = re.compile(r"法定代表人|负责人|董事会|监事会|证券事务代表")
HEADER_KEEP = re.compile(r"20\d\d|年|第|季度报告|三季报")


def _lines(page: Page) -> list:
    """Body lines of a page: without the running header and without the page-number line."""
    return [ln for ln in make_lines(page.body_words)
            if not (ln.top > page.height - 95 and PAGE_NO_RE.fullmatch(squash(ln.text)))]


def _key_words(pages: list[Page]) -> list[Word]:
    anchor = _find_anchor(pages)
    words: list[Word] = []
    for ln in _lines(pages[anchor.page - 1]):
        if abs(ln.bottom - anchor.header_bottom) < 0.01 or (anchor.header_bottom - 90 <= ln.top <= anchor.header_bottom
                                                            and "单位" in ln.text):
            words.extend(ln.words)
    found: set[str] = set()
    for start, end in _row_bands(pages, anchor):
        band = _band_words(pages, start, end)
        words.extend(band)
        field = classify(_row_label(band))
        if field:
            found.add(field)
        if found == set(FIELDS):
            if end is not None:
                words.extend(w for ln in _lines(pages[end.page - 1]) if abs(ln.top - end.top) < 0.01 for w in ln.words)
            break
    return words


def _statement_words(pages: list[Page], first: int) -> list[Word]:
    words: list[Word] = []
    started = False
    for page in pages[first - 1:]:
        for ln in _lines(page):
            text = squash(ln.text)
            if ANY_TITLE.match(text):
                started = True
            if not started:
                continue
            if SIGNATURE.search(text):
                continue
            if "编制单位" in text:
                ws = sorted(ln.words, key=lambda w: w.x0)
                words.append(Word("编制单位：示例公司", ws[0].x0, ws[0].x1, ws[0].top, ws[0].bottom, ws[0].page))
                words.extend(w for w in ws[1:] if any(k in w.text for k in ("单位", "币种", "审计")))
                continue
            words.extend(ln.words)
    return words


IDENTITY = re.compile(r"[A-Za-z]|股份有限公司|集团|广东|珠海")


def _repage(words: list[Word], page_no: int) -> list[Word]:
    """Renumber the page and blank out whatever still smells of an issuer or a place."""
    return [Word("示例" if IDENTITY.search(w.text) else w.text, w.x0, w.x1, w.top, w.bottom, page_no) for w in words]


def capture(pdf_path: str, code: str, name: str) -> dict:
    pages, _ = load_pages(pdf_path)
    real = extract_report(pdf_path)
    kept: dict[int, list[Word]] = {}
    for word in _key_words(pages) + _statement_words(pages, _first_statement_page(pages)):
        kept.setdefault(word.page, []).append(word)
    margin = find_gross_margin(pages)
    if margin:
        kept.setdefault(margin[1], []).extend(
            w for ln in _lines(pages[margin[1] - 1]) if ln.text == margin[2] for w in ln.words)
    reduced = []
    for no in (n for n in sorted(kept) if kept[n]):
        src = pages[no - 1]
        page_no = [w for ln in make_lines(src.words) if ln.top > src.height - 95 and PAGE_NO_RE.fullmatch(squash(ln.text))
                   for w in ln.words]
        running = [Word(w.text if w.top > src.header_cut or HEADER_KEEP.search(w.text) else "示例", w.x0, w.x1,
                        w.top, w.bottom, len(reduced) + 1)
                   for w in src.words if w.top < src.header_cut or w in page_no]
        reduced.append(Page(len(reduced) + 1, src.width, src.height, running + _repage(kept[no], len(reduced) + 1)))
    cover = f"证券代码：{code}\n证券简称：{name}\n{name}股份有限公司 {real.year} 年第三季度报告"
    check = extract_from_pages(reduced, cover, "fixture.pdf", "0" * 64)
    figures = lambda rep: {k: v for k, v in rep.headline().items() if not k.endswith("_page")}  # noqa: E731
    if figures(check) != figures(real) or not check.ok:
        raise SystemExit(f"fixture does not reproduce the PDF extraction for {real.code}: {check.checks}")
    return {"cover_text": cover, "pages": dump_pages(reduced)}


def _first_statement_page(pages: list[Page]) -> int:
    return next(p.no for p in pages if any(ANY_TITLE.match(squash(ln.text)) for ln in _lines(p)))


def main(argv: list[str]) -> None:
    if len(argv) != 5:
        raise SystemExit(__doc__)
    data = capture(argv[1], argv[3], argv[4])
    with gzip.open(argv[2], "wt", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {argv[2]}: {len(data['pages'])} pages, {sum(len(p['words']) for p in data['pages'])} words")


if __name__ == "__main__":
    main(sys.argv)
