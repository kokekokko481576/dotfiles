"""定期イベント(固定費)と実績明細の照合・過去明細からの定期候補。ADR 0018。

- 固定費だけを扱う。金額は**完全一致**のみ(許容範囲・変動費は実装しない: 本人の決定 2026-12-11)。
- 表示名は本人が付けた名前のまま。明細の表記は `aliases`(照合用の別名)に持つ。
- 取り込んだ実績を定期の回に紐づける(= 予測が実績に置き換わり二重計上しない)条件:
  支払い元が同じ(銀行口座同士 / 同じカード)・金額が完全一致・発生日と明細日が近い(±WINDOW_DAYS)・別名(または表示名)が明細の店名に一致。
  一致する定期がちょうど1件なら自動で紐づける。複数、または別名が一致しない(金額・支払い元・日付は一致)場合は**勝手に統合せず確認待ち**にし、
  候補を `recurring_candidates` に残して本人が選ぶ(選ぶと別名も保存して次回から自動)。
"""
import difflib
import json
import sqlite3
from collections import Counter
from datetime import date, timedelta

import money
import money_repo as repo

WINDOW_DAYS = 5      # 引落日の土日ずれ・利用日のずれを許す日数
SIM = 0.8            # 店名が似ているとみなす類似度(正規化後)
MIN_COUNT = 2


def _norm(s) -> str:
    return money.normalize_merchant(s or "")


def names_hit(names, title) -> bool:
    n = _norm(title)
    for a in names:
        na = _norm(a)
        if len(na) >= 2 and len(n) >= 2 and (na in n or n in na):
            return True
    return False


def similar(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    if min(len(a), len(b)) >= 4 and (a in b or b in a):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= SIM


def _ev_src(ev):
    return ("card", ev["card_account_id"]) if ev.get("card_account_id") else ("acct", ev["account_id"])


def _rec_src(rec):
    return ("card", rec["card_account_id"]) if rec.get("card_account_id") else ("acct", rec["account_id"])


def _ev_day(ev):
    return money.to_date(ev["committed_at"] if ev.get("card_account_id") and ev.get("committed_at") else ev["cashflow_at"])


def _taken(conn, rec_id, period) -> bool:
    return bool(conn.execute("SELECT 1 FROM money_events WHERE recurring_id=? AND recurring_period=? "
                             "AND status IN ('committed','settled')", (rec_id, period)).fetchone())


def _nearest(rec, day, window=WINDOW_DAYS):
    best = None
    for period, d in money.recurring_occurrences(rec, day - timedelta(days=40), day + timedelta(days=40)):
        diff = abs((d - day).days)
        if diff <= window and (best is None or diff < best[0]):
            best = (diff, period, d)
    return best


def _rec_names(rec):
    return [*rec.get("aliases", []), rec["title"]]


def match_event(conn, actor: str, event_id: int, commit=False) -> dict:
    """取り込んだ実績イベントを定期の回に紐づける。戻り値 result: linked / review / none。"""
    ev = repo.get_event(conn, event_id)
    if ev.get("recurring_id") or ev["status"] not in ("committed", "settled") or ev["kind"] not in ("expense", "income"):
        return {"result": "none"}
    day = _ev_day(ev)
    cands = []
    for rec in repo.list_recurring(conn):
        if not rec["active"] or rec["kind"] != ev["kind"] or rec["amount"] != ev["amount"] or _rec_src(rec) != _ev_src(ev):
            continue
        near = _nearest(rec, day)
        if near is None or _taken(conn, rec["id"], near[1]):
            continue
        cands.append({"rec": rec, "period": near[1], "diff": near[0], "alias": names_hit(_rec_names(rec), ev["title"])})
    if not cands:
        return {"result": "none"}
    strong = [c for c in cands if c["alias"]]
    if len(strong) == 1:
        c = strong[0]
        conn.execute("UPDATE money_events SET recurring_id=?, recurring_period=?, updated_at=? WHERE id=?",
                     (c["rec"]["id"], c["period"], repo.now_iso(), event_id))
        repo.audit(conn, actor, "recurring_link", "money_event", event_id, {"recurring_id": c["rec"]["id"], "period": c["period"]})
        if commit:
            conn.commit()
        return {"result": "linked", "recurring_id": c["rec"]["id"], "period": c["period"]}
    pool = strong or cands
    ids = [c["rec"]["id"] for c in pool][:5]
    note = ("定期の候補が複数あります(勝手に統合しません): " if strong else "金額・支払い元・日付が定期と一致しますが明細表記が違います: ") \
        + "、".join(f"「{c['rec']['title']}」" for c in pool[:5])
    conn.execute("UPDATE money_events SET needs_review=1, recurring_candidates=?, "
                 "review_note=CASE WHEN review_note IS NULL OR review_note='' THEN ? ELSE review_note || ' / ' || ? END, "
                 "updated_at=? WHERE id=?", (json.dumps(ids), note, note, repo.now_iso(), event_id))
    repo.audit(conn, actor, "recurring_review", "money_event", event_id, {"candidates": ids})
    if commit:
        conn.commit()
    return {"result": "review", "candidates": ids}


def resolve(conn, actor: str, event_id: int, recurring_id: int | None) -> dict:
    """確認待ちの解決。recurring_id を選ぶと紐づけ+別名を保存、None なら「別物」として確認待ちを外す。"""
    ev = repo.get_event(conn, event_id)
    if recurring_id is not None:
        rec = repo.get_recurring(conn, recurring_id)
        if rec["kind"] != ev["kind"]:
            raise repo.RepoError("定期イベントとkindが一致しません")
        day = _ev_day(ev)
        near = _nearest(rec, day, 31)
        period = near[1] if near else str(day)[:7]
        if _taken(conn, rec["id"], period):
            raise repo.RepoError("その回には既に確定した実績があります", "conflict")
        try:
            conn.execute("UPDATE money_events SET recurring_id=?, recurring_period=?, needs_review=0, review_note=NULL, "
                         "recurring_candidates=NULL, updated_at=? WHERE id=?", (rec["id"], period, repo.now_iso(), event_id))
        except sqlite3.IntegrityError:
            conn.rollback()
            raise repo.RepoError("その回には既に確定した実績があります", "conflict")
        if not names_hit(rec["aliases"], ev["title"]):  # 次回から自動で照合できるよう明細表記を保存
            aliases = repo.norm_aliases([*rec["aliases"], ev["title"]][:10])
            conn.execute("UPDATE recurring_events SET aliases=? WHERE id=?", (json.dumps(aliases, ensure_ascii=False), rec["id"]))
        repo.audit(conn, actor, "recurring_resolve", "money_event", event_id, {"recurring_id": rec["id"]})
    else:
        conn.execute("UPDATE money_events SET needs_review=0, review_note=NULL, recurring_candidates=NULL, updated_at=? WHERE id=?",
                     (repo.now_iso(), event_id))
        repo.audit(conn, actor, "recurring_dismiss", "money_event", event_id, {})
    conn.commit()
    return repo.get_event(conn, event_id)


def reviews(conn) -> list[dict]:
    recs = {r["id"]: r for r in repo.list_recurring(conn)}
    accts = {a["id"]: a for a in repo.list_accounts(conn)}
    out = []
    for r in conn.execute("SELECT * FROM money_events WHERE needs_review=1 AND recurring_candidates IS NOT NULL "
                          "AND recurring_id IS NULL AND status!='cancelled' ORDER BY cashflow_at, id"):
        ev = dict(r)
        ids = [i for i in json.loads(ev["recurring_candidates"] or "[]") if i in recs]
        if not ids:
            continue
        src = accts.get(ev["card_account_id"] or ev["account_id"])
        out.append({"event": {k: ev[k] for k in ("id", "title", "amount", "kind", "status", "committed_at", "cashflow_at", "review_note")},
                    "source_name": src["name"] if src else None,
                    "candidates": [{"id": i, "title": recs[i]["title"], "aliases": recs[i]["aliases"], "amount": recs[i]["amount"],
                                    "day_of_month": recs[i]["day_of_month"]} for i in ids]})
    return out


def next_date(day_of_month: int, today: date) -> date:
    """次回発生日(今日以降で最も近い、毎月 day_of_month 日。月末超えは月末)。"""
    d = money.clamp_day(today.year, today.month, day_of_month)
    if d >= today:
        return d
    y, m = money.add_months(today.year, today.month, 1)
    return money.clamp_day(y, m, day_of_month)


def candidates(conn, sort: str = "count", today: date | None = None) -> list[dict]:
    """過去明細から定期候補: 同じ支払い元(収入は入金先)・同じ金額・似た店名/摘要で、別々の月に2回以上出た支出・収入。"""
    accts = {a["id"]: a for a in repo.list_accounts(conn)}
    recs = [r for r in repo.list_recurring(conn) if r["active"]]
    groups: dict[tuple, list] = {}
    evs = [e for e in repo.list_events(conn) if e["status"] in ("committed", "settled") and e["kind"] in ("expense", "income")
           and not e.get("recurring_id") and not (e["kind"] == "income" and e.get("card_account_id"))]
    for e in sorted(evs, key=lambda e: (_ev_day(e), e["id"])):
        key = (e["kind"], *_ev_src(e), e["amount"])
        n = _norm(e["title"])
        for cl in groups.setdefault(key, []):
            if similar(cl["norm"], n):
                cl["events"].append(e)
                break
        else:
            groups[key].append({"norm": n, "events": [e]})
    out = []
    for (ekind, kind, sid, amount), cls in groups.items():
        for cl in cls:
            es = cl["events"]
            months = {str(_ev_day(e))[:7] for e in es}
            if len(es) < MIN_COUNT or len(months) < MIN_COUNT:
                continue
            titles = Counter(e["title"] for e in es)
            names = list(dict.fromkeys(t for t, _ in titles.most_common()))
            if any(_rec_src(r) == (kind, sid) and r["kind"] == ekind and r["amount"] == amount and names_hit(_rec_names(r), t) for r in recs for t in names):
                continue  # 登録済みの定期と同じもの
            last = max(es, key=lambda e: (_ev_day(e), e["id"]))
            days = Counter(_ev_day(e).day for e in es)
            src = accts.get(sid)
            out.append({"kind": ekind, "title": names[0], "aliases": names[:5], "amount": amount, "count": len(es),
                        "pay_account_id": sid, "pay_kind": src["kind"] if src else None, "pay_name": src["name"] if src else None,
                        "last_date": str(_ev_day(last)), "day_of_month": days.most_common(1)[0][0],
                        "dates": [str(_ev_day(e)) for e in es][-6:]})
    today = today or date.today()
    for c in out:
        c["next_date"] = str(next_date(c["day_of_month"], today))
    if sort == "next":   # 日程の近さ順(次回発生日が近い順。同日は回数の多い順)
        out.sort(key=lambda c: (c["next_date"], -c["count"], c["last_date"]))
    else:                # 回数順(同数は直近の請求日が新しい順)
        out.sort(key=lambda c: (-c["count"], _neg(c["last_date"])))
    return out


def _neg(s: str) -> str:
    return "".join(chr(ord("9") - (ord(ch) - ord("0"))) if ch.isdigit() else ch for ch in s)


def statements(conn, q: str = "", kind: str | None = None, limit: int = 30) -> list[dict]:
    """別名を選ぶための過去明細検索。1回しか出ていない明細も含む。同じ(種別・支払い元・金額・店名)は1行にまとめる。"""
    accts = {a["id"]: a for a in repo.list_accounts(conn)}
    nq = _norm(q)
    rows: dict[tuple, dict] = {}
    for e in repo.list_events(conn):
        if e["status"] not in ("committed", "settled") or e["kind"] not in ("expense", "income") or e.get("recurring_id"):
            continue
        if kind and e["kind"] != kind:
            continue
        if e["kind"] == "income" and e.get("card_account_id"):
            continue
        if nq and nq not in _norm(e["title"]):
            continue
        kd, sid = _ev_src(e)
        day = _ev_day(e)
        key = (e["kind"], kd, sid, e["amount"], _norm(e["title"]))
        r = rows.get(key)
        if r is None:
            src = accts.get(sid)
            r = rows[key] = {"title": e["title"], "kind": e["kind"], "amount": e["amount"], "pay_account_id": sid,
                             "pay_kind": src["kind"] if src else None, "pay_name": src["name"] if src else None,
                             "count": 0, "last_date": str(day), "day_of_month": day.day}
        r["count"] += 1
        if str(day) >= r["last_date"]:
            r["last_date"], r["day_of_month"], r["title"] = str(day), day.day, e["title"]
    return sorted(rows.values(), key=lambda r: (r["last_date"], r["count"]), reverse=True)[:max(1, min(limit, 100))]
