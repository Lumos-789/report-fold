"""A small service: upload quarterly report PDFs, see them folded into one table, export Excel."""

from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates

from . import __version__
from .excel import build_workbook
from .extract import CompanyReport, extract_report
from .fold import company_row, source_rows, summarize
from .store import Store

Reader = Callable[[str], CompanyReport]
MAX_UPLOAD_BYTES = 60 * 1024 * 1024
SHA256 = re.compile(r"[0-9a-f]{64}")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx_bytes(records: list[dict], summary: dict) -> bytes:
    buffer = io.BytesIO()
    build_workbook(records, summary).save(buffer)
    return buffer.getvalue()


def create_app(data_dir: Path, reader: Reader = extract_report) -> FastAPI:
    app = FastAPI(title="report-fold", version=__version__)
    app.state.store = Store(Path(data_dir))
    app.state.reader = reader
    templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
    templates.env.filters["num"] = lambda value: f"{value:,.2f}"
    store: Store = app.state.store

    def view(outcomes: list[dict]) -> dict:
        records = store.all()
        return {"summary": summarize([rec["row"] for rec in records]), "outcomes": outcomes, "version": __version__}

    async def ingest(upload: UploadFile) -> dict:
        content = await upload.read()
        sha = hashlib.sha256(content).hexdigest()

        def result(status: str, detail: str) -> dict:
            return {"file": upload.filename, "status": status, "detail": detail}

        if not content.startswith(b"%PDF"):
            return result("失败", "不是 PDF 文件")
        if len(content) > MAX_UPLOAD_BYTES:
            return result("失败", "超过 60 MB 上限")
        if store.has(sha):
            return result("已存在", f"sha256 {sha[:12]}… 已在表里")
        tmp = store.root / "tmp" / f"{sha}.pdf"
        tmp.write_bytes(content)
        try:
            report = await run_in_threadpool(app.state.reader, str(tmp))
        except Exception as exc:  # the reason goes on the page; nothing is stored for a failed file
            return result("失败", f"{type(exc).__name__}: {exc}")
        finally:
            tmp.unlink(missing_ok=True)
        store.save(sha, {"row": company_row(report, {"file": upload.filename, "sha": sha}), "sources": source_rows(report)},
                    content)
        passed = sum(c.ok for c in report.checks)
        return result("通过" if report.ok else "已收录，核对未通过",
                      f"{report.code} {report.short_name}，核对 {passed}/{len(report.checks)}")

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        return templates.TemplateResponse(request, "index.html", view([]))

    @app.post("/", response_class=HTMLResponse)
    async def upload(request: Request, files: list[UploadFile] = File(...)):
        outcomes = [await ingest(item) for item in files]
        return templates.TemplateResponse(request, "index.html", view(outcomes))

    @app.get("/reports/{sha}")
    async def report_json(sha: str):
        record = store.get(sha) if SHA256.fullmatch(sha) else None
        if record is None:
            raise HTTPException(404, "no such report")
        return JSONResponse(record)

    @app.delete("/reports/{sha}")
    async def remove(sha: str):
        if not (SHA256.fullmatch(sha) and store.delete(sha)):
            raise HTTPException(404, "no such report")
        return {"deleted": sha}

    @app.get("/reports.xlsx")
    async def reports_xlsx():
        records = store.all()
        content = await run_in_threadpool(_xlsx_bytes, records, summarize([rec["row"] for rec in records]))
        return Response(content, media_type=XLSX,
                        headers={"Content-Disposition": "attachment; filename=report-fold.xlsx"})

    @app.get("/healthz")
    async def health():
        return {"status": "ok", "version": __version__, "reports": len(store.all())}

    return app
