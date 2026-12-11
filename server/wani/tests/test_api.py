"""API(FastAPI TestClient)と、既存アプリ(PWA配信・/api/state)が壊れていないことの確認。"""
import importlib
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "api.db"))
    import money_api
    app = FastAPI()
    app.include_router(money_api.router)
    return TestClient(app)


def test_money_api_flow(client):
    h = {"X-Wani-Actor": "pytest"}
    bank = client.post("/api/money/accounts", json={"name": "テスト銀行", "kind": "bank"}, headers=h).json()
    card = client.post("/api/money/accounts", json={"name": "テストカード", "kind": "card", "closing_day": 15,
                       "payment_day": 10, "payment_account_id": bank["id"]}, headers=h).json()
    assert client.post("/api/money/snapshots", json={"account_id": bank["id"], "as_of": "2026-12-01",
                                                     "amount": 100000}, headers=h).status_code == 201
    r = client.post("/api/money/events", json={"kind": "expense", "title": "購入", "amount": 30000,
                    "card_account_id": card["id"], "committed_at": "2026-12-05"}, headers=h)
    assert r.status_code == 201 and r.json()["cashflow_at"] == "2027-01-10"
    c = client.get("/api/money/conservative", params={"today": "2026-12-10"}).json()
    assert c["actual_total"] == 100000 and c["conservative_total"] == 70000
    f = client.get("/api/money/forecast", params={"start": "2026-12-10", "end": "2027-01-15"}).json()
    assert f["min_balance"] == {"total": 70000, "date": "2027-01-10"}
    f2 = client.get("/api/money/forecast", params={"start": "2026-12-10", "days": 5,
                                                   "include_recurring": False, "include_income": False}).json()
    assert f2["options"]["include_recurring"] is False
    # 変動費は定期イベントにできない / 不正入力は4xx
    bad = client.post("/api/money/recurring", json={"title": "食費", "kind": "expense", "cost_class": "variable",
                      "amount": 1, "account_id": bank["id"], "day_of_month": 1, "start_date": "2026-01-01"})
    assert bad.status_code == 400
    semi = client.post("/api/money/recurring", json={"title": "散髪", "kind": "expense", "cost_class": "semi_fixed",
                       "amount": 4000, "account_id": bank["id"], "day_of_month": 5, "start_date": "2026-01-01"}, headers=h)
    assert semi.status_code == 400 and "固定" in semi.json()["detail"]
    ok = client.post("/api/money/recurring", json={"title": "家賃", "kind": "expense", "amount": 50000,
                     "account_id": bank["id"], "day_of_month": 27, "start_date": "2026-01-01"}, headers=h)
    assert ok.status_code == 201 and ok.json()["cost_class"] == "fixed"  # cost_class 省略=固定額
    assert client.post("/api/money/events", json={"kind": "expense", "title": "x", "amount": -1,
                       "account_id": bank["id"], "cashflow_at": "2026-12-12"}).status_code == 422
    assert client.get("/api/money/forecast", params={"days": 9999}).status_code == 422
    assert client.patch("/api/money/events/999", json={"status": "cancelled"}).status_code == 404
    assert client.get("/api/money/sync").json()["sources"]["gmail_notice"]["maybe_unreflected"] is True
    assert {a["actor"] for a in client.get("/api/money/audit").json()["audit"]} == {"pytest"}


def test_import_endpoint_dedups(client):
    bank = client.post("/api/money/accounts", json={"name": "B", "kind": "bank"}).json()
    body = {"kind": "expense", "title": "店", "amount": 500, "account_id": bank["id"],
            "committed_at": "2026-12-05", "cashflow_at": "2026-12-05", "source": "csv_import", "source_id": "1"}
    assert client.post("/api/money/events/import", json=body).json()["result"] == "inserted"
    assert client.post("/api/money/events/import", json=body).json()["result"] == "duplicate_same_source"


def test_existing_app_still_works_with_money_router(tmp_path, monkeypatch):
    """main.py にルーターを足しても、既存の /api/state・PWA配信・healthz が動く。"""
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html>wani</html>")
    for k in ("GITHUB_TOKEN", "GITHUB_PROJECT_OWNER", "GITHUB_PROJECT_NUMBER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("STATIC_DIR", str(static))
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "m.db"))
    monkeypatch.setenv("N8N_TODAY_SCHEDULE_URL", "http://127.0.0.1:9/x")
    monkeypatch.setenv("N8N_TODOS_URL", "http://127.0.0.1:9/x")
    for m in ("main", "store", "github_tasks", "mood", "money_api", "db"):
        sys.modules.pop(m, None)
    main = importlib.import_module("main")
    c = TestClient(main.app)
    assert c.get("/healthz").json() == {"ok": True}
    st = c.get("/api/state").json()
    assert st["mock"] is True and "tasks" in st and "mood" in st
    assert "wani" in c.get("/").text
    assert c.get("/api/money/accounts").json() == {"accounts": []}


def test_account_default_safety_and_connections_api(client):
    a = client.post("/api/money/accounts", json={"name": "A", "kind": "bank"}).json()
    assert a["safety_level"] == 0
    conns = client.get("/api/money/connections").json()["connections"]
    assert [c["key"] for c in conns] == ["gmail_notice", "moneyforward", "csv_import", "muse_sync", "manual"]
    assert all(set(c) >= {"status", "last_sync_at", "needs_reauth", "import_method", "login_available"} for c in conns)
    r = client.patch("/api/money/connections/gmail_notice", json={"status": "connected"})
    assert r.status_code == 200 and r.json()["status"] == "connected"
    assert client.patch("/api/money/connections/nope", json={"status": "connected"}).status_code == 404
    assert client.patch("/api/money/connections/gmail_notice", json={"status": "bogus"}).status_code == 422
    # 認証情報らしき項目は受け付けない(モデルに存在しない=無視され、更新項目なしで400)
    r = client.patch("/api/money/connections/gmail_notice", json={"password": "x", "token": "y"})
    assert r.status_code == 400
