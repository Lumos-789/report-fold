"""Command line: fold PDFs into files, or serve the upload page."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .excel import build_workbook
from .extract import extract_report
from .fold import company_row, fold, source_rows


def _fold(paths: list[Path]) -> tuple[dict, list[dict], list[str]]:
    reports, failures = [], []
    for path in paths:
        try:
            reports.append(extract_report(str(path)))
        except Exception as exc:
            failures.append(f"{path.name}: {type(exc).__name__}: {exc}")
    records = [{"row": company_row(r, {"file": r.file}), "sources": source_rows(r)} for r in reports]
    return fold(reports), records, failures


def cmd_table(args: argparse.Namespace) -> int:
    result, records, failures = _fold([Path(p) for p in args.pdf])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(
        json.dumps({"title": "report-fold 汇总", "version": __version__, **result}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    build_workbook(records, result).save(args.out / "summary.xlsx")
    print(f"{'代码':<8}{'简称':<10}{'总收入(亿)':>12}{'同比%':>9}{'归母(亿)':>11}{'同比%':>9}{'扣非(亿)':>11}{'同比%':>9}{'经营现金流(亿)':>15}{'同比%':>9}  核对")
    for r in result["rows"]:
        print(f"{r['code']:<8}{r['name']:<10}{r['total_rev']['yi']:>12,.2f}{r['total_rev']['yoy_pct']:>9.2f}"
              f"{r['np_parent']['yi']:>11,.2f}{r['np_parent']['yoy_pct']:>9.2f}{r['np_deduct']['yi']:>11,.2f}"
              f"{r['np_deduct']['yoy_pct']:>9.2f}{r['ocf']['yi']:>15,.2f}{r['ocf']['yoy_pct']:>9.2f}  "
              f"{'通过' if r['ok'] else '未通过'}")
    print(f"写入 {args.out / 'summary.json'} 和 {args.out / 'summary.xlsx'}；核对 {result['checks_total'] - result['checks_failed']}/{result['checks_total']}")
    for line in failures:
        print(f"抽取失败  {line}", file=sys.stderr)
    return 1 if failures or result["checks_failed"] else 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .web import create_app

    uvicorn.run(create_app(Path(args.data)), host=args.host, port=args.port, log_level="info")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="report-fold", description="把上市公司季报 PDF 汇成一张可比的表。")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    table = sub.add_parser("table", help="读取若干季报 PDF，写出 summary.json 和 summary.xlsx")
    table.add_argument("pdf", nargs="+", help="季报 PDF 文件")
    table.add_argument("--out", type=Path, default=Path("out"), help="输出目录（默认 ./out）")
    table.set_defaults(run=cmd_table)
    serve = sub.add_parser("serve", help="起上传页面（默认只监听本机）")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--data", default="data", help="存放上传文件和结果的目录（默认 ./data）")
    serve.set_defaults(run=cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.run(args)
