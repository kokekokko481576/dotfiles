"""タスク運用ルールと「今日やる量の目安」の計算(純粋関数。DB・ネットワークに触れない)。

ルールの定義は ADR 0010。ステータスの意味:
- waiting   = Todoへの昇格待ち(他人待ちではない) / Todo = 近いうちにやる / In Progress = 着手中
- Review    = 確認待ち。7日以上触っていないものは放置として目立たせる
- Done      = 完了 / wish list = やれたらいい(進捗・今日の目安の対象外)
In Progress には カテゴリごとの同時進行の上限がある(超える操作は警告し、勝手に進めない)。
"""
from datetime import date, datetime, timedelta
from statistics import median

# 昇格の順路(waiting → Todo → In Progress → Review → Done)。wish list は脇に置く
WORKFLOW = ["waiting", "Todo", "In Progress", "Review", "Done"]
RULES = {
    "workflow": WORKFLOW,
    "side_columns": ["wish list"],
    "wip_limits": {"バイト": 3, "研究": 3, "生活・趣味": 2},  # ロボコン運営は上限なし(未指定)
    "review_stale_days": 7,
    "due_soon_days": 3,
}
CAPACITY_WINDOW_DAYS = 28
CAPACITY_MIN_ACTIVE_DAYS = 3   # 完了のあった日がこれ未満なら、実績が足りないので目安を出さない
SLEEP_OK_RATIO = 0.9           # 必要量の90%以上なら補正しない
SLEEP_MIN_FACTOR = 0.7         # 睡眠不足の補正は最大でも30%減


def _n(s) -> str:
    return (s or "").strip().casefold()


def in_progress_count(tasks: list[dict], category: str | None, exclude_item: str | None = None) -> int:
    return sum(1 for t in tasks if _n(t.get("status")) == "in progress"
               and t.get("category") == category and t.get("item_id") != exclude_item)


def wip_check(tasks: list[dict], item_id: str, new_status: str, limits: dict | None = None) -> dict | None:
    """In Progress へ移す操作が上限を超えるなら警告情報を返す(超えないなら None)。"""
    if _n(new_status) != "in progress":
        return None
    task = next((t for t in tasks if t.get("item_id") == item_id), None)
    if task is None or _n(task.get("status")) == "in progress":
        return None
    cat = task.get("category")
    limit = (limits or RULES["wip_limits"]).get(cat)
    if limit is None:
        return None
    current = in_progress_count(tasks, cat, exclude_item=item_id)
    if current + 1 > limit:
        return {"code": "wip_limit", "category": cat, "limit": limit, "current": current,
                "message": f"「{cat}」の In Progress は上限 {limit} 件です(現在 {current} 件)。進めると {current + 1} 件になります。"}
    return None


def capacity(history: dict, today: date, tasks: list[dict], sleep: dict | None = None,
             done_log: list[str] | None = None, manual_default: float | None = None) -> dict:
    """今日やる件数の目安。根拠は常に method に列挙する(断定しない)。

    目安 = 直近28日の「完了のあった日」の平均完了件数(実績) × 睡眠補正。
    実績は、waniで Done にした記録(history)と、Project の Done 項目の最終更新日(done_log。
    Done にした日の近似)を日ごとに比べて多い方を採る(二重に数えない)。
    タスクの大きさ(見積もり)は考慮しない。実績が足りないときは目安を出さない。
    """
    start = today - timedelta(days=CAPACITY_WINDOW_DAYS)
    done_by_day = {}
    for k, v in (history or {}).items():
        try:
            d = date.fromisoformat(k)
        except ValueError:
            continue
        n = int((v or {}).get("done") or 0)
        if start <= d < today and n > 0:   # 今日は途中なので実績に含めない
            done_by_day[d] = n
    gh_by_day: dict = {}
    for ts in done_log or []:
        try:
            d = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().date()
        except ValueError:
            continue
        gh_by_day[d] = gh_by_day.get(d, 0) + 1
    gh_today = gh_by_day.get(today, 0)
    for d, n in gh_by_day.items():
        if start <= d < today:
            done_by_day[d] = max(done_by_day.get(d, 0), n)
    active_days, total = len(done_by_day), sum(done_by_day.values())
    done_today = max(int(((history or {}).get(today.isoformat()) or {}).get("done") or 0), gh_today)
    method = [f"直近{CAPACITY_WINDOW_DAYS}日(今日を除く)に完了のあった日: {active_days}日、完了 {total}件"
              "(waniの完了記録と、ProjectのDone項目の更新日から集計)"]
    out = {"window_days": CAPACITY_WINDOW_DAYS, "active_days": active_days, "total_done": total,
           "done_today": done_today, "baseline": None, "factor": 1.0, "target": None, "remaining": None,
           "sleep": None, "method": method,
           "caveat": "タスクの大きさ(所要時間)は考慮していません。あくまで過去の完了ペースからの目安です。"}
    baseline = None
    if active_days >= CAPACITY_MIN_ACTIVE_DAYS:
        baseline = round(total / active_days, 1)
        method.append(f"完了のあった日の平均 = {total} ÷ {active_days} = {baseline}件/日")
    elif manual_default:
        baseline = float(manual_default)
        out["manual"] = True
        method.append(f"完了のあった日が{CAPACITY_MIN_ACTIVE_DAYS}日未満のため、手動設定の暫定値 {baseline:g}件/日を使います(設定: WANI_DAILY_TARGET_DEFAULT)")
    else:
        method.append(f"完了のあった日が{CAPACITY_MIN_ACTIVE_DAYS}日未満のため、目安は出しません(実績がたまるか、暫定値を設定すると表示されます)")
    if baseline is not None:
        out["baseline"] = baseline
        factor = 1.0
        if sleep and sleep.get("total_min") and sleep.get("need_min"):
            ratio = sleep["total_min"] / sleep["need_min"]
            out["sleep"] = {"total_min": sleep["total_min"], "need_min": sleep["need_min"], "ratio": round(ratio, 2)}
            if ratio < SLEEP_OK_RATIO:
                factor = max(SLEEP_MIN_FACTOR, round(ratio, 2))
                method.append(f"睡眠補正: 昨夜は必要量の{round(ratio * 100)}%({SLEEP_OK_RATIO * 100:.0f}%未満)のため × {factor}(最大{round((1 - SLEEP_MIN_FACTOR) * 100)}%減。仮の係数)")
            else:
                method.append(f"睡眠補正なし: 昨夜は必要量の{round(ratio * 100)}%")
        else:
            method.append("睡眠データが無いため睡眠補正なし")
        out["factor"] = factor
        out["target"] = max(1, round(baseline * factor))
        out["remaining"] = max(out["target"] - done_today, 0)
        method.append(f"目安 = {baseline} × {factor} ≒ {out['target']}件(今日の完了 {done_today}件 → 残り {out['remaining']}件)")
    today_s = today.isoformat()
    open_ = [t for t in tasks if _n(t.get("status")) in ("todo", "in progress", "review")]
    out["hints"] = {
        "overdue": sum(1 for t in open_ if t.get("due") and t["due"] < today_s),
        "due_today": sum(1 for t in open_ if t.get("due") == today_s),
        "in_progress": sum(1 for t in tasks if _n(t.get("status")) == "in progress"),
    }
    return out


def days_since(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return max((now - dt).days, 0)
    return max((now.astimezone(dt.tzinfo) - dt).days, 0)
