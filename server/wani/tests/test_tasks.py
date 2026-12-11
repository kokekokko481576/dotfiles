"""タスク運用ルール(In Progress上限・目安の計算)と、拡張したタスクAPI(モックモード)のテスト。"""
import importlib
import sys
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

import task_rules as tr


def T(i, status, cat=None, **kw):
    return {"item_id": i, "title": i, "status": status, "category": cat, **kw}


# ---------------------------------------------------------------- ルール(純粋関数)
def test_wip_limit_per_category():
    tasks = [T("a", "In Progress", "研究"), T("b", "In Progress", "研究"), T("c", "In Progress", "研究"),
             T("d", "Todo", "研究"), T("e", "Todo", "生活・趣味"), T("f", "Todo", None), T("g", "Todo", "ロボコン運営")]
    w = tr.wip_check(tasks, "d", "In Progress")
    assert w and w["code"] == "wip_limit" and w["limit"] == 3 and w["current"] == 3 and w["category"] == "研究"
    assert tr.wip_check(tasks, "e", "In Progress") is None            # 生活・趣味は 0/2
    assert tr.wip_check(tasks, "f", "In Progress") is None            # 未分類は上限なし
    assert tr.wip_check(tasks, "g", "In Progress") is None            # ロボコン運営は上限未指定
    assert tr.wip_check(tasks, "d", "Review") is None                 # In Progress 以外への移動は対象外
    assert tr.wip_check(tasks, "a", "In Progress") is None            # すでに In Progress


def test_wip_limit_leisure_is_two():
    tasks = [T("a", "In Progress", "生活・趣味"), T("b", "In Progress", "生活・趣味"), T("c", "Todo", "生活・趣味")]
    assert tr.wip_check(tasks, "c", "in progress")["limit"] == 2      # 大文字小文字は無視


def test_capacity_needs_enough_history_and_explains_method():
    c = tr.capacity({"2026-12-01": {"done": 2}}, date(2026, 12, 11), [], None)
    assert c["target"] is None and "目安は出しません" in " ".join(c["method"])
    hist = {f"2026-12-0{i}": {"done": 3} for i in range(1, 6)}
    c = tr.capacity(hist, date(2026, 12, 11), [], {"total_min": 430, "need_min": 430})
    assert c["baseline"] == 3.0 and c["factor"] == 1.0 and c["target"] == 3
    assert any("平均" in m for m in c["method"]) and "大きさ" in c["caveat"]


def test_capacity_sleep_adjustment_is_bounded_and_today_excluded():
    hist = {f"2026-12-0{i}": {"done": 4} for i in range(1, 6)}
    hist["2026-12-11"] = {"done": 1}                                   # 今日は実績に入れず、残り計算にだけ使う
    c = tr.capacity(hist, date(2026, 12, 11), [], {"total_min": 100, "need_min": 430})
    assert c["factor"] == 0.7 and c["target"] == 3 and c["done_today"] == 1 and c["remaining"] == 2
    c = tr.capacity(hist, date(2026, 12, 11), [], {"total_min": 400, "need_min": 430})  # 93% は補正なし
    assert c["factor"] == 1.0


def test_capacity_uses_project_done_dates_and_manual_default():
    log = [f"2026-12-0{d}T03:00:00Z" for d in (1, 1, 2, 3, 3, 3)]       # 3日 / 計6件(日ごとに wani記録と比べて多い方)
    c = tr.capacity({"2026-12-03": {"done": 1}}, date(2026, 12, 11), [], None, log)
    assert c["active_days"] == 3 and c["total_done"] == 6 and c["baseline"] == 2.0 and c["target"] == 2
    c = tr.capacity({}, date(2026, 12, 11), [], None, [], manual_default=3)     # 実績不足のときだけ手動の暫定値
    assert c["target"] == 3 and c["manual"] is True and "手動設定" in " ".join(c["method"])
    assert tr.capacity({}, date(2026, 12, 11), [], None, [])["target"] is None


def test_capacity_hints_count_due():
    tasks = [T("a", "Todo", due="2026-12-10"), T("b", "In Progress", due="2026-12-11"), T("c", "wish list", due="2026-12-01")]
    h = tr.capacity({}, date(2026, 12, 11), tasks)["hints"]
    assert h == {"overdue": 1, "due_today": 1, "in_progress": 1}      # wish list は数えない


def test_days_since():
    now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
    assert tr.days_since("2026-12-04T11:00:00Z", now) == 7 and tr.days_since(None, now) is None


# ---------------------------------------------------------------- API(モックモード)
@pytest.fixture
def api(tmp_path, monkeypatch):
    static = tmp_path / "static"; static.mkdir(); (static / "index.html").write_text("<html>wani</html>")
    for k in ("GITHUB_TOKEN", "GITHUB_PROJECT_OWNER", "GITHUB_PROJECT_NUMBER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data")); monkeypatch.setenv("STATIC_DIR", str(static))
    monkeypatch.setenv("WANI_DB_PATH", str(tmp_path / "m.db"))
    monkeypatch.setenv("HEALTH_DATA_DIR", str(tmp_path / "nohealth"))
    monkeypatch.setenv("N8N_TODAY_SCHEDULE_URL", "http://127.0.0.1:9/x"); monkeypatch.setenv("N8N_TODOS_URL", "http://127.0.0.1:9/x")
    for m in ("main", "store", "github_tasks", "mood", "money_api", "db"):
        sys.modules.pop(m, None)
    return TestClient(importlib.import_module("main").app)


def test_state_exposes_categories_and_rules(api):
    s = api.get("/api/state").json()
    assert s["categories"] == ["バイト", "研究", "生活・趣味", "ロボコン運営"]
    assert s["rules"]["wip_limits"] == {"バイト": 3, "研究": 3, "生活・趣味": 2} and s["rules"]["review_stale_days"] == 7
    assert s["rules"]["workflow"] == ["waiting", "Todo", "In Progress", "Review", "Done"]


def test_quick_add_with_category_status_due(api):
    r = api.post("/api/tasks", json={"title": "新タスク", "category": "研究", "status": "waiting", "due": "2026-12-20"})
    assert r.status_code == 200
    t = r.json()["task"]
    assert (t["category"], t["status"], t["due"]) == ("研究", "waiting", "2026-12-20") and t["updated_at"]
    assert api.post("/api/tasks", json={"title": "x", "category": "存在しない"}).status_code == 400
    assert api.post("/api/tasks", json={"title": "x", "status": "nope"}).status_code == 400
    assert api.post("/api/tasks", json={"title": "x", "due": "20261220"}).status_code == 400
    plain = api.post("/api/tasks", json={"title": "従来どおり"}).json()["task"]      # 既存呼び出しの互換
    assert plain["status"] == "Todo" and plain["category"] is None


def test_category_update_and_clear(api):
    tid = api.get("/api/state").json()["tasks"][0]["item_id"]
    assert api.post(f"/api/tasks/{tid}/category", json={"category": "バイト"}).json()["task"]["category"] == "バイト"
    assert api.post(f"/api/tasks/{tid}/category", json={"category": None}).json()["task"]["category"] is None
    assert api.post(f"/api/tasks/{tid}/category", json={"category": "??"}).status_code == 400
    assert api.post("/api/tasks/none/category", json={"category": "研究"}).status_code == 400


def test_status_update_warns_but_never_moves_unasked(api):
    ids = [api.post("/api/tasks", json={"title": f"研究{i}", "category": "研究", "status": "In Progress"}).json()["task"]["item_id"] for i in range(3)]
    extra = api.post("/api/tasks", json={"title": "4つ目", "category": "研究", "status": "Todo"}).json()["task"]["item_id"]
    r = api.post(f"/api/tasks/{extra}/status", json={"status": "In Progress", "check_wip": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "wip_limit" and r.json()["detail"]["limit"] == 3
    st = {t["item_id"]: t["status"] for t in api.get("/api/state").json()["tasks"]}
    assert st[extra] == "Todo"                                         # 警告時は動かない
    ok = api.post(f"/api/tasks/{extra}/status", json={"status": "In Progress", "check_wip": True, "force": True})
    assert ok.status_code == 200
    # check_wip を付けない従来の呼び出し(Discord等)は従来どおり通る
    other = api.post("/api/tasks", json={"title": "5つ目", "category": "研究"}).json()["task"]["item_id"]
    assert api.post(f"/api/tasks/{other}/status", json={"status": "In Progress"}).status_code == 200


def test_capacity_endpoint_works_without_sleep(api):
    c = api.get("/api/capacity").json()
    assert "method" in c and c["target"] is None and c["sleep"] is None and "hints" in c


def test_body_is_clipped_for_state_payload():
    import github_tasks
    assert github_tasks._clip_body(None) == ""
    assert github_tasks._clip_body("a\r\nb") == "a\nb"
    out = github_tasks._clip_body("x" * 5000)
    assert len(out) == 2001 and out.endswith("…")
