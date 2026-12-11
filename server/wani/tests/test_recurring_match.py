"""定期候補(過去明細から)と、実績明細との照合・二重計上防止。名前・金額はすべて架空。ADR 0018。"""
import base64

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

H = {"X-Wani-Actor": "pytest"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "m.db"))
    import money_api
    app = FastAPI()
    app.include_router(money_api.router)
    return TestClient(app)


ACCTS = [{"key": "bankA", "name": "テスト銀行A", "kind": "bank"},
         {"key": "cardA", "name": "テストカードA", "kind": "card", "closing_day": 15, "payment_day": 10, "payment_account_key": "bankA"}]


def mf(c, txns, accounts=ACCTS, balances=None):
    r = c.post("/api/money/ingest/moneyforward", json={"accounts": accounts, "balances": balances or [], "transactions": txns}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def t(key, date, amount, title, **kw):
    return {"account_key": key, "date": date, "amount": amount, "title": title, **kw}


def ids(c):
    return {a["name"]: a["id"] for a in c.get("/api/money/accounts").json()["accounts"]}


def mkrec(c, **kw):
    body = {"title": "動画配信", "kind": "expense", "amount": 1490, "day_of_month": 12, "start_date": "2026-10-01", **kw}
    r = c.post("/api/money/recurring", json=body, headers=H)
    assert r.status_code == 201 or r.status_code == 200, r.text
    return r.json()


def forecast(c, **kw):
    return c.get("/api/money/forecast", params={"start": "2026-12-01", "end": "2027-02-28", **kw}).json()


def test_candidates_need_same_source_amount_similar_name_and_distinct_months(client):
    mf(client, [
        t("bankA", "2026-10-12", -1490, "ﾃｽﾄﾍﾞﾝ ｺｳﾊﾞｲ"), t("bankA", "2026-11-12", -1490, "テストベン コウバイ"),
        t("bankA", "2026-11-20", -300, "同月2回"), t("bankA", "2026-11-20", -300, "同月2回"),   # 同じ月だけ → 候補にしない
        t("bankA", "2026-10-05", -980, "金額が違う"), t("bankA", "2026-11-05", -990, "金額が違う"),
        t("cardA", "2026-10-03", -500, "テストカフェ"), t("cardA", "2026-11-03", -500, "テストカフェ"),
        t("bankA", "2026-10-03", -500, "テストカフェ"), t("bankA", "2026-11-04", -500, "テストカフェ"),   # 同じ店でも支払い元が違えば別
    ])
    cs = client.get("/api/money/recurring/candidates").json()["candidates"]
    by = {(c["pay_name"], c["amount"]): c for c in cs}
    assert set(by) == {("テスト銀行A", 1490), ("テストカードA", 500), ("テスト銀行A", 500)}
    c = by[("テスト銀行A", 1490)]
    assert c["count"] == 2 and c["last_date"] == "2026-11-12" and c["day_of_month"] == 12 and c["pay_kind"] == "bank"
    assert len(c["aliases"]) == 2 and c["pay_account_id"] == ids(client)["テスト銀行A"]
    card = by[("テストカードA", 500)]
    assert card["pay_kind"] == "card" and card["pay_account_id"] == ids(client)["テストカードA"]
    # 定期を登録すると、その候補は出なくなる(別名で照合)
    mkrec(client, account_id=ids(client)["テスト銀行A"], aliases=["ﾃｽﾄﾍﾞﾝ ｺｳﾊﾞｲ"])
    assert (("テスト銀行A", 1490) not in {(c["pay_name"], c["amount"]) for c in client.get("/api/money/recurring/candidates").json()["candidates"]})


def test_aliases_are_saved_edited_normalized_and_limited(client):
    bank = ids(mf(client, []) and client)["テスト銀行A"]
    r = mkrec(client, account_id=bank, aliases=["  ﾃｽﾄ  ｺｳﾊﾞｲ ", "ﾃｽﾄ ｺｳﾊﾞｲ", ""])
    assert r["aliases"] == ["ﾃｽﾄ ｺｳﾊﾞｲ"] and r["title"] == "動画配信"   # 表示名は明細表記に寄せない
    p = client.patch(f"/api/money/recurring/{r['id']}", json={"aliases": ["A店", "B店"]}, headers=H).json()
    assert p["aliases"] == ["A店", "B店"] and p["title"] == "動画配信" and p["amount"] == 1490
    assert client.patch(f"/api/money/recurring/{r['id']}", json={"amount": 2000}, headers=H).json()["aliases"] == ["A店", "B店"]
    assert client.get("/api/money/recurring").json()["recurring"][0]["aliases"] == ["A店", "B店"]
    assert client.patch(f"/api/money/recurring/{r['id']}", json={"aliases": [f"x{i}" for i in range(11)]}, headers=H).status_code == 422


def test_bank_statement_replaces_forecast_once(client):
    mf(client, [], balances=[{"account_key": "bankA", "as_of": "2026-12-01", "amount": 100000}])
    bank = ids(client)["テスト銀行A"]
    rec = mkrec(client, account_id=bank, aliases=["ﾃｽﾄﾍﾞﾝ ｺｳﾊﾞｲ"])
    before = [e for e in forecast(client)["events"] if e["title"] == "動画配信"]
    assert [e["date"] for e in before] == ["2026-12-12", "2027-01-12", "2027-02-12"]
    r = mf(client, [t("bankA", "2026-12-14", -1490, "ﾃｽﾄﾍﾞﾝ ｺｳﾊﾞｲ")])   # 土日で2日遅れて引き落とし
    assert r["transactions"]["inserted"] == 1 and r["transactions"]["recurring_linked"] == 1
    ev = client.get("/api/money/events").json()["events"][0]
    assert ev["recurring_id"] == rec["id"] and ev["recurring_period"] == "2026-12" and not ev["needs_review"]
    after = forecast(client)["events"]
    dec = [e for e in after if e["date"].startswith("2026-12") and e["title"] in ("動画配信", "ﾃｽﾄﾍﾞﾝ ｺｳﾊﾞｲ")]
    assert [(e["title"], e["source"]) for e in dec] == [("ﾃｽﾄﾍﾞﾝ ｺｳﾊﾞｲ", "event")]   # 12月分は実績1件だけ
    assert sum(1 for e in after if e["title"] == "動画配信") == 2                     # 1月・2月は予測のまま
    f = forecast(client)
    assert [p["total"] for p in f["points"] if p["date"] == "2026-12-31"] == [100000 - 1490]
    # 再同期・再取り込みでは増えも再照合もしない
    assert mf(client, [t("bankA", "2026-12-14", -1490, "ﾃｽﾄﾍﾞﾝ ｺｳﾊﾞｲ")])["transactions"]["duplicate"] == 1


def test_card_usage_links_by_usage_month_for_card_recurring(client):
    mf(client, [], balances=[{"account_key": "bankA", "as_of": "2026-12-01", "amount": 100000}])
    card = ids(client)["テストカードA"]
    rec = mkrec(client, card_account_id=card, aliases=["ﾃｽﾄﾍﾞﾝ"])
    r = mf(client, [t("cardA", "2026-12-13", -1490, "ﾃｽﾄﾍﾞﾝ ﾃﾞﾝｷ")])
    assert r["transactions"]["recurring_linked"] == 1
    ev = client.get("/api/money/events").json()["events"][0]
    assert ev["recurring_id"] == rec["id"] and ev["recurring_period"] == "2026-12" and ev["cashflow_at"] == "2027-01-10"
    shown = [e for e in forecast(client)["events"] if e["date"] == "2027-01-10"]
    assert len(shown) == 1 and shown[0]["source"] == "event"
    c = client.get("/api/money/conservative", params={"today": "2026-12-20"}).json()
    assert c["conservative_total"] == 100000 - 1490


def test_no_match_when_amount_source_or_date_differ_or_inactive(client):
    mf(client, [])
    a = ids(client)
    mkrec(client, account_id=a["テスト銀行A"], aliases=["ﾃｽﾄ"])
    for txn in [t("bankA", "2026-12-12", -1491, "ﾃｽﾄ"), t("bankA", "2026-12-22", -1490, "ﾃｽﾄ"),
                t("cardA", "2026-12-12", -1490, "ﾃｽﾄ"), t("bankA", "2026-12-12", 1490, "ﾃｽﾄ")]:
        r = mf(client, [txn])["transactions"]
        assert r["recurring_linked"] == 0 and r["recurring_review"] == 0, txn
    assert all(not e["needs_review"] or e["title"] != "ﾃｽﾄ" for e in client.get("/api/money/events").json()["events"] if e["amount"] == 1491)


def test_ambiguous_candidates_are_not_merged_and_can_be_resolved(client):
    mf(client, [], balances=[{"account_key": "bankA", "as_of": "2026-12-01", "amount": 100000}])
    bank = ids(client)["テスト銀行A"]
    r1 = mkrec(client, title="サービスA", account_id=bank, aliases=["ﾃｽﾄ"], day_of_month=12)
    r2 = mkrec(client, title="サービスB", account_id=bank, aliases=["ﾃｽﾄ"], day_of_month=13)
    r = mf(client, [t("bankA", "2026-12-12", -1490, "ﾃｽﾄ ｻｰﾋﾞｽ")])["transactions"]
    assert r["recurring_linked"] == 0 and r["recurring_review"] == 1
    ev = client.get("/api/money/events").json()["events"][0]
    assert ev["recurring_id"] is None and ev["needs_review"] and "複数" in ev["review_note"]
    rv = client.get("/api/money/recurring/reviews").json()["reviews"]
    assert len(rv) == 1 and {c["title"] for c in rv[0]["candidates"]} == {"サービスA", "サービスB"} and rv[0]["source_name"] == "テスト銀行A"
    # 確認待ちの間は統合されていない(予測も残る)=二重計上に見えるのでわかる状態
    assert any(e["title"] == "サービスA" and e["date"] == "2026-12-12" for e in forecast(client)["events"])
    res = client.post(f"/api/money/events/{ev['id']}/resolve-recurring", json={"recurring_id": r1["id"]}, headers=H)
    assert res.status_code == 200 and res.json()["recurring_id"] == r1["id"] and not res.json()["needs_review"]
    assert client.get("/api/money/recurring/reviews").json()["reviews"] == []
    assert not any(e["title"] == "サービスA" and e["date"] == "2026-12-12" for e in forecast(client)["events"])
    assert client.get("/api/money/recurring").json()["recurring"][0]["aliases"] == ["ﾃｽﾄ"]   # 既存の別名で一致するので増やさない
    # 同じ回を別の明細で二重に紐づけようとすると拒否
    mf(client, [t("bankA", "2026-12-12", -1490, "別の明細")])
    other = next(e for e in client.get("/api/money/events").json()["events"] if e["title"] == "別の明細")
    assert client.post(f"/api/money/events/{other['id']}/resolve-recurring", json={"recurring_id": r1["id"]}, headers=H).status_code == 409


def test_alias_mismatch_with_single_candidate_goes_to_review_then_learns_alias(client):
    mf(client, [], balances=[{"account_key": "bankA", "as_of": "2026-12-01", "amount": 100000}])
    bank = ids(client)["テスト銀行A"]
    rec = mkrec(client, title="家の電気", account_id=bank, amount=7000, day_of_month=25)   # 別名なし・表示名が明細と違う
    r = mf(client, [t("bankA", "2026-12-25", -7000, "ﾃｽﾄﾃﾞﾝﾘｮｸ")])["transactions"]
    assert r["recurring_linked"] == 0 and r["recurring_review"] == 1
    ev = client.get("/api/money/events").json()["events"][0]
    assert "明細表記が違います" in ev["review_note"]
    client.post(f"/api/money/events/{ev['id']}/resolve-recurring", json={"recurring_id": rec["id"]}, headers=H)
    # 翌月は別名が保存されているので自動で置き換わる
    r = mf(client, [t("bankA", "2027-01-25", -7000, "ﾃｽﾄﾃﾞﾝﾘｮｸ")])["transactions"]
    assert r["recurring_linked"] == 1 and r["recurring_review"] == 0
    # 「別物」として外す
    rec2 = mkrec(client, title="別件", account_id=bank, amount=800, day_of_month=3)
    mf(client, [t("bankA", "2027-01-03", -800, "ﾋﾞｯｸﾘ")])
    e2 = next(e for e in client.get("/api/money/events").json()["events"] if e["title"] == "ﾋﾞｯｸﾘ")
    d = client.post(f"/api/money/events/{e2['id']}/resolve-recurring", json={"recurring_id": None}, headers=H).json()
    assert d["recurring_id"] is None and not d["needs_review"]


def test_csv_import_and_events_import_api_also_reconcile(client):
    mf(client, [])
    bank = ids(client)["テスト銀行A"]
    mkrec(client, account_id=bank, aliases=["ﾃｽﾄﾍﾞﾝ"], day_of_month=12)
    csv = "取扱日,摘要,受入金額,払出金額,残高\n2026/12/12,ﾃｽﾄﾍﾞﾝ,,1490,50000\n"
    body = {"content_b64": base64.b64encode(csv.encode()).decode(), "profile": "yucho", "account_id": bank}
    p = client.post("/api/money/csv/preview", json=body, headers=H).json()
    assert p["plan"]["recurring_linked"] == 1
    assert client.post("/api/money/csv/import", json=body, headers=H).json()["plan"]["recurring_linked"] == 1
    assert client.post("/api/money/csv/import", json=body, headers=H).json()["plan"]["duplicate"] == 1
    r = client.post("/api/money/events/import", json={"source": "muse", "source_id": "x1", "kind": "expense", "status": "settled",
                    "title": "ﾃｽﾄﾍﾞﾝ", "amount": 1490, "account_id": bank, "cashflow_at": "2027-01-12"}, headers=H).json()
    assert r["result"] == "inserted" and r["recurring"] == "linked"


def test_existing_flows_unchanged_cardless_recurring_and_manual_event(client):
    mf(client, [], balances=[{"account_key": "bankA", "as_of": "2026-12-01", "amount": 100000}])
    bank = ids(client)["テスト銀行A"]
    rec = mkrec(client, account_id=bank)   # 別名なし(従来どおりの定期)
    assert rec["aliases"] == []
    ev = client.post("/api/money/events", json={"kind": "expense", "status": "committed", "title": "手入力", "amount": 1490,
                     "account_id": bank, "committed_at": "2026-12-12", "cashflow_at": "2026-12-12", "recurring_id": rec["id"]}, headers=H)
    assert ev.status_code == 201 and ev.json()["recurring_period"] == "2026-12"
    assert not any(e["title"] == "動画配信" and e["date"] == "2026-12-12" for e in forecast(client)["events"])


def test_ui_wiring_candidates_aliases_and_reviews_pc_and_mobile():
    from pathlib import Path
    st = Path(__file__).resolve().parent.parent / "static"
    rd = lambda n: (st / n).read_text(encoding="utf-8")
    pc, pcjs, mo = rd("pc.html"), rd("pc.js"), rd("mobile.js")
    assert 'id="rec-cands"' in pc and 'id="rec-reviews"' in pc and 'name="aliases"' in pc and "明細表記" in pc
    for js in (pcjs, mo):
        assert "recurring/candidates" in js and "recurring/reviews" in js and "resolve-recurring" in js and "aliases" in js
    assert "過去明細" in pcjs and "過去明細" in mo
    assert "prefers-color-scheme" not in rd("pc.css")


def test_income_candidates_and_matching_and_review(client):
    """収入の定期候補(#14): 入金先・金額・似た摘要で別月2回以上。支出候補と区別でき、照合・確認待ち・別名学習も同じ仕組み。"""
    mf(client, [], balances=[{"account_key": "bankA", "as_of": "2026-12-01", "amount": 100000}])
    mf(client, [
        t("bankA", "2026-10-25", 50000, "ｼﾔｷﾕｳ ﾃｽﾄｶﾌﾞ"), t("bankA", "2026-11-25", 50000, "ｼﾔｷﾕｳ ﾃｽﾄｶﾌﾞ"),
        t("bankA", "2026-10-10", 3000, "変動収入"), t("bankA", "2026-11-10", 3100, "変動収入"),      # 金額が違う→候補にしない
        t("bankA", "2026-11-05", 800, "同月だけ"), t("bankA", "2026-11-06", 800, "同月だけ"),
        t("bankA", "2026-10-02", -700, "ｼﾔｷﾕｳ ﾃｽﾄｶﾌﾞ"), t("bankA", "2026-11-02", -700, "ｼﾔｷﾕｳ ﾃｽﾄｶﾌﾞ"),  # 同じ店名でも支出は別候補
    ])
    cs = client.get("/api/money/recurring/candidates").json()["candidates"]
    by = {(c["kind"], c["amount"]): c for c in cs}
    assert set(by) == {("income", 50000), ("expense", 700)}
    c = by[("income", 50000)]
    assert c["count"] == 2 and c["last_date"] == "2026-11-25" and c["day_of_month"] == 25 and c["pay_name"] == "テスト銀行A" and c["pay_kind"] == "bank"
    bank = ids(client)["テスト銀行A"]
    rec = mkrec(client, title="給与(架空)", kind="income", amount=50000, day_of_month=25, account_id=bank, aliases=c["aliases"])
    assert ("income", 50000) not in {(x["kind"], x["amount"]) for x in client.get("/api/money/recurring/candidates").json()["candidates"]}
    assert any(e["title"] == "給与(架空)" and e["date"] == "2026-12-25" for e in forecast(client)["events"])
    r = mf(client, [t("bankA", "2026-12-26", 50000, "ｼﾔｷﾕｳ ﾃｽﾄｶﾌﾞ")])["transactions"]    # 土日で1日遅れて入金
    assert r["recurring_linked"] == 1
    ev = next(e for e in client.get("/api/money/events").json()["events"] if e["recurring_id"] == rec["id"])
    assert ev["kind"] == "income" and ev["recurring_period"] == "2026-12"
    fe = forecast(client)["events"]
    assert not any(e["title"] == "給与(架空)" and e["date"].startswith("2026-12") for e in fe)
    assert sum(1 for e in fe if e["date"].startswith("2026-12") and e["delta_total"] == 50000) == 1
    # 金額が違う入金・支出は照合しない
    r = mf(client, [t("bankA", "2027-01-25", 50001, "ｼﾔｷﾕｳ ﾃｽﾄｶﾌﾞ"), t("bankA", "2027-01-25", -50000, "ｼﾔｷﾕｳ ﾃｽﾄｶﾌﾞ")])["transactions"]
    assert r["recurring_linked"] == 0
    # 別名が違う収入は確認待ち→選ぶと別名を学習
    rec2 = mkrec(client, title="家賃収入(架空)", kind="income", amount=30000, day_of_month=5, account_id=bank)
    r = mf(client, [t("bankA", "2026-12-05", 30000, "ﾔﾁﾝ ﾆｭｳｷﾝ")])["transactions"]
    assert r["recurring_linked"] == 0 and r["recurring_review"] == 1
    rv = client.get("/api/money/recurring/reviews").json()["reviews"]
    assert [c["title"] for c in rv[0]["candidates"]] == ["家賃収入(架空)"]
    client.post(f"/api/money/events/{rv[0]['event']['id']}/resolve-recurring", json={"recurring_id": rec2["id"]}, headers=H)
    assert mf(client, [t("bankA", "2027-01-05", 30000, "ﾔﾁﾝ ﾆｭｳｷﾝ")])["transactions"]["recurring_linked"] == 1


def test_income_candidate_ui_wiring():
    from pathlib import Path
    st = Path(__file__).resolve().parent.parent / "static"
    for n in ("pc.js", "mobile.js"):
        js = (st / n).read_text(encoding="utf-8")
        assert 'c.kind === "income"' in js and "収入" in js
    assert "c.kind ||" in (st / "pc.js").read_text(encoding="utf-8") and "pre.kind" in (st / "mobile.js").read_text(encoding="utf-8")


def _cand_data(client):
    mf(client, [], balances=[{"account_key": "bankA", "as_of": "2026-12-01", "amount": 100000}])
    tx = []
    for m in ("2026-08", "2026-09", "2026-10", "2026-11"):          # 4回・毎月28日
        tx.append(t("bankA", f"{m}-28", -500, "ｶｲｽｳ ﾃｽﾄ"))
    for m in ("2026-10", "2026-11"):                                # 2回・毎月14日
        tx.append(t("bankA", f"{m}-14", -800, "ﾁｶｲ ﾃｽﾄ"))
    for m in ("2026-09", "2026-10", "2026-11"):                     # 3回・毎月20日(収入)
        tx.append(t("bankA", f"{m}-20", 7000, "ｼｭｳﾆｭｳ ﾃｽﾄ"))
    tx.append(t("bankA", "2026-11-03", -1200, "ﾋﾄﾘ ﾃｽﾄ"))           # 1回だけ(候補にはならない)
    mf(client, tx)


def test_candidate_sort_count_vs_next_and_next_date(client):
    _cand_data(client)
    f = lambda s: client.get("/api/money/recurring/candidates", params={"sort": s}).json()["candidates"]
    assert [(c["amount"], c["count"]) for c in f("count")] == [(500, 4), (7000, 3), (800, 2)]
    assert f("count") == client.get("/api/money/recurring/candidates").json()["candidates"]    # 既定は回数順
    import recurring_match
    from datetime import date
    nx = [(c["amount"], c["next_date"]) for c in f("next")]
    d = {a: n for a, n in nx}
    from datetime import date as _d
    today = _d.today()
    assert d[800] == str(recurring_match.next_date(14, today)) and d[500] == str(recurring_match.next_date(28, today))
    assert [x[1] for x in nx] == sorted(x[1] for x in nx)                                       # 次回が近い順
    assert client.get("/api/money/recurring/candidates", params={"sort": "x"}).status_code == 422
    assert recurring_match.next_date(31, date(2027, 2, 10)) == date(2027, 2, 28)
    assert recurring_match.next_date(5, date(2026, 12, 11)) == date(2027, 1, 5) and recurring_match.next_date(11, date(2026, 12, 11)) == date(2026, 12, 11)


def test_all_candidates_returned_beyond_20(client):
    mf(client, [])
    tx = []
    for i in range(25):
        for m in ("2026-10", "2026-11"):
            tx.append(t("bankA", f"{m}-10", -(1000 + i), f"ﾃｽﾄﾃﾝ{chr(65 + i % 26)}{i:02d}ｺｳｻﾞ{'ﾊ' * i}"))
    mf(client, tx)
    assert len(client.get("/api/money/recurring/candidates").json()["candidates"]) == 25   # 上限なしで全件


def test_statement_search_includes_single_occurrence_and_both_kinds(client):
    _cand_data(client)
    s = lambda **p: client.get("/api/money/recurring/statements", params=p).json()["statements"]
    one = s(q="ﾋﾄﾘ")
    assert len(one) == 1 and one[0]["count"] == 1 and one[0]["amount"] == 1200 and one[0]["day_of_month"] == 3 and one[0]["pay_name"] == "テスト銀行A"
    assert {x["kind"] for x in s()} == {"expense", "income"}
    assert all(x["kind"] == "income" for x in s(kind="income")) and s(kind="income")[0]["amount"] == 7000
    assert s(q="存在しない") == []
    assert s(q="ｶｲｽｳ")[0]["count"] == 4 and len(s(q="ｶｲｽｳ")) == 1                         # 同じ明細は1行にまとめる
    # 定期に紐づいた明細は出ない
    bank = ids(client)["テスト銀行A"]
    mkrec(client, account_id=bank, amount=800, aliases=["ﾁｶｲ ﾃｽﾄ"], day_of_month=14)
    mf(client, [t("bankA", "2026-12-14", -800, "ﾁｶｲ ﾃｽﾄ")])
    assert all(x["title"] != "ﾁｶｲ ﾃｽﾄ" or x["count"] == 2 for x in s(q="ﾁｶｲ"))


def test_picked_statement_becomes_alias_and_reconciles(client):
    _cand_data(client)
    bank = ids(client)["テスト銀行A"]
    pick = client.get("/api/money/recurring/statements", params={"q": "ﾋﾄﾘ"}).json()["statements"][0]
    rec = mkrec(client, title="分かりやすい名前", kind=pick["kind"], amount=pick["amount"], day_of_month=pick["day_of_month"],
                account_id=pick["pay_account_id"], aliases=[pick["title"]])
    assert rec["title"] == "分かりやすい名前" and rec["aliases"] == ["ﾋﾄﾘ ﾃｽﾄ"] and pick["pay_account_id"] == bank
    assert mf(client, [t("bankA", "2026-12-03", -1200, "ﾋﾄﾘ ﾃｽﾄ")])["transactions"]["recurring_linked"] == 1


def test_sort_pref_alias_picker_warning_ui_wiring():
    from pathlib import Path
    st = Path(__file__).resolve().parent.parent / "static"
    pc, mo, html = (st / "pc.js").read_text(encoding="utf-8"), (st / "mobile.js").read_text(encoding="utf-8"), (st / "pc.html").read_text(encoding="utf-8")
    for js in (pc, mo):
        assert "wani.cand.sort" in js and "もっと見る" in js and "日程の近さ順" in js and "回数順" in js
        assert "recurring/statements" in js and "二重にカウント" in js and "sort=" in js
    assert 'id="rec-stmt-q"' in html and 'id="rec-stmt-res"' in html
