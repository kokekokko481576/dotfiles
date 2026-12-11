"""口座連携の取り込み(マネーフォワードME同期・CSV取り込みの共通処理)。ADR 0016。

- 認証情報は扱わない。口座キー(例 "yucho")と明細・残高だけを受け取る。
- 金額の符号は統一: **支出・カード利用は負、収入・入金・返金は正**(カードも利用は負)。
- 冪等性: 明細は (source, source_id) で一意。再送・再取り込みは何も増やさない。
  source は "moneyforward" / "csv"。source_id は外部IDがあればそれ、無ければ内容のハッシュ+同一内容の連番。
- 二重計上の防止:
  * 口座側の「カード引落」と、カード側の「利用」は別物。口座側のカード引落・口座間の振替・カード返金は
    **支出として数えず** ignored_txns に残す(件数は結果に出す)。カード利用は利用日(committed)で数え、
    実際の引き落とし日(cashflow)に口座から出る扱い。
  * 別経路(MFとCSV、手入力)の同一取引は同じイベントに統合する(同額・同口座・同日、または近い日で店名一致)。
    同じ経路の別行は統合しない(同日に同額を2回買った場合を潰さない)。
  * 同額・近い日付だが店名が違うものは捨てずに確認待ち(needs_review)として数える(ADR 0005)。
- 呼び出し側が commit / rollback する(プレビューは全部実行してから rollback)。
"""
import hashlib
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta

import money
import money_repo as repo
import recurring_match

DUP_WINDOW_DAYS = repo.DUP_WINDOW_DAYS
MAX_TXNS = 5000
STALE_HOURS = repo.SYNC_STALE_HOURS
SOURCE_STALL_HOURS = 48  # 同期は成功しているのに取得元の更新時刻が止まっている=再認証切れの疑い
LINK_KINDS = ("bank", "card", "cash", "other")
_PAY_WORDS = ("カード", "クレジット", "エポス", "EPOS")
_NOT_PAY_WORDS = ("デビット", "DEBIT")


def _n(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").strip()


def looks_like_card_payment(title: str, card_names=()) -> bool:
    """口座側の出金が「クレジットカードの引き落とし」らしいか(店名からの推定。type で明示されていればそちらを優先)。"""
    t = _n(title).upper()
    if any(w in t for w in _NOT_PAY_WORDS):
        return False
    if any(w.upper() in t for w in _PAY_WORDS):
        return True
    return any(_n(c).upper() in t for c in card_names if len(_n(c)) >= 3)


def _ts(v) -> str | None:
    if v is None or v == "":
        return None
    return v.isoformat(timespec="seconds") if isinstance(v, datetime) else str(v)


# ---------------------------------------------------------------- 口座の対応付け

def _link(conn, source, key):
    r = conn.execute("SELECT * FROM account_links WHERE source=? AND ext_key=?", (source, key)).fetchone()
    return dict(r) if r else None


def resolve_accounts(conn, actor, source: str, specs: list[dict], create_missing=True) -> dict:
    """口座キー → {account, action: linked|existing|created}。既存の口座は絶対に上書きしない
    (作成時だけ締め日などを入れる)。名前が一致する既存口座があれば作らず対応付ける。"""
    out: dict = {}
    by_name = {_n(a["name"]): a for a in repo.list_accounts(conn)}
    for spec in sorted(specs, key=lambda s: s.get("kind") == "card"):  # 銀行→カード(引落口座を先に解決)
        key = spec["key"]
        lk = _link(conn, source, key)
        if lk:
            out[key] = {"account": repo._get(conn, "accounts", lk["account_id"]), "action": "existing"}
            continue
        acc = by_name.get(_n(spec["name"]))
        action = "linked"
        if acc is None:
            if not create_missing:
                raise repo.RepoError(f"口座キー {key} に対応する口座がありません")
            pay_id = None
            if spec["kind"] == "card" and spec.get("payment_account_key"):
                pk = spec["payment_account_key"]
                pay = out.get(pk) or ({"account": repo._get(conn, "accounts", _link(conn, source, pk)["account_id"])}
                                      if _link(conn, source, pk) else None)
                pay_id = pay["account"]["id"] if pay else None
            acc = repo.create_account(conn, actor, {
                "name": spec["name"], "kind": spec["kind"], "safety_level": 0,
                "closing_day": spec.get("closing_day"), "payment_day": spec.get("payment_day"),
                "payment_account_id": pay_id}, commit=False)
            by_name[_n(acc["name"])] = acc
            action = "created"
        conn.execute("INSERT INTO account_links(source,ext_key,account_id,created_at) VALUES (?,?,?,?)",
                     (source, key, acc["id"], repo.now_iso()))
        out[key] = {"account": acc, "action": action}
    return out


def touch_link(conn, source, key, ok: bool, source_updated_at=None, reauth=False, error=None):
    ts = repo.now_iso()
    st = "reauth" if reauth else ("ok" if ok else "error")
    conn.execute(
        "UPDATE account_links SET status=?, last_attempt_at=?, "
        "last_success_at=CASE WHEN ? THEN ? ELSE last_success_at END, "
        "source_updated_at=COALESCE(?, source_updated_at), last_error=? WHERE source=? AND ext_key=?",
        (st, ts, int(ok), ts, source_updated_at, (error or None) and str(error)[:200], source, key))


# ---------------------------------------------------------------- 明細1行の取り込み

def _seen(conn, source, sid):
    if conn.execute("SELECT 1 FROM event_sources WHERE source=? AND source_id=?", (source, sid)).fetchone():
        return True
    return bool(conn.execute("SELECT 1 FROM ignored_txns WHERE source=? AND source_id=?", (source, sid)).fetchone())


def assign_source_ids(rows: list[dict], scope: str) -> None:
    """外部IDが無い行に内容ハッシュ+連番を付ける(同じ内容の行が複数あっても区別でき、再送しても同じIDになる)。"""
    seen: Counter = Counter()
    for r in rows:
        if r.get("external_id"):
            r["source_id"] = f"{scope}:{r['external_id']}"[:200]
            continue
        base = f"{scope}|{r['date']}|{r['amount']}|{_n(r['title'])}|{r.get('balance', '')}"
        seen[base] += 1
        r["source_id"] = hashlib.sha1(base.encode()).hexdigest()[:20] + f":{seen[base]}"


def _end_of_next_month(d: date) -> date:
    y, m = money.add_months(d.year, d.month, 2)
    return money.clamp_day(y, m, 1) - timedelta(days=1)


def _find_match(conn, d: dict, source: str, is_card: bool):
    col = "card_account_id" if is_card else "account_id"
    q = (f"SELECT * FROM money_events WHERE kind=? AND status!='cancelled' AND amount=? AND {col}=?"
         + ("" if is_card else " AND card_account_id IS NULL"))
    day = money.to_date(d["committed_at"] if is_card else d["cashflow_at"])
    norm = money.normalize_merchant(d["title"])
    matches, near = [], []
    for e in repo._rows(conn.execute(q, (d["kind"], d["amount"], d[col]))):
        if conn.execute("SELECT 1 FROM event_sources WHERE event_id=? AND source=?", (e["id"], source)).fetchone():
            continue  # 同じ経路の別行は別取引(同日の同額2回を潰さない)
        diff = abs((money.to_date(e["committed_at"] or e["cashflow_at"]) - day).days)
        same_title = money.normalize_merchant(e["title"]) == norm
        if diff == 0:  # 同日・同額・同口座は店名が違っても同一とみなす(MFとCSVで表記が違うことがある)
            matches.append((0 if same_title else 1, e))
        elif diff <= DUP_WINDOW_DAYS:
            if same_title:
                matches.append((2, e))
            else:
                near.append(e)
    matches.sort(key=lambda t: (t[0], t[1]["id"]))
    return (matches[0][1] if matches else None), near


def ingest_row(conn, actor: str, source: str, acct: dict, r: dict, card_names=()) -> dict:
    """1明細を取り込む。戻り値 result: inserted / inserted_review / matched / duplicate / ignored。失敗は RepoError。"""
    sid = r["source_id"]
    if _seen(conn, source, sid):
        return {"result": "duplicate"}
    amt, title, typ = r["amount"], (r["title"] or "").strip() or "(摘要なし)", r.get("type")
    day: date = r["date"]
    if not isinstance(amt, int) or amt == 0:
        raise repo.RepoError("金額が0または整数ではありません")
    if (typ == "income" and amt < 0) or (typ == "expense" and amt > 0):
        raise repo.RepoError("type と金額の符号が一致しません")
    is_card = acct["kind"] == "card"
    reason = None
    if typ == "transfer":
        reason = "transfer"
    elif typ == "card_payment":
        reason = "card_payment"
    elif is_card and amt > 0:
        reason = "card_payment" if looks_like_card_payment(title) and "返金" not in title else "refund"
    elif not is_card and amt < 0 and typ in (None, "expense") and looks_like_card_payment(title, card_names):
        reason = "card_payment"
    if reason:
        conn.execute("INSERT INTO ignored_txns(source,source_id,account_id,txn_date,amount,title,reason,created_at)"
                     " VALUES (?,?,?,?,?,?,?,?)", (source, sid, acct["id"], day.isoformat(), amt, title[:120], reason,
                                                    repo.now_iso()))
        return {"result": "ignored", "reason": reason}

    note = None
    if is_card:
        pay_id = acct.get("payment_account_id")
        if not pay_id:
            raise repo.RepoError(f"カード「{acct['name']}」の引き落とし口座が未設定です(PCの口座登録で設定してください)")
        if r.get("payment_date"):
            cf = r["payment_date"]
        elif acct.get("closing_day") and acct.get("payment_day"):
            cf = money.card_cashflow_date(acct["closing_day"], acct["payment_day"], day, acct["payment_month_offset"])
        else:
            cf = _end_of_next_month(day)
            note = "カードの締め日・引落日が未設定のため、引き落とし日を翌月末に仮置き(設定後に確認)"
        d = {"kind": "expense", "status": "committed", "title": title[:120], "amount": -amt,
             "account_id": pay_id, "card_account_id": acct["id"], "committed_at": day, "cashflow_at": cf}
    else:
        d = {"kind": "expense" if amt < 0 else "income", "status": "settled", "title": title[:120],
             "amount": abs(amt), "account_id": acct["id"], "cashflow_at": day,
             "committed_at": day if amt < 0 else None}
    exact, near = _find_match(conn, d, source, is_card)
    if exact:
        conn.execute("INSERT INTO event_sources(event_id, source, source_id, seen_at) VALUES (?,?,?,?)",
                     (exact["id"], source, sid, repo.now_iso()))
        if exact["status"] == "planned":  # 予定が実績になった
            conn.execute("UPDATE money_events SET status=?, updated_at=? WHERE id=?",
                         (d["status"], repo.now_iso(), exact["id"]))
        repo.audit(conn, actor, "match", "money_event", exact["id"], {"source": source})
        return {"result": "matched", "event_id": exact["id"]}
    if near:
        d["needs_review"] = 1
        note = "同額・近い日付の既存イベント #" + ",".join(str(e["id"]) for e in near) + " と重複の可能性(店名が不一致)"
    if note:
        d["needs_review"], d["review_note"] = 1, note
    ev = repo.create_event(conn, actor, d, source=source, source_id=sid, commit=False)
    rm = recurring_match.match_event(conn, actor, ev["id"])  # 定期の予測を実績に置き換える(曖昧なら確認待ち)
    return {"result": "inserted_review" if d.get("needs_review") else "inserted", "event_id": ev["id"],
            "recurring": rm["result"]}


def ingest_rows(conn, actor: str, source: str, acct: dict, rows: list[dict]) -> dict:
    """行ごとにセーブポイントを切り、1行の失敗が他の行を巻き込まないようにする。"""
    card_names = [a["name"] for a in repo.list_accounts(conn) if a["kind"] == "card"]
    counts: Counter = Counter()
    ignored: Counter = Counter()
    failures, samples = [], []
    for r in rows:
        conn.execute("SAVEPOINT row_ingest")
        try:
            res = ingest_row(conn, actor, source, acct, r, card_names)
            conn.execute("RELEASE row_ingest")
        except (repo.RepoError, KeyError, ValueError) as e:
            conn.execute("ROLLBACK TO row_ingest")
            conn.execute("RELEASE row_ingest")
            counts["failed"] += 1
            failures.append({"ref": r.get("ref"), "reason": str(e)[:200]})
            continue
        counts[res["result"]] += 1
        if res.get("recurring") in ("linked", "review"):
            counts["recurring_" + res["recurring"]] += 1
        if res["result"] == "ignored":
            ignored[res["reason"]] += 1
        if res["result"] in ("matched", "inserted_review") and len(samples) < 30:
            samples.append({"ref": r.get("ref"), "date": r["date"].isoformat(), "amount": r["amount"],
                            "title": r["title"], "result": res["result"], "event_id": res.get("event_id")})
    return {"inserted": counts["inserted"], "inserted_review": counts["inserted_review"], "matched": counts["matched"],
            "duplicate": counts["duplicate"], "recurring_linked": counts["recurring_linked"],
            "recurring_review": counts["recurring_review"], "ignored": dict(ignored), "ignored_total": sum(ignored.values()),
            "failed": counts["failed"], "failures": failures[:50], "samples": samples}


# ---------------------------------------------------------------- マネーフォワードME同期

def _d(v, label) -> date:
    try:
        return money.to_date(v)
    except Exception:
        raise repo.RepoError(f"{label}が日付として読めません: {v!r}")


def ingest_moneyforward(conn, actor: str, payload: dict, dry_run=False, now: datetime | None = None) -> dict:
    """Muse が MF から読んだ残高・明細を取り込む。1リクエスト=1トランザクション(dry_run は最後に rollback)。"""
    source = "moneyforward"
    now = now or datetime.now()
    if len(payload.get("transactions", [])) > MAX_TXNS:
        raise repo.RepoError(f"明細が多すぎます(1回{MAX_TXNS}件まで。分割して送ってください)")
    if not conn.in_transaction:
        conn.execute("BEGIN")
    try:
        specs = payload.get("accounts", [])
        res = resolve_accounts(conn, actor, source, specs, payload.get("create_missing", True))
        for key in {t["account_key"] for t in payload.get("transactions", [])} | \
                {b["account_key"] for b in payload.get("balances", [])}:
            if key not in res:  # accounts に無くても対応付け済みなら使える
                lk = _link(conn, source, key)
                if not lk:
                    raise repo.RepoError(f"accounts に無い口座キーです: {key}(accounts[] に name/kind を入れて送ってください)")
                res[key] = {"account": repo._get(conn, "accounts", lk["account_id"]), "action": "existing"}
        reauth = {s["key"] for s in specs if s.get("reauth_required")}
        upd = {s["key"]: _ts(s.get("source_updated_at")) for s in specs}

        snap = Counter()
        failures = []
        for b in payload.get("balances", []):
            acc = res[b["account_key"]]["account"]
            try:
                if acc["kind"] == "card":
                    raise repo.RepoError("カードには残高スナップショットを登録できません")
                if b["account_key"] in reauth:
                    snap["skipped_reauth"] += 1
                    continue  # 再認証待ちの口座の残高は古い可能性が高く、新しい残高として記録しない
                as_of = _d(b["as_of"], "as_of")
                if as_of > now.date():
                    raise repo.RepoError("as_of が未来日です")
                su = upd.get(b["account_key"])
                if su and as_of > money.to_date(su[:10]):
                    raise repo.RepoError("as_of が取得元の更新日より新しいです(残高の有効日を送ってください)")
                same = conn.execute("SELECT 1 FROM balance_snapshots WHERE account_id=? AND as_of=? AND amount=?",
                                    (acc["id"], as_of.isoformat(), int(b["amount"]))).fetchone()
                if same:
                    snap["skipped_same"] += 1
                else:
                    repo.add_snapshot(conn, actor, acc["id"], as_of, int(b["amount"]), source=source, commit=False)
                    snap["inserted"] += 1
            except repo.RepoError as e:
                snap["failed"] += 1
                failures.append({"ref": f"balance:{b['account_key']}", "reason": str(e)})

        by_acct: dict[str, list] = {}
        for i, t in enumerate(payload.get("transactions", [])):
            try:
                row = {"date": _d(t["date"], "date"), "amount": int(t["amount"]), "title": t.get("title", ""),
                       "type": t.get("type"), "external_id": t.get("external_id"), "ref": f"txn[{i}]",
                       "payment_date": _d(t["payment_date"], "payment_date") if t.get("payment_date") else None}
            except (repo.RepoError, ValueError, TypeError) as e:
                failures.append({"ref": f"txn[{i}]", "reason": str(e)})
                continue
            by_acct.setdefault(t["account_key"], []).append(row)
        tx = {"inserted": 0, "inserted_review": 0, "matched": 0, "duplicate": 0, "failed": 0, "recurring_linked": 0,
              "recurring_review": 0, "ignored": {},
              "ignored_total": 0, "samples": []}
        for key, rows in by_acct.items():
            acc = res[key]["account"]
            assign_source_ids(rows, f"{key}")
            r = ingest_rows(conn, actor, source, acc, rows)
            for k in ("inserted", "inserted_review", "matched", "duplicate", "failed", "ignored_total",
                      "recurring_linked", "recurring_review"):
                tx[k] += r[k]
            for k, v in r["ignored"].items():
                tx["ignored"][k] = tx["ignored"].get(k, 0) + v
            tx["samples"] += r["samples"]
            failures += r["failures"]

        for key in res:
            if key in {s["key"] for s in specs}:
                touch_link(conn, source, key, ok=True, source_updated_at=upd.get(key), reauth=key in reauth)
        any_reauth = bool(reauth)
        all_reauth = bool(specs) and len(reauth) == len(specs)
        repo.record_sync(conn, actor, source, True, commit=False)
        repo.update_connection(conn, actor, source, {"status": "needs_reauth" if all_reauth else "connected",
                                                       "needs_reauth": any_reauth}, commit=False)
        out = {"ok": True, "dry_run": dry_run, "received_at": now.isoformat(timespec="seconds"),
               "accounts": [{"key": k, "account_id": v["account"]["id"], "name": v["account"]["name"],
                             "kind": v["account"]["kind"], "action": v["action"]} for k, v in res.items()],
               "snapshots": dict(snap), "transactions": tx, "failures": failures[:50],
               "reauth_required": sorted(reauth)}
    except Exception:
        conn.rollback()
        raise
    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    return out


def record_failure(conn, actor: str, source: str, error: str | None, needs_reauth: bool, accounts: list[dict]) -> dict:
    """同期失敗の記録。データは更新せず、最終成功時刻はそのまま(=古いデータを最新と見せない)。"""
    repo.record_sync(conn, actor, source, False, error, commit=False)
    for a in accounts:
        touch_link(conn, source, a["key"], ok=False, reauth=bool(a.get("reauth_required")), error=a.get("error") or error)
    if source in repo.KNOWN_SOURCES:
        repo.update_connection(conn, actor, source,
                               {"status": "needs_reauth" if needs_reauth else "error", "needs_reauth": needs_reauth},
                               commit=False)
    conn.commit()
    return repo.sync_view(conn)[source]


# ---------------------------------------------------------------- 口座ごとの鮮度(接続画面・お金画面用)

def sources_view(conn, now: datetime | None = None) -> dict:
    """口座ごとの残高基準日と同期状態。古い・再認証が必要そうな口座を見分ける。"""
    now = now or datetime.now()
    accounts = repo.list_accounts(conn)
    snaps = {}
    for s in repo.list_snapshots(conn):
        snaps[s["account_id"]] = s
    links: dict[int, list] = {}
    for r in conn.execute("SELECT * FROM account_links ORDER BY source, ext_key"):
        links.setdefault(r["account_id"], []).append(dict(r))
    ign = {r[0]: r[1] for r in conn.execute("SELECT account_id, COUNT(*) FROM ignored_txns GROUP BY account_id")}
    review = {r[0]: r[1] for r in conn.execute(
        "SELECT COALESCE(card_account_id, account_id), COUNT(*) FROM money_events WHERE needs_review=1 "
        "AND status!='cancelled' GROUP BY 1")}
    out = []
    for a in accounts:
        if not a.get("active", 1):
            continue
        sn = snaps.get(a["id"])
        ls = []
        reasons = []
        for l in links.get(a["id"], []):
            ok_at = datetime.fromisoformat(l["last_success_at"]) if l["last_success_at"] else None
            su = datetime.fromisoformat(l["source_updated_at"]) if l["source_updated_at"] else None
            stale = ok_at is None or now - ok_at > timedelta(hours=STALE_HOURS) or l["status"] == "error"
            stalled = su is not None and now - su > timedelta(hours=SOURCE_STALL_HOURS)
            reauth = l["status"] == "reauth" or (stalled and not stale)
            if l["status"] == "reauth":
                reasons.append("再認証が必要(取得元から通知あり)")
            elif stalled and not stale:
                reasons.append("取得元の更新が止まっています(再認証切れの可能性)")
            if stale:
                reasons.append("同期が古い・失敗しています(最新として扱えません)")
            ls.append({"source": l["source"], "key": l["ext_key"], "status": l["status"],
                       "last_success_at": l["last_success_at"], "source_updated_at": l["source_updated_at"],
                       "last_error": l["last_error"], "stale": stale, "reauth_suspected": reauth})
        out.append({"account_id": a["id"], "name": a["name"], "kind": a["kind"],
                    "snapshot_as_of": sn["as_of"] if sn else None, "snapshot_source": sn["source"] if sn else None,
                    "snapshot_age_days": (now.date() - money.to_date(sn["as_of"])).days if sn else None,
                    "links": ls, "stale": any(l["stale"] for l in ls), "reauth_suspected": any(l["reauth_suspected"] for l in ls),
                    "reasons": reasons, "ignored_count": ign.get(a["id"], 0), "review_count": review.get(a["id"], 0)})
    flagged = [x for x in out if x["stale"] or x["reauth_suspected"]]
    return {"accounts": out, "needs_attention": bool(flagged),
            "summary": [f"{x['name']}: " + " / ".join(dict.fromkeys(x["reasons"])) for x in flagged],
            "sync": {k: v for k, v in repo.sync_view(conn, now).items() if k in ("moneyforward", "csv_import")}}
