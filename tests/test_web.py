"""The service, the on-disk store, the command line, and the one real PDF in the repo."""

import hashlib
import html
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from report_fold import cli
from report_fold.web import create_app
from report_fold.words import load_pages, page_text
from report_fold.store import Store

from conftest import LETTERS


def tiny_pdf(text: str) -> bytes:
    """A minimal, valid one-line PDF built by hand so no real filing ships with the tests."""
    stream = f"BT /F1 12 Tf 20 150 Td ({text}) Tj ET".encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Root 1 0 R /Size %d >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
    return bytes(out)


def test_words_are_read_from_a_real_pdf(tmp_path):
    content = tiny_pdf("Revenue 1,234.56 7.89%")
    path = tmp_path / "tiny.pdf"
    path.write_bytes(content)
    pages, sha = load_pages(path)
    assert sha == hashlib.sha256(content).hexdigest()
    assert [w.text for w in pages[0].words] == ["Revenue", "1,234.56", "7.89%"]
    assert [w.text for w in pages[0].body_words] == ["Revenue", "1,234.56", "7.89%"]
    assert "Revenue 1,234.56 7.89%" in page_text(path, 1)


def test_store_keeps_one_record_per_file(tmp_path):
    store = Store(tmp_path / "data")
    store.save("a" * 64, {"row": {"code": "1"}}, b"%PDF-1.4 x")
    assert store.has("a" * 64) and store.get("a" * 64)["row"]["code"] == "1"
    assert len(store.all()) == 1 and store.delete("a" * 64) and not store.has("a" * 64)
    assert not store.delete("a" * 64)
    with pytest.raises(ValueError):
        store.get("../etc")


def _content(letter: str) -> bytes:
    return b"%PDF-1.4 fixture " + letter.encode()


def _reader(reports):
    def read(path: str):
        return reports[Path(path).read_bytes()[-1:].decode()]
    return read


@pytest.fixture
def client(tmp_path, reports):
    return TestClient(create_app(tmp_path / "data", reader=_reader(reports)))


def _post(client, letters):
    return client.post("/", files=[("files", (f"r{l}.pdf", _content(l), "application/pdf")) for l in letters])


def test_health_and_empty_page(client):
    body = client.get("/healthz").json()
    assert body == {"status": "ok", "version": "0.1.0", "reports": 0}
    page = client.get("/")
    assert page.status_code == 200 and "表里还没有报告" in page.text


def test_upload_fold_export(client):
    page = _post(client, LETTERS)
    assert page.status_code == 200
    text = page.text
    for letter in LETTERS:
        assert f"示例公司{letter}" in text
    assert text.count('class="tag ok"') >= 6 and "3,690.87" in text and "42" in text
    assert client.get("/healthz").json()["reports"] == 6
    sheet = client.get("/reports.xlsx")
    assert sheet.status_code == 200 and sheet.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    book = load_workbook(io.BytesIO(sheet.content))
    assert book.sheetnames == ["总表", "核对", "出处"] and book["总表"].max_row >= 8
    sha = hashlib.sha256(_content("A")).hexdigest()
    record = client.get(f"/reports/{sha}")
    assert record.status_code == 200 and record.json()["row"]["code"] == "900001"
    assert record.json()["row"]["source"]["file"] == "rA.pdf" and len(record.json()["sources"]) >= 16
    assert client.get(f"/reports/{sha}/x").status_code == 404
    assert client.get("/reports/not-a-sha").status_code == 404


def test_same_file_twice_is_stored_once(client):
    assert "通过" in _post(client, "A").text
    assert "已存在" in _post(client, "A").text
    assert client.get("/healthz").json()["reports"] == 1


def test_non_pdf_and_unreadable_pdfs_are_reported(client, tmp_path):
    bad = client.post("/", files=[("files", ("notes.txt", b"hello", "text/plain"))])
    assert "不是 PDF 文件" in bad.text and client.get("/healthz").json()["reports"] == 0

    def failing(path):
        raise ValueError("key data table: missing rows ['ocf']")

    strict = TestClient(create_app(tmp_path / "other", reader=failing))
    page = strict.post("/", files=[("files", ("r.pdf", _content("B"), "application/pdf"))])
    assert "失败" in page.text and "ValueError: key data table: missing rows ['ocf']" in html.unescape(page.text)
    assert strict.get("/healthz").json()["reports"] == 0
    assert not list((tmp_path / "other" / "tmp").iterdir()), "the parked upload is removed either way"


def test_delete(client):
    _post(client, "AB")
    sha = hashlib.sha256(_content("A")).hexdigest()
    assert client.delete(f"/reports/{sha}").json() == {"deleted": sha}
    assert client.get("/healthz").json()["reports"] == 1
    assert client.delete(f"/reports/{sha}").status_code == 404


def test_command_line_writes_json_and_excel(tmp_path, reports, monkeypatch, capsys):
    monkeypatch.setattr(cli, "extract_report", _reader(reports))
    pdfs = []
    for letter in "AB":
        path = tmp_path / f"{letter}.pdf"
        path.write_bytes(_content(letter))
        pdfs.append(str(path))
    out = tmp_path / "out"
    assert cli.main(["table", *pdfs, "--out", str(out)]) == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["n"] == 2 and summary["checks_total"] == 14 and summary["all_checks_ok"]
    assert load_workbook(out / "summary.xlsx")["总表"]["C3"].value == 227.68
    assert "写入" in capsys.readouterr().out
    for argv in (["--help"], ["table", "--help"], ["serve", "--help"]):
        with pytest.raises(SystemExit) as done:
            cli.main(argv)
        assert done.value.code == 0, "help screens exit cleanly and touch nothing"

    def failing(path):
        raise RuntimeError("no title")

    monkeypatch.setattr(cli, "extract_report", failing)
    assert cli.main(["table", pdfs[0], "--out", str(out)]) == 1
    assert "抽取失败" in capsys.readouterr().err
