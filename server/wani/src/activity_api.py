"""活動表示API(読み取り専用): 歩数・活動カロリー・距離・心拍。

データの正は health-receiver の SQLite(raw_events)。睡眠と同様に read-only で読む。
- 歩数/活動カロリー/距離は書き出しアプリが日別合計として送ってくる(start_time が日付)。同じ日は
  新しい raw_events(id が大きい方)を採用する。出所(data_origin)は付かないため、スマホの歩数が
  混ざる可能性がある(バンドを着けていない日にも歩数が出る)。
- 心拍は Mi Fitness(com.xiaomi.wearable)のレコードのみ。最終受信日時を返し、止まっていれば画面で分かるようにする。
"""
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Query

HEALTH_DIR = os.environ.get("HEALTH_DATA_DIR", "/health")
PERSON = os.environ.get("HEALTH_PERSON", "koichiro")
HR_ORIGIN = "com.xiaomi.wearable"
JST = timezone(timedelta(hours=9))
STEP_GOAL = 8000  # 歩数リングの目安。表示用で、判定には使わない

router = APIRouter(prefix="/api/activity")
DAILY = (("steps", "count", "steps"), ("active_calories", "calories", "kcal"), ("distance", "meters", "meters"))


def _day(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(JST).date().isoformat() if ts else None


def build_summary(days: int = 7, today: str | None = None, db: str | None = None):
    path = db or os.path.join(HEALTH_DIR, "health_connect.sqlite")
    td = datetime.now(JST).date() if not today else datetime.fromisoformat(today).date()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "SELECT payload_json FROM raw_events WHERE person=? AND (payload_json LIKE '%\"steps\":[%' OR "
            "payload_json LIKE '%\"active_calories\":[%' OR payload_json LIKE '%\"distance\":[%' OR "
            "payload_json LIKE '%\"heart_rate\":[%') ORDER BY id DESC", (PERSON,)).fetchall()
    finally:
        con.close()
    daily, hr = {}, {}
    last_hr = None
    for (pl,) in rows:  # 新しい順: 最初に見えた値を採用
        try:
            d = json.loads(pl)
        except ValueError:
            continue
        for key, field, name in DAILY:
            for r in d.get(key) or []:
                if isinstance(r, dict) and r.get(field) is not None and r.get("start_time"):
                    daily.setdefault(_day(r["start_time"]), {}).setdefault(name, round(float(r[field])))
        for r in d.get("heart_rate") or []:
            if not isinstance(r, dict) or (r.get("metadata") or {}).get("data_origin") != HR_ORIGIN or not r.get("time"):
                continue
            t = datetime.fromisoformat(r["time"]).astimezone(JST)
            hr.setdefault(t.isoformat(), r)
            last_hr = max(last_hr or t, t)
    by_day = {}
    for r in hr.values():
        t = datetime.fromisoformat(r["time"]).astimezone(JST)
        b = by_day.setdefault(t.date().isoformat(), {"mins": [], "maxs": [], "avgs": []})
        b["mins"].append(r.get("min", r.get("bpm"))); b["maxs"].append(r.get("max", r.get("bpm"))); b["avgs"].append(r.get("avg", r.get("bpm")))
    out = []
    for i in range(days - 1, -1, -1):
        ds = (td - timedelta(days=i)).isoformat()
        v, h = daily.get(ds, {}), by_day.get(ds)
        out.append({
            "date": ds, "steps": v.get("steps"), "kcal": v.get("kcal"), "meters": v.get("meters"),
            "hr": None if not h else {"min": min(h["mins"]), "max": max(h["maxs"]), "avg": round(sum(h["avgs"]) / len(h["avgs"]))},
        })
    return {
        "available": True, "as_of": td.isoformat(), "step_goal": STEP_GOAL, "days": out,
        "heart_rate_last": last_hr.isoformat(timespec="minutes") if last_hr else None,
        "note": "歩数・距離・カロリーは日別合計(出所不明のためスマホの歩数を含む可能性あり)",
    }


@router.get("/summary")
def summary(days: int = Query(7, ge=1, le=60), today: str | None = None):
    try:
        return build_summary(days, today)
    except Exception as e:
        return {"available": False, "reason": type(e).__name__}
