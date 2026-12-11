"""sleep_stats.py / sleep_advice.py 共通: 設定読込・睡眠セッションの取得。

集計は raw_events(正)から作る。sleep_sessions には data_origin 列が無いため。
- 対象は設定の origin(既定 com.xiaomi.wearable=Mi Fitness)の記録のみ。ダミー(Google Fit系)は除外。
- 同じセッションの再送/更新は metadata.id(無ければ start+end)で束ね、後から届いた方を採用。
- 1つの起床日に複数あれば最長を主睡眠とし、min_main_sleep_min 未満は仮眠として除外。
日付の帰属は起床日(終了日, JST)。
"""
import json
import sqlite3
from datetime import date
from pathlib import Path

from last_sleep import JST, parse, stage_minutes, stage_segments

DEFAULT_CONFIG = Path(__file__).with_name("sleep_config.json")


def load_config(path=None):
    return json.loads(Path(path or DEFAULT_CONFIG).read_text(encoding="utf-8"))


def hhmm_to_min(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def fmt_hhmm(minutes):
    minutes = round(minutes) % 1440
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def minute_of_day(dt):
    return dt.hour * 60 + dt.minute


def load_sessions(cfg, db_path=None):
    """主睡眠のリスト(起床日昇順)。各要素のdict: wake_date(date), start, end, total_min, stages(dict)"""
    con = sqlite3.connect(f"file:{db_path or cfg['db_path']}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT payload_json FROM raw_events WHERE person=? AND payload_json LIKE '%\"sleep\":[{%' ORDER BY id",
        (cfg["person"],),
    ).fetchall()
    uniq = {}
    for (pl,) in rows:
        try:
            sleeps = json.loads(pl).get("sleep") or []
        except ValueError:
            continue
        for sl in sleeps:
            if not isinstance(sl, dict):
                continue
            meta = sl.get("metadata") or {}
            if meta.get("data_origin") != cfg["origin"]:
                continue
            stages = sl.get("stages") or []
            end = parse(sl.get("session_end_time") or sl.get("end_time"))
            start = parse(sl.get("session_start_time") or sl.get("start_time"))
            if start is None and stages:
                starts = [parse(s.get("start_time")) for s in stages if s.get("start_time")]
                start = min(starts) if starts else None
            dur = sl.get("duration_seconds")
            if end is None:
                continue
            if start is None and dur is not None:
                start = end.fromtimestamp(end.timestamp() - float(dur), tz=JST)
            if start is None:
                continue
            total = round(float(dur) / 60) if dur is not None else round((end - start).total_seconds() / 60)
            key = meta.get("id") or (start.isoformat(), end.isoformat())
            uniq[key] = {
                "wake_date": end.date(),
                "start": start,
                "end": end,
                "total_min": total,
                "stages": stage_minutes(json.dumps(stages)) if stages else None,
                "segments": stage_segments(stages),
            }
    best = {}
    for s in uniq.values():
        if s["total_min"] < cfg["min_main_sleep_min"]:
            continue
        cur = best.get(s["wake_date"])
        if cur is None or s["total_min"] > cur["total_min"]:
            best[s["wake_date"]] = s
    return [best[d] for d in sorted(best)]


def today_jst(override=None):
    from datetime import datetime
    return date.fromisoformat(override) if override else datetime.now(JST).date()
