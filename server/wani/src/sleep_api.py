"""睡眠表示API(読み取り専用)。

データの正は health-receiver の SQLite。集計ロジックは health-receiver/bin/ のものを
そのまま使う(二重実装しない)。コンテナには DB ディレクトリと bin/ を read-only で
マウントする(docker-compose.yml)。未マウント/DB欠如でも他機能を落とさず available=false を返す。
"""
import os
import sys
from datetime import timedelta

from fastapi import APIRouter, Query

HEALTH_BIN = os.environ.get("HEALTH_BIN_DIR", "/app/health_bin")
HEALTH_DIR = os.environ.get("HEALTH_DATA_DIR", "/health")

router = APIRouter(prefix="/api/sleep")


def _load_modules():
    if HEALTH_BIN not in sys.path:
        sys.path.insert(0, HEALTH_BIN)
    import sleep_advice, sleep_common, sleep_stats  # noqa: E401
    return sleep_common, sleep_stats, sleep_advice


def _cfg(common):
    cfg = common.load_config(os.path.join(HEALTH_BIN, "sleep_config.json"))
    cfg["db_path"] = os.path.join(HEALTH_DIR, "health_connect.sqlite")
    cfg["state_path"] = os.path.join(HEALTH_DIR, "advice_state.json")
    return cfg


def build_summary(days: int = 7, today: str | None = None, db: str | None = None):
    common, stats, advice = _load_modules()
    cfg = _cfg(common)
    td = common.today_jst(today)
    sessions = [s for s in common.load_sessions(cfg, db) if s["wake_date"] <= td]
    by = {s["wake_date"]: s for s in sessions}
    nights = []
    for i in range(days - 1, -1, -1):
        d = td - timedelta(days=i)
        s = by.get(d)
        st = (s or {}).get("stages") or {}
        nights.append({
            "date": d.isoformat(),
            "total_min": s["total_min"] if s else None,
            "bed_time": common.fmt_hhmm(common.minute_of_day(s["start"])) if s else None,
            "wake_time": common.fmt_hhmm(common.minute_of_day(s["end"])) if s else None,
            "segments": [
                {"t": common.fmt_hhmm(common.minute_of_day(g["start"])), "m": round((g["end"] - g["start"]).total_seconds() / 60, 1), "k": g["stage"]}
                for g in (s or {}).get("segments", [])
            ],
            "stages": {k[:-4]: st.get(k) for k in ("light_min", "deep_min", "rem_min", "awake_min")} if st else None,
        })
    adv = advice.build(cfg, db, None, today, save=False)  # 状態ファイルは更新しない(読み取り専用)
    return {
        "available": True,
        "as_of": td.isoformat(),
        "target_wake": cfg["target_wake"],
        "need_sleep_min": adv["need_sleep_min"],
        "nights": nights,
        "last_night": adv["last_night"],
        "stats": stats.build(cfg, db, today)["windows"],
        "advice": {
            "recommended_bed_time": adv["recommended_bed_time"],
            "wake_rank": adv["wake_rank"],
            "feedback_reason": adv["feedback"]["reason"],
        },
    }


@router.get("/summary")
def summary(days: int = Query(7, ge=1, le=60), today: str | None = None):
    try:
        return build_summary(days, today)
    except Exception as e:  # DB未マウント等。詳細は返さない
        return {"available": False, "reason": type(e).__name__}
