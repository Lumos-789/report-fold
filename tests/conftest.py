import gzip
import json
from pathlib import Path

import pytest

from report_fold.extract import extract_from_pages
from report_fold.words import load_pages_dump

FIXTURES = Path(__file__).parent / "fixtures"
LETTERS = "ABCDEF"


def load_fixture(letter: str) -> tuple[list, str]:
    """Pages of a real quarterly report (positions and figures verbatim, names removed)."""
    with gzip.open(FIXTURES / f"fixture_{letter}.json.gz", "rt", encoding="utf-8") as fh:
        data = json.load(fh)
    return load_pages_dump(data["pages"]), data["cover_text"]


@pytest.fixture(scope="session")
def golden() -> dict:
    return json.loads((Path(__file__).parent / "golden.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def reports():
    return {letter: extract_from_pages(*load_fixture(letter), file=f"fixture_{letter}.pdf", sha256="0" * 64)
            for letter in LETTERS}
