import json
import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BIN = Path(__file__).resolve().parents[2] / "health-receiver" / "bin"


def make_db(path):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE raw_events (id INTEGER PRIMARY KEY, person TEXT, payload_json TEXT)")
    for i, (s, e) in enumerate([("2026-12-09T14:00:00Z", "2026-12-09T21:30:00Z"), ("2026-12-10T14:30:00Z", "2026-12-10T21:00:00Z")]):
        pl = {"sleep": [{"metadata": {"id": f"x{i}", "data_origin": "com.xiaomi.wearable"},
                         "session_start_time": s, "session_end_time": e, "duration_seconds": 0,
                         "stages": []}]}
        pl["sleep"][0].pop("duration_seconds")
        pl["sleep"][0]["stages"] = [{"stage": 5, "start_time": s, "end_time": e}] if i == 1 else []
        con.execute("INSERT INTO raw_events(person,payload_json) VALUES('koichiro',?)", (json.dumps(pl, separators=(",", ":")),))
    con.commit(); con.close()


def test_sleep_summary(tmp_path, monkeypatch):
    if not BIN.exists():
        import pytest; pytest.skip("health-receiver/bin がない")
    monkeypatch.setenv("HEALTH_BIN_DIR", str(BIN))
    monkeypatch.setenv("HEALTH_DATA_DIR", str(tmp_path))
    make_db(tmp_path / "health_connect.sqlite")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    import importlib, sleep_api
    importlib.reload(sleep_api)
    d = sleep_api.build_summary(7, "2026-12-11", str(tmp_path / "health_connect.sqlite"))
    assert d["available"] and len(d["nights"]) == 7
    got = [n for n in d["nights"] if n["total_min"]]
    assert [n["date"] for n in got] == ["2026-12-10", "2026-12-11"]  # 起床日(JST)
    assert got[0]["total_min"] == 450 and got[0]["bed_time"] == "23:00"
    seg = got[-1]["segments"]
    assert seg and seg[0]["k"] == "deep" and seg[0]["t"] == "23:30" and seg[0]["m"] == 390.0
    assert not (tmp_path / "advice_state.json").exists()  # 読み取り専用: 状態を書かない


def test_sleep_unavailable(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTH_BIN_DIR", str(BIN))
    monkeypatch.setenv("HEALTH_DATA_DIR", str(tmp_path / "none"))
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    import importlib, sleep_api
    importlib.reload(sleep_api)
    r = sleep_api.summary(7, None)
    assert r["available"] is False
