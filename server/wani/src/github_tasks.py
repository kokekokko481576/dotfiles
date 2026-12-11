"""
GitHub Projects V2クライアント + モックフォールバック。

GraphQL部分はtask-agent/src/github_client.pyと同じ手法(Projects V2はRESTに
対応していないためGraphQLのみ)。環境変数はtask-agent/.envと共用の
GITHUB_TOKEN / GITHUB_PROJECT_OWNER / GITHUB_PROJECT_OWNER_TYPE /
GITHUB_PROJECT_NUMBER / GITHUB_STATUS_FIELD_NAME を読む。

GITHUB_TOKEN未設定ならモックモード: /app/dataのJSONを同じ形で読み書きする。
朝PATを設定して再起動すれば、コード変更なしで本物に切り替わる。
"""
import logging
import os
import threading
import time
from datetime import datetime, timezone

import requests

import store
import task_detail

log = logging.getLogger(__name__)

GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"
CACHE_TTL_SEC = 60  # /api/state毎にGraphQLを叩かないための読み取りキャッシュ

def _env(name: str, default: str = "") -> str:
    # docker composeのenv_fileは行内コメントを値に含めてしまうため、防御的に除去する
    # (過去に「GITHUB_PROJECT_NUMBER=  # コメント」で起動ループになった)
    return os.environ.get(name, default).split("#")[0].strip()


def _int_env(name: str) -> int:
    raw = _env(name)
    try:
        return int(raw or "0")
    except ValueError:
        log.warning("環境変数 %s が数値でないため無視します: %r", name, raw)
        return 0


GITHUB_TOKEN = _env("GITHUB_TOKEN")
PROJECT_OWNER = _env("GITHUB_PROJECT_OWNER")
PROJECT_OWNER_TYPE = _env("GITHUB_PROJECT_OWNER_TYPE", "organization")
PROJECT_NUMBER = _int_env("GITHUB_PROJECT_NUMBER")
STATUS_FIELD_NAME = _env("GITHUB_STATUS_FIELD_NAME") or "Status"
# 期限として読み書きする日付フィールド名。ユーザーのProjectには「期限」「着手」の
# 2つのDATEフィールドがあり、読み書きが別フィールドに割れると「保存したのに
# 変わらない」事故になるため、名前で1つに固定する(無ければ最初のDATEフィールド)
DUE_FIELD_NAME = _env("GITHUB_DUE_FIELD_NAME") or "期限"
# カテゴリ(単一選択フィールド: バイト/研究/生活・趣味/ロボコン運営)。無ければカテゴリ機能は空で動く
CATEGORY_FIELD_NAME = _env("GITHUB_CATEGORY_FIELD_NAME") or "カテゴリ"

MOCK_MODE = not (GITHUB_TOKEN and PROJECT_OWNER and PROJECT_NUMBER)
# ユーザーの実Projectと同じ並び(guide/13参照)。実モードではGitHubから取得した選択肢が使われる
MOCK_STATUSES = ["waiting", "Todo", "In Progress", "Review", "Done", "wish list"]
MOCK_CATEGORIES = ["バイト", "研究", "生活・趣味", "ロボコン運営"]

_ITEMS_QUERY = """
query($login: String!, $number: Int!, $after: String) {
  %(owner_field)s(login: $login) {
    projectV2(number: $number) {
      id
      fields(first: 30) {
        nodes {
          ... on ProjectV2SingleSelectField { id name options { id name } }
          ... on ProjectV2Field { id name dataType }
        }
      }
      items(first: 50, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          updatedAt
          fieldValues(first: 20) {
            nodes {
              ... on ProjectV2ItemFieldSingleSelectValue {
                name
                field { ... on ProjectV2SingleSelectField { name } }
              }
              ... on ProjectV2ItemFieldDateValue {
                date
                field { ... on ProjectV2FieldCommon { name } }
              }
            }
          }
          content {
            ... on Issue {
              number title url state updatedAt body
              labels(first: 20) { nodes { name } }
              repository { nameWithOwner }
            }
            ... on PullRequest {
              number title url prState: state updatedAt body
              isDraft merged reviewDecision
              prAuthor: author { login }
              commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
              labels(first: 20) { nodes { name } }
              repository { nameWithOwner }
            }
            ... on DraftIssue {
              draftTitle: title
              draftBody: body
            }
          }
        }
      }
    }
  }
}
"""

_UPDATE_STATUS_MUTATION = """
mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $optionId: String!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $projectId
    itemId: $itemId
    fieldId: $fieldId
    value: { singleSelectOptionId: $optionId }
  }) {
    projectV2Item { id }
  }
}
"""

# Draft item(リポジトリに属さないメモ的タスク)としてProjectに直接追加する。
# issue作成と違いリポジトリ指定が不要なので、UI/Discordからの気軽な追加に向く
_ADD_DRAFT_MUTATION = """
mutation($projectId: ID!, $title: String!) {
  addProjectV2DraftIssue(input: { projectId: $projectId, title: $title }) {
    projectItem { id }
  }
}
"""

# 日付フィールド(期限)の設定・クリア
_UPDATE_DATE_MUTATION = """
mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $date: Date!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $projectId, itemId: $itemId, fieldId: $fieldId, value: { date: $date }
  }) {
    projectV2Item { id }
  }
}
"""

_CLEAR_FIELD_MUTATION = """
mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!) {
  clearProjectV2ItemFieldValue(input: {
    projectId: $projectId, itemId: $itemId, fieldId: $fieldId
  }) {
    projectV2Item { id }
  }
}
"""

# Project内の手動並び順を変更する(afterId=nullで先頭へ)。
# 冒険モードの敵の隊列 = Projectの並び順で、GitHub側のボードにも反映される
_MOVE_ITEM_MUTATION = """
mutation($projectId: ID!, $itemId: ID!, $afterId: ID) {
  updateProjectV2ItemPosition(input: {
    projectId: $projectId, itemId: $itemId, afterId: $afterId
  }) {
    items(first: 1) { totalCount }
  }
}
"""


_ADD_ITEM_MUTATION = """
mutation($projectId: ID!, $contentId: ID!) {
  addProjectV2ItemById(input: { projectId: $projectId, contentId: $contentId }) { item { id } }
}
"""


def _clip_body(text, limit=2000):
    text = (text or "").replace("\r\n", "\n").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


class TaskSource:
    """GitHub Projects V2またはモックJSONを同一インターフェースで扱う。"""

    def __init__(self):
        self.mock = MOCK_MODE
        self._lock = threading.Lock()
        self._cache: list[dict] | None = None
        self._cache_at = 0.0
        self._project_id = None
        self._status_field_id = None
        self._status_options: dict[str, str] = {}
        self._date_field_id = None    # DUE_FIELD_NAMEのDATEフィールド
        self._date_field_name = None  # 実際に使っているフィールド名
        self._category_field_id = None
        self._category_options: dict[str, str] = {}
        self._done_log: list[str] = []   # Doneの項目の最終更新時刻(今日やる量の目安の実績に使う)
        if not self.mock:
            self._session = requests.Session()
            self._session.headers.update({
                "Authorization": f"Bearer {GITHUB_TOKEN}",
                "Content-Type": "application/json",
                "Accept": "application/vnd.github+json",
            })

    # ---- 読み取り ----

    DETAIL_TTL = 120          # 詳細(本文・コメント・タイムライン)のキャッシュ秒数
    DETAIL_PAGE = {"comments": 30, "timeline": 50}

    def detail(self, item_id: str, comments_after: str | None = None, timeline_after: str | None = None,
               fresh: bool = False) -> dict:
        """issue/PR の本文・コメント・タイムライン(参照・関連コミット等)。読み取り専用。キャッシュ付き。"""
        if self.mock:
            t = next((x for x in store.load_mock_tasks() if x["item_id"] == item_id), None)
            if not t:
                return {"ok": False, "error": "タスクが見つかりません"}
            return task_detail.mock_detail(t)
        key = (item_id, comments_after, timeline_after)
        cache = self.__dict__.setdefault("_detail_cache", {})
        hit = cache.get(key)
        if hit and not fresh and time.time() - hit[0] < self.DETAIL_TTL:
            return hit[1]
        data = self._graphql(task_detail.QUERY, {"id": item_id, "cn": self.DETAIL_PAGE["comments"], "ca": comments_after,
                                                 "tn": self.DETAIL_PAGE["timeline"], "ta": timeline_after})
        out = task_detail.normalize(data)
        out["fetched_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if out.get("ok"):
            if len(cache) > 200:
                cache.clear()
            cache[key] = (time.time(), out)
        return out

    def list_tasks(self, force_refresh: bool = False) -> list[dict]:
        if self.mock:
            return store.load_mock_tasks()
        with self._lock:
            if (
                not force_refresh
                and self._cache is not None
                and time.time() - self._cache_at < CACHE_TTL_SEC
            ):
                return self._cache
            self._cache = self._fetch_items()
            self._cache_at = time.time()
            return self._cache

    def status_names(self) -> list[str]:
        if self.mock:
            return MOCK_STATUSES
        if not self._status_options:
            self.list_tasks()
        return list(self._status_options)

    def done_dates(self) -> list[str]:
        """Doneにした日の近似(Done項目の最終更新時刻)。表示から除外したクローズ済みDoneも含む。"""
        if self.mock:
            return [t["updated_at"] for t in store.load_mock_tasks()
                    if (t.get("status") or "").casefold() == "done" and t.get("updated_at")]
        if self._cache is None:
            self.list_tasks()
        return list(self._done_log)

    def category_names(self) -> list[str]:
        if self.mock:
            return MOCK_CATEGORIES
        if self._cache is None:
            self.list_tasks()
        return list(self._category_options)

    # ---- 更新 ----

    def update_status(self, item_id: str, status_name: str) -> dict:
        """Statusを更新し {ok, old_status, new_status, task} を返す。"""
        tasks = self.list_tasks()
        task = next((t for t in tasks if t["item_id"] == item_id), None)
        if task is None:
            return {"ok": False, "error": f"item_id '{item_id}' が見つかりません"}
        old_status = task.get("status")

        if self.mock:
            matched = self._match_status(status_name, MOCK_STATUSES)
            if matched is None:
                return {"ok": False,
                        "error": f"'{status_name}' はStatusの選択肢にありません({MOCK_STATUSES})"}
            task["status"] = matched
            store.save_mock_tasks(tasks)
        else:
            matched = self._match_status(status_name, list(self._status_options))
            if matched is None:
                return {"ok": False,
                        "error": f"'{status_name}' はStatusの選択肢にありません"
                                 f"({list(self._status_options)})"}
            self._graphql(_UPDATE_STATUS_MUTATION, {
                "projectId": self._project_id,
                "itemId": item_id,
                "fieldId": self._status_field_id,
                "optionId": self._status_options[matched],
            })
            with self._lock:
                self._cache_at = 0.0  # 次回読み取りで再取得
            task = dict(task, status=matched)

        return {"ok": True, "old_status": old_status, "new_status": matched, "task": task}

    def move_item(self, item_id: str, after_id: str | None) -> dict:
        """itemをafter_idの直後(Noneなら先頭)へ移動する。"""
        tasks = self.list_tasks()
        if not any(t["item_id"] == item_id for t in tasks):
            return {"ok": False, "error": f"item_id '{item_id}' が見つかりません"}
        if after_id is not None and not any(t["item_id"] == after_id for t in tasks):
            return {"ok": False, "error": f"after_id '{after_id}' が見つかりません"}

        if self.mock:
            moving = next(t for t in tasks if t["item_id"] == item_id)
            rest = [t for t in tasks if t["item_id"] != item_id]
            if after_id is None:
                rest.insert(0, moving)
            else:
                idx = next(i for i, t in enumerate(rest) if t["item_id"] == after_id)
                rest.insert(idx + 1, moving)
            store.save_mock_tasks(rest)
        else:
            self._graphql(_MOVE_ITEM_MUTATION, {
                "projectId": self._project_id,
                "itemId": item_id,
                "afterId": after_id,
            })
            with self._lock:
                self._cache_at = 0.0
        return {"ok": True}

    def update_category(self, item_id: str, category: str | None) -> dict:
        """カテゴリ(単一選択フィールド)を設定またはクリアする。"""
        tasks = self.list_tasks()
        task = next((t for t in tasks if t["item_id"] == item_id), None)
        if task is None:
            return {"ok": False, "error": f"item_id '{item_id}' が見つかりません"}
        options = MOCK_CATEGORIES if self.mock else list(self._category_options)
        matched = None
        if category:
            matched = next((o for o in options if o.strip().casefold() == category.strip().casefold()), None)
            if matched is None:
                return {"ok": False, "error": f"'{category}' はカテゴリの選択肢にありません({options})"}
        if self.mock:
            task["category"] = matched
            store.save_mock_tasks(tasks)
            return {"ok": True, "task": task}
        if self._category_field_id is None:
            return {"ok": False, "error": "Projectにカテゴリのフィールドがありません"}
        if matched:
            self._graphql(_UPDATE_STATUS_MUTATION, {
                "projectId": self._project_id, "itemId": item_id,
                "fieldId": self._category_field_id, "optionId": self._category_options[matched]})
        else:
            self._graphql(_CLEAR_FIELD_MUTATION, {
                "projectId": self._project_id, "itemId": item_id, "fieldId": self._category_field_id})
        with self._lock:
            self._cache_at = 0.0
        return {"ok": True, "task": dict(task, category=matched)}

    def update_due(self, item_id: str, due: str | None) -> dict:
        """期限(日付フィールド)を設定またはクリアする。"""
        tasks = self.list_tasks()
        task = next((t for t in tasks if t["item_id"] == item_id), None)
        if task is None:
            return {"ok": False, "error": f"item_id '{item_id}' が見つかりません"}

        if self.mock:
            task["due"] = due
            store.save_mock_tasks(tasks)
            return {"ok": True, "task": task}

        if self._date_field_id is None:
            return {"ok": False,
                    "error": "Projectに日付フィールドがありません(ボードで追加してください)"}
        variables = {"projectId": self._project_id, "itemId": item_id,
                     "fieldId": self._date_field_id}
        if due:
            self._graphql(_UPDATE_DATE_MUTATION, {**variables, "date": due})
        else:
            self._graphql(_CLEAR_FIELD_MUTATION, variables)
        with self._lock:
            self._cache_at = 0.0
        return {"ok": True, "task": dict(task, due=due)}

    def create_task(self, title: str, category: str | None = None, status: str | None = None,
                    due: str | None = None) -> dict:
        """Draft itemとしてタスクを追加し、作成されたtaskを返す。

        category / status(初期列) / due は任意。追加後の個別設定に失敗しても、作られたタスクは
        そのまま返し、失敗した項目は warnings に入れる(二重作成を避けるため全体は失敗にしない)。
        """
        title = title.strip()
        if not title:
            return {"ok": False, "error": "タイトルが空です"}
        if len(title) > 200:
            return {"ok": False, "error": "タイトルが長すぎます(200文字まで)"}

        statuses = MOCK_STATUSES if self.mock else None
        if not self.mock:
            self.list_tasks()  # project_id / 各フィールド情報を確保
            statuses = list(self._status_options)
        want_status = None
        if status:
            want_status = self._match_status(status, statuses)
            if want_status is None:
                return {"ok": False, "error": f"'{status}' はStatusの選択肢にありません({statuses})"}
        cats = MOCK_CATEGORIES if self.mock else list(self._category_options)
        want_cat = None
        if category:
            want_cat = next((o for o in cats if o.strip().casefold() == category.strip().casefold()), None)
            if want_cat is None:
                return {"ok": False, "error": f"'{category}' はカテゴリの選択肢にありません({cats})"}

        if self.mock:
            tasks = store.load_mock_tasks()
            item_id = f"mock-{max((int(t['item_id'].split('-')[1]) for t in tasks if t['item_id'].startswith('mock-')), default=0) + 1}"
            task = {"item_id": item_id, "number": None, "title": title, "url": "",
                    "repo": "", "labels": [], "status": want_status or "Todo", "draft": True,
                    "category": want_cat, "due": due, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            tasks.append(task)
            store.save_mock_tasks(tasks)
            return {"ok": True, "task": task, "warnings": []}

        data = self._graphql(_ADD_DRAFT_MUTATION,
                             {"projectId": self._project_id, "title": title})
        item_id = data["addProjectV2DraftIssue"]["projectItem"]["id"]
        warnings: list[str] = []
        # 新規DraftはStatus未設定なので明示的に設定(指定なしはTodo。選択肢に無ければ未設定のまま)
        target = want_status or self._match_status("Todo", statuses)
        if target:
            try:
                self._graphql(_UPDATE_STATUS_MUTATION, {
                    "projectId": self._project_id, "itemId": item_id,
                    "fieldId": self._status_field_id, "optionId": self._status_options[target]})
            except Exception as e:
                warnings.append(f"初期列の設定に失敗: {e}")
        if want_cat and self._category_field_id:
            try:
                self._graphql(_UPDATE_STATUS_MUTATION, {
                    "projectId": self._project_id, "itemId": item_id,
                    "fieldId": self._category_field_id, "optionId": self._category_options[want_cat]})
            except Exception as e:
                warnings.append(f"カテゴリの設定に失敗: {e}")
        if due and self._date_field_id:
            try:
                self._graphql(_UPDATE_DATE_MUTATION, {
                    "projectId": self._project_id, "itemId": item_id,
                    "fieldId": self._date_field_id, "date": due})
            except Exception as e:
                warnings.append(f"期限の設定に失敗: {e}")
        with self._lock:
            self._cache_at = 0.0
        task = {"item_id": item_id, "number": None, "title": title, "url": "",
                "repo": "", "labels": [], "status": target or "Todo", "draft": True,
                "category": want_cat, "due": due if not any("期限" in w for w in warnings) else None,
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        return {"ok": True, "task": task, "warnings": warnings}

    def add_content_item(self, content_id: str) -> str:
        """既存のissue/PR(GraphQLノードID)をProjectへ追加し、item_idを返す(既にあれば同じIDが返る=冪等)。"""
        if self.mock:
            raise RuntimeError("モックモードではPRを追加できません")
        self.list_tasks()  # project_id を確保
        data = self._graphql(_ADD_ITEM_MUTATION, {"projectId": self._project_id, "contentId": content_id})
        with self._lock:
            self._cache_at = 0.0
        return data["addProjectV2ItemById"]["item"]["id"]

    def graphql(self, query: str, variables: dict) -> dict:
        """同期処理などモジュール外から使うための薄い公開口(読み取り・追加系のみに使う)。"""
        return self._graphql(query, variables)

    # ---- 内部 ----

    @staticmethod
    def _match_status(name: str, options: list[str]) -> str | None:
        # LLM経由の指定は空白・大文字小文字が揺れるため寛容に照合する
        normalized = name.strip().casefold()
        for opt in options:
            if opt.strip().casefold() == normalized:
                return opt
        aliases = {"todo": "Todo", "doing": "In Progress", "in progress": "In Progress",
                   "inprogress": "In Progress", "done": "Done", "完了": "Done",
                   "着手": "In Progress", "進行中": "In Progress", "未着手": "Todo",
                   "レビュー": "Review", "確認": "Review",
                   "待ち": "waiting", "待機": "waiting", "保留": "waiting",
                   "後回し": "wish list", "あとで": "wish list", "いつか": "wish list",
                   "wishlist": "wish list", "wish": "wish list"}
        alias = aliases.get(normalized)
        if alias:
            # エイリアス先も実際の選択肢名と大文字小文字を無視して照合する
            for opt in options:
                if opt.strip().casefold() == alias.casefold():
                    return opt
        return None

    def _graphql(self, query: str, variables: dict) -> dict:
        resp = self._session.post(
            GITHUB_GRAPHQL_URL, json={"query": query, "variables": variables}, timeout=30
        )
        resp.raise_for_status()
        payload = resp.json()
        if "errors" in payload:
            raise RuntimeError(f"GitHub GraphQLエラー: {payload['errors']}")
        return payload["data"]

    def _fetch_items(self) -> list[dict]:
        owner_field = "user" if PROJECT_OWNER_TYPE == "user" else "organization"
        query = _ITEMS_QUERY % {"owner_field": owner_field}

        items: list[dict] = []
        done_log: list[str] = []
        after = None
        while True:
            data = self._graphql(query, {
                "login": PROJECT_OWNER, "number": PROJECT_NUMBER, "after": after,
            })
            project = data[owner_field]["projectV2"]
            if project is None:
                raise RuntimeError(
                    f"Project #{PROJECT_NUMBER} が {PROJECT_OWNER} 配下に見つかりません")
            self._project_id = project["id"]
            for field in project["fields"]["nodes"]:
                if not field:
                    continue
                if field.get("name") == STATUS_FIELD_NAME and "options" in field:
                    self._status_field_id = field["id"]
                    self._status_options = {o["name"]: o["id"] for o in field["options"]}
                elif field.get("name") == CATEGORY_FIELD_NAME and "options" in field:
                    self._category_field_id = field["id"]
                    self._category_options = {o["name"]: o["id"] for o in field["options"]}
                elif field.get("dataType") == "DATE":
                    if field.get("name") == DUE_FIELD_NAME:
                        # 名前一致を最優先
                        self._date_field_id = field["id"]
                        self._date_field_name = field["name"]
                    elif self._date_field_id is None:
                        # フォールバック: 最初のDATEフィールド
                        self._date_field_id = field["id"]
                        self._date_field_name = field.get("name")

            for node in project["items"]["nodes"]:
                content = node.get("content") or {}
                is_draft = "draftTitle" in content
                # issue/PRの状態。CLOSED/MERGED = 実質完了
                gh_state = content.get("state") or content.get("prState")
                closed = (not is_draft) and gh_state in ("CLOSED", "MERGED")
                status_name = None
                due = None
                category = None
                for fv in node["fieldValues"]["nodes"]:
                    if not fv:
                        continue
                    fname = fv.get("field", {}).get("name")
                    if fname == STATUS_FIELD_NAME:
                        status_name = fv.get("name")
                    elif fname == CATEGORY_FIELD_NAME:
                        category = fv.get("name")
                    elif "date" in fv and fname == self._date_field_name:
                        # 書き込み先と同じフィールドだけを期限として読む
                        # (「着手」など他のDATEフィールドは無視)
                        due = fv.get("date")
                _upd = max(filter(None, [node.get("updatedAt"), content.get("updatedAt")]), default=None)
                if (status_name or "").casefold() == "done" or (closed and not status_name):
                    if _upd:
                        done_log.append(_upd)
                if closed:
                    # クローズ済み+Status=Doneは整理済みとして非表示(従来どおり)。
                    # クローズ済みなのにStatusがTodo等のまま(ボードの更新漏れ)は
                    # 「読み取れないissue」に見えるため、Doneとして表示する
                    if (status_name or "").casefold() == "done":
                        continue
                    status_name = "Done"
                is_pr = "prState" in content
                pr = None
                if is_pr:
                    cn = ((content.get("commits") or {}).get("nodes") or [{}])
                    roll = (((cn[0] or {}).get("commit") or {}).get("statusCheckRollup") or {}).get("state")
                    pr = {"author": (content.get("prAuthor") or {}).get("login"),
                          "draft": bool(content.get("isDraft")), "merged": bool(content.get("merged")),
                          "review_decision": content.get("reviewDecision") or None,  # APPROVED/CHANGES_REQUESTED/REVIEW_REQUIRED/None
                          "checks": roll}  # SUCCESS/FAILURE/ERROR/PENDING/EXPECTED/None
                items.append({
                    "item_id": node["id"],
                    "kind": "pr" if is_pr else ("draft" if is_draft else "issue"),
                    "pr": pr,
                    "number": content.get("number"),  # Draftはnull
                    "title": content.get("draftTitle") or content.get("title") or "(無題)",
                    "url": content.get("url", ""),
                    "repo": (content.get("repository") or {}).get("nameWithOwner", ""),
                    "labels": [l["name"] for l in (content.get("labels") or {}).get("nodes", [])],
                    "status": status_name or "Todo",
                    "draft": is_draft,
                    "due": due,
                    "closed": closed,
                    "category": category,
                    # 詳細表示用の本文(長いものは切り詰める。/api/state は頻繁に呼ばれるため)
                    "body": _clip_body(content.get("body") or content.get("draftBody")),
                    # 最後に触れた時刻(Projectの項目 or issue本体の新しい方)。Status変更もitemの更新に含まれる
                    "updated_at": max(filter(None, [node.get("updatedAt"), content.get("updatedAt")]), default=None),
                })

            page_info = project["items"]["pageInfo"]
            if not page_info["hasNextPage"]:
                break
            after = page_info["endCursor"]

        self._done_log = done_log
        log.info("GitHub Projectから%d件のopen issueを取得", len(items))
        return items
