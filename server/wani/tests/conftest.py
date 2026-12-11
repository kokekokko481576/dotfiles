import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import db  # noqa: E402


@pytest.fixture
def conn(tmp_path, monkeypatch):
    """テストごとに一時DB(本番の /app/data や実データには触れない)。"""
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "test.db"))
    c = db.connect()
    yield c
    c.close()
