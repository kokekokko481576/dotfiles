"""
金銭ドメインの計算(DBに触れない純粋関数)。仕様は docs/money-requirements.md。

用語:
- スナップショット: 口座の実残高(as_of 当日分まで反映済み)。cashflow_at <= as_of のイベントは
  「すでに実残高に入っている」ものとして二重に数えない。
- 確定支出控除後残高(conservative): 実残高 − 確定済み・未精算の支出。将来収入・定期イベント・
  計画支出は含めない。入金済み(settled)の収入だけ数える。
- 日付別予測残高(forecast): 発生日(cashflow_at)順に収入予定・定期イベント・計画支出・振替を積む。
"""
import calendar
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

BALANCE_KINDS = ("bank", "cash", "other")  # 残高を持つ口座(カードは持たない)


def to_date(v) -> date:
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def clamp_day(y: int, m: int, d: int) -> date:
    return date(y, m, min(d, calendar.monthrange(y, m)[1]))


def add_months(y: int, m: int, n: int) -> tuple[int, int]:
    idx = y * 12 + (m - 1) + n
    return idx // 12, idx % 12 + 1


def card_cashflow_date(closing_day: int, payment_day: int, purchase: date,
                       payment_month_offset: int = 1) -> date:
    """カード購入日 → 引き落とし日。締め日(31=月末)以前の購入はその月の締め、超えたら翌月の締め。
    引き落としは締め月の payment_month_offset か月後の payment_day(月末超えは月末に丸める)。
    土日祝の繰り延べは未対応(docs/money-requirements.md §8.3)。"""
    y, m = purchase.year, purchase.month
    if purchase.day > clamp_day(y, m, closing_day).day:
        y, m = add_months(y, m, 1)
    py, pm = add_months(y, m, payment_month_offset)
    return clamp_day(py, pm, payment_day)


def normalize_merchant(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").casefold()
    return "".join(ch for ch in s if ch.isalnum())


# ---------------------------------------------------------------- 基礎

def base_state(accounts: list[dict], snapshots: list[dict]) -> dict[int, dict]:
    """残高を持つ口座ごとの最新スナップショット {account_id: {amount, as_of(date|None), name, safety_level}}"""
    latest: dict[int, dict] = {}
    for s in sorted(snapshots, key=lambda r: (r["as_of"], r["id"])):
        latest[s["account_id"]] = s
    out = {}
    for a in accounts:
        if a["kind"] not in BALANCE_KINDS or not a.get("active", 1):
            continue
        s = latest.get(a["id"])
        out[a["id"]] = {
            "name": a["name"],
            "safety_level": a.get("safety_level") or 0,  # 任意設定。未設定は0円
            "amount": s["amount"] if s else 0,
            "as_of": to_date(s["as_of"]) if s else None,
        }
    return out


def legs(ev: dict) -> list[tuple[int, int]]:
    """イベントが動かす(口座, 増減額)。振替は両方の口座を動かすが合計は変わらない。"""
    k, amt = ev["kind"], ev["amount"]
    if k == "transfer":
        return [(ev["from_account_id"], -amt), (ev["to_account_id"], +amt)]
    sign = -1 if k == "expense" else +1
    return [(ev["account_id"], sign * amt)]


def _reflected(acct_state: dict | None, cashflow: date, floor: date | None) -> bool:
    """このイベントは既に実残高に入っている(=数えない)か。"""
    if acct_state is None:
        return True  # 残高対象外の口座(カード等)は無視
    if acct_state["as_of"] is not None:
        return cashflow <= acct_state["as_of"]
    return floor is not None and cashflow < floor  # スナップショット無しは floor 以降のみ


# ---------------------------------------------------------------- 確定支出控除後残高

def conservative_balance(accounts, snapshots, events, today: date) -> dict:
    base = base_state(accounts, snapshots)
    deductions, received = [], []
    per = {aid: b["amount"] for aid, b in base.items()}
    for ev in events:
        if ev["status"] not in ("committed", "settled"):
            continue  # planned / cancelled は数えない
        k = ev["kind"]
        if k in ("reimbursement",):
            continue  # 立替見込みは入金まで数えない
        if k == "income" and ev["status"] != "settled":
            continue  # 収入は入金済みのみ
        if k == "expense" and ev.get("committed_at") and to_date(ev["committed_at"]) > today:
            continue  # 確定日が未来のものはまだ確定していない
        cf = to_date(ev["cashflow_at"])
        for aid, delta in legs(ev):
            if _reflected(base.get(aid), cf, today):
                continue
            per[aid] += delta
            if k == "expense":
                deductions.append(ev["id"])
            elif k == "income":
                received.append(ev["id"])
    total_actual = sum(b["amount"] for b in base.values())
    total = sum(per.values())
    return {
        "today": today.isoformat(),
        "actual_total": total_actual,
        "conservative_total": total,
        "deducted_event_ids": sorted(set(deductions)),
        "received_event_ids": sorted(set(received)),
        "accounts": [
            {"account_id": aid, "name": base[aid]["name"], "actual": base[aid]["amount"],
             "as_of": base[aid]["as_of"].isoformat() if base[aid]["as_of"] else None,
             "conservative": per[aid], "safety_level": base[aid]["safety_level"]}
            for aid in base
        ],
        "warnings": [f"口座「{b['name']}」にスナップショットがありません(残高0として計算)"
                     for b in base.values() if b["as_of"] is None],
    }


# ---------------------------------------------------------------- 定期イベント

def recurring_occurrences(rec: dict, lo: date, hi: date) -> list[tuple[str, date]]:
    """[lo, hi] に入る回の (period 'YYYY-MM', 発生日)。月次のみ。"""
    if not rec.get("active", 1):
        return []
    start = to_date(rec["start_date"])
    end = to_date(rec["end_date"]) if rec.get("end_date") else None
    out = []
    y, m = lo.year, lo.month
    while (y, m) <= (hi.year, hi.month):
        d = clamp_day(y, m, rec["day_of_month"])
        if lo <= d <= hi and d >= start and (end is None or d <= end):
            out.append((f"{y}-{m:02d}", d))
        y, m = add_months(y, m, 1)
    return out


def replaced_periods(events: list[dict]) -> set[tuple[int, str]]:
    """確定(committed/settled)イベントで置き換え済みの定期イベントの回。"""
    return {(e["recurring_id"], e["recurring_period"]) for e in events
            if e.get("recurring_id") and e.get("recurring_period")
            and e["status"] in ("committed", "settled")}


# ---------------------------------------------------------------- 日付別予測

@dataclass
class ForecastOptions:
    include_income: bool = True          # 収入予定(planned/committed の収入、定期収入)
    include_recurring: bool = True       # 定期イベント(家賃・散髪等の予測)
    include_planned: bool = True         # 計画支出(planned の支出)
    include_reimbursement: bool = False  # 立替精算見込み(未確定収入)


def _event_included(ev: dict, o: ForecastOptions) -> bool:
    st, k = ev["status"], ev["kind"]
    if st == "cancelled":
        return False
    if k == "income":
        return st == "settled" or o.include_income
    if k == "reimbursement":
        return st == "settled" or o.include_reimbursement
    if k == "expense":
        return st in ("committed", "settled") or (st == "planned" and o.include_planned)
    return True  # transfer


def forecast(accounts, snapshots, events, recurring, start: date, end: date,
             opts: ForecastOptions | None = None) -> dict:
    o = opts or ForecastOptions()
    if end < start:
        raise ValueError("end は start 以降にしてください")
    base = base_state(accounts, snapshots)
    items = []  # (date, [(acct, delta)], meta)
    for ev in events:
        if not _event_included(ev, o):
            continue
        items.append((to_date(ev["cashflow_at"]), legs(ev), {
            "source": "event", "event_id": ev["id"], "title": ev["title"], "kind": ev["kind"],
            "status": ev["status"], "estimated": False}))
    if o.include_recurring:
        done = replaced_periods(events)
        known = [b["as_of"] for b in base.values() if b["as_of"]]
        lo = (min(known) + timedelta(days=1)) if known else start
        by_id = {a["id"]: a for a in accounts}
        for rec in recurring:
            if rec["kind"] == "income" and not o.include_income:
                continue
            card = by_id.get(rec.get("card_account_id")) if rec.get("card_account_id") else None
            usable = bool(card and card.get("closing_day") and card.get("payment_day"))
            # カード払いは発生日=利用日。引き落とし日が範囲に入るよう、利用日は約2か月前から数える
            rng_lo = min(lo, start) - (timedelta(days=62) if usable else timedelta(0))
            for period, d in recurring_occurrences(rec, rng_lo, end):
                if (rec["id"], period) in done:
                    continue
                sign = -1 if rec["kind"] == "expense" else +1
                acct, cf = rec["account_id"], d
                if usable:
                    cf = card_cashflow_date(card["closing_day"], card["payment_day"], d, card.get("payment_month_offset", 1))
                    acct = card.get("payment_account_id") or acct
                items.append((cf, [(acct, sign * rec["amount"])], {
                    "source": "recurring", "recurring_id": rec["id"], "period": period,
                    "title": rec["title"], "kind": rec["kind"], "status": "forecast",
                    "estimated": bool(rec.get("amount_is_estimate")),
                    **({"card_account_id": card["id"], "used_on": d.isoformat()} if usable else {})}))

    deltas: dict[date, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    shown = []
    for d, lg, meta in items:
        eff = [(a, x) for a, x in lg if not _reflected(base.get(a), d, start)]
        if not eff:
            continue
        for a, x in eff:
            deltas[d][a] += x
        if start <= d <= end:
            shown.append({**meta, "date": d.isoformat(),
                          "delta_total": sum(x for _, x in eff),
                          "accounts": [{"account_id": a, "delta": x} for a, x in eff]})
    shown.sort(key=lambda r: (r["date"], r["kind"], r["title"]))

    bal = {aid: b["amount"] for aid, b in base.items()}
    for d in sorted(k for k in deltas if k < start):  # 開始日前(スナップショット以後)の分
        for a, x in deltas[d].items():
            bal[a] += x
    points, day = [], start
    while day <= end:
        for a, x in deltas.get(day, {}).items():
            bal[a] += x
        points.append({"date": day.isoformat(), "total": sum(bal.values()),
                       "accounts": dict(bal)})
        day += timedelta(days=1)

    mn = min(points, key=lambda p: (p["total"], p["date"]))
    below, per_min = [], []
    for aid, b in base.items():
        m = min(points, key=lambda p: (p["accounts"][aid], p["date"]))
        per_min.append({"account_id": aid, "name": b["name"], "min_balance": m["accounts"][aid],
                        "date": m["date"], "safety_level": b["safety_level"]})
        sl = b["safety_level"]
        if sl is not None and m["accounts"][aid] < sl:
            below.append({"account_id": aid, "name": b["name"], "min_balance": m["accounts"][aid],
                          "date": m["date"], "safety_level": sl, "shortfall": sl - m["accounts"][aid]})
    neg = next((p["date"] for p in points if p["total"] < 0), None)
    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "options": o.__dict__,
        "points": points,
        "events": shown,
        "min_balance": {"total": mn["total"], "date": mn["date"]},
        "first_negative_date": neg,
        "accounts_min": per_min,
        "below_safety": below,
        "warnings": [f"口座「{b['name']}」にスナップショットがありません(残高0として計算)"
                     for b in base.values() if b["as_of"] is None],
    }
