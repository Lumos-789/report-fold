"""Reports kept on disk, one JSON record per uploaded file, keyed by the file's sha256."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SHA256 = re.compile(r"[0-9a-f]{64}")


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        for sub in ("reports", "pdf", "tmp"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    def has(self, sha: str) -> bool:
        return self._path(sha).exists()

    def save(self, sha: str, record: dict, pdf: bytes) -> None:
        (self.root / "pdf" / f"{sha}.pdf").write_bytes(pdf)
        self._path(sha).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    def get(self, sha: str) -> dict | None:
        path = self._path(sha)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def delete(self, sha: str) -> bool:
        if not self.has(sha):
            return False
        self._path(sha).unlink()
        (self.root / "pdf" / f"{sha}.pdf").unlink(missing_ok=True)
        return True

    def all(self) -> list[dict]:
        found = []
        for path in sorted((self.root / "reports").glob("*.json")):
            if SHA256.fullmatch(path.stem):
                found.append(json.loads(path.read_text(encoding="utf-8")))
        return found

    def _path(self, sha: str) -> Path:
        if not SHA256.fullmatch(sha):
            raise ValueError(f"not a sha256: {sha!r}")
        return self.root / "reports" / f"{sha}.json"
