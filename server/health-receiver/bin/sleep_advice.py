#!/usr/bin/env python3
"""今夜の推奨就寝時刻 + 起床ランク(出研ゲーム用)をJSONで出す。

使い方: sleep_advice.py [--config PATH] [--db PATH] [--state PATH] [--today YYYY-MM-DD] [--no-save]

推奨就寝 = 目標起床 - 必要睡眠量 - 入眠潜時 - フィードバック調整
- 必要睡眠量: 既定は default_need_sleep_min(450=7.5h)。主睡眠が min_sessions_for_estimate 件
  以上溜まったら、休日(土日)の総睡眠中央値(休日が3件未満なら全体の中央値)で推定。
  need_sleep_clamp_min の範囲に丸め、5分単位。
- フィードバック調整: 直近 late_streak_days 日(連続する起床日)すべて
  目標+late_wake_threshold_min 超の起床 → 推奨就寝を feedback_step_min(15分)前倒し。
  調整量は状態ファイルに持ち、1日(=実行日)あたり最大±15分しか動かさない
  (条件成立で+15、不成立で-15して0に戻す。上限 feedback_max_adjust_min)。
  同じ日に何度実行しても二重に動かさない。--no-save なら状態を読むだけ。
- 起床ランク: 今日の起床時刻を 〜(目標-60分) 大勝利 / 〜目標 勝ち / 〜(目標+60分) アウト / それ以降 大負け。
  既定(目標08:00)で 〜07:00 / 〜08:00 / 〜09:00。境界は含む(07:00ちょうどは大勝利)。
  今日の起床が未記録なら rank は null。
"""
import argparse
import json
import statistics as st
from datetime import datetime, timedelta
from pathlib import Path

from last_sleep import JST
from sleep_common import fmt_hhmm, hhmm_to_min, load_config, load_sessions, minute_of_day, today_jst


def estimate_need(sessions, cfg):
    n = len(sessions)
    base = {"sessions_count": n, "sessions_needed_for_estimate": cfg["min_sessions_for_estimate"]}
    if n < cfg["min_sessions_for_estimate"]:
        return cfg["default_need_sleep_min"], "default", base
    we = [s["total_min"] for s in sessions if s["wake_date"].weekday() >= 5]
    if len(we) >= 3:
        raw, src = st.median(we), "estimated_weekend_median"
    else:
        raw, src = st.median(s["total_min"] for s in sessions), "estimated_all_median"
    lo, hi = cfg["need_sleep_clamp_min"]
    return int(min(hi, max(lo, 5 * round(raw / 5)))), src, base


def late_streak(by_date, today, cfg):
    """today(無ければ前日)で終わる連続した起床日のうち、遅起きが続いた日数を返す。"""
    end = today if today in by_date else today - timedelta(days=1)
    limit = hhmm_to_min(cfg["target_wake"]) + cfg["late_wake_threshold_min"]
    run, d = 0, end
    while d in by_date and minute_of_day(by_date[d]["end"]) > limit:
        run += 1
        d -= timedelta(days=1)
    return run


def apply_feedback(streak, today, cfg, state_path, save):
    p = Path(state_path)
    state = json.loads(p.read_text()) if p.exists() else {"last_date": None, "adjustment_min": 0}
    last = state["last_date"]
    adj, step = state["adjustment_min"], 0
    met = streak >= cfg["late_streak_days"]
    if last is None or last < today.isoformat():
        step = cfg["feedback_step_min"] if met else -min(adj, cfg["feedback_step_min"])
        step = min(step, cfg["feedback_max_adjust_min"] - adj)
        adj += step
        if save:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"last_date": today.isoformat(), "adjustment_min": adj}))
    reason = (
        f"直近{streak}日連続で目標起床+{cfg['late_wake_threshold_min']}分超の遅起き"
        if met else "遅起きの連続なし(調整は据え置き/解消方向)"
    )
    return {
        "late_streak_days": streak,
        "condition_met": met,
        "adjustment_min": adj,
        "step_today_min": step,
        "already_applied_today": last == today.isoformat(),
        "reason": reason,
    }


def wake_rank(by_date, today, cfg):
    s = by_date.get(today)
    if s is None:
        return {"date": today.isoformat(), "rank": None, "wake_time": None, "note": "今日の起床は未記録"}
    target = hhmm_to_min(cfg["target_wake"])
    w = minute_of_day(s["end"])
    if w <= target - cfg["rank_big_win_margin_min"]:
        rank = "大勝利"
    elif w <= target:
        rank = "勝ち"
    elif w <= target + cfg["rank_out_margin_min"]:
        rank = "アウト"
    else:
        rank = "大負け"
    return {
        "date": today.isoformat(),
        "wake_time": fmt_hhmm(w),
        "target_wake": cfg["target_wake"],
        "diff_from_target_min": w - target,
        "rank": rank,
    }


def build(cfg, db=None, state=None, today=None, save=True):
    today = today_jst(today)
    sessions = [s for s in load_sessions(cfg, db) if s["wake_date"] <= today]
    by_date = {s["wake_date"]: s for s in sessions}
    need, src, need_info = estimate_need(sessions, cfg)
    fb = apply_feedback(late_streak(by_date, today, cfg), today, cfg, state or cfg["state_path"], save)
    base_bed = hhmm_to_min(cfg["target_wake"]) - need - cfg["sleep_latency_min"]
    rec = base_bed - fb["adjustment_min"]
    rec_dt = datetime.combine(today, datetime.min.time(), JST) + timedelta(minutes=rec % 1440)
    if rec_dt.hour < 12:  # 日付をまたぐ就寝は翌日の時刻として出す
        rec_dt += timedelta(days=1)
    last = sessions[-1] if sessions else None
    return {
        "as_of": today.isoformat(),
        "target_wake": cfg["target_wake"],
        "need_sleep_min": need,
        "need_source": src,
        **need_info,
        "sleep_latency_min": cfg["sleep_latency_min"],
        "base_bed_time": fmt_hhmm(base_bed),
        "feedback": fb,
        "recommended_bed_time": fmt_hhmm(rec),
        "recommended_bed_datetime": rec_dt.isoformat(timespec="minutes"),
        "last_night": None if last is None else {
            "wake_date": last["wake_date"].isoformat(),
            "bed_time": fmt_hhmm(minute_of_day(last["start"])),
            "wake_time": fmt_hhmm(minute_of_day(last["end"])),
            "total_sleep_min": last["total_min"],
            "sleep_debt_min": need - last["total_min"],
        },
        "wake_rank": wake_rank(by_date, today, cfg),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--db")
    ap.add_argument("--state")
    ap.add_argument("--today")
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    print(json.dumps(build(load_config(a.config), a.db, a.state, a.today, not a.no_save), ensure_ascii=False))


if __name__ == "__main__":
    main()
