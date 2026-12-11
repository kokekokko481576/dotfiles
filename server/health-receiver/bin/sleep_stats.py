#!/usr/bin/env python3
"""睡眠集計。直近7/14/28日と全期間(起床日ベース)をJSONで出す。

使い方: sleep_stats.py [--config PATH] [--db PATH] [--today YYYY-MM-DD]
各期間: n_nights, insufficient_data(n_nights < min_nights_for_stats)、
総睡眠(平均/中央値/最長)、就寝・起床の中央値とばらつき(標準偏差,分)、平日(月-金)/休日(土日)の差、
ステージ比率。データが足りない項目は null。実データが1件でも落ちない。
就寝時刻は日付をまたぐため、正午起点の分に直して集計する。
"""
import argparse
import json
import statistics as st
from datetime import timedelta

from sleep_common import fmt_hhmm, load_config, load_sessions, minute_of_day, today_jst

STAGE_KEYS = ("light", "deep", "rem", "awake", "other")


def bed_shifted(s):
    return (minute_of_day(s["start"]) - 720) % 1440  # 正午=0 起点


def r1(x):
    return None if x is None else round(x, 1)


def sd(values):
    return round(st.pstdev(values), 1) if len(values) >= 2 else None


def med(values):
    return st.median(values) if values else None


def window_stats(sessions, cfg):
    n = len(sessions)
    out = {"n_nights": n, "insufficient_data": n < cfg["min_nights_for_stats"]}
    if n == 0:
        return out
    totals = [s["total_min"] for s in sessions]
    beds = [bed_shifted(s) for s in sessions]
    wakes = [minute_of_day(s["end"]) for s in sessions]
    longest = max(sessions, key=lambda s: s["total_min"])
    out["total_sleep_min"] = {"mean": r1(st.mean(totals)), "median": r1(med(totals)), "stdev": sd(totals)}
    out["longest_sleep"] = {"wake_date": longest["wake_date"].isoformat(), "total_min": longest["total_min"]}
    out["bed_time"] = {"median": fmt_hhmm(med(beds) + 720), "stdev_min": sd(beds)}
    out["wake_time"] = {"median": fmt_hhmm(med(wakes)), "stdev_min": sd(wakes)}

    wd = [s for s in sessions if s["wake_date"].weekday() < 5]
    we = [s for s in sessions if s["wake_date"].weekday() >= 5]
    diff = {"weekday_nights": len(wd), "weekend_nights": len(we)}
    if wd and we:
        diff["total_sleep_min"] = r1(st.mean(s["total_min"] for s in we) - st.mean(s["total_min"] for s in wd))
        diff["bed_time_min"] = r1(st.mean(bed_shifted(s) for s in we) - st.mean(bed_shifted(s) for s in wd))
        diff["wake_time_min"] = r1(st.mean(minute_of_day(s["end"]) for s in we) - st.mean(minute_of_day(s["end"]) for s in wd))
        diff["note"] = "休日(土日)の平均 - 平日の平均。日本の祝日は休日扱いしない"
    else:
        diff["total_sleep_min"] = diff["bed_time_min"] = diff["wake_time_min"] = None
    out["weekday_vs_weekend"] = diff

    staged = [s["stages"] for s in sessions if s["stages"]]
    tot = sum(sum(x[f"{k}_min"] for k in STAGE_KEYS) for x in staged)
    out["stage_ratio"] = (
        {k: round(sum(x[f"{k}_min"] for x in staged) / tot, 3) for k in STAGE_KEYS}
        if tot else None
    )
    return out


def build(cfg, db=None, today=None):
    today = today_jst(today)
    sessions = [s for s in load_sessions(cfg, db) if s["wake_date"] <= today]
    windows = {}
    for label, days in (("7d", 7), ("14d", 14), ("28d", 28), ("all", None)):
        sel = sessions if days is None else [s for s in sessions if s["wake_date"] > today - timedelta(days=days)]
        windows[label] = window_stats(sel, cfg)
    return {"as_of": today.isoformat(), "origin": cfg["origin"], "windows": windows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--db")
    ap.add_argument("--today")
    a = ap.parse_args()
    print(json.dumps(build(load_config(a.config), a.db, a.today), ensure_ascii=False))


if __name__ == "__main__":
    main()
