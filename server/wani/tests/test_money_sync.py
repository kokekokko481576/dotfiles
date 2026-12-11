"""口座連携(MF同期受け口・CSV取り込み)のテスト。口座名・金額・店名はすべて架空。ADR 0016。"""
import base64
from datetime import date, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import csv_import
import db
import money
import money_ingest as ing
import money_repo as repo

H = {"X-Wani-Actor": "muse"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "s.db"))
    import money_api
    app = FastAPI()
    app.include_router(money_api.router)
    return TestClient(app)


def accts(card_days=True):
    card = {"key": "cardA", "name": "テストカードA", "kind": "card", "payment_account_key": "bankA"}
    if card_days:
        card.update(closing_day=15, payment_day=10)
    return [{"key": "bankA", "name": "テスト銀行A", "kind": "bank"}, card]


def mf(client, body, dry=False):
    return client.post("/api/money/ingest/moneyforward" + ("?dry_run=true" if dry else ""), json=body, headers=H)


BASE = {
    "accounts": accts(),
    "balances": [{"account_key": "bankA", "as_of": "2026-12-10", "amount": 100000}],
    "transactions": [
        {"account_key": "cardA", "date": "2026-12-05", "amount": -3000, "title": "テスト書店"},
        {"account_key": "bankA", "date": "2026-12-08", "amount": -1200, "title": "テスト食堂"},
        {"account_key": "bankA", "date": "2026-12-09", "amount": 50000, "title": "テスト仕送り"},
        {"account_key": "bankA", "date": "2026-12-10", "amount": -20000, "title": "ｶｰﾄﾞﾋﾞﾙ ﾃｽﾄｶｰﾄﾞ"},
        {"account_key": "bankA", "date": "2026-12-10", "amount": -7000, "title": "口座移動", "type": "transfer"},
    ],
}


def test_first_sync_creates_links_and_is_idempotent(client):
    r = mf(client, BASE).json()
    assert r["ok"] and {a["action"] for a in r["accounts"]} == {"created"}
    assert r["snapshots"] == {"inserted": 1}
    t = r["transactions"]
    assert (t["inserted"], t["failed"], t["ignored_total"]) == (3, 0, 2)
    assert t["ignored"] == {"card_payment": 1, "transfer": 1}
    # 再送しても何も増えない(口座も作り直さない)
    r2 = mf(client, BASE).json()
    assert {a["action"] for a in r2["accounts"]} == {"existing"}
    assert r2["snapshots"] == {"skipped_same": 1}
    t2 = r2["transactions"]
    assert (t2["inserted"], t2["duplicate"], t2["ignored_total"]) == (0, 5, 0)
    assert len(client.get("/api/money/accounts").json()["accounts"]) == 2
    assert len(client.get("/api/money/events").json()["events"]) == 3
    ev = client.get("/api/money/events").json()["events"]
    card_ev = next(e for e in ev if e["title"] == "テスト書店")
    assert card_ev["card_account_id"] and card_ev["status"] == "committed" and card_ev["cashflow_at"] == "2027-01-10"
    assert not card_ev["needs_review"]


def test_card_payment_and_transfer_are_not_counted_as_expense(client):
    mf(client, BASE)
    c = client.get("/api/money/conservative", params={"today": "2026-12-11"}).json()
    # 残高10万 − カード利用3,000(未引落) だけ。2,0000のカード引落と振替7,000・食堂/仕送り(基準日以前)は数えない
    assert c["actual_total"] == 100000 and c["conservative_total"] == 97000
    assert sum(1 for _ in client.get("/api/money/events").json()["events"] if _["kind"] == "transfer") == 0


def test_existing_account_by_name_is_linked_not_duplicated_or_overwritten(client):
    a = client.post("/api/money/accounts", json={"name": "テスト銀行A", "kind": "bank", "safety_level": 5000}).json()
    r = mf(client, {"accounts": [{"key": "bankA", "name": "テスト銀行A", "kind": "bank"}]}).json()
    assert r["accounts"][0]["action"] == "linked" and r["accounts"][0]["account_id"] == a["id"]
    assert client.get("/api/money/accounts").json()["accounts"][0]["safety_level"] == 5000
    r = mf(client, {"accounts": [{"key": "bankA", "name": "テスト銀行A", "kind": "bank"}], "create_missing": False}).json()
    assert r["accounts"][0]["action"] == "existing"
    bad = mf(client, {"accounts": [{"key": "zzz", "name": "未知", "kind": "bank"}], "create_missing": False})
    assert bad.status_code == 400


def test_dry_run_saves_nothing(client):
    r = mf(client, BASE, dry=True).json()
    assert r["dry_run"] and r["transactions"]["inserted"] == 3
    assert client.get("/api/money/accounts").json()["accounts"] == []
    assert client.get("/api/money/events").json()["events"] == []
    assert client.get("/api/money/sources").json()["accounts"] == []


def test_unknown_account_key_and_row_failures_do_not_poison_batch(client):
    body = {**BASE, "transactions": BASE["transactions"] + [
        {"account_key": "nope", "date": "2026-12-01", "amount": -1, "title": "x"}]}
    assert mf(client, body).status_code == 400
    body = {**BASE, "transactions": BASE["transactions"] + [
        {"account_key": "bankA", "date": "2026-12-01", "amount": -5, "title": "不整合", "type": "income"}]}
    r = mf(client, body).json()
    assert r["transactions"]["failed"] == 1 and r["transactions"]["inserted"] == 3
    assert "type と金額の符号" in r["failures"][0]["reason"]


def test_same_day_same_amount_twice_in_one_batch_are_both_kept(client):
    rows = [{"account_key": "bankA", "date": "2026-12-12", "amount": -500, "title": "テスト自販機"}] * 2
    r = mf(client, {"accounts": accts(), "transactions": rows}).json()
    assert r["transactions"]["inserted"] == 2 and r["transactions"]["matched"] == 0
    assert mf(client, {"accounts": accts(), "transactions": rows}).json()["transactions"]["duplicate"] == 2


def test_match_with_manual_event_and_review_for_different_name(client):
    mf(client, {"accounts": accts()})
    accs = {a["name"]: a["id"] for a in client.get("/api/money/accounts").json()["accounts"]}
    client.post("/api/money/events", json={"kind": "expense", "status": "planned", "title": "予定の買い物", "amount": 800,
                                           "account_id": accs["テスト銀行A"], "cashflow_at": "2026-12-12"}, headers=H)
    client.post("/api/money/events", json={"kind": "expense", "status": "committed", "title": "手入力の別件", "amount": 900,
                                           "account_id": accs["テスト銀行A"], "committed_at": "2026-12-21",
                                           "cashflow_at": "2026-12-21"}, headers=H)
    r = mf(client, {"accounts": accts(), "transactions": [
        {"account_key": "bankA", "date": "2026-12-12", "amount": -800, "title": "別表記"},
        {"account_key": "bankA", "date": "2026-12-22", "amount": -900, "title": "近い日"}]}).json()["transactions"]
    assert r["matched"] == 1 and r["inserted"] == 0 and r["inserted_review"] == 1  # 同日同額は統合、近い日・店名違いは確認待ち
    ev = client.get("/api/money/events").json()["events"]
    assert next(e for e in ev if e["title"] == "予定の買い物")["status"] == "settled"
    assert [e["needs_review"] for e in ev if e["title"] == "近い日"] == [1]


def test_card_without_schedule_gets_review_flag_and_missing_payment_account_fails(client):
    r = mf(client, {"accounts": accts(card_days=False), "transactions": [
        {"account_key": "cardA", "date": "2026-12-05", "amount": -3000, "title": "テスト書店"}]}).json()
    assert r["transactions"]["inserted_review"] == 1
    e = client.get("/api/money/events").json()["events"][0]
    assert e["needs_review"] and e["cashflow_at"] == "2027-01-31"
    # 引落口座の無いカード
    r = mf(client, {"accounts": [{"key": "cardZ", "name": "引落なしカード", "kind": "card"}], "transactions": [
        {"account_key": "cardZ", "date": "2026-12-05", "amount": -1, "title": "x"}]}).json()
    assert r["transactions"]["failed"] == 1 and "引き落とし口座" in r["failures"][0]["reason"]


def test_snapshot_guards_reauth_future_and_source_updated(client):
    body = {"accounts": [{"key": "bankA", "name": "テスト銀行A", "kind": "bank", "reauth_required": True}],
            "balances": [{"account_key": "bankA", "as_of": "2026-12-10", "amount": 1}]}
    r = mf(client, body).json()
    assert r["snapshots"] == {"skipped_reauth": 1} and client.get("/api/money/conservative").json()["accounts"][0]["as_of"] is None
    body = {"accounts": [{"key": "bankA", "name": "テスト銀行A", "kind": "bank", "source_updated_at": "2026-12-01T09:00:00"}],
            "balances": [{"account_key": "bankA", "as_of": "2026-12-10", "amount": 1},
                         {"account_key": "bankA", "as_of": "2999-01-01", "amount": 1}]}
    assert mf(client, body).json()["snapshots"] == {"failed": 2}


def test_failure_keeps_last_success_and_flags_reauth(client):
    mf(client, BASE)
    ok_at = client.get("/api/money/sync").json()["sources"]["moneyforward"]["last_success_at"]
    r = client.post("/api/money/sync/moneyforward", json={"ok": False, "error": "再認証が必要", "needs_reauth": True,
                    "accounts": [{"key": "bankA", "reauth_required": True}]}, headers=H)
    assert r.status_code == 200
    s = client.get("/api/money/sync").json()["sources"]["moneyforward"]
    assert s["status"] == "error" and s["last_success_at"] == ok_at and s["last_error"] == "再認証が必要"
    c = {c["key"]: c for c in client.get("/api/money/connections").json()["connections"]}["moneyforward"]
    assert c["needs_reauth"] and c["status"] == "needs_reauth"
    src = client.get("/api/money/sources").json()
    bank = next(a for a in src["accounts"] if a["name"] == "テスト銀行A")
    assert bank["reauth_suspected"] and src["needs_attention"] and any("再認証" in x for x in src["summary"])
    # 再同期に成功すると解除される
    mf(client, BASE)
    c = {c["key"]: c for c in client.get("/api/money/connections").json()["connections"]}["moneyforward"]
    assert c["status"] == "connected" and not c["needs_reauth"]


def test_sources_view_flags_stalled_source_and_stale_sync():
    conn = db.connect()
    spec = [{"key": "bankA", "name": "テスト銀行A", "kind": "bank", "source_updated_at": "2026-12-01T00:00:00"}]
    ing.ingest_moneyforward(conn, "t", {"accounts": spec, "balances": [], "transactions": []},
                            now=datetime(2026, 12, 10, 12, 0))
    v = ing.sources_view(conn, datetime(2026, 12, 10, 12, 30))
    a = v["accounts"][0]
    assert a["reauth_suspected"] and not a["stale"] and "取得元の更新が止まっています" in a["reasons"][0]
    v = ing.sources_view(conn, datetime(2026, 12, 20, 12, 0))
    assert v["accounts"][0]["stale"] and v["needs_attention"]
    conn.close()


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "direct.db"))


# ---------------------------------------------------------------- CSV

def b64(text, enc="utf-8"):
    return base64.b64encode(text.encode(enc)).decode()


YUCHO = "取扱日,摘要,受入金額,払出金額,残高\n2026/12/01,テスト給与,100000,,200000\n2026/12/02,ﾃｽﾄｽｰﾊﾟｰ,,1500,198500\n2026/12/03,ｶｰﾄﾞﾋﾞﾙ ﾃｽﾄｶｰﾄﾞ,,30000,168500\n"
CARD = "ご利用日,ご利用箇所,ご利用金額\n2026/12/05,テスト書店,3000\n2026/12/06,テスト書店,3000\n2026/12/07,テストカフェ,800\n"


def test_decode_delimiter_dates_amounts():
    raw = "日付\t金額\n令和8年12月1日\t△1,200\n".encode("cp932")
    text, enc = csv_import.decode(raw)
    assert enc == "cp932" and csv_import.detect_delimiter(text) == "\t"
    assert csv_import.decode("あ,い".encode("utf-8"))[1] == "utf-8"
    assert csv_import.parse_date("令和8年12月1日") == date(2026, 12, 1) and csv_import.parse_date("R8.12.1") == date(2026, 12, 1)
    assert csv_import.parse_date("2026年1月5日") == date(2026, 1, 5) and csv_import.parse_date("20261205") == date(2026, 12, 5)
    assert csv_import.parse_date("12/05") is None and csv_import.parse_date("2026/02/30") is None
    assert csv_import.parse_amount("¥1,200") == 1200 and csv_import.parse_amount("△300") == -300
    assert csv_import.parse_amount("-5,000") == -5000 and csv_import.parse_amount("abc") is None
    with pytest.raises(csv_import.CsvError):
        csv_import.decode(b"   ")


def post(client, path, **kw):
    return client.post("/api/money/csv/" + path, json=kw, headers=H)


def mkacct(client, name="テスト銀行A", kind="bank", **kw):
    return client.post("/api/money/accounts", json={"name": name, "kind": kind, **kw}).json()


def test_csv_preview_shows_mapping_counts_and_saves_nothing(client):
    bank = mkacct(client)
    p = post(client, "preview", content_b64=b64(YUCHO, "cp932"), profile="yucho", account_id=bank["id"]).json()
    assert p["encoding"] == "cp932" and p["delimiter"] == "," and p["header_row"] == 0
    assert p["mapping"] == {"date": 0, "title": 1, "deposit": 2, "withdrawal": 3, "balance": 4} and p["mapping_source"] == "header"
    assert p["profile_verified"] is False  # 実CSV未確認を偽らない
    assert p["summary"]["count"] == 3 and p["summary"]["date_from"] == "2026-12-01" and p["summary"]["date_to"] == "2026-12-03"
    assert p["summary"]["sum_in"] == 100000 and p["summary"]["sum_out"] == 31500
    assert p["plan"]["inserted"] == 2 and p["plan"]["ignored"] == {"card_payment": 1} and "committed" not in p
    assert client.get("/api/money/events").json()["events"] == []


def test_csv_import_idempotent_and_dedupes_with_mf(client):
    r = mf(client, {"accounts": accts(), "transactions": [
        {"account_key": "bankA", "date": "2026-12-02", "amount": -1500, "title": "別名スーパー"}]}).json()
    assert r["transactions"]["inserted"] == 1
    bank = next(a for a in client.get("/api/money/accounts").json()["accounts"] if a["kind"] == "bank")
    kw = dict(content_b64=b64(YUCHO), profile="yucho", account_id=bank["id"])
    p = post(client, "preview", **kw).json()
    assert p["plan"]["matched"] == 1 and p["plan"]["inserted"] == 1  # MF分と同日同額は統合
    done = post(client, "import", **kw).json()
    assert done["committed"] and done["plan"]["matched"] == 1
    assert len(client.get("/api/money/events").json()["events"]) == 2
    again = post(client, "import", **kw).json()
    assert again["plan"]["duplicate"] == 3 and again["plan"]["inserted"] == 0 and again["plan"]["matched"] == 0
    assert len(client.get("/api/money/events").json()["events"]) == 2
    # MFが後から同じ明細を再送しても増えない
    again = mf(client, {"accounts": accts(), "transactions": [
        {"account_key": "bankA", "date": "2026-12-02", "amount": -1500, "title": "別名スーパー"}]}).json()
    assert again["transactions"]["duplicate"] == 1
    conn = {c["key"]: c for c in client.get("/api/money/connections").json()["connections"]}["csv_import"]
    assert conn["status"] == "connected" and conn["last_sync_at"]


def test_csv_card_usage_positive_is_inverted_and_identical_rows_kept(client):
    bank = mkacct(client)
    card = mkacct(client, "テストカードA", "card", closing_day=15, payment_day=10, payment_account_id=bank["id"])
    kw = dict(content_b64=b64(CARD), profile="epos", account_id=card["id"])
    p = post(client, "preview", **kw).json()
    assert p["invert_sign"] and p["summary"]["sum_out"] == 6800 and p["summary"]["sum_in"] == 0
    done = post(client, "import", **kw).json()
    assert done["plan"]["inserted"] == 3  # 同日ではない同額2件+別店
    ev = client.get("/api/money/events").json()["events"]
    assert len(ev) == 3 and all(e["card_account_id"] == card["id"] and e["cashflow_at"] == "2027-01-10" for e in ev[:2])
    assert post(client, "import", **kw).json()["plan"]["duplicate"] == 3


def test_csv_headerless_guess_manual_mapping_and_failures(client):
    bank = mkacct(client)
    text = "2026/12/01,テストA,1000\n2026/12/02,テストB,x\n不明な日付,テストC,3\n\n"
    p = post(client, "preview", content_b64=b64(text), account_id=bank["id"]).json()
    assert p["header_row"] == -1 and p["mapping_source"] == "guess" and p["warnings"]
    assert p["mapping"] == {"date": 0, "title": 1, "amount": 2}
    assert p["summary"]["count"] == 1 and p["summary"]["failed_rows"] == 2
    assert [f["ref"] for f in p["failures"]] == ["2行目", "3行目"] and "金額" in p["failures"][0]["reason"]
    q = post(client, "preview", content_b64=b64(text), account_id=bank["id"], header_row=-1,
             mapping={"date": 0, "title": 1, "withdrawal": 2}).json()
    assert q["mapping_source"] == "manual" and q["summary"]["count"] == 1


def test_csv_no_account_new_account_and_bad_input(client):
    p = post(client, "preview", content_b64=b64(YUCHO), profile="yucho").json()
    assert p["plan"] is None and p["summary"]["count"] == 3 and p["ready"] is False
    n = post(client, "import", content_b64=b64(YUCHO), profile="yucho",
             new_account={"name": "新規テスト口座", "kind": "bank"}).json()
    assert n["committed"] and any(a["name"] == "新規テスト口座" for a in client.get("/api/money/accounts").json()["accounts"])
    assert post(client, "preview", content_b64="!!!").status_code == 400
    assert post(client, "preview", content_b64=b64("")).status_code == 400
    assert post(client, "preview", content_b64=b64("a,b"), profile="zzz").status_code == 400
    # 不明な列対応のまま取り込みはできない
    assert post(client, "import", content_b64=b64("あ,い\nう,え\n"), account_id=1).status_code in (400, 404)
    assert post(client, "preview", content_b64=b64(YUCHO), account_id=999).status_code == 404


def test_profiles_are_all_marked_unverified_and_no_secret_columns(client):
    ps = client.get("/api/money/csv/profiles").json()["profiles"]
    assert {p["key"] for p in ps} >= {"yucho", "epos", "smbc_olive"} and not any(p["verified"] for p in ps)
    cols = {r[1] for r in db.connect().execute("PRAGMA table_info(account_links)")}
    assert not ({"password", "token", "secret", "credential"} & cols)


def test_ui_wiring_pc_and_mobile_and_no_browser_storage():
    from pathlib import Path
    st = Path(__file__).resolve().parent.parent / "static"
    rd = lambda n: (st / n).read_text(encoding="utf-8")
    js, css = rd("money-sync.js"), rd("money-sync.css")
    for page in ("pc.html", "index.html"):
        assert "money-sync.js" in rd(page) and "money-sync.css" in rd(page)
    assert "money-sync.js" in rd("sw.js") and "money-sync.css" in rd("sw.js")
    assert "localStorage" not in js and "sessionStorage" not in js and "prefers-color-scheme" not in css
    assert 'id="conn-csv"' in rd("pc.html") and 'id="fresh-banner"' in rd("pc.html")
    assert "csvCard" in rd("pc.js") and "csvCard" in rd("mobile.js") and "attentionText" in rd("pc.js") and "attentionText" in rd("mobile.js")
    assert "min-height: 44px" in css and "api/money/csv/" in js and 'run("preview")' in js and 'run("import")' in js
    assert "ingest/moneyforward" in js  # Muse向けURLを画面に出す
