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


def test_normalize_pr_extras():
    g = _gql()
    c = g["node"]["content"]
    c["__typename"] = "PullRequest"
    c.update({"merged": False, "isDraft": False, "reviewDecision": "CHANGES_REQUESTED", "baseRefName": "main", "headRefName": "feat/x",
              "additions": 10, "deletions": 2, "changedFiles": 3, "mergeable": "MERGEABLE",
              "reviews": {"totalCount": 2, "nodes": [
                  {"author": {"login": "kokko"}, "state": "COMMENTED", "submittedAt": "2026-12-05T00:00:00Z", "url": "ru", "body": "確認します"},
                  {"author": {"login": "bob"}, "state": "APPROVED", "submittedAt": "2026-12-03T00:00:00Z", "url": "ru2", "body": ""}]},
              "reviewThreads": {"totalCount": 1, "nodes": [{"isResolved": False, "isOutdated": False, "path": "a/b.py", "line": 7,
                  "comments": {"nodes": [{"author": {"login": "kokko"}, "createdAt": "2026-12-05T01:00:00Z", "url": "tu", "body": "ここ直して", "diffHunk": "@@ -1 +1 @@\n+x"}]}}]},
              "prCommits": {"totalCount": 120, "nodes": [{"commit": {"abbreviatedOid": "a1", "messageHeadline": "feat", "url": "cu", "committedDate": "2026-12-02T00:00:00Z",
                  "authors": {"nodes": [{"name": "Alice A", "user": {"login": "alice"}}]}}}]},
              "files": {"totalCount": 3, "nodes": [{"path": "a/b.py", "additions": 8, "deletions": 1, "changeType": "MODIFIED"}]},
              "lastCommit": {"nodes": [{"commit": {"statusCheckRollup": {"state": "FAILURE", "contexts": {"totalCount": 2, "nodes": [
                  {"__typename": "CheckRun", "name": "build", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "du"},
                  {"__typename": "StatusContext", "context": "ci/x", "state": "SUCCESS", "targetUrl": "tu2"}]}}}}]}})
    d = td.normalize(g)
    pr = d["pr"]
    assert d["kind"] == "pr" and pr["review_decision"] == "CHANGES_REQUESTED" and pr["head"] == "feat/x" and pr["changed_files"] == 3
    assert [r["author"] for r in pr["reviews"]["items"]] == ["bob", "kokko"]            # 時系列
    assert pr["threads"]["items"][0]["path"] == "a/b.py" and pr["threads"]["items"][0]["comments"][0]["body"] == "ここ直して"
    assert pr["commits"]["total"] == 120 and pr["commits"]["items"][0]["author"] == "alice"
    assert pr["files"]["items"][0] == {"path": "a/b.py", "add": 8, "del": 1, "type": "modified"}
    assert pr["checks"]["state"] == "FAILURE" and [c["state"] for c in pr["checks"]["items"]] == ["failure", "success"]


def test_normalize_issue_has_no_pr_block():
    assert "pr" not in td.normalize(_gql())


def test_query_does_not_write():
    assert "mutation" not in td.QUERY.lower()
