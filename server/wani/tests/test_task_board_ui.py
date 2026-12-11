"""タスクボードUI(PC/スマホ共通)の静的テストと task-board.js の純関数テスト(node があれば実行)。"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "static"
read = lambda n: (STATIC / n).read_text(encoding="utf-8")


def code_lines(name):
    return [l for l in read(name).splitlines() if not l.strip().startswith("//")]


def test_pc_html_ids_used_by_pc_js_exist():
    html, js = read("pc.html"), read("pc.js")
    for i in ["tb-cap", "tb-attn", "tb-cats", "tb-q", "tb-add", "tb-refresh", "tb-msg", "tb-board", "tb-foot", "tb-dlg", "tb-dlg-form"]:
        assert f'id="{i}"' in html, i
        assert i in js, i
    assert "tasks-meta" not in js and "tasks-body" not in js
    assert html.index("task-board.js") < html.index("pc.js")


def test_no_innerhtml_in_board_code():
    for n in ["task-board.js", "pc.js", "mobile.js", "md.js", "task-detail.js"]:
        assert not [l for l in code_lines(n) if "innerHTML" in l], n


def test_mobile_tasks_structure():
    html, js, css, sw = read("index.html"), read("mobile.js"), read("mobile.css"), read("sw.js")
    assert 'id="m-tasks"' in html and 'id="m-fab"' in html
    assert '"game"' in js and "setTab(\"game\")" in js
    assert 'body[data-tab="game"] #m-app' in css and 'body[data-tab]:not([data-tab="game"]) #tasks-app' in css
    assert "task-board.js" in sw and "md.js" in sw and "task-detail.js" in sw and "wani-v17" in sw
    assert "他人待ち" not in html and "Todoへの昇格待ち" in html
    # 状態変更は上限チェックを有効にして呼ぶ(警告せず自動で進めない)
    assert "check_wip: true" in js and "check_wip: true" in read("pc.js")


def test_touch_target_rules():
    css = read("mobile.css")
    for sel in [".m-chipbtn", ".m-search", ".m-sq"]:
        assert sel in css
    assert re.search(r"\.m-chipbtn\s*\{[^}]*min-height:\s*44px", css)
    assert re.search(r"\.m-sq\s*\{[^}]*width:\s*44px", css)


NODE_TEST = r"""
const W = require(process.argv[2]); const out = {};
const now = new Date(2026, 11, 11, 12, 0, 0);
out.next = ["waiting","Todo","In Progress","Review","Done","wish list"].map((s) => (W.nextStep(s) || {}).to || null);
out.due = ["2026-12-09", "2026-12-11", "2026-12-13", "2026-12-30", null].map((d) => W.dueInfo(d, now, 3).kind);
const rules = { wip_limits: { "研究": 3, "バイト": 3, "生活・趣味": 2 }, review_stale_days: 7, due_soon_days: 3 };
const mk = (id, st, cat, extra) => Object.assign({ item_id: id, title: id, status: st, category: cat, updated_at: "2026-12-01T00:00:00Z" }, extra || {});
const tasks = [mk("a", "In Progress", "生活・趣味"), mk("b", "In Progress", "生活・趣味"), mk("c", "Todo", "生活・趣味"), mk("d", "Todo", "ロボコン運営"), mk("r", "Review", "研究", { updated_at: "2026-12-01T00:00:00Z" })];
out.exceed = !!W.wouldExceed(tasks, tasks[2], "In Progress", rules);
out.noLimit = !!W.wouldExceed(tasks, tasks[3], "In Progress", rules);
out.stale = W.enrich(tasks[4], now, rules).staleReview;
out.filter = W.filterTasks(tasks.map((t) => W.enrich(t, now, rules)), { category: "生活・趣味", query: "", attention: false }).length;
const its = [mk("x1", "Todo", "研究", { due: "2026-12-09" }), mk("x2", "Todo", "バイト", { due: "2026-12-09" }), mk("x3", "Todo", "バイト", { due: "2026-12-12" })].map((t) => W.enrich(t, now, rules));
out.cnt_all = W.attentionCounts(W.scope(its, { category: "all", query: "" }));
out.cnt_baito = W.attentionCounts(W.scope(its, { category: "バイト", query: "" }));
out.cnt_q = W.attentionCounts(W.scope(its, { category: "all", query: "x3" }));
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_task_board_pure_functions(tmp_path):
    f = tmp_path / "t.js"
    f.write_text(NODE_TEST, encoding="utf-8")
    r = subprocess.run(["node", str(f), str(STATIC / "task-board.js")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o["next"] == ["Todo", "In Progress", "Review", "Done", None, "Todo"]
    assert o["due"] == ["overdue", "today", "soon", "later", "none"]
    assert o["exceed"] is True      # 生活・趣味は上限2で既に2件
    assert o["noLimit"] is False    # ロボコン運営は上限なし
    assert o["stale"] is True       # 10日更新なしのReview
    assert o["filter"] == 3
    # 要対応カウントはカテゴリ・検索の絞り込みに連動する
    assert (o["cnt_all"]["overdue"], o["cnt_all"]["dueSoon"]) == (2, 1)
    assert (o["cnt_baito"]["overdue"], o["cnt_baito"]["dueSoon"]) == (1, 1)
    assert (o["cnt_q"]["overdue"], o["cnt_q"]["dueSoon"]) == (0, 1)


def test_drag_only_no_move_buttons():
    """状態変更はドラッグに統一(ADR 0011): 昇格ボタン・移動メニュー・カテゴリ移動ボタンを置かない。"""
    pc, mo = read("pc.js"), read("mobile.js")
    for src in (pc, mo):
        assert "nextStep" not in src
        assert "移動…" not in src and "状態を移動" not in src
    assert "openTaskMenu" not in mo and "editTask" not in pc
    assert "dragstart" in pc and "drop" in pc
    assert "touchstart" in mo and "LONGPRESS_MS" in mo and "m-board" in mo and "requestAnimationFrame" in mo
    assert "check_wip: true" in pc and "check_wip: true" in mo  # ドラッグでも上限警告


def test_counts_follow_scope_and_detail_drawer():
    pc, mo = read("pc.js"), read("mobile.js")
    assert "W.scope(items" in pc and "W.scope(items" in mo
    assert 'id="tb-drawer"' in read("pc.html") and "openDrawer" in pc and "openTaskDetail" in mo


def test_legacy_plan_modal_hidden_outside_game_tab():
    assert '#plan-backdrop' in read("mobile.css") and 'body:not([data-tab="game"])' in read("mobile.css")


def test_mobile_is_horizontal_board_like_pc():
    mo, css = read("mobile.js"), read("mobile.css")
    assert "m-cols" not in mo and "m-dropbar" not in mo and "m-dz" not in css      # 列切替・上部ドロップゾーンは廃止
    assert re.search(r"\.m-board\s*\{[^}]*overflow-x:\s*auto", css) and "scroll-snap-type: x" in css
    assert "scroll-snap-type: none" in css                                           # ドラッグ中はスナップを切る
    assert "scrollLeft" in mo and "scrollBy" in mo                                   # 端部の自動スクロール(横=ボード/縦=ページ)
    for i in ("md.js", "task-detail.js", "task-detail.css"):
        assert i in read("index.html") and i in read("pc.html"), i
    assert read("index.html").index('src="md.js') < read("index.html").index('src="task-detail.js') < read("index.html").index('src="mobile.js')


MD_TEST = r"""
const M = require(process.argv[2]); const out = {};
const flat = (n) => JSON.stringify(n);
const evil = M.parse('<script>alert(1)</script> <img src=x onerror=alert(1)> [x](javascript:alert(1)) [ok](https://example.com/a) ![i](javascript:x)', {});
out.noRawHtmlNodes = !/"t":"(script|html|img)"/.test(flat(evil));
const links = []; (function walk(n) { if (Array.isArray(n)) n.forEach(walk); else if (n && typeof n === "object") { if (n.t === "link") links.push(n.href); Object.values(n).forEach(walk); } })(evil);
out.links = links;
const doc = ["# H", "", "- [x] a", "- [ ] b", "", "```js", "let a = '<b>';", "```", "", "> q", "", "| a | b |", "|---|---|", "| 1 | 2 |", "", "@bob #12 o/r#3 **b**"].join(String.fromCharCode(10));
const p = M.parse(doc, { repo: "x/y" });
out.types = p.map((b) => b.t);
out.tasks = p[1].items.map((i) => i.task);
const para = p[p.length - 1].c;
out.mention = para.find((n) => n.t === "mention").href; out.ref = para.find((n) => n.t === "ref").href;
out.crossRepoRef = para.filter((n) => n.t === "ref")[1].href;
const big = "**a** ".repeat(5000); const t0 = Date.now(); M.parse(big); out.fast = Date.now() - t0 < 3000;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_markdown_is_safe_and_github_like(tmp_path):
    f = tmp_path / "m.js"; f.write_text(MD_TEST, encoding="utf-8")
    r = subprocess.run(["node", str(f), str(STATIC / "md.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o["noRawHtmlNodes"] is True                       # HTML はノードにならず、文字として表示される
    assert o["links"] == ["https://example.com/a"]           # javascript: は除外、http(s)のみ
    assert o["types"] == ["h", "list", "codeblock", "quote", "table", "p"]
    assert o["tasks"] == [True, False]
    assert o["mention"] == "https://github.com/bob"
    assert o["ref"] == "https://github.com/x/y/issues/12" and o["crossRepoRef"] == "https://github.com/o/r/issues/3"
    assert o["fast"] is True


def test_detail_pane_is_read_only_and_never_posts():
    src = read("task-detail.js")
    assert "method" not in src and "POST" not in src          # コメント投稿などの書き込みは入れない(閲覧のみ)
    assert "GitHubで開く" in src and "fail(e)" in src          # 失敗時は理由を出し、GitHubへの導線を残す


def test_drawer_closes_on_outside_click():
    js = read("pc.js")
    assert 'document.addEventListener("click"' in js and "closeDrawer();" in js
    assert "#tb-drawer, .tcard" in js    # ドロワー内・カード上のクリックでは閉じない


PR_NODE_TEST = r"""
const W = require(process.argv[2]);
const pr = { item_id: "p", kind: "pr", title: "t", status: "Todo", pr: { author: "alice", draft: false, review_decision: "CHANGES_REQUESTED", checks: "FAILURE" },
  review_sync: { phase: "re_review", label: "再レビュー待ち" } };
const issue = { item_id: "i", kind: "issue", title: "t", status: "Todo", pr: null };
console.log(JSON.stringify({ pr: W.prBadges(pr), issue: W.prBadges(issue), none: W.prBadges({}),
  wait: W.prBadges({ kind: "pr", pr: { author: "b", draft: true, checks: "SUCCESS" }, review_sync: { phase: "waiting_author", label: "作者対応待ち" } }) }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_pr_badges(tmp_path):
    f = tmp_path / "p.js"
    f.write_text(PR_NODE_TEST, encoding="utf-8")
    r = subprocess.run(["node", str(f), str(STATIC / "task-board.js")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert [b["text"] for b in o["pr"]] == ["PR", "@alice", "再レビュー待ち", "変更要求", "✗ チェック失敗"]
    assert o["issue"] == [] and o["none"] == []
    assert [b["text"] for b in o["wait"]] == ["PR(ドラフト)", "@b", "作者対応待ち", "✓ チェック成功"] and o["wait"][2]["cls"] == "wait"


def test_pr_ui_wiring_keeps_drag_only_and_readonly():
    pc, mob, det = read("pc.js"), read("mobile.js"), read("task-detail.js")
    assert "prBadgeRow(t" in pc and "W.prBadges" in mob               # PC/スマホのカードにPRバッジ
    assert 'id="tb-sync"' in read("pc.html") and "api/review-sync" in pc and "api/review-sync" in mob
    assert "prSections" in det and "fetch(" in det and "POST" not in det  # 詳細はPR専用セクション付き・読み取り専用のまま
    for needle in ["チェック結果", "レビュー", "コミット", "変更ファイル"]:
        assert needle in det
    # カードには移動・カテゴリ変更のボタンを足していない(ドラッグのみ・カテゴリは詳細内)
    card = pc[pc.index("function cardEl"):pc.index("// 詳細サイドピーク")]
    assert 'el("button"' not in card


def test_pr_sync_endpoints_in_mock_mode(client=None):
    from fastapi.testclient import TestClient
    import main
    c = TestClient(main.app)
    s = c.get("/api/review-sync").json()
    assert s["mock"] is True and "repos" in s
    r = c.post("/api/review-sync").json()
    assert r["ok"] is False and r["mock"] is True
