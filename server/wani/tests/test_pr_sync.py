"""レビュー依頼PRの同期(判定・Projectへの反映・手動移動の尊重・Done化)。GitHub には接続しない。"""
import pytest

import pr_sync

ME = "kokko"


def pr(n, author="alice", requested=(), reviews=(), events=(), draft=False, state="OPEN", url=None):
    return {"id": f"PR{n}", "repo": "o/r", "number": n, "title": f"t{n}", "url": url or f"https://github.com/o/r/pull/{n}",
            "draft": draft, "state": state, "author": author, "requested": list(requested),
            "reviews": [{"author": a, "at": at, "state": st} for a, at, st in reviews], "author_events": list(events)}


# ---- 判定 ----

def test_classify_unreviewed_is_todo():
    assert pr_sync.classify(pr(1), ME) == ("Todo", "unreviewed")


def test_classify_requested_reviewer_is_todo_even_after_my_review():
    p = pr(1, requested=["kokko"], reviews=[(ME, "2026-12-01T00:00:00Z", "COMMENTED")])
    assert pr_sync.classify(p, ME) == ("Todo", "requested")


def test_classify_author_activity_after_my_review_is_rereview():
    p = pr(1, reviews=[(ME, "2026-12-01T00:00:00Z", "COMMENTED")], events=["2026-12-02T00:00:00Z"])
    assert pr_sync.classify(p, ME) == ("Todo", "re_review")


def test_classify_reviewed_and_no_author_activity_is_review():
    p = pr(1, reviews=[(ME, "2026-12-03T00:00:00Z", "COMMENTED")], events=["2026-12-02T00:00:00Z"])
    assert pr_sync.classify(p, ME) == ("Review", "waiting_author")


def test_classify_uses_latest_review_and_ignores_pending_and_others():
    p = pr(1, reviews=[(ME, "2026-12-01T00:00:00Z", "COMMENTED"), (ME, "2026-12-05T00:00:00Z", "CHANGES_REQUESTED"),
                       ("bob", "2026-12-09T00:00:00Z", "APPROVED"), (ME, "2026-12-10T00:00:00Z", "PENDING")],
           events=["2026-12-04T00:00:00Z"])
    assert pr_sync.classify(p, ME) == ("Review", "waiting_author")


@pytest.mark.parametrize("p", [pr(1, draft=True), pr(2, author="kokko"), pr(3, state="MERGED"), pr(4, state="CLOSED")])
def test_classify_excludes_draft_own_and_closed(p):
    assert pr_sync.classify(p, ME) == (None, None)


def test_normalize_collects_only_author_activity():
    node = {"id": "X", "number": 5, "title": "t", "url": "u", "isDraft": False, "state": "OPEN", "author": {"login": "Alice"},
            "reviewRequests": {"nodes": [{"requestedReviewer": {"__typename": "User", "login": "Kokko"}}, {"requestedReviewer": {"__typename": "Team"}}]},
            "reviews": {"nodes": [{"author": {"login": "kokko"}, "submittedAt": "2026-12-01T00:00:00Z", "state": "COMMENTED"}]},
            "commits": {"nodes": [{"commit": {"committedDate": "2026-12-02T00:00:00Z"}}]},
            "comments": {"nodes": [{"author": {"login": "alice"}, "createdAt": "2026-12-03T00:00:00Z"}, {"author": {"login": "bob"}, "createdAt": "2026-12-09T00:00:00Z"}]},
            "reviewThreads": {"nodes": [{"comments": {"nodes": [{"author": {"login": "alice"}, "createdAt": "2026-12-04T00:00:00Z"}, {"author": {"login": "kokko"}, "createdAt": "2026-12-08T00:00:00Z"}]}}]}}
    p = pr_sync.normalize_pr(node, "o/r")
    assert p["author"] == "alice" and p["requested"] == ["kokko"]
    assert sorted(p["author_events"]) == ["2026-12-02T00:00:00Z", "2026-12-03T00:00:00Z", "2026-12-04T00:00:00Z"]


# ---- 同期 ----

class FakeSource:
    mock = False

    def __init__(self, tasks=None):
        self.tasks = {t["item_id"]: t for t in (tasks or [])}
        self.calls = []
        self.n = 0

    def graphql(self, q, v):
        raise AssertionError("fetch はモンキーパッチされる想定")

    def list_tasks(self, force_refresh=False):
        return [dict(t) for t in self.tasks.values()]

    def add_content_item(self, content_id):
        self.n += 1
        iid = f"item-{self.n}"
        self.calls.append(("add", content_id))
        n = int(content_id[2:])
        self.tasks[iid] = {"item_id": iid, "url": f"https://github.com/o/r/pull/{n}", "status": "", "category": None}
        return iid

    def update_status(self, iid, status):
        self.calls.append(("status", iid, status))
        self.tasks[iid]["status"] = status
        return {"ok": True}

    def update_category(self, iid, cat):
        self.calls.append(("cat", iid, cat))
        self.tasks[iid]["category"] = cat
        return {"ok": True}


@pytest.fixture
def sync_env(tmp_path, monkeypatch):
    monkeypatch.setattr(pr_sync, "SYNC_FILE", tmp_path / "review_sync.json")
    monkeypatch.setattr(pr_sync, "DATA_DIR", tmp_path)
    state = {"prs": [], "states": {}}
    monkeypatch.setattr(pr_sync, "fetch_open_prs", lambda g, repos: (ME, state["prs"]))
    monkeypatch.setattr(pr_sync, "fetch_states", lambda g, ids: {i: state["states"].get(i, "OPEN") for i in ids})
    return state


def test_first_sync_adds_targets_with_todo_and_category(sync_env):
    sync_env["prs"] = [pr(1), pr(2, reviews=[(ME, "2026-12-03T00:00:00Z", "COMMENTED")]), pr(3, draft=True), pr(4, author=ME)]
    src = FakeSource()
    r = pr_sync.sync(src)
    assert r["ok"] and r["targets"] == 2 and len(r["added"]) == 2
    assert [c for c in src.calls if c[0] == "add"] == [("add", "PR1"), ("add", "PR2")]   # draft/自分のPRは入れない
    st = {t["url"][-1]: t for t in src.tasks.values()}
    assert st["1"]["status"] == "Todo" and st["2"]["status"] == "Review"
    assert st["1"]["category"] == "バイト" and st["2"]["category"] == "バイト"
    tracked = pr_sync.load()["items"]
    assert len(tracked) == 2 and all(e["auto_status"] for e in tracked.values())


def test_second_sync_is_idempotent_and_keeps_manual_move(sync_env):
    sync_env["prs"] = [pr(1)]
    src = FakeSource()
    pr_sync.sync(src)
    iid = next(iter(src.tasks))
    src.tasks[iid]["status"] = "In Progress"          # 本人がドラッグ
    src.calls.clear()
    r = pr_sync.sync(src)
    assert r["ok"] and not r["added"] and not r["moved"] and src.calls == []
    assert src.tasks[iid]["status"] == "In Progress"   # 判定(Todo)が変わらない間は上書きしない


def test_state_change_moves_card_to_review_and_back(sync_env):
    sync_env["prs"] = [pr(1)]
    src = FakeSource()
    pr_sync.sync(src)
    iid = next(iter(src.tasks))
    sync_env["prs"] = [pr(1, reviews=[(ME, "2026-12-05T00:00:00Z", "COMMENTED")], events=["2026-12-04T00:00:00Z"])]
    r = pr_sync.sync(src)
    assert src.tasks[iid]["status"] == "Review" and len(r["moved"]) == 1
    sync_env["prs"] = [pr(1, reviews=[(ME, "2026-12-05T00:00:00Z", "COMMENTED")], events=["2026-12-06T00:00:00Z"])]
    r = pr_sync.sync(src)
    assert src.tasks[iid]["status"] == "Todo" and "re_review" == pr_sync.load()["items"][iid]["phase"]


def test_merged_or_closed_goes_done_once(sync_env):
    sync_env["prs"] = [pr(1), pr(2)]
    src = FakeSource()
    pr_sync.sync(src)
    sync_env["prs"] = []                                # 両方openから消えた
    sync_env["states"] = {"PR1": "MERGED", "PR2": "CLOSED"}
    r = pr_sync.sync(src)
    assert len(r["done"]) == 2 and all(t["status"] == "Done" for t in src.tasks.values())
    src.calls.clear()
    assert pr_sync.sync(src)["done"] == [] and src.calls == []   # 2回目は何もしない


def test_existing_project_item_is_adopted_without_touching(sync_env):
    sync_env["prs"] = [pr(1)]
    src = FakeSource([{"item_id": "mine", "url": "https://github.com/o/r/pull/1", "status": "In Progress", "category": "研究"}])
    r = pr_sync.sync(src)
    assert r["adopted"] and not r["added"] and src.calls == []
    assert src.tasks["mine"]["status"] == "In Progress" and src.tasks["mine"]["category"] == "研究"
    assert pr_sync.annotate([{"item_id": "mine"}])[0]["review_sync"]["adopted"] is True


def test_removed_from_project_is_not_readded(sync_env):
    sync_env["prs"] = [pr(1)]
    src = FakeSource()
    pr_sync.sync(src)
    src.tasks.clear()                                   # 本人がProjectから外した
    src.calls.clear()
    r = pr_sync.sync(src)
    assert not r["added"] and src.calls == []


def test_failure_reports_reason_and_does_not_raise(sync_env, monkeypatch):
    def boom(g, repos):
        raise RuntimeError("repo を読めません")
    monkeypatch.setattr(pr_sync, "fetch_open_prs", boom)
    r = pr_sync.sync(FakeSource())
    assert r["ok"] is False and "読めません" in r["error"]
    assert pr_sync.status()["last"]["ok"] is False


def test_mock_mode_is_noop_and_annotate_marks_cards(sync_env):
    class M(FakeSource):
        mock = True
    assert pr_sync.sync(M())["mock"] is True
    sync_env["prs"] = [pr(1)]
    src = FakeSource()
    pr_sync.sync(src)
    iid = next(iter(src.tasks))
    a = pr_sync.annotate([{"item_id": iid}, {"item_id": "other"}])
    assert a[0]["review_sync"] == {"phase": "unreviewed", "label": "未レビュー", "adopted": False} and "review_sync" not in a[1]


def test_setup_retries_until_item_is_visible(sync_env, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    sync_env["prs"] = [pr(1)]

    class Laggy(FakeSource):
        miss = 2
        def update_status(self, iid, status):
            if self.miss:
                self.miss -= 1
                return {"ok": False, "error": "item_id が見つかりません"}
            return super().update_status(iid, status)
    src = Laggy()
    r = pr_sync.sync(src)
    iid = next(iter(src.tasks))
    assert not r["errors"] and src.tasks[iid]["status"] == "Todo" and src.tasks[iid]["category"] == "バイト"
    assert pr_sync.load()["items"][iid]["setup_done"] is True


def test_failed_setup_is_retried_next_sync_without_readding(sync_env, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    sync_env["prs"] = [pr(1)]

    class Down(FakeSource):
        down = True
        def update_status(self, iid, status):
            if self.down:
                return {"ok": False, "error": "反映待ち"}
            return super().update_status(iid, status)
    src = Down()
    r = pr_sync.sync(src)
    iid = next(iter(src.tasks))
    assert r["errors"] and pr_sync.load()["items"][iid]["setup_done"] is False
    src.down = False
    src.calls.clear()
    r = pr_sync.sync(src)
    assert not r["errors"] and not r["added"] and ("add", "PR1") not in src.calls
    assert src.tasks[iid]["status"] == "Todo" and src.tasks[iid]["category"] == "バイト"
    assert pr_sync.load()["items"][iid]["setup_done"] is True
