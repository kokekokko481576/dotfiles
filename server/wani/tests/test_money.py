"""金銭ドメインのテスト。金額・口座名は全て架空のテスト値(実データは使わない)。"""
from datetime import date

import pytest

import money
import money_repo as repo

D = date.fromisoformat
ACTOR = "test"


def setup_accounts(conn, bank_amount=100_000, as_of="2026-12-01"):
    bank = repo.create_account(conn, ACTOR, {"name": "テスト銀行", "kind": "bank", "safety_level": 20_000})
    card = repo.create_account(conn, ACTOR, {"name": "テストカード", "kind": "card", "closing_day": 15,
                                             "payment_day": 10, "payment_account_id": bank["id"]})
    sub = repo.create_account(conn, ACTOR, {"name": "テスト銀行2", "kind": "bank"})
    repo.add_snapshot(conn, ACTOR, bank["id"], D(as_of), bank_amount)
    repo.add_snapshot(conn, ACTOR, sub["id"], D(as_of), 50_000)
    return bank, card, sub


def state(conn):
    return repo.list_accounts(conn), repo.list_snapshots(conn), repo.list_events(conn), repo.list_recurring(conn)


def test_conservative_deducts_committed_card_purchase_once(conn):
    bank, card, _ = setup_accounts(conn)
    # 12/05 にカード購入(締め15日 → 12月締め → 翌月10日に引き落とし)
    ev = repo.create_event(conn, ACTOR, {"kind": "expense", "status": "committed", "title": "購入A",
                                         "amount": 30_000, "card_account_id": card["id"],
                                         "committed_at": "2026-12-05"})
    assert ev["cashflow_at"] == "2027-01-10"
    assert ev["account_id"] == bank["id"]
    acc, snaps, evs, rec = state(conn)
    c = money.conservative_balance(acc, snaps, evs, D("2026-12-10"))
    assert c["actual_total"] == 150_000
    assert c["conservative_total"] == 120_000  # 購入時点で1回だけ引く
    assert c["deducted_event_ids"] == [ev["id"]]
    # 予測側: 購入日(12/05)には動かず、引き落とし日(1/10)に1回だけ動く(二重計上しない)
    f = money.forecast(acc, snaps, evs, rec, D("2026-12-10"), D("2027-01-31"))
    by = {p["date"]: p["total"] for p in f["points"]}
    assert by["2026-12-10"] == 150_000
    assert by["2027-01-09"] == 150_000
    assert by["2027-01-10"] == 120_000
    assert by["2027-01-31"] == 120_000


def test_conservative_excludes_future_income_planned_recurring_and_reimbursement(conn):
    bank, _, _ = setup_accounts(conn)
    repo.create_event(conn, ACTOR, {"kind": "income", "status": "planned", "title": "仕送り予定",
                                    "amount": 80_000, "account_id": bank["id"], "cashflow_at": "2026-12-25"})
    repo.create_event(conn, ACTOR, {"kind": "reimbursement", "status": "committed", "title": "立替見込み",
                                    "amount": 5_000, "account_id": bank["id"], "cashflow_at": "2026-12-20"})
    repo.create_event(conn, ACTOR, {"kind": "expense", "status": "planned", "title": "計画支出",
                                    "amount": 9_000, "account_id": bank["id"], "cashflow_at": "2026-12-15"})
    repo.create_recurring(conn, ACTOR, {"title": "家賃", "kind": "expense", "cost_class": "fixed",
                                        "amount": 50_000, "account_id": bank["id"], "day_of_month": 27,
                                        "start_date": "2026-01-01"})
    acc, snaps, evs, rec = state(conn)
    c = money.conservative_balance(acc, snaps, evs, D("2026-12-10"))
    assert c["conservative_total"] == c["actual_total"] == 150_000


def test_received_income_counts_but_not_double_when_in_snapshot(conn):
    bank, _, _ = setup_accounts(conn, as_of="2026-12-01")
    # スナップショット(12/01)より前の入金は実残高に入っている → 数えない
    repo.create_event(conn, ACTOR, {"kind": "income", "status": "settled", "title": "給料(済)",
                                    "amount": 10_000, "account_id": bank["id"], "cashflow_at": "2026-11-25"})
    # スナップショット後の入金済みは数える
    repo.create_event(conn, ACTOR, {"kind": "income", "status": "settled", "title": "仕送り(済)",
                                    "amount": 7_000, "account_id": bank["id"], "cashflow_at": "2026-12-03"})
    acc, snaps, evs, _ = state(conn)
    c = money.conservative_balance(acc, snaps, evs, D("2026-12-10"))
    assert c["conservative_total"] == 150_000 + 7_000


def test_transfer_between_own_accounts_is_not_income_or_expense(conn):
    bank, _, sub = setup_accounts(conn)
    repo.create_event(conn, ACTOR, {"kind": "transfer", "status": "committed", "title": "口座間",
                                    "from_account_id": bank["id"], "to_account_id": sub["id"],
                                    "amount": 40_000, "cashflow_at": "2026-12-12"})
    acc, snaps, evs, rec = state(conn)
    c = money.conservative_balance(acc, snaps, evs, D("2026-12-10"))
    assert c["conservative_total"] == 150_000 and c["deducted_event_ids"] == []
    f = money.forecast(acc, snaps, evs, rec, D("2026-12-10"), D("2026-12-20"))
    last = f["points"][-1]
    assert last["total"] == 150_000  # 合計は変わらない
    assert last["accounts"][bank["id"]] == 60_000 and last["accounts"][sub["id"]] == 90_000
    assert all(e["kind"] == "transfer" for e in f["events"])


def test_transfer_validation(conn):
    bank, card, _ = setup_accounts(conn)
    with pytest.raises(repo.RepoError):
        repo.create_event(conn, ACTOR, {"kind": "transfer", "status": "committed", "title": "x", "amount": 1,
                                        "from_account_id": bank["id"], "to_account_id": bank["id"],
                                        "cashflow_at": "2026-12-12"})
    with pytest.raises(repo.RepoError):
        repo.create_event(conn, ACTOR, {"kind": "transfer", "status": "committed", "title": "x", "amount": 1,
                                        "from_account_id": bank["id"], "to_account_id": card["id"],
                                        "cashflow_at": "2026-12-12"})


def test_recurring_fixed_only_in_forecast_and_others_rejected(conn):
    bank, _, _ = setup_accounts(conn)
    repo.create_recurring(conn, ACTOR, {"title": "家賃", "kind": "expense", "cost_class": "fixed",
                                        "amount": 50_000, "account_id": bank["id"], "day_of_month": 27,
                                        "start_date": "2026-01-01"})
    repo.create_recurring(conn, ACTOR, {"title": "サブスク", "kind": "expense", "cost_class": "fixed",
                                        "amount": 1_000, "account_id": bank["id"], "day_of_month": 31,
                                        "start_date": "2026-01-01"})
    # 金額が変動するもの(準固定費・見込み値)も、変動費(食費)も、定期イベントには登録できない
    for bad in ({"cost_class": "semi_fixed"}, {"cost_class": "variable"},
                {"cost_class": "fixed", "amount_is_estimate": True}):
        with pytest.raises(repo.RepoError, match="固定"):
            repo.create_recurring(conn, ACTOR, {"title": "散髪/食費", "kind": "expense", "amount": 4_000,
                                                "account_id": bank["id"], "day_of_month": 5,
                                                "start_date": "2026-01-01", **bad})
    rec_id = repo.list_recurring(conn)[0]["id"]
    with pytest.raises(repo.RepoError):
        repo.update_recurring(conn, ACTOR, rec_id, {"amount_is_estimate": True})
    acc, snaps, evs, rec = state(conn)
    assert [r["title"] for r in rec] == ["家賃", "サブスク"]
    f = money.forecast(acc, snaps, evs, rec, D("2026-12-10"), D("2027-01-31"))
    titles = [(e["date"], e["title"]) for e in f["events"]]
    assert ("2026-12-27", "家賃") in titles and ("2026-12-31", "サブスク") in titles
    assert ("2027-01-31", "サブスク") in titles  # 月末丸め(31日)
    off = money.forecast(acc, snaps, evs, rec, D("2026-12-10"), D("2027-01-31"),
                         money.ForecastOptions(include_recurring=False))
    assert off["events"] == [] and off["points"][-1]["total"] == 150_000


def test_recurring_replaced_by_confirmed_event_no_double_count(conn):
    bank, _, _ = setup_accounts(conn)
    rec = repo.create_recurring(conn, ACTOR, {"title": "家賃", "kind": "expense", "cost_class": "fixed",
                                              "amount": 50_000, "account_id": bank["id"], "day_of_month": 27,
                                              "start_date": "2026-01-01"})
    acc, snaps, evs, recs = state(conn)
    f0 = money.forecast(acc, snaps, evs, recs, D("2026-12-10"), D("2026-12-31"))
    assert f0["points"][-1]["total"] == 100_000 and len(f0["events"]) == 1

    # 実際の請求が確定(金額が予測と違っても、確定側を採用して予測は消える)
    ev = repo.create_event(conn, ACTOR, {"kind": "expense", "status": "committed", "title": "家賃12月",
                                         "amount": 52_000, "account_id": bank["id"], "committed_at": "2026-12-08",
                                         "cashflow_at": "2026-12-27", "recurring_id": rec["id"]})
    assert ev["recurring_period"] == "2026-12"
    acc, snaps, evs, recs = state(conn)
    f1 = money.forecast(acc, snaps, evs, recs, D("2026-12-10"), D("2026-12-31"))
    assert f1["points"][-1]["total"] == 150_000 - 52_000  # 50,000+52,000 の二重計上にならない
    assert [e["source"] for e in f1["events"]] == ["event"]
    # 翌月分の予測はそのまま残る
    f2 = money.forecast(acc, snaps, evs, recs, D("2026-12-10"), D("2027-01-31"))
    assert [(e["date"], e["source"]) for e in f2["events"]] == [("2026-12-27", "event"), ("2027-01-27", "recurring")]
    # 同じ回に確定イベントをもう1つ作ろうとするとDBが拒否する
    with pytest.raises(repo.RepoError) as ei:
        repo.create_event(conn, ACTOR, {"kind": "expense", "status": "committed", "title": "家賃12月(重複)",
                                        "amount": 52_000, "account_id": bank["id"], "committed_at": "2026-12-08",
                                        "cashflow_at": "2026-12-27", "recurring_id": rec["id"]})
    assert ei.value.code == "conflict"


def test_forecast_min_balance_date_and_safety_and_toggles(conn):
    bank, _, sub = setup_accounts(conn, bank_amount=60_000)  # 合計110,000
    repo.create_event(conn, ACTOR, {"kind": "expense", "status": "committed", "title": "大きな支出",
                                    "amount": 70_000, "account_id": bank["id"], "committed_at": "2026-12-08",
                                    "cashflow_at": "2026-12-15"})
    repo.create_event(conn, ACTOR, {"kind": "income", "status": "committed", "title": "仕送り",
                                    "amount": 80_000, "account_id": bank["id"], "cashflow_at": "2026-12-20"})
    repo.create_event(conn, ACTOR, {"kind": "reimbursement", "status": "planned", "title": "立替",
                                    "amount": 3_000, "account_id": bank["id"], "cashflow_at": "2026-12-22"})
    acc, snaps, evs, rec = state(conn)
    f = money.forecast(acc, snaps, evs, rec, D("2026-12-10"), D("2026-12-31"))
    assert f["min_balance"] == {"total": 40_000, "date": "2026-12-15"}
    assert f["points"][-1]["total"] == 40_000 + 80_000  # 立替は既定では含めない
    assert f["first_negative_date"] is None
    # 口座別: 銀行は -10,000 まで下がり安全水準(20,000)を割る
    assert [b["name"] for b in f["below_safety"]] == ["テスト銀行"]
    assert f["below_safety"][0]["min_balance"] == -10_000 and f["below_safety"][0]["date"] == "2026-12-15"
    # トグル
    no_inc = money.forecast(acc, snaps, evs, rec, D("2026-12-10"), D("2026-12-31"),
                            money.ForecastOptions(include_income=False))
    assert no_inc["points"][-1]["total"] == 40_000
    with_re = money.forecast(acc, snaps, evs, rec, D("2026-12-10"), D("2026-12-31"),
                             money.ForecastOptions(include_reimbursement=True))
    assert with_re["points"][-1]["total"] == 123_000


def test_forecast_ignores_events_already_in_snapshot(conn):
    bank, _, _ = setup_accounts(conn, as_of="2026-12-10")
    repo.create_event(conn, ACTOR, {"kind": "expense", "status": "committed", "title": "済み",
                                    "amount": 9_999, "account_id": bank["id"], "committed_at": "2026-12-09",
                                    "cashflow_at": "2026-12-10"})  # as_of当日 = 反映済み
    acc, snaps, evs, rec = state(conn)
    f = money.forecast(acc, snaps, evs, rec, D("2026-12-10"), D("2026-12-12"))
    assert f["points"][0]["total"] == 150_000


def test_card_cashflow_date_rules():
    f = money.card_cashflow_date
    assert f(15, 10, D("2026-12-15")) == D("2027-01-10")   # 締め日当日は当月締め
    assert f(15, 10, D("2026-12-16")) == D("2027-02-10")   # 超えたら翌月締め
    assert f(31, 27, D("2026-12-31")) == D("2027-01-27")   # 月末締め
    assert f(15, 31, D("2026-01-01"), 1) == D("2026-02-28")  # 月末超えは丸める


def test_import_idempotent_cross_source_dedup_and_review(conn):
    bank, card, _ = setup_accounts(conn)
    base = {"kind": "expense", "status": "committed", "title": "ショップＡ", "amount": 1_200,
            "card_account_id": card["id"], "committed_at": "2026-12-05"}
    r1 = repo.import_event(conn, ACTOR, "epos_mail", "msg-1", base)
    assert r1["result"] == "inserted"
    # 同じ経路の再取り込みは何もしない
    assert repo.import_event(conn, ACTOR, "epos_mail", "msg-1", base)["result"] == "duplicate_same_source"
    # 別経路で同じ購入(店名は全角/半角・空白違い、日付1日ずれ)→ 同一購入として紐づく
    r2 = repo.import_event(conn, ACTOR, "csv_import", "row-9",
                           {**base, "title": "ｼｮｯﾌﾟ A ", "committed_at": "2026-12-06"})
    assert r2 == {"result": "matched", "event_id": r1["event_id"]}
    assert len(repo.list_events(conn)) == 1
    n = conn.execute("SELECT COUNT(*) FROM event_sources WHERE event_id=?", (r1["event_id"],)).fetchone()[0]
    assert n == 2
    # 同額・近い日付だが店名が違う → 捨てずに確認待ちで残す(数える=保守側)
    r3 = repo.import_event(conn, ACTOR, "yucho_notice", "n-3", {**base, "title": "別の店"})
    assert r3["result"] == "inserted_review"
    ev = repo.get_event(conn, r3["event_id"])
    assert ev["needs_review"] == 1 and str(r1["event_id"]) in ev["review_note"]
    # 別カード・別金額は重複扱いにしない
    r4 = repo.import_event(conn, ACTOR, "epos_mail", "msg-4", {**base, "amount": 1_201})
    assert r4["result"] == "inserted"


def test_sync_state_shows_last_success_and_stale(conn):
    v = repo.sync_view(conn)
    assert v["gmail_notice"]["status"] == "never" and v["gmail_notice"]["maybe_unreflected"] is True
    repo.record_sync(conn, ACTOR, "gmail_notice", True)
    assert repo.sync_view(conn)["gmail_notice"]["maybe_unreflected"] is False
    repo.record_sync(conn, ACTOR, "gmail_notice", False, "timeout")
    v = repo.sync_view(conn)["gmail_notice"]
    assert v["status"] == "error" and v["last_success_at"] and v["maybe_unreflected"] is True  # 最終成功時刻は残る


def test_audit_log_written_without_amounts_for_snapshots(conn):
    bank, _, _ = setup_accounts(conn, bank_amount=123_456)
    log = repo.list_audit(conn)
    assert any(a["entity"] == "balance_snapshot" for a in log)
    assert not any("123456" in (a["detail"] or "") for a in log)


def test_migration_idempotent_and_db_path_env(tmp_path, monkeypatch):
    import db
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "sub" / "x.db"))
    c = db.connect()
    assert db.migrate(c) == 4 and db.migrate(c) == 4  # 再実行しても壊れない
    assert (tmp_path / "sub" / "x.db").exists()
    c.close()


def test_connection_can_be_closed_from_another_thread(tmp_path, monkeypatch):
    """FastAPIの依存関係(生成と後始末)は別スレッドで動くことがある。実機で発覚した不具合の回帰テスト。"""
    import threading
    import db
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "thr.db"))
    c = db.connect()
    errors = []

    def close_it():
        try:
            c.execute("SELECT 1").fetchone()
            c.close()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    th = threading.Thread(target=close_it)
    th.start(); th.join()
    assert errors == []


def test_safety_level_is_optional_default_zero(conn):
    a = repo.create_account(conn, ACTOR, {"name": "安全水準なし", "kind": "bank"})
    assert a["safety_level"] == 0
    repo.add_snapshot(conn, ACTOR, a["id"], D("2026-12-01"), 30_000)
    acc, snaps, evs, rec = state(conn)
    base = money.base_state(acc, snaps)
    assert base[a["id"]]["safety_level"] == 0
    f = money.forecast(acc, snaps, evs, rec, D("2026-12-01"), D("2026-12-20"))
    assert f["below_safety"] == []  # 水準0円で、マイナスにならなければ警告なし
    repo.create_event(conn, ACTOR, {"kind": "expense", "status": "committed", "title": "大きな支出",
                                    "amount": 31_000, "account_id": a["id"], "committed_at": "2026-12-05",
                                    "cashflow_at": "2026-12-10"})
    acc, snaps, evs, rec = state(conn)
    f = money.forecast(acc, snaps, evs, rec, D("2026-12-01"), D("2026-12-20"))
    assert [b["min_balance"] for b in f["below_safety"]] == [-1_000]  # 0円(=口座がマイナス)を割る
    # 既存DBでNULLだった安全水準は0として扱う
    assert money.base_state([{**acc[0], "safety_level": None}], snaps)[a["id"]]["safety_level"] == 0


def test_connections_list_and_state_without_credentials(conn):
    v = {c["key"]: c for c in repo.connections_view(conn)}
    assert set(v) == {"gmail_notice", "moneyforward", "csv_import", "muse_sync", "manual"}
    g = v["gmail_notice"]
    assert g["status"] == "not_configured" and g["auth"] == "oauth" and g["login_available"] is False
    assert g["last_sync_at"] is None and g["needs_reauth"] is False and g["import_method"]
    assert v["manual"]["status"] == "connected"
    assert v["manual"]["maybe_unreflected"] is False  # 手動は同期が無い
    # 状態の更新と最終同期の反映
    repo.record_sync(conn, ACTOR, "muse_sync", True)
    out = repo.update_connection(conn, ACTOR, "gmail_notice", {"status": "needs_reauth", "note": "再ログイン待ち"})
    assert out["status"] == "needs_reauth" and out["needs_reauth"] is True and out["note"] == "再ログイン待ち"
    v = {c["key"]: c for c in repo.connections_view(conn)}
    assert v["muse_sync"]["last_sync_at"] and v["muse_sync"]["maybe_unreflected"] is False
    with pytest.raises(repo.RepoError) as ei:
        repo.update_connection(conn, ACTOR, "unknown", {"status": "connected"})
    assert ei.value.code == "not_found"
    # 認証情報用の列・項目は存在しない
    cols = {r[1] for r in conn.execute("PRAGMA table_info(connections)")}
    assert cols == {"key", "status", "needs_reauth", "note", "updated_at"}
