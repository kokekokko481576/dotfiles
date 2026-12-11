"""レビュー依頼PRをタスクボード(Projects V2)へ同期する。

方針(ADR 0013):
- 対象リポジトリ(WANI_REVIEW_REPOS)の「open・非draft・作者が自分ではない」PRのうち、
  自分(WANI_REVIEW_USER。未設定ならトークンの持ち主)がレビューすべきものだけを扱う。
  リポジトリのissueは追加しない。
- 判定(classify):
    レビュー依頼(requested reviewer)が自分 / 自分のレビューがまだ無い / 自分の最新レビュー後に作者の
    コミットか返信がある → Todo(再レビュー待ちを含む)
    自分がレビュー済みで、その後に作者の動きが無い → Review(作者対応待ち)
- Projectへの反映: 新規はTodo+カテゴリ(既定「バイト」)で追加。2回目以降は「判定が変わった時だけ」列を動かし、
  判定が変わらない間は本人が手でドラッグした列を上書きしない。merge/closeされたPRはDoneへ。
- 同期対象PRの識別は Project のフィールドを増やさず、DATA_DIR/review_sync.json に item_id を記録する。
  (すでに本人がProjectへ入れていたPRは「引き取り」扱いで、列には触らない。)
- GitHubへの書き込みは「Projectへ項目追加」「Status/カテゴリ更新」だけ。PR・issue本体は変更しない。
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

DATA_DIR = Path(os.environ.get("DATA_DIR", "/app/data"))
SYNC_FILE = DATA_DIR / "review_sync.json"

REPOS = [r.strip() for r in os.environ.get("WANI_REVIEW_REPOS", "kokekokko481576/Go2_deploy").split(",") if r.strip()]
CATEGORY = os.environ.get("WANI_REVIEW_CATEGORY", "バイト")
ME_OVERRIDE = os.environ.get("WANI_REVIEW_USER", "").strip()
try:
    INTERVAL_MIN = int(os.environ.get("WANI_REVIEW_SYNC_MINUTES", "30") or 0)
except ValueError:
    INTERVAL_MIN = 30

PHASE_LABEL = {
    "requested": "レビュー依頼",
    "unreviewed": "未レビュー",
    "re_review": "再レビュー待ち",
    "waiting_author": "作者対応待ち",
}

_PRS_QUERY = """
query($owner: String!, $name: String!) {
  viewer { login }
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: 50, orderBy: {field: UPDATED_AT, direction: DESC}) {
      nodes {
        id number title url isDraft state
        author { login }
        reviewRequests(first: 20) { nodes { requestedReviewer { __typename ... on User { login } } } }
        reviews(last: 50) { nodes { author { login } submittedAt state } }
        commits(last: 1) { nodes { commit { committedDate } } }
        comments(last: 30) { nodes { author { login } createdAt } }
        reviewThreads(last: 50) { nodes { comments(last: 10) { nodes { author { login } createdAt } } } }
      }
    }
  }
}
"""

_STATES_QUERY = """
query($ids: [ID!]!) {
  nodes(ids: $ids) { ... on PullRequest { id state merged } }
}
"""


def _login(x) -> str:
    return ((x or {}).get("login") or "").lower()


def normalize_pr(node: dict, repo: str) -> dict:
    """GraphQLのPRノードを判定に必要な最小形にする。"""
    reqs = []
    for n in (node.get("reviewRequests") or {}).get("nodes") or []:
        rr = (n or {}).get("requestedReviewer") or {}
        if rr.get("login"):
            reqs.append(rr["login"].lower())
    reviews = [{"author": _login(r.get("author")), "at": r.get("submittedAt"), "state": r.get("state")}
               for r in (node.get("reviews") or {}).get("nodes") or [] if r]
    author_events: list[str] = []
    author = _login(node.get("author"))
    for c in (node.get("comments") or {}).get("nodes") or []:
        if c and _login(c.get("author")) == author and c.get("createdAt"):
            author_events.append(c["createdAt"])
    for th in (node.get("reviewThreads") or {}).get("nodes") or []:
        for c in ((th or {}).get("comments") or {}).get("nodes") or []:
            if c and _login(c.get("author")) == author and c.get("createdAt"):
                author_events.append(c["createdAt"])
    for cm in (node.get("commits") or {}).get("nodes") or []:
        d = ((cm or {}).get("commit") or {}).get("committedDate")
        if d:
            author_events.append(d)
    return {"id": node["id"], "repo": repo, "number": node["number"], "title": node.get("title"), "url": node.get("url"),
            "draft": bool(node.get("isDraft")), "state": node.get("state") or "OPEN", "author": author,
            "requested": reqs, "reviews": reviews, "author_events": author_events}


def classify(pr: dict, me: str) -> tuple[str | None, str | None]:
    """(望ましい列, フェーズ)を返す。対象外なら (None, None)。列は 'Todo' か 'Review'。"""
    me = me.lower()
    if pr["state"] != "OPEN" or pr["draft"] or pr["author"] == me:
        return None, None
    if me in pr["requested"]:
        return "Todo", "requested"
    mine = [r["at"] for r in pr["reviews"] if r["author"] == me and r.get("state") != "PENDING" and r.get("at")]
    if not mine:
        return "Todo", "unreviewed"
    last = max(mine)
    if any(t > last for t in pr["author_events"]):
        return "Todo", "re_review"
    return "Review", "waiting_author"


# ---- 状態ファイル ----

_lock = threading.Lock()


def load() -> dict:
    try:
        d = json.loads(SYNC_FILE.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            d.setdefault("items", {})
            return d
    except (OSError, ValueError):
        pass
    return {"items": {}, "last": None}


def save(d: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SYNC_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(SYNC_FILE)


def annotate(tasks: list[dict]) -> list[dict]:
    """/api/state 用: 同期対象PRのカードに review_sync(フェーズ表示)を付ける。元のリストは変えない。"""
    items = load()["items"]
    if not items:
        return tasks
    out = []
    for t in tasks:
        e = items.get(t["item_id"])
        if e and not e.get("finished"):
            t = {**t, "review_sync": {"phase": e.get("phase"), "label": PHASE_LABEL.get(e.get("phase") or "", ""),
                                      "adopted": bool(e.get("adopted"))}}
        out.append(t)
    return out


# ---- GitHub 取得 ----

def fetch_open_prs(graphql, repos: list[str]) -> tuple[str, list[dict]]:
    me, prs = ME_OVERRIDE, []
    for repo in repos:
        owner, _, name = repo.partition("/")
        data = graphql(_PRS_QUERY, {"owner": owner, "name": name})
        me = me or _login(data.get("viewer"))
        r = data.get("repository")
        if not r:
            raise RuntimeError(f"{repo} を読めません(権限またはリポジトリ名を確認してください)")
        prs += [normalize_pr(n, repo) for n in r["pullRequests"]["nodes"] if n]
    return me, prs


def fetch_states(graphql, ids: list[str]) -> dict[str, str]:
    """PRノードID→ 'OPEN'/'CLOSED'/'MERGED'。"""
    out: dict[str, str] = {}
    for i in range(0, len(ids), 50):
        data = graphql(_STATES_QUERY, {"ids": ids[i:i + 50]})
        for n in data.get("nodes") or []:
            if n:
                out[n["id"]] = "MERGED" if n.get("merged") else n.get("state")
    return out


# ---- 同期本体 ----

def sync(source, now: datetime | None = None) -> dict:
    """1回分の同期を実行して結果の要約を返す(失敗は ok=False と理由)。"""
    now = now or datetime.now(timezone.utc)
    if source.mock:
        return {"ok": False, "mock": True, "error": "モックモードではPR同期は動きません(GITHUB_TOKEN未設定)"}
    if not _lock.acquire(blocking=False):
        return {"ok": False, "error": "同期が実行中です"}
    try:
        return _sync(source, now)
    finally:
        _lock.release()


def _setup_item(source, iid: str, status: str, label: str, errors: list[str], tries: int = 6, wait: float = 1.5) -> bool:
    """追加直後の項目に Status とカテゴリを設定する。GitHub側の反映が遅れて一覧に出ない間はリトライする。
    成功したら True。失敗は errors に理由を積み、呼び出し側が次回の同期でやり直す(setup_done を立てない)。"""
    import time
    last = "不明"
    for i in range(tries):
        source.list_tasks(force_refresh=True)
        r = source.update_status(iid, status)
        if r.get("ok"):
            last = None
            break
        last = r.get("error")
        time.sleep(wait)
    if last:
        errors.append(f"{label}: 列の設定に失敗(次回の同期で再試行): {last}")
        return False
    if CATEGORY:
        r = source.update_category(iid, CATEGORY)
        if not r.get("ok"):
            errors.append(f"{label}: カテゴリ設定に失敗(次回の同期で再試行): {r.get('error')}")
            return False
    return True


def _sync(source, now: datetime) -> dict:
    res = {"ok": True, "at": now.isoformat(timespec="seconds"), "repos": REPOS,
           "added": [], "moved": [], "done": [], "adopted": [], "skipped": [], "targets": 0, "errors": []}
    st = load()
    try:
        me, prs = fetch_open_prs(source.graphql, REPOS)
        tasks = source.list_tasks(force_refresh=True)
        by_item = {t["item_id"]: t for t in tasks}
        by_url = {t["url"]: t for t in tasks if t.get("url")}
        items = st["items"]
        by_pr = {e["pr_id"]: iid for iid, e in items.items() if e.get("pr_id")}
        open_ids = set()

        # 追加済みだが列/カテゴリの設定が終わっていない項目を仕上げる(前回の失敗の自己修復)
        for iid, e in items.items():
            if e.get("adopted") or e.get("finished") or e.get("setup_done"):
                continue
            if iid in by_item and e.get("desired"):
                e["setup_done"] = _setup_item(source, iid, e["desired"], f"{e['repo']}#{e['number']}", res["errors"], tries=2)

        for pr in prs:
            open_ids.add(pr["id"])
            desired, phase = classify(pr, me)
            if desired is None:
                continue
            res["targets"] += 1
            label = f"{pr['repo']}#{pr['number']}"
            iid = by_pr.get(pr["id"])
            if iid is None:
                exist = by_url.get(pr["url"])
                if exist:  # 本人がすでにProjectへ入れていた: 引き取るが列は触らない
                    items[exist["item_id"]] = {"pr_id": pr["id"], "repo": pr["repo"], "number": pr["number"], "adopted": True,
                                               "desired": desired, "phase": phase, "auto_status": None, "since": res["at"]}
                    res["adopted"].append(label)
                    continue
                item_id = source.add_content_item(pr["id"])
                items[item_id] = {"pr_id": pr["id"], "repo": pr["repo"], "number": pr["number"], "adopted": False,
                                  "desired": desired, "phase": phase, "auto_status": desired, "since": res["at"],
                                  "setup_done": False}
                save(st)  # 追加済みを先に記録(以降で失敗しても二重追加しない)
                items[item_id]["setup_done"] = _setup_item(source, item_id, desired, label, res["errors"])
                res["added"].append(f"{label} → {desired}")
                continue
            e = items[iid]
            e["phase"] = phase
            e.pop("finished", None)
            if e.get("desired") != desired:
                # 判定が変わった時だけ列を動かす(本人の手動移動は、判定が同じ間は尊重する)
                t = by_item.get(iid)
                if t is None:
                    res["skipped"].append(f"{label}(Projectから外されています)")
                elif t["status"] != desired:
                    r = source.update_status(iid, desired)
                    if r.get("ok"):
                        res["moved"].append(f"{label}: {t['status']} → {desired}")
                        e["auto_status"] = desired
                    else:
                        res["errors"].append(f"{label}: 移動に失敗: {r.get('error')}")
                        continue
                e["desired"] = desired
            else:
                e["desired"] = desired

        # 追跡中でopen一覧に無い = merge/close済み(またはdraft化等)。状態を見てDoneへ
        gone = [e["pr_id"] for e in items.values() if e.get("pr_id") and e["pr_id"] not in open_ids and not e.get("finished")]
        if gone:
            states = fetch_states(source.graphql, gone)
            for iid, e in list(items.items()):
                if e.get("pr_id") not in gone:
                    continue
                s = states.get(e["pr_id"])
                if s in ("MERGED", "CLOSED"):
                    t = by_item.get(iid)
                    if t and (t["status"] or "").casefold() != "done":
                        r = source.update_status(iid, "Done")
                        if r.get("ok"):
                            res["done"].append(f"{e['repo']}#{e['number']}: {s}")
                        else:
                            res["errors"].append(f"{e['repo']}#{e['number']}: Done移動に失敗: {r.get('error')}")
                            continue
                    e["finished"] = s
    except Exception as ex:  # ネットワーク・権限など。ボード操作は止めず理由だけ残す
        log.exception("レビューPR同期に失敗")
        res["ok"] = False
        res["error"] = f"{type(ex).__name__}: {str(ex)[:300]}"
    st["last"] = {k: res.get(k) for k in ("ok", "at", "error", "added", "moved", "done", "adopted", "skipped", "targets", "errors", "repos")}
    save(st)
    if res["added"] or res["moved"] or res["done"]:
        log.info("レビューPR同期: 追加%s 移動%s Done%s", res["added"], res["moved"], res["done"])
    return res


def status() -> dict:
    st = load()
    return {"enabled": True, "repos": REPOS, "category": CATEGORY, "interval_min": INTERVAL_MIN, "last": st.get("last"),
            "tracked": len([1 for e in st["items"].values() if not e.get("finished")])}


def start_background(source) -> None:
    """定期同期のスレッドを起動する(モック/間隔0なら何もしない)。"""
    if source.mock or INTERVAL_MIN <= 0:
        return

    def loop():
        import time
        time.sleep(20)  # 起動直後はアプリの初期化を優先
        while True:
            try:
                sync(source)
            except Exception:
                log.exception("レビューPR同期スレッドで例外")
            time.sleep(INTERVAL_MIN * 60)

    threading.Thread(target=loop, name="review-sync", daemon=True).start()
