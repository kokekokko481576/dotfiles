"""定期イベントの支払い元(銀行口座/カード)選択。口座名・金額はすべて架空。ADR 0017。"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

H = {"X-Wani-Actor": "pytest"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "r.db"))
    import money_api
    app = FastAPI()
    app.include_router(money_api.router)
    return TestClient(app)


def setup(c, card_days=True):
    bank = c.post("/api/money/accounts", json={"name": "テスト銀行", "kind": "bank"}, headers=H).json()
    other = c.post("/api/money/accounts", json={"name": "テスト銀行2", "kind": "bank"}, headers=H).json()
    kw = {"closing_day": 15, "payment_day": 10, "payment_account_id": bank["id"]} if card_days else {}
    card = c.post("/api/money/accounts", json={"name": "テストカード", "kind": "card", **kw}, headers=H).json()
    c.post("/api/money/snapshots", json={"account_id": bank["id"], "as_of": "2026-12-01", "amount": 100000}, headers=H)
    c.post("/api/money/snapshots", json={"account_id": other["id"], "as_of": "2026-12-01", "amount": 50000}, headers=H)
    return bank, other, card


def rec(c, **kw):
    body = {"title": "定期", "kind": "expense", "amount": 1000, "day_of_month": 20, "start_date": "2026-12-01", **kw}
    return c.post("/api/money/recurring", json=body, headers=H)


def fc(c, **kw):
    return c.get("/api/money/forecast", params={"start": "2026-12-10", "end": "2027-03-01", **kw}).json()


def total_on(f, day):
    return next(p["total"] for p in f["points"] if p["date"] == day)


def test_bank_source_flows_out_of_that_account_on_the_day(client):
    bank, other, _ = setup(client)
    r = rec(client, account_id=other["id"]).json()
    assert r["account_id"] == other["id"] and r["card_account_id"] is None
    f = fc(client)
    assert total_on(f, "2026-12-19") == 150000 and total_on(f, "2026-12-20") == 149000
    ev = next(e for e in f["events"] if e["date"] == "2026-12-20")
    assert ev["accounts"] == [{"account_id": other["id"], "delta": -1000}] and "card_account_id" not in ev


def test_card_source_uses_closing_and_payment_day_and_pays_from_card_account(client):
    bank, other, card = setup(client)
    r = rec(client, card_account_id=card["id"]).json()
    assert r["card_account_id"] == card["id"] and r["account_id"] == bank["id"]
    f = fc(client)
    # 12/20利用 → 締め15日超過なので1月締め → 2/10 に引落口座(bank)から出る。12/20 には動かない
    assert total_on(f, "2026-12-20") == 150000  # 利用日には動かない
    ev = sorted((e for e in f["events"] if e.get("card_account_id") == card["id"]), key=lambda e: e["date"])
    assert ev[0]["date"] == "2027-02-10" and ev[0]["used_on"] == "2026-12-20"
    assert all(a["account_id"] == bank["id"] for e in ev for a in e["accounts"])  # カード自体の残高ではなく引落口座から出る
    assert total_on(f, "2027-02-09") - total_on(f, "2027-02-10") == 1000
    # 開始日が引き落とし日より後でも、まだ引き落とされていない利用(12/20)は数える(利用日は約2か月さかのぼる)
    f2 = fc(client, start="2027-02-01", end="2027-02-28")
    assert any(e["date"] == "2027-02-10" and e["used_on"] == "2026-12-20" for e in f2["events"])


def test_card_account_id_in_account_id_is_accepted_and_normalized(client):
    bank, _, card = setup(client)
    r = rec(client, account_id=card["id"]).json()
    assert r["card_account_id"] == card["id"] and r["account_id"] == bank["id"]


def test_validation_errors_have_clear_reasons(client):
    bank, _, card = setup(client)
    assert "支払い元" in rec(client).json()["detail"]
    assert rec(client, account_id=999).status_code == 404
    assert "支出だけ" in rec(client, kind="income", card_account_id=card["id"]).json()["detail"]
    assert "カード口座を指定" in rec(client, card_account_id=bank["id"]).json()["detail"]
    nodays = client.post("/api/money/accounts", json={"name": "未設定カード", "kind": "card"}, headers=H).json()
    d = rec(client, card_account_id=nodays["id"])
    assert d.status_code == 400 and "未設定" in d.json()["detail"]
    assert rec(client, account_id=bank["id"], cost_class="variable").status_code == 400  # 固定額のみ(既存ルール)


def test_patch_changes_source_both_ways_and_keeps_it_selectable(client):
    bank, other, card = setup(client)
    r = rec(client, account_id=bank["id"]).json()
    p = client.patch(f"/api/money/recurring/{r['id']}", json={"card_account_id": card["id"]}, headers=H).json()
    assert p["card_account_id"] == card["id"] and p["account_id"] == bank["id"]
    p = client.patch(f"/api/money/recurring/{r['id']}", json={"account_id": other["id"]}, headers=H).json()
    assert p["card_account_id"] is None and p["account_id"] == other["id"]
    p = client.patch(f"/api/money/recurring/{r['id']}", json={"amount": 2500, "title": "改名", "start_date": "2026-11-01"}, headers=H).json()
    assert p["amount"] == 2500 and p["account_id"] == other["id"]  # 支払い元は触らなければそのまま
    assert client.patch(f"/api/money/recurring/{r['id']}", json={}, headers=H).status_code == 400
    listed = client.get("/api/money/recurring").json()["recurring"][0]
    assert listed["account_id"] == other["id"] and "card_account_id" in listed  # 編集時の選択状態の復元に使う


def test_confirmed_card_event_replaces_the_forecast_once_and_deducts_from_conservative(client):
    bank, _, card = setup(client)
    r = rec(client, card_account_id=card["id"]).json()
    before = fc(client)
    ev = client.post("/api/money/events", json={"kind": "expense", "status": "committed", "title": "定期", "amount": 1000,
                     "card_account_id": card["id"], "committed_at": "2026-12-20", "recurring_id": r["id"]}, headers=H).json()
    assert ev["recurring_period"] == "2026-12" and ev["cashflow_at"] == "2027-02-10"  # 回=利用月。引き落とし日は既存ロジック
    after = fc(client)
    # 12/20分は二重に数えない(予測は確定イベントに置き換わり、2/10に1回だけ-1000)
    assert total_on(after, "2027-02-09") - total_on(after, "2027-02-10") == 1000
    assert sum(1 for e in after["events"] if e["date"] == "2027-02-10") == 1
    assert total_on(before, "2027-02-10") == total_on(after, "2027-02-10")  # 予測→確定に置き換わっても合計は変わらない
    c = client.get("/api/money/conservative", params={"today": "2026-12-25"}).json()
    assert c["actual_total"] == 150000 and c["conservative_total"] == 149000  # 確定支出控除後残高に反映
    # 定期(予測)だけでは確定支出控除後残高は動かない(確定したイベントだけ引く。ADR 0002/0007)
    assert client.get("/api/money/conservative", params={"today": "2026-12-19"}).json()["conservative_total"] == 150000


def test_ui_wiring_pc_and_mobile_select_with_kind_and_empty_state_and_edit():
    from pathlib import Path
    st = Path(__file__).resolve().parent.parent / "static"
    rd = lambda n: (st / n).read_text(encoding="utf-8")
    pc, pcjs, mo, ms = rd("pc.html"), rd("pc.js"), rd("mobile.js"), rd("money-sync.js")
    assert 'id="f-recurring"' in pc and 'name="account_id"' in pc and "支払い元" in pc and 'id="rec-list"' in pc and 'id="rec-empty"' in pc
    for js in (pcjs, mo):
        assert "銀行" in js and "カード" in js and "payLabel" in js
    assert "rec-edit" in pcjs and "api/money/recurring/" in pcjs and "PATCH" in pcjs
    assert "api/money/recurring" in mo and "PATCH" in mo and "pc.html#money" in mo
    assert "card_account_id" in pcjs and "card_account_id" in mo
    assert "prefers-color-scheme" not in rd("pc.css")
