"""タスク詳細(issue本文・コメント・参照・関連コミット)の整形とAPI。GitHub には接続しない。"""
import task_detail as td
from test_tasks import api  # noqa: F401  (モックAPIのfixtureを再利用)


def _gql():
    return {"node": {"content": {
        "__typename": "Issue", "number": 12, "title": "T", "url": "https://github.com/o/r/issues/12", "state": "OPEN",
        "createdAt": "2026-12-01T00:00:00Z", "updatedAt": "2026-12-10T00:00:00Z", "closedAt": None, "body": "本文\r\n2行目",
        "author": {"login": "alice", "url": "https://github.com/alice"},
        "labels": {"nodes": [{"name": "bug", "color": "d73a4a"}]}, "assignees": {"nodes": [{"login": "bob"}]},
        "repository": {"nameWithOwner": "o/r"},
        "comments": {"totalCount": 31, "pageInfo": {"hasNextPage": True, "endCursor": "C30"},
                     "nodes": [{"author": {"login": "bob"}, "createdAt": "2026-12-02T00:00:00Z", "url": "u", "body": "@alice 見ました"}, None]},
        "timelineItems": {"totalCount": 3, "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [
            {"__typename": "ClosedEvent", "createdAt": "2026-12-09T00:00:00Z", "actor": {"login": "bob"},
             "closer": {"__typename": "Commit", "abbreviatedOid": "abc1234", "messageHeadline": "fix #12", "url": "cu"}},
            {"__typename": "CrossReferencedEvent", "createdAt": "2026-12-03T00:00:00Z", "actor": {"login": "alice"},
             "source": {"__typename": "PullRequest", "number": 15, "title": "PR", "url": "pu", "state": "MERGED", "merged": True,
                        "repository": {"nameWithOwner": "o/r2"}}},
            {"__typename": "ReferencedEvent", "createdAt": "2026-12-04T00:00:00Z", "actor": {"login": "alice"},
             "commit": {"abbreviatedOid": "def5678", "messageHeadline": "wip", "url": "du"}, "commitRepository": {"nameWithOwner": "o/r"}},
        ]},
    }}}


def test_normalize_issue():
    d = td.normalize(_gql())
    assert d["ok"] and d["kind"] == "issue" and d["body"] == "本文\n2行目" and d["author"]["login"] == "alice"
    assert d["labels"] == [{"name": "bug", "color": "d73a4a"}] and d["assignees"] == ["bob"]
    assert d["comments"]["total"] == 31 and d["comments"]["has_more"] and d["comments"]["cursor"] == "C30"
    assert len(d["comments"]["items"]) == 1                      # None は除外
    kinds = [e["kind"] for e in d["timeline"]["items"]]
    assert kinds == ["referenced_by", "commit", "closed"]       # 時系列に並べ替え
    ref = d["timeline"]["items"][0]["ref"]
    assert ref["type"] == "pr" and ref["number"] == 15 and ref["repo"] == "o/r2"
    assert d["timeline"]["items"][2]["ref"] == {"type": "commit", "oid": "abc1234", "title": "fix #12", "url": "cu"}


def test_normalize_missing_content_and_draft():
    assert td.normalize({"node": {"content": None}})["ok"] is False
    assert td.normalize({"node": None})["ok"] is False
    d = td.normalize({"node": {"content": {"__typename": "DraftIssue", "title": "D", "body": "b", "createdAt": "x", "updatedAt": "y", "creator": {"login": "me"}}}})
    assert d["ok"] and d["kind"] == "draft" and d["author"]["login"] == "me"


def test_long_body_is_clipped():
    g = _gql(); g["node"]["content"]["body"] = "x" * (td.BODY_LIMIT + 10)
    assert "省略" in td.normalize(g)["body"]


def test_detail_api_mock_and_not_found(api):  # noqa: F811
    tid = api.get("/api/state").json()["tasks"][0]["item_id"]
    r = api.get(f"/api/tasks/{tid}/detail")
    assert r.status_code == 200 and r.json()["ok"] and "comments" in r.json() and "timeline" in r.json()
    assert api.get("/api/tasks/nope/detail").status_code == 404


def test_detail_api_reports_failure_reason(api, monkeypatch):  # noqa: F811
    import main
    def boom(*a, **k): raise RuntimeError("rate limited")
    monkeypatch.setattr(main.source, "detail", boom)
    r = api.get("/api/tasks/x/detail")
    assert r.status_code == 502 and "rate limited" in r.json()["detail"]
