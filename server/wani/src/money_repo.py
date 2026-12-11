"""金銭ドメインのDBアクセス。書き込みは必ず audit_log に残す(誤操作・エージェント誤書き込みの追跡用)。"""
import json
import sqlite3
import uuid
from datetime import date, datetime, timedelta

import money

DUP_WINDOW_DAYS = 3  # 別経路の同一購入とみなす購入日のずれ
# 接続(取り込み経路)の定義。認証情報を預かるスクレイピングは標準経路にしない(ADR 0006)。
# status の初期値は not_configured(manual のみ常に利用可)。実際の外部認証・保存方法は未決定のため未実装
CONNECTIONS = [
    {"key": "gmail_notice", "label": "Gmail(購入・利用通知メール)", "provider": "google", "auth": "oauth",
     "import_method": "購入・利用通知メールを解析して取り込む(Google OAuthのログインボタン方式を想定。未実装)"},
    {"key": "moneyforward", "label": "マネーフォワードME(Muse経由)", "provider": "moneyforward", "auth": "none",
     "import_method": "MuseがMFから読んだ残高・明細を POST /api/money/ingest/moneyforward で送る(認証情報はwaniに保存しない)"},
    {"key": "csv_import", "label": "CSV取り込み", "provider": None, "auth": "none",
     "import_method": "ゆうちょ・EPOS・SMBC Oliveなどの明細CSVを画面からアップロードする(予備経路)"},
    {"key": "muse_sync", "label": "Muse経由の同期(その他)", "provider": "muse", "auth": "none",
     "import_method": "Museが取得したデータを POST /api/money/events/import・/sync/muse_sync で送る"},
    {"key": "manual", "label": "手動(スナップショット・手入力)", "provider": None, "auth": "none",
     "import_method": "残高スナップショットとイベントを画面/APIから手で入力する"},
]
KNOWN_SOURCES = [c["key"] for c in CONNECTIONS]
SYNC_STALE_HOURS = 36


class RepoError(ValueError):
    """入力不正(APIでは400/404/409にする)。code: invalid / not_found / conflict"""

    def __init__(self, msg, code="invalid"):
        super().__init__(msg)
        self.code = code


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def audit(conn, actor, action, entity, entity_id=None, detail=None):
    conn.execute("INSERT INTO audit_log(at, actor, action, entity, entity_id, detail) VALUES (?,?,?,?,?,?)",
                 (now_iso(), actor, action, entity, entity_id,
                  json.dumps(detail, ensure_ascii=False, default=str) if detail is not None else None))


def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def _get(conn, table, id_):
    r = conn.execute(f"SELECT * FROM {table} WHERE id=?", (id_,)).fetchone()
    if r is None:
        raise RepoError(f"{table} id={id_} が見つかりません", "not_found")
    return dict(r)


# ---------------------------------------------------------------- accounts / snapshots

def create_account(conn, actor, d: dict, commit=True) -> dict:
    if d["kind"] == "card":
        pa = d.get("payment_account_id")
        if pa is not None and _get(conn, "accounts", pa)["kind"] == "card":
            raise RepoError("引き落とし口座にカードは指定できません")
    try:
        cur = conn.execute(
            "INSERT INTO accounts(name, kind, safety_level, closing_day, payment_day, payment_month_offset,"
            " payment_account_id, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (d["name"], d["kind"], d.get("safety_level") or 0, d.get("closing_day"), d.get("payment_day"),
             d.get("payment_month_offset", 1), d.get("payment_account_id"), now_iso()))
    except sqlite3.IntegrityError as e:
        raise RepoError(f"口座を作成できません: {e}", "conflict")
    audit(conn, actor, "create", "account", cur.lastrowid, {"name": d["name"], "kind": d["kind"]})
    if commit:
        conn.commit()
    return _get(conn, "accounts", cur.lastrowid)


def list_accounts(conn):
    return _rows(conn.execute("SELECT * FROM accounts ORDER BY id"))


def add_snapshot(conn, actor, account_id, as_of: date, amount: int, source="manual", commit=True) -> dict:
    acc = _get(conn, "accounts", account_id)
    if acc["kind"] == "card":
        raise RepoError("カード口座には残高スナップショットを登録できません")
    cur = conn.execute("INSERT INTO balance_snapshots(account_id, as_of, amount, source, created_at)"
                       " VALUES (?,?,?,?,?)", (account_id, as_of.isoformat(), amount, source, now_iso()))
    # 監査ログには金額を残さない(残高を第三者に見せない/ログに残さない方針。口座IDと日付のみ)
    audit(conn, actor, "create", "balance_snapshot", cur.lastrowid,
          {"account_id": account_id, "as_of": as_of.isoformat(), "source": source})
    if commit:
        conn.commit()
    return _get(conn, "balance_snapshots", cur.lastrowid)


def list_snapshots(conn):
    return _rows(conn.execute("SELECT * FROM balance_snapshots ORDER BY as_of, id"))


# ---------------------------------------------------------------- events

def _resolve_card(conn, d: dict) -> dict:
    """カード購入なら引き落とし口座・引き落とし日を補う。"""
    d = dict(d)
    if not d.get("card_account_id"):
        return d
    card = _get(conn, "accounts", d["card_account_id"])
    if card["kind"] != "card":
        raise RepoError("card_account_id はカード口座を指定してください")
    if d["kind"] != "expense":
        raise RepoError("カード購入は expense のみです")
    if not d.get("account_id"):
        d["account_id"] = card["payment_account_id"]
        if not d["account_id"]:
            raise RepoError("カードの引き落とし口座が未設定です(account_id を指定するかカードに設定)")
    if not d.get("cashflow_at"):
        if not (card["closing_day"] and card["payment_day"]):
            raise RepoError("カードの締め日・引き落とし日が未設定のため、cashflow_at を指定してください")
        base = money.to_date(d.get("committed_at") or date.today())
        d["cashflow_at"] = money.card_cashflow_date(
            card["closing_day"], card["payment_day"], base, card["payment_month_offset"]).isoformat()
    return d


def _validate_event(conn, d: dict) -> dict:
    d = _resolve_card(conn, d)
    k = d["kind"]
    if not d.get("cashflow_at"):
        raise RepoError("cashflow_at(実際の引き落とし・入金日)は必須です")
    if k == "transfer":
        if d.get("card_account_id") or d.get("account_id"):
            raise RepoError("transfer は from_account_id / to_account_id のみ指定してください")
        for key in ("from_account_id", "to_account_id"):
            if not d.get(key):
                raise RepoError(f"transfer には {key} が必要です")
            if _get(conn, "accounts", d[key])["kind"] == "card":
                raise RepoError("振替にカード口座は使えません")
        if d["from_account_id"] == d["to_account_id"]:
            raise RepoError("振替元と振替先が同じです")
    else:
        if d.get("from_account_id") or d.get("to_account_id"):
            raise RepoError("from/to_account_id は transfer 専用です")
        if not d.get("account_id"):
            raise RepoError("account_id は必須です")
        if _get(conn, "accounts", d["account_id"])["kind"] == "card":
            raise RepoError("account_id にカードは指定できません(card_account_id を使う)")
    if k == "expense" and d["status"] in ("committed", "settled") and not d.get("committed_at"):
        d["committed_at"] = date.today().isoformat()
    if d.get("recurring_id"):
        rec = _get(conn, "recurring_events", d["recurring_id"])
        if rec["kind"] != k:
            raise RepoError("定期イベントとkindが一致しません")
        if not d.get("recurring_period"):  # カード払いは利用月(定期イベントの回=利用日の月)、それ以外は入出金月
            d["recurring_period"] = str(d["committed_at"] if d.get("card_account_id") and d.get("committed_at")
                                        else d["cashflow_at"])[:7]
    return d


def create_event(conn, actor, d: dict, source="manual", source_id=None, commit=True) -> dict:
    d = _validate_event(conn, d)
    ts = now_iso()
    try:
        cur = conn.execute(
            "INSERT INTO money_events(kind,status,title,amount,account_id,from_account_id,to_account_id,"
            "card_account_id,committed_at,cashflow_at,recurring_id,recurring_period,needs_review,review_note,"
            "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (d["kind"], d["status"], d["title"], d["amount"], d.get("account_id"), d.get("from_account_id"),
             d.get("to_account_id"), d.get("card_account_id"), _s(d.get("committed_at")),
             _s(d["cashflow_at"]), d.get("recurring_id"), d.get("recurring_period"),
             int(d.get("needs_review", 0)), d.get("review_note"), ts, ts))
        conn.execute("INSERT INTO event_sources(event_id, source, source_id, seen_at) VALUES (?,?,?,?)",
                     (cur.lastrowid, source, source_id or uuid.uuid4().hex, ts))
    except sqlite3.IntegrityError as e:
        if commit:
            conn.rollback()
        raise RepoError(f"イベントを作成できません(重複の可能性): {e}", "conflict")
    audit(conn, actor, "create", "money_event", cur.lastrowid,
          {"kind": d["kind"], "status": d["status"], "source": source})
    if commit:
        conn.commit()
    return get_event(conn, cur.lastrowid)


def _s(v):
    return None if v is None else str(v)[:10]


def get_event(conn, id_):
    return _get(conn, "money_events", id_)


def list_events(conn, status=None, date_from=None, date_to=None):
    q, args = "SELECT * FROM money_events WHERE 1=1", []
    if status:
        q += " AND status=?"; args.append(status)
    if date_from:
        q += " AND cashflow_at>=?"; args.append(str(date_from))
    if date_to:
        q += " AND cashflow_at<=?"; args.append(str(date_to))
    return _rows(conn.execute(q + " ORDER BY cashflow_at, id", args))


_PATCHABLE = ("status", "title", "amount", "cashflow_at", "committed_at", "recurring_id",
              "recurring_period", "needs_review", "review_note")


def update_event(conn, actor, id_, patch: dict) -> dict:
    cur_ev = get_event(conn, id_)
    patch = {k: v for k, v in patch.items() if k in _PATCHABLE}
    if not patch:
        raise RepoError("更新する項目がありません")
    merged = {**cur_ev, **patch}
    merged = _validate_event(conn, {k: v for k, v in merged.items()
                                    if k not in ("id", "created_at", "updated_at")})
    sets = {k: _s(merged[k]) if k in ("cashflow_at", "committed_at") else merged[k]
            for k in set(patch) | {"recurring_period", "committed_at"}}
    try:
        conn.execute("UPDATE money_events SET " + ",".join(f"{k}=?" for k in sets) + ", updated_at=? WHERE id=?",
                     [*sets.values(), now_iso(), id_])
    except sqlite3.IntegrityError as e:
        conn.rollback()
        raise RepoError(f"更新できません(同じ定期イベントの同じ回に確定イベントが既にあります): {e}", "conflict")
    audit(conn, actor, "update", "money_event", id_, {k: v for k, v in patch.items() if k != "amount"})
    conn.commit()
    return get_event(conn, id_)


def import_event(conn, actor, source: str, source_id: str, d: dict, window_days=DUP_WINDOW_DAYS) -> dict:
    """自動取り込み(通知メール・明細・CSV等)の入口。重複排除と照合。
    1. (source, source_id) が既出 → 何もしない(冪等)
    2. 別経路で同額・購入日が近い・店名が一致する既存イベントがある → 同一購入として source を追記
    3. 同額・購入日が近いが店名が違う → 新規作成するが needs_review=1(捨てない。数える=保守側)
    4. それ以外 → 新規作成"""
    ex = conn.execute("SELECT event_id FROM event_sources WHERE source=? AND source_id=?",
                      (source, source_id)).fetchone()
    if ex:
        return {"result": "duplicate_same_source", "event_id": ex[0]}
    d = _resolve_card(conn, {**d, "kind": d.get("kind", "expense")})
    day = money.to_date(d.get("committed_at") or d["cashflow_at"])
    near = [e for e in list_events(conn)
            if e["kind"] == d["kind"] and e["status"] != "cancelled" and e["amount"] == d["amount"]
            and (e["card_account_id"] == d.get("card_account_id"))
            and abs((money.to_date(e["committed_at"] or e["cashflow_at"]) - day).days) <= window_days]
    norm = money.normalize_merchant(d["title"])
    same = [e for e in near if money.normalize_merchant(e["title"]) == norm]
    if same:
        e = same[0]
        conn.execute("INSERT INTO event_sources(event_id, source, source_id, seen_at) VALUES (?,?,?,?)",
                     (e["id"], source, source_id, now_iso()))
        audit(conn, actor, "match", "money_event", e["id"], {"source": source})
        conn.commit()
        return {"result": "matched", "event_id": e["id"]}
    if near:
        d = {**d, "needs_review": 1,
             "review_note": "同額・近い日付の既存イベント #" + ",".join(str(e["id"]) for e in near)
                            + " と重複の可能性(店名が不一致)"}
    ev = create_event(conn, actor, d, source=source, source_id=source_id)
    return {"result": "inserted_review" if near else "inserted", "event_id": ev["id"]}


# ---------------------------------------------------------------- recurring

def resolve_pay_source(conn, kind: str, account_id, card_account_id) -> tuple[int, int | None]:
    """定期イベントの支払い元 → (残高が動く口座ID, カードID|None)。
    カード(card_account_id、または account_id がカード口座)ならカードの引落口座から出る。表記ゆれ防止のため必ずIDで受ける。"""
    if not card_account_id and account_id and _get(conn, "accounts", account_id)["kind"] == "card":
        card_account_id, account_id = account_id, None
    if card_account_id:
        card = _get(conn, "accounts", card_account_id)
        if card["kind"] != "card":
            raise RepoError("card_account_id はカード口座を指定してください")
        if kind != "expense":
            raise RepoError("カードを支払い元にできるのは支出だけです")
        if not (card["closing_day"] and card["payment_day"] and card["payment_account_id"]):
            raise RepoError(f"カード「{card['name']}」の締め日・引落日・引落口座が未設定です。先に口座登録で設定してください")
        return card["payment_account_id"], card["id"]
    if not account_id:
        raise RepoError("支払い元(口座またはカード)を選んでください")
    _get(conn, "accounts", account_id)
    return account_id, None


def create_recurring(conn, actor, d: dict) -> dict:
    if d["cost_class"] != "fixed" or d.get("amount_is_estimate"):
        raise RepoError("定期イベントにできるのは金額が固定のもの(家賃など)だけです。金額が変動するもの・食費などの"
                        "変動費は定期イベントにせず、必要なら計画支出として個別に登録してください")
    acct, card = resolve_pay_source(conn, d["kind"], d.get("account_id"), d.get("card_account_id"))
    cur = conn.execute(
        "INSERT INTO recurring_events(title,kind,cost_class,amount,amount_is_estimate,account_id,card_account_id,"
        "day_of_month,start_date,end_date,aliases,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (d["title"], d["kind"], d["cost_class"], d["amount"], int(d.get("amount_is_estimate", 0)),
         acct, card, d["day_of_month"], _s(d["start_date"]), _s(d.get("end_date")),
         json.dumps(norm_aliases(d.get("aliases")), ensure_ascii=False), now_iso()))
    audit(conn, actor, "create", "recurring_event", cur.lastrowid, {"title": d["title"], "kind": d["kind"]})
    conn.commit()
    return get_recurring(conn, cur.lastrowid)


def norm_aliases(v) -> list[str]:
    """明細表記(照合用の別名)の正規化: 空白除去・重複排除・最大10件・各120文字まで。"""
    out = []
    for a in (v or []):
        a = " ".join(str(a).split())[:120]
        if a and a not in out:
            out.append(a)
    if len(out) > 10:
        raise RepoError("明細表記は10件までです")
    return out


def _rec_out(r: dict) -> dict:
    r = dict(r)
    try:
        r["aliases"] = json.loads(r.get("aliases") or "[]")
    except ValueError:
        r["aliases"] = []
    return r


def get_recurring(conn, id_):
    return _rec_out(_get(conn, "recurring_events", id_))


def list_recurring(conn):
    return [_rec_out(r) for r in _rows(conn.execute("SELECT * FROM recurring_events ORDER BY id"))]


def update_recurring(conn, actor, id_, patch: dict) -> dict:
    cur_rec = _get(conn, "recurring_events", id_)
    if "aliases" in patch:
        patch = {**patch, "aliases": json.dumps(norm_aliases(patch["aliases"]), ensure_ascii=False)}
    if patch.get("amount_is_estimate"):
        raise RepoError("見込み値の定期イベントは登録できません(固定額のみ)")
    allowed = {k: v for k, v in patch.items()
               if k in ("title", "amount", "day_of_month", "end_date", "start_date", "active", "aliases")}
    if "account_id" in patch or "card_account_id" in patch:  # 支払い元の変更(IDで指定。両方空は不可)
        acct, card = resolve_pay_source(conn, cur_rec["kind"], patch.get("account_id"), patch.get("card_account_id"))
        allowed["account_id"], allowed["card_account_id"] = acct, card
    if not allowed:
        raise RepoError("更新する項目がありません")
    conn.execute("UPDATE recurring_events SET " + ",".join(f"{k}=?" for k in allowed) + " WHERE id=?",
                 [*(_s(v) if k in ("end_date", "start_date") else v for k, v in allowed.items()), id_])
    audit(conn, actor, "update", "recurring_event", id_, {k: v for k, v in allowed.items() if k not in ("amount", "aliases")})
    conn.commit()
    return get_recurring(conn, id_)


# ---------------------------------------------------------------- sync state / audit

def record_sync(conn, actor, source: str, ok: bool, error: str | None = None, commit=True) -> dict:
    ts = now_iso()
    if ok:
        conn.execute("INSERT INTO sync_states(source,status,last_success_at,last_attempt_at,last_error)"
                     " VALUES (?,?,?,?,NULL) ON CONFLICT(source) DO UPDATE SET status='ok',"
                     "last_success_at=excluded.last_success_at,last_attempt_at=excluded.last_attempt_at,last_error=NULL",
                     (source, "ok", ts, ts))
    else:
        conn.execute("INSERT INTO sync_states(source,status,last_attempt_at,last_error) VALUES (?,?,?,?)"
                     " ON CONFLICT(source) DO UPDATE SET status='error',last_attempt_at=excluded.last_attempt_at,"
                     "last_error=excluded.last_error", (source, "error", ts, (error or "")[:300]))
    audit(conn, actor, "sync_ok" if ok else "sync_error", "sync_state", None, {"source": source})
    if commit:
        conn.commit()
    return sync_view(conn)[source]


def sync_view(conn, now: datetime | None = None, stale_hours=SYNC_STALE_HOURS) -> dict:
    """経路ごとの最終成功時刻と「未反映の可能性」。古いデータを最新として見せない。"""
    now = now or datetime.now()
    rows = {r["source"]: dict(r) for r in conn.execute("SELECT * FROM sync_states")}
    out = {}
    for src in dict.fromkeys([*KNOWN_SOURCES, *rows]):
        r = rows.get(src) or {"source": src, "status": "never", "last_success_at": None,
                              "last_attempt_at": None, "last_error": None}
        ok_at = r["last_success_at"]
        stale = (r["status"] != "ok" or ok_at is None
                 or now - datetime.fromisoformat(ok_at) > timedelta(hours=stale_hours))
        out[src] = {**r, "maybe_unreflected": stale}
    return out


def list_audit(conn, limit=100):
    return _rows(conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (min(limit, 500),)))


# ---------------------------------------------------------------- connections(接続一覧)

CONNECTION_STATUSES = ("not_configured", "connected", "needs_reauth", "error", "disabled")


def connections_view(conn, now: datetime | None = None, stale_hours=SYNC_STALE_HOURS) -> list[dict]:
    """接続状態・最終同期・再認証要否・取り込み方法の一覧。認証情報は扱わない。"""
    saved = {r["key"]: dict(r) for r in conn.execute("SELECT * FROM connections")}
    sync = sync_view(conn, now, stale_hours)
    out = []
    for c in CONNECTIONS:
        st = saved.get(c["key"]) or {}
        status = st.get("status") or ("connected" if c["key"] == "manual" else "not_configured")
        sy = sync[c["key"]]
        out.append({
            **c,
            "status": status,
            "needs_reauth": bool(st.get("needs_reauth")) or status == "needs_reauth",
            "last_sync_at": sy["last_success_at"],
            "last_error": sy["last_error"],
            # 手動入力には「同期」が無いので未反映の可能性は出さない
            "maybe_unreflected": sy["maybe_unreflected"] and status != "disabled" and c["key"] != "manual",
            "login_available": False,  # OAuthログインは保存方法の決定後に実装(ADR 0006)
            "note": st.get("note"),
        })
    return out


def update_connection(conn, actor, key: str, patch: dict, commit=True) -> dict:
    if key not in KNOWN_SOURCES:
        raise RepoError(f"未知の接続: {key}", "not_found")
    patch = {k: v for k, v in patch.items() if k in ("status", "needs_reauth", "note")}
    if not patch:
        raise RepoError("更新する項目がありません")
    if patch.get("status") and patch["status"] not in CONNECTION_STATUSES:
        raise RepoError("statusが不正です")
    cur = conn.execute("SELECT * FROM connections WHERE key=?", (key,)).fetchone()
    base = dict(cur) if cur else {"status": "connected" if key == "manual" else "not_configured",
                                  "needs_reauth": 0, "note": None}
    merged = {**base, **{k: (int(v) if k == "needs_reauth" else v) for k, v in patch.items()}}
    conn.execute("INSERT INTO connections(key,status,needs_reauth,note,updated_at) VALUES (?,?,?,?,?)"
                 " ON CONFLICT(key) DO UPDATE SET status=excluded.status, needs_reauth=excluded.needs_reauth,"
                 " note=excluded.note, updated_at=excluded.updated_at",
                 (key, merged["status"], merged["needs_reauth"], merged.get("note"), now_iso()))
    audit(conn, actor, "update", "connection", None, {"key": key, **{k: v for k, v in patch.items() if k != "note"}})
    if commit:
        conn.commit()
    return next(c for c in connections_view(conn) if c["key"] == key)
