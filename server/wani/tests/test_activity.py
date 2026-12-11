import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import activity_api  # noqa: E402


def _db(path, payloads):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE raw_events (id INTEGER PRIMARY KEY, person TEXT, payload_json TEXT)")
    for p in payloads:
        con.execute("INSERT INTO raw_events(person,payload_json) VALUES('koichiro',?)", (json.dumps(p, separators=(",", ":")),))
    con.commit(); con.close()


def test_daily_totals_newest_wins_and_hr(tmp_path):
    day = lambda d, **k: {"start_time": f"2026-12-{d:02d}T00:00:00+09:00", "end_time": f"2026-12-{d+1:02d}T00:00:00+09:00", **k}
    old = {"steps": [day(10, count=100)], "active_calories": [day(10, calories=50.4)], "distance": [day(10, meters=800.0)]}
    new = {"steps": [day(10, count=7684), day(11, count=1411)], "active_calories": [day(10, calories=519.2)], "distance": [day(10, meters=3455.0)],
           "heart_rate": [{"time": "2026-12-10T01:00:00+09:00", "bpm": 60, "min": 55, "max": 70, "avg": 60, "metadata": {"data_origin": "com.xiaomi.wearable"}},
                          {"time": "2026-12-10T02:00:00+09:00", "bpm": 99, "metadata": {"data_origin": "dummy.app"}}]}
    _db(tmp_path / "h.sqlite", [old, new])
    d = activity_api.build_summary(3, "2026-12-11", str(tmp_path / "h.sqlite"))
    by = {x["date"]: x for x in d["days"]}
    assert by["2026-12-10"]["steps"] == 7684 and by["2026-12-10"]["kcal"] == 519  # 新しい受信が優先
    assert by["2026-12-11"]["steps"] == 1411 and by["2026-12-11"]["kcal"] is None
    assert by["2026-12-10"]["hr"] == {"min": 55, "max": 70, "avg": 60}  # Mi Fitness以外は除外
    assert d["heart_rate_last"].startswith("2026-12-10T01:00")


def test_activity_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(activity_api, "HEALTH_DIR", str(tmp_path / "none"))
    assert activity_api.summary(7, None)["available"] is False
