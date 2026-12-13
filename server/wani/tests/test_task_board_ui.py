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
    assert "task-board.js" in sw and "md.js" in sw and "task-detail.js" in sw and "wani-v25" in sw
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


FILTER_NODE_TEST = r"""
const W = require(process.argv[2]); const out = {};
const cats = ["バイト", "研究", "生活・趣味", "ロボコン運営"];
const t = (id, o) => Object.assign({ item_id: id, title: id, status: "Todo", category: null, updated_at: "2026-12-11T00:00:00Z", kind: "issue", repo: "o/r" }, o || {});
const items = [t("b1", { category: "バイト", title: "棚卸し" }), t("r1", { category: "研究", title: "KFの理解" }), t("r2", { category: "研究", title: "論文 improve", kind: "pr", repo: "o/Go2_deploy", number: 7, pr: { author: "riku0622", draft: false, review_decision: "CHANGES_REQUESTED" }, review_sync: { label: "再レビュー待ち" } }),
  t("l1", { category: "生活・趣味", title: "部屋の整理" }), t("n1", { title: "メモ", kind: "draft" })].map((x) => W.enrich(x, new Date(2026, 11, 11), {}));
const ids = (f) => W.filterTasks(items, f).map((x) => x.item_id).join(",");
out.parse = [W.parseQuery('foo NOT bar -"baz qux" "a b" - e-mail NOT'), W.parseQuery('NOT "x y"  -ｚ'), W.parseQuery('"unterminated -x')];
out.q = { and: ids({ query: "研究 KF" }), not1: ids({ query: "NOT 研究" }), not2: ids({ query: "-研究 -バイト" }), phrase: ids({ query: '"論文 improve"' }), negphrase: ids({ query: '研究 -"論文 improve"' }),
  author: ids({ query: "riku0622" }), at: ids({ query: "@riku0622" }), repo: ids({ query: "go2_deploy" }), pr: ids({ query: "pr" }), notpr: ids({ query: "-pr" }), issue: ids({ query: "issue -研究" }),
  draft: ids({ query: "ドラフト" }), phase: ids({ query: "再レビュー" }), dec: ids({ query: "変更要求" }), uncat: ids({ query: "未分類" }), num: ids({ query: "#7" }), full: ids({ query: "ＫＦ" }), empty: ids({ query: "   " }) };
out.cat = { none: ids({ exclude: ["バイト"] }), all: ids({ exclude: [] }), only: ids({ exclude: W.presets(cats)[2].exclude }), uncatOff: ids({ exclude: [W.NONE] }), combo: ids({ exclude: ["バイト"], query: "-研究" }), old: ids({ category: "研究" }) };
out.presets = W.presets(cats).map((p) => [p.key, p.exclude.length]);
out.desc = [[], ["バイト"], W.presets(cats)[2].exclude, ["バイト", "研究"], ["研究", "生活・趣味", "ロボコン運営", W.NONE]].map((e) => W.describeFilter(e, cats));
out.toggle = [W.toggleCategory(["バイト"], "バイト"), W.toggleCategory([], "研究")];
// 件数の連動(カテゴリ+検索の範囲)
const due = (id, cat, extra) => W.enrich(Object.assign(t(id, { category: cat, due: "2026-12-09" }), extra || {}), new Date(2026, 11, 11), {});
const ds = [due("a", "バイト"), due("b", "研究"), due("c", "研究", { title: "NGword" })];
out.cnt = [W.attentionCounts(W.scope(ds, { exclude: [] })).overdue, W.attentionCounts(W.scope(ds, { exclude: ["バイト"] })).overdue, W.attentionCounts(W.scope(ds, { exclude: ["バイト"], query: "NOT ng" })).overdue];
out.single = [W.singleCategory(W.presets(cats)[2].exclude, cats), W.singleCategory(["バイト"], cats), W.singleCategory([], cats)];
// 保存
const mem = {}; const st = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = v; } };
out.load0 = W.loadFilter(st); W.saveFilter(st, { exclude: [], q: "-pr" }); out.load1 = W.loadFilter(st);
mem[Object.keys(mem)[0]] = "{broken"; out.loadBad = W.loadFilter(st); out.loadNull = W.loadFilter(null);
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_filter_checkbox_and_not_search(tmp_path):
    f = tmp_path / "f.js"
    f.write_text(FILTER_NODE_TEST, encoding="utf-8")
    r = subprocess.run(["node", str(f), str(STATIC / "task-board.js")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    p = o["parse"]
    assert p[0] == {"pos": ["foo", "a b", "e-mail"], "neg": ["bar", "baz qux"]}      # 単独の - と末尾の NOT は無視。e-mail は除外語にしない
    assert p[1] == {"pos": [], "neg": ["x y", "z"]}                                    # 全角マイナス・全角文字は半角に正規化
    assert p[2] == {"pos": ["unterminated -x"], "neg": []}                                       # 閉じていない引用符は最後まで句
    q = o["q"]
    assert q["and"] == "r1" and q["not1"] == "b1,l1,n1" and q["not2"] == "l1,n1" and q["phrase"] == "r2" and q["negphrase"] == "r1"
    assert q["author"] == "r2" and q["at"] == "r2" and q["repo"] == "r2" and q["num"] == "r2" and q["full"] == "r1"
    assert q["pr"] == "r2" and q["notpr"] == "b1,r1,l1,n1"                            # "improve" の "pr" には反応しない(種別だけ)
    assert q["issue"] == "b1,l1" and q["draft"] == "n1" and q["phase"] == "r2" and q["dec"] == "r2" and q["uncat"] == "n1"
    assert q["empty"] == "b1,r1,r2,l1,n1"
    c = o["cat"]
    assert c["none"] == "r1,r2,l1,n1" and c["all"] == "b1,r1,r2,l1,n1" and c["only"] == "b1" and c["uncatOff"] == "b1,r1,r2,l1"
    assert c["combo"] == "l1,n1" and c["old"] == "r1,r2"
    assert o["presets"] == [["all", 0], ["no-baito", 1], ["only-baito", 4], ["none", 5]]
    assert o["desc"] == ["すべて", "バイト以外", "バイトのみ", "研究・生活・趣味・ロボコン運営・未分類のみ".replace("研究・生活・趣味・ロボコン運営・未分類のみ", "バイト・研究以外"), "バイトのみ"]
    assert o["toggle"] == [[], ["研究"]]
    assert o["cnt"] == [3, 2, 1]                                                       # 期限切れ件数がカテゴリ・検索に連動
    assert o["single"] == ["バイト", None, None]
    assert o["load0"] == {"exclude": ["バイト"], "q": "", "saved": False}              # 保存なし → 初期は「バイト以外」
    assert o["load1"] == {"exclude": [], "q": "-pr", "saved": True}                    # 保存済みが優先(すべて表示も保存される)
    assert o["loadBad"]["exclude"] == ["バイト"] and o["loadNull"]["exclude"] == ["バイト"]


def test_filter_ui_wiring_pc_and_mobile():
    pc, mob, tb = read("pc.js"), read("mobile.js"), read("task-board.js")
    for js in (pc, mob):
        assert "W.loadFilter(W.defaultStorage())" in js and "saveFilter" in js and "W.presets(" in js and "W.toggleCategory(" in js
        assert 'type: "checkbox"' in js and "W.filterTasks(items, { exclude:" in js
        assert "W.scope(items, { exclude:" in js or "W.scope(items, fScope())" in js
        assert all("wani.cand.sort" in l for l in js.splitlines() if "localStorage" in l)  # 保存は task-board.js だけが行う(絞り込み設定のみ) (例外: 定期候補の並び順の設定のみ。#15)
    assert "m-filter" in mob and "m-check" in read("mobile.css") and re.search(r"\.m-check\s*\{[^}]*min-height:\s*44px", read("mobile.css"))
    assert "wani.taskFilter.v1" in tb and 'DEFAULT_EXCLUDE = ["バイト"]' in tb


def test_white_base_theme_is_fixed_and_consistent():
    """ADR 0015: 白ベース固定。OS設定でダークに切り替わらず、全画面が同じ配色変数を使う。"""
    for name in ("style.css", "pc.css", "mobile.css"):
        assert "prefers-color-scheme" not in read(name), name
    st, pc, mo = read("style.css"), read("pc.css"), read("mobile.css")
    assert "color-scheme: light" in st and "color-scheme:light" in pc
    assert "--bg: #f6f7f9" in st and "--panel: #ffffff" in st and "--bg:#f6f7f9" in pc and "--card:#fff" in pc
    # 列とカードは白、境界線と影で区切る
    assert "--card2:#fff" in pc and "box-shadow:var(--shadow)" in pc
    assert "box-shadow: var(--shadow)" in mo
    assert 'content="#ffffff"' in read("index.html") and '"#ffffff"' in read("manifest.json")

    def lum(h):
        h = h.lstrip("#")
        c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c]
        return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]

    def ratio(a, b):
        la, lb = sorted((lum(a), lum(b)), reverse=True)
        return (la + .05) / (lb + .05)
    # 白背景上の文字色(補助文字・警告色・期限色・ボタン文字)がAA(4.5)を満たす
    for fg in ("#1f2933", "#5b6772", "#c0392b", "#9a6200", "#278043"):
        assert ratio(fg, "#ffffff") >= 4.5, fg
    assert ratio("#ffffff", "#278043") >= 4.5  # 緑ボタンの白文字
    # チャート/PRバッジの固定色も白で判別できる
    for fg in ("#1a7f37", "#cf222e", "#9a6700", "#3b4cc0"):
        assert ratio(fg, "#ffffff") >= 4.5, fg


# ---- カテゴリ絞り込みの並び替え(#20) ----
ORDER_NODE = r"""
const W = require(process.argv[2]); const out = {};
const keys = ["バイト", "研究", "ラボ業務", W.NONE];
out.default = W.orderKeys(keys, []);
out.saved = W.orderKeys(keys, ["研究", W.NONE]);                     // 部分的な保存 → 残りは元の順で後ろ
out.stale = W.orderKeys(keys, ["消えた", "ラボ業務", "ラボ業務", 5]);  // 消えたカテゴリ・重複・不正値は無視
out.added = W.orderKeys(keys.concat(["新規"]), ["研究", "バイト"]);   // 後から増えたカテゴリは末尾
out.move = [W.moveKey(keys, "研究", 0), W.moveKey(keys, "バイト", 3), W.moveKey(keys, "研究", -1), W.moveKey(keys, "x", 1)];
const mem = {}; const st = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = v; } };
W.saveOrder(st, ["研究", "バイト"]);
out.roundtrip = W.loadOrder(st);
mem["wani.cat.order"] = "{壊れた"; out.broken = W.loadOrder(st); out.nostore = W.loadOrder(null);
// 並び順は絞り込み設定(exclude/q)と別保存で、互いに影響しない
W.saveFilter(st, { exclude: ["バイト"], q: "a" }); W.saveOrder(st, ["研究"]);
out.filterKept = W.loadFilter(st).exclude; out.orderKept = W.loadOrder(st);
out.presets = W.presets(["バイト", "研究"]).map((p) => p.exclude.length);
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_category_order_pure_functions(tmp_path):
    f = tmp_path / "o.js"
    f.write_text(ORDER_NODE, encoding="utf-8")
    r = subprocess.run(["node", str(f), str(STATIC / "task-board.js")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    N = "__none__"
    assert o["default"] == ["バイト", "研究", "ラボ業務", N]
    assert o["saved"] == ["研究", N, "バイト", "ラボ業務"]
    assert o["stale"] == ["ラボ業務", "バイト", "研究", N]
    assert o["added"] == ["研究", "バイト", "ラボ業務", N, "新規"]
    assert o["move"] == [["研究", "バイト", "ラボ業務", N], ["研究", "ラボ業務", N, "バイト"], keys_same(), keys_same()]
    assert o["roundtrip"] == ["研究", "バイト"] and o["broken"] == [] and o["nostore"] == []
    assert o["filterKept"] == ["バイト"] and o["orderKept"] == ["研究"]
    assert o["presets"] == [0, 1, 2, 3]  # 件数・プリセットは並び順に依存しない


def keys_same():
    return ["バイト", "研究", "ラボ業務", "__none__"]


def test_cat_sort_wiring_and_conflict_free():
    sort, pc, mo, pcss, mcss = read("cat-sort.js"), read("pc.js"), read("mobile.js"), read("pc.css"), read("mobile.css")
    # ドラッグはハンドルだけで始まり、ラベル(チェック)とは別要素
    assert 'closest(".cat-grip")' in sort and "setPointerCapture" in sort and "pointerdown" in sort
    assert "touch-action:none" in pcss.replace(" ", "") and "touch-action:none" in mcss.replace(" ", "")
    assert ".sorting .catcheck" in pcss and ".sorting .m-check" in mcss  # ドラッグ中はチェックを誤操作しない
    assert "ArrowLeft" in sort and "ArrowDown" in sort  # キーボードでも並び替え可
    for src in (pc, mo):
        assert "WaniCatSort.attach" in src and "orderKeys" in src and "saveOrder" in src
    # ラベルの外にハンドルを置く(ラベル内だとクリックでチェックが切り替わる)
    assert "item.append(grip, lab)" in pc and "item.append(grip, lab)" in mo
    assert not [l for l in code_lines("cat-sort.js") if "innerHTML" in l]
    # 読み込み順・オフラインキャッシュ
    for h in ("pc.html", "index.html"):
        t = read(h)
        assert t.index("task-board.js") < t.index("cat-sort.js") < t.index('src="pc.js' if h == "pc.html" else 'src="mobile.js')
    assert "cat-sort.js" in read("sw.js")
    # タスクカードのドラッグ移動(HTML5 DnD)は残っている
    assert "dragstart" in pc and 'c.draggable = true' in pc


# ---- 全選択解除(#21) ----
CLEAR_NODE = r"""
const W = require(process.argv[2]); const out = {};
const cats = ["バイト", "研究", "生活・趣味"];
const mk = (id, c) => W.enrich({ item_id: id, title: id, status: "Todo", category: c, updated_at: "2026-12-12T00:00:00Z" }, new Date(2026, 11, 13), { wip_limits: {} });
const items = [mk("a", "バイト"), mk("b", "研究"), mk("c", null), mk("d", "生活・趣味")];
const clear = W.presets(cats).find((p) => p.key === "none").exclude;
out.clearEx = clear;
out.allHidden = [W.allHidden(clear, cats), W.allHidden([], cats), W.allHidden(["バイト"], cats), W.allHidden(clear.slice(1), cats)];
out.shownAfterClear = W.filterTasks(items, { exclude: clear }).length;
// 全解除 → 1つだけチェック(=その1つだけ除外から外す)
const one = W.toggleCategory(clear, "研究");
out.one = W.filterTasks(items, { exclude: one }).map((t) => t.item_id);
out.oneDesc = W.describeFilter(one, cats);
out.clearDesc = W.describeFilter(clear, cats);
out.single = W.singleCategory(one, cats);
// 全解除でも要対応カウントは0、他のプリセットへ戻れる
out.cnt = W.attentionCounts(W.scope(items, { exclude: clear })).overdue;
out.back = W.presets(cats).map((p) => W.filterTasks(items, { exclude: p.exclude }).length);
// 並び順は全解除と独立
out.order = W.orderKeys(cats.concat([W.NONE]), ["研究"]);
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_clear_all_categories(tmp_path):
    f = tmp_path / "c.js"
    f.write_text(CLEAR_NODE, encoding="utf-8")
    r = subprocess.run(["node", str(f), str(STATIC / "task-board.js")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert sorted(o["clearEx"]) == sorted(["バイト", "研究", "生活・趣味", "__none__"])
    assert o["allHidden"] == [True, False, False, False]
    assert o["shownAfterClear"] == 0
    assert o["one"] == ["b"] and o["oneDesc"] == "研究のみ" and o["single"] == "研究"
    assert o["clearDesc"] == "すべて解除"
    assert o["cnt"] == 0
    assert o["back"] == [4, 3, 1, 0]  # すべて / バイト以外 / バイトのみ / すべて解除
    assert o["order"][0] == "研究"


def test_clear_all_ui_wiring():
    pc, mo, pcss, mcss = read("pc.js"), read("mobile.js"), read("pc.css"), read("mobile.css")
    # プリセット行に出る(PC・スマホ共通ループ)ので、チェック/ドラッグ並び替えとは別要素
    assert "W.presets(" in pc and "W.presets(" in mo
    # 全解除時の説明(何も出ない理由)
    assert "W.allHidden(" in pc and "W.allHidden(" in mo
    assert "すべてのカテゴリが非表示です" in pc and "すべてのカテゴリが非表示です" in mo
    assert "tb-none-note" in pcss and "m-none-note" in mcss
    # #20 のハンドル・#8 のカードDnDは残っている
    assert "WaniCatSort.attach" in pc and "WaniCatSort.attach" in mo and "dragstart" in pc
