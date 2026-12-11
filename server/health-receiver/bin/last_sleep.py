#!/usr/bin/env python3
"""直近の睡眠セッションを1行JSONで出す。日付の帰属は起床日(終了日, JST)。

使い方: last_sleep.py [--db PATH] [--person koichiro] [--date YYYY-MM-DD]
  --date 省略時は最新の1件。指定時はその起床日のセッションのうち総睡眠が最長のもの。
出力: wake_date, bed_time, wake_time, total_sleep_min に加え、ステージ内訳
  light_min / deep_min / rem_min / awake_min / other_min(分類不能。stagesが無い場合は5つともnull)。
ステージは文字列(light/deep/rem/awake)と、Health Connectの数値コード
(1 awake, 2 sleeping, 3 out_of_bed, 4 light, 5 deep, 6 rem, 7 awake_in_bed)の両方を解釈する。
DBが空/該当なしなら {"found": false} を出して終了コード0。
"""
import argparse
import json
import sqlite3
from datetime import datetime, timezone, timedelta

JST = timezone(timedelta(hours=9))
DEFAULT_DB = "/mnt/data/ai/health-receiver/health_connect.sqlite"


def parse(ts):
    if not ts:
        return None
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return (dt if dt.tzinfo else dt.replace(tzinfo=JST)).astimezone(JST)


STAGE_NAMES = {
    "light": "light", "deep": "deep", "rem": "rem", "awake": "awake",
    "1": "awake", "3": "awake", "7": "awake", "4": "light", "5": "deep", "6": "rem",
}
STAGE_KEYS = ("light", "deep", "rem", "awake")


def stage_minutes(stages_json):
    """ステージ別の分数dictを返す。stagesが無ければ全てNone。"""
    try:
        stages = json.loads(stages_json) if stages_json else []
    except ValueError:
        stages = []
    if not stages:
        return {f"{k}_min": None for k in STAGE_KEYS + ("other",)}
    secs = dict.fromkeys(STAGE_KEYS + ("other",), 0.0)
    for st in stages:
        d = st.get("duration_seconds")
        if d is None:
            a, b = parse(st.get("start_time")), parse(st.get("end_time"))
            d = (b - a).total_seconds() if a and b else 0
        secs[STAGE_NAMES.get(str(st.get("stage")).lower(), "other")] += d
    return {f"{k}_min": round(v / 60) for k, v in secs.items()}


def stage_segments(stages):
    """時系列のセグメント [{start(datetime JST), end, stage(light/deep/rem/awake/other)}] を開始順で返す。"""
    out = []
    for st in stages or []:
        a, b = parse(st.get("start_time")), parse(st.get("end_time"))
        if a is None:
            continue
        if b is None and st.get("duration_seconds") is not None:
            b = a + timedelta(seconds=float(st["duration_seconds"]))
        if b is None or b <= a:
            continue
        out.append({"start": a, "end": b, "stage": STAGE_NAMES.get(str(st.get("stage")).lower(), "other")})
    return sorted(out, key=lambda x: x["start"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--person", default="koichiro")
    ap.add_argument("--date")
    a = ap.parse_args()

    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT session_start, session_end, duration_seconds, stages_json FROM sleep_sessions WHERE person=?",
        (a.person,),
    ).fetchall()
    cands = []
    for s, e, d, stages in rows:
        end = parse(e)
        if end is None:
            continue
        start = parse(s)
        mins = round(d / 60) if d is not None else (round((end - start).total_seconds() / 60) if start else None)
        cands.append({
            "wake_date": end.date().isoformat(),
            "bed_time": start.isoformat(timespec="minutes") if start else None,
            "wake_time": end.isoformat(timespec="minutes"),
            "total_sleep_min": mins,
            **stage_minutes(stages),
        })
    if a.date:
        cands = [c for c in cands if c["wake_date"] == a.date]
        cands.sort(key=lambda c: c["total_sleep_min"] or 0, reverse=True)
    else:
        cands.sort(key=lambda c: c["wake_time"], reverse=True)
    print(json.dumps(cands[0] if cands else {"found": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
