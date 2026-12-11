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
    for n in ["task-board.js", "pc.js", "mobile.js"]:
        assert not [l for l in code_lines(n) if "innerHTML" in l], n


def test_mobile_tasks_structure():
    html, js, css, sw = read("index.html"), read("mobile.js"), read("mobile.css"), read("sw.js")
    assert 'id="m-tasks"' in html and 'id="m-fab"' in html
    assert '"game"' in js and "setTab(\"game\")" in js
    assert 'body[data-tab="game"] #m-app' in css and 'body[data-tab]:not([data-tab="game"]) #tasks-app' in css
    assert "task-board.js" in sw and "wani-v14" in sw
    assert "他人待ち" not in html and "Todoへの昇格待ち" in html
    # 状態変更は上限チェックを有効にして呼ぶ(警告せず自動で進めない)
    assert "check_wip: true" in js and "check_wip: true" in read("pc.js")


def test_touch_target_rules():
    css = read("mobile.css")
    for sel in [".m-chipbtn", ".m-col ", ".m-search", ".m-sq"]:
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
