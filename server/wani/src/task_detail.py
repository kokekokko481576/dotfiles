"""タスク詳細(GitHub の issue/PR の本文・コメント・タイムライン)の取得と整形。読み取り専用。

GraphQL の応答を UI が扱いやすい形に整える(`normalize`)。コメント投稿などの書き込みは行わない。
"""
from __future__ import annotations

BODY_LIMIT = 60000      # 本文の上限(これを超える分は切る)
COMMENT_LIMIT = 20000   # コメント1件の上限

_COMMON = """
  number title url state createdAt updatedAt closedAt body
  author { login url }
  labels(first: 30) { nodes { name color } }
  assignees(first: 10) { nodes { login } }
  repository { nameWithOwner }
  comments(first: $cn, after: $ca) {
    totalCount
    pageInfo { hasNextPage endCursor }
    nodes { author { login } createdAt url body }
  }
"""
_REFS = """
  ... on CrossReferencedEvent { createdAt actor { login } isCrossRepository
    source { __typename
      ... on Issue { number title url state repository { nameWithOwner } }
      ... on PullRequest { number title url state merged repository { nameWithOwner } } } }
  ... on ReferencedEvent { createdAt actor { login }
    commit { abbreviatedOid messageHeadline url } commitRepository { nameWithOwner } }
  ... on ClosedEvent { createdAt actor { login }
    closer { __typename
      ... on Commit { abbreviatedOid messageHeadline url }
      ... on PullRequest { number title url } } }
  ... on ReopenedEvent { createdAt actor { login } }
  ... on MentionedEvent { createdAt actor { login } }
  ... on ConnectedEvent { createdAt actor { login }
    subject { __typename
      ... on Issue { number title url state }
      ... on PullRequest { number title url state } } }
"""
_ISSUE_TYPES = "CROSS_REFERENCED_EVENT, REFERENCED_EVENT, CLOSED_EVENT, REOPENED_EVENT, MENTIONED_EVENT, CONNECTED_EVENT"
_PR_TYPES = _ISSUE_TYPES  # PRのコミットは commits(下の _PR_EXTRA)で専用に取るのでタイムラインには入れない

# PR 専用の情報: レビュー・レビューコメント(スレッド)・コミット・変更ファイル・チェック結果
_PR_EXTRA = """
          isDraft reviewDecision baseRefName headRefName additions deletions changedFiles mergeable
          reviews(first: 50) { totalCount nodes { author { login } state submittedAt url body } }
          reviewThreads(first: 50) { totalCount nodes { isResolved isOutdated path line
            comments(first: 20) { nodes { author { login } createdAt url body diffHunk } } } }
          prCommits: commits(first: 100) { totalCount nodes { commit { abbreviatedOid messageHeadline url committedDate
            authors(first: 1) { nodes { name user { login } } } } } }
          files(first: 100) { totalCount nodes { path additions deletions changeType } }
          lastCommit: commits(last: 1) { nodes { commit { statusCheckRollup { state contexts(first: 50) {
            totalCount nodes { __typename
              ... on CheckRun { name status conclusion detailsUrl }
              ... on StatusContext { context state targetUrl } } } } } } }
"""

QUERY = """
query($id: ID!, $cn: Int!, $ca: String, $tn: Int!, $ta: String) {
  node(id: $id) {
    ... on ProjectV2Item {
      content {
        __typename
        ... on Issue {%(common)s
          timelineItems(first: $tn, after: $ta, itemTypes: [%(it)s]) {
            totalCount pageInfo { hasNextPage endCursor }
            nodes { __typename %(refs)s } } }
        ... on PullRequest {%(common)s merged mergedAt %(pr)s
          timelineItems(first: $tn, after: $ta, itemTypes: [%(pt)s]) {
            totalCount pageInfo { hasNextPage endCursor }
            nodes { __typename %(refs)s } } }
        ... on DraftIssue { title body createdAt updatedAt creator { login } }
      }
    }
  }
}
""" % {"common": _COMMON, "refs": _REFS, "it": _ISSUE_TYPES, "pt": _PR_TYPES, "pr": _PR_EXTRA}


def _login(x) -> str | None:
    return (x or {}).get("login")


def _clip(s, limit):
    s = (s or "").replace("\r\n", "\n")
    return s if len(s) <= limit else s[:limit].rstrip() + "\n\n…(長いため以降を省略。GitHubで全文を確認してください)"


def _ref(node: dict) -> dict | None:
    if not node:
        return None
    t = node.get("__typename")
    if t in ("Issue", "PullRequest"):
        return {"type": "pr" if t == "PullRequest" else "issue", "number": node.get("number"), "title": node.get("title"),
                "url": node.get("url"), "state": (node.get("state") or "").lower(), "merged": node.get("merged"),
                "repo": (node.get("repository") or {}).get("nameWithOwner")}
    if t == "Commit":
        return {"type": "commit", "oid": node.get("abbreviatedOid"), "title": node.get("messageHeadline"), "url": node.get("url")}
    return None


def _event(n: dict) -> dict | None:
    t = n.get("__typename")
    base = {"at": n.get("createdAt"), "actor": _login(n.get("actor"))}
    if t == "CrossReferencedEvent":
        return {**base, "kind": "referenced_by", "ref": _ref(n.get("source"))}
    if t == "ReferencedEvent":
        c = n.get("commit") or {}
        return {**base, "kind": "commit", "ref": {"type": "commit", "oid": c.get("abbreviatedOid"), "title": c.get("messageHeadline"),
                                                   "url": c.get("url"), "repo": (n.get("commitRepository") or {}).get("nameWithOwner")}}
    if t == "ClosedEvent":
        return {**base, "kind": "closed", "ref": _ref(n.get("closer"))}
    if t == "ReopenedEvent":
        return {**base, "kind": "reopened", "ref": None}
    if t == "MentionedEvent":
        return {**base, "kind": "mentioned", "ref": None}
    if t == "ConnectedEvent":
        return {**base, "kind": "connected", "ref": _ref(n.get("subject"))}
    if t == "PullRequestCommit":
        c = n.get("commit") or {}
        return {"at": c.get("committedDate"), "actor": None, "kind": "pr_commit",
                "ref": {"type": "commit", "oid": c.get("abbreviatedOid"), "title": c.get("messageHeadline"), "url": c.get("url")}}
    return None


def _pr_info(c: dict) -> dict:
    """PR専用部分(レビュー・スレッド・コミット・ファイル・チェック)を UI 用に整える。"""
    def at(x, key):
        return (x or {}).get(key) or {}
    reviews = [{"author": _login(r.get("author")), "state": r.get("state"), "at": r.get("submittedAt"), "url": r.get("url"),
                "body": _clip(r.get("body"), COMMENT_LIMIT)} for r in at(c, "reviews").get("nodes") or [] if r]
    reviews.sort(key=lambda r: r.get("at") or "")
    threads = []
    for t in at(c, "reviewThreads").get("nodes") or []:
        if not t:
            continue
        cms = [{"author": _login(m.get("author")), "at": m.get("createdAt"), "url": m.get("url"),
                "body": _clip(m.get("body"), COMMENT_LIMIT), "diff": (m.get("diffHunk") or "")[:1500]}
               for m in (t.get("comments") or {}).get("nodes") or [] if m]
        threads.append({"path": t.get("path"), "line": t.get("line"), "resolved": bool(t.get("isResolved")),
                        "outdated": bool(t.get("isOutdated")), "comments": cms})
    commits = []
    for n in at(c, "prCommits").get("nodes") or []:
        cm = (n or {}).get("commit") or {}
        au = ((cm.get("authors") or {}).get("nodes") or [{}])[0] or {}
        commits.append({"oid": cm.get("abbreviatedOid"), "title": cm.get("messageHeadline"), "url": cm.get("url"),
                        "at": cm.get("committedDate"), "author": _login(au.get("user")) or au.get("name")})
    files = [{"path": f.get("path"), "add": f.get("additions"), "del": f.get("deletions"), "type": (f.get("changeType") or "").lower()}
             for f in at(c, "files").get("nodes") or [] if f]
    roll = (((at(c, "lastCommit").get("nodes") or [{}])[0] or {}).get("commit") or {}).get("statusCheckRollup") or {}
    checks = []
    for n in (roll.get("contexts") or {}).get("nodes") or []:
        if not n:
            continue
        if n.get("__typename") == "CheckRun":
            done = (n.get("status") or "") == "COMPLETED"
            checks.append({"name": n.get("name"), "state": (n.get("conclusion") or "").lower() if done else (n.get("status") or "").lower(),
                           "url": n.get("detailsUrl")})
        else:
            checks.append({"name": n.get("context"), "state": (n.get("state") or "").lower(), "url": n.get("targetUrl")})
    return {
        "draft": bool(c.get("isDraft")), "review_decision": c.get("reviewDecision"), "base": c.get("baseRefName"),
        "head": c.get("headRefName"), "additions": c.get("additions"), "deletions": c.get("deletions"),
        "changed_files": c.get("changedFiles"), "mergeable": c.get("mergeable"),
        "reviews": {"total": at(c, "reviews").get("totalCount", 0), "items": reviews},
        "threads": {"total": at(c, "reviewThreads").get("totalCount", 0), "items": threads},
        "commits": {"total": at(c, "prCommits").get("totalCount", 0), "items": commits},
        "files": {"total": at(c, "files").get("totalCount", 0), "items": files},
        "checks": {"state": roll.get("state"), "total": (roll.get("contexts") or {}).get("totalCount", 0), "items": checks},
    }


def normalize(data: dict) -> dict:
    """GraphQL の `data` を UI 用に整える。content が取れない(権限なし等)場合は ok=False。"""
    content = ((data or {}).get("node") or {}).get("content")
    if not content:
        return {"ok": False, "error": "詳細を取得できませんでした(項目が見つからないか、リポジトリを読む権限がありません)"}
    typ = content.get("__typename")
    if typ == "DraftIssue":
        return {"ok": True, "kind": "draft", "number": None, "title": content.get("title"), "url": "", "state": "draft",
                "repo": "", "author": {"login": _login(content.get("creator"))}, "created_at": content.get("createdAt"),
                "updated_at": content.get("updatedAt"), "closed_at": None, "labels": [], "assignees": [],
                "body": _clip(content.get("body"), BODY_LIMIT),
                "comments": {"total": 0, "items": [], "has_more": False, "cursor": None},
                "timeline": {"total": 0, "items": [], "has_more": False, "cursor": None}}
    comments = content.get("comments") or {}
    tl = content.get("timelineItems") or {}
    events = [e for e in (_event(n) for n in tl.get("nodes") or [] if n) if e]
    events.sort(key=lambda e: e.get("at") or "")
    out = {
        "ok": True, "kind": "pr" if typ == "PullRequest" else "issue",
        "number": content.get("number"), "title": content.get("title"), "url": content.get("url"),
        "state": ("merged" if content.get("merged") else (content.get("state") or "").lower()),
        "repo": (content.get("repository") or {}).get("nameWithOwner"),
        "author": {"login": _login(content.get("author")), "url": (content.get("author") or {}).get("url")},
        "created_at": content.get("createdAt"), "updated_at": content.get("updatedAt"), "closed_at": content.get("closedAt"),
        "labels": [{"name": l["name"], "color": l.get("color")} for l in (content.get("labels") or {}).get("nodes", []) if l],
        "assignees": [a["login"] for a in (content.get("assignees") or {}).get("nodes", []) if a],
        "body": _clip(content.get("body"), BODY_LIMIT),
        "comments": {
            "total": comments.get("totalCount", 0), "has_more": bool((comments.get("pageInfo") or {}).get("hasNextPage")),
            "cursor": (comments.get("pageInfo") or {}).get("endCursor"),
            "items": [{"author": _login(c.get("author")), "created_at": c.get("createdAt"), "url": c.get("url"),
                       "body": _clip(c.get("body"), COMMENT_LIMIT)} for c in comments.get("nodes") or [] if c],
        },
        "timeline": {
            "total": tl.get("totalCount", 0), "has_more": bool((tl.get("pageInfo") or {}).get("hasNextPage")),
            "cursor": (tl.get("pageInfo") or {}).get("endCursor"), "items": events,
        },
    }
    if typ == "PullRequest":
        out["pr"] = _pr_info(content)
    return out


def mock_detail(task: dict) -> dict:
    """モック用。タスクの body と、あれば comments/events/pr(テスト用の任意フィールド)をそのまま使う。"""
    out = _mock_base(task)
    if task.get("kind") == "pr":
        out["kind"] = "pr"
        out["pr"] = task.get("pr_detail") or _pr_info({})
    return out


def _mock_base(task: dict) -> dict:
    return {
        "ok": True, "kind": "issue" if task.get("repo") else "draft", "number": task.get("number"), "title": task.get("title"),
        "url": task.get("url") or "", "state": "closed" if (task.get("status") or "").lower() == "done" else "open",
        "repo": task.get("repo") or "", "author": {"login": task.get("author") or "mock-user"},
        "created_at": task.get("created_at") or task.get("updated_at"), "updated_at": task.get("updated_at"), "closed_at": None,
        "labels": [{"name": l, "color": "888888"} for l in task.get("labels") or []], "assignees": task.get("assignees") or [],
        "body": task.get("body") or "",
        "comments": {"total": len(task.get("comments") or []), "items": task.get("comments") or [], "has_more": False, "cursor": None},
        "timeline": {"total": len(task.get("events") or []), "items": task.get("events") or [], "has_more": False, "cursor": None},
    }
