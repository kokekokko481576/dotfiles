// タスクボードの共通ロジック(PC画面 pc.js とスマホ画面 mobile.js で共有する純粋関数)。
// DOMには触れない。ブラウザでは window.WaniTasks、Node(テスト)では module.exports として使える。
(function (root) {
  "use strict";
  const WORKFLOW = ["waiting", "Todo", "In Progress", "Review", "Done"];
  const SIDE = ["wish list"];
  const norm = (s) => (s || "").trim().toLowerCase();
  const same = (a, b) => norm(a) === norm(b);

  // 列の意味(ADR 0010)。waiting は「他人待ち」ではなく「Todoへの昇格待ち」
  const COLUMN_HINT = {
    waiting: "Todoへ昇格待ち", todo: "近いうちにやる", "in progress": "着手中",
    review: "確認待ち", done: "完了", "wish list": "やれたらいい",
  };
  const hint = (status) => COLUMN_HINT[norm(status)] || "";

  // 昇格・完了の次の一手。Done はこれ以上進めない(戻すのは「移動」から)
  // (UIでは使わない: 状態変更はドラッグに統一したため。ADR 0011)
  const NEXT = {
    waiting: { to: "Todo", label: "Todoへ昇格" },
    todo: { to: "In Progress", label: "着手する" },
    "in progress": { to: "Review", label: "レビューへ" },
    review: { to: "Done", label: "完了にする" },
    "wish list": { to: "Todo", label: "Todoへ" },
  };
  const nextStep = (status) => NEXT[norm(status)] || null;

  // 日付(YYYY-MM-DD)はローカル日付として扱う
  function parseDay(s) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || "");
    return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null;
  }
  function dayDiff(a, b) { return Math.round((a - b) / 86400000); }
  function todayDate(now) { const d = now || new Date(); return new Date(d.getFullYear(), d.getMonth(), d.getDate()); }

  function dueInfo(due, now, soonDays) {
    const d = parseDay(due);
    if (!d) return { kind: "none", label: "", days: null };
    const n = dayDiff(d, todayDate(now)), md = `${d.getMonth() + 1}/${d.getDate()}`;
    if (n < 0) return { kind: "overdue", label: `${-n}日超過`, days: n, md };
    if (n === 0) return { kind: "today", label: "今日まで", days: 0, md };
    if (n <= (soonDays == null ? 3 : soonDays)) return { kind: "soon", label: `あと${n}日`, days: n, md };
    return { kind: "later", label: md, days: n, md };
  }

  function ageDays(iso, now) {
    if (!iso) return null;
    const t = Date.parse(iso);
    if (isNaN(t)) return null;
    return Math.max(Math.floor(((now || new Date()).getTime() - t) / 86400000), 0);
  }
  const ageLabel = (n) => (n == null ? "" : n === 0 ? "今日更新" : `${n}日前`);

  const repoShort = (repo) => (repo ? repo.split("/").pop() : "");

  function enrich(task, now, rules) {
    const r = rules || {};
    const age = ageDays(task.updated_at, now);
    const due = dueInfo(task.due, now, r.due_soon_days);
    const open = !same(task.status, "done");
    return Object.assign({}, task, {
      age, ageText: ageLabel(age), dueInfo: due, repoName: repoShort(task.repo),
      staleReview: same(task.status, "review") && age != null && age >= (r.review_stale_days || 7),
      urgent: open && !same(task.status, "wish list") && (due.kind === "overdue" || due.kind === "today"),
      soon: open && !same(task.status, "wish list") && due.kind === "soon",
    });
  }

  // 要対応: 期限切れ・今日まで・期限間近(wish list/Done除く)と、Reviewの放置
  const needsAttention = (t) => t.urgent || t.soon || t.staleReview;
  function attentionCounts(items) {
    return {
      overdue: items.filter((t) => t.dueInfo.kind === "overdue" && !same(t.status, "done") && !same(t.status, "wish list")).length,
      dueSoon: items.filter((t) => (t.dueInfo.kind === "today" || t.dueInfo.kind === "soon") && !same(t.status, "done") && !same(t.status, "wish list")).length,
      staleReview: items.filter((t) => t.staleReview).length,
    };
  }

  // カテゴリごとの In Progress 数と上限。limit が無いカテゴリ(ロボコン運営・未分類)は上限なし
  function wipSummary(tasks, rules, categories) {
    const limits = (rules && rules.wip_limits) || {};
    const names = (categories || []).concat([null]);
    return names.map((c) => {
      const count = tasks.filter((t) => same(t.status, "in progress") && (t.category || null) === c).length;
      const limit = c != null && limits[c] != null ? limits[c] : null;
      return { category: c, count, limit, state: limit == null ? "none" : count > limit ? "over" : count === limit ? "full" : "ok" };
    }).filter((w) => w.limit != null || w.count > 0);
  }
  // In Progress へ移すと上限を超えるか(超えるなら警告用の情報を返す。サーバーも同じ判定をする)
  function wouldExceed(tasks, task, toStatus, rules) {
    if (!same(toStatus, "in progress") || same(task.status, "in progress")) return null;
    const limit = ((rules && rules.wip_limits) || {})[task.category];
    if (limit == null) return null;
    const current = tasks.filter((t) => same(t.status, "in progress") && t.category === task.category && t.item_id !== task.item_id).length;
    return current + 1 > limit ? { category: task.category, limit, current } : null;
  }

  // 絞り込み(カテゴリ・検索)の範囲。要対応カウントはこの範囲で数える(要対応フィルタ自体は含めない)
  function scope(items, f) { return filterTasks(items, { category: f && f.category, query: f && f.query, attention: false }); }

  function filterTasks(items, f) {
    const q = norm(f && f.query), cat = (f && f.category) || "all";
    return items.filter((t) => {
      if (cat === "none" ? t.category : cat !== "all" && t.category !== cat) return false;
      if (f && f.attention && !needsAttention(t)) return false;
      if (!q) return true;
      return [t.title, t.repo, t.category, (t.labels || []).join(" "), t.number ? "#" + t.number : ""].some((x) => norm(x).includes(q));
    });
  }

  // 列ごとに分ける(列内の順序はProjectの並び順のまま)。未知のStatusは Todo 扱いにしない(その名前の列を足す)
  function columns(items, statuses) {
    const order = (statuses && statuses.length ? statuses : WORKFLOW.concat(SIDE));
    const cols = order.map((s) => ({ status: s, hint: hint(s), items: [] }));
    for (const t of items) {
      let c = cols.find((x) => same(x.status, t.status));
      if (!c) { c = { status: t.status, hint: "", items: [] }; cols.push(c); }
      c.items.push(t);
    }
    return cols;
  }

  // カテゴリ色(色相)。固定4つ+未知カテゴリは文字列から決める
  const HUES = { "研究": 215, "バイト": 35, "生活・趣味": 140, "ロボコン運営": 280 };
  function catHue(name) {
    if (!name) return null;
    if (HUES[name] != null) return HUES[name];
    let h = 0; for (const ch of name) h = (h * 31 + ch.codePointAt(0)) % 360; return h;
  }

  // PRカードのバッジ: [{text, cls, title}]。PRであること・作者・レビュー状態・チェック状態・同期フェーズ。
  // cls は task-detail.css の .prb-* に対応(DOMには触れない)
  const DECISION = { APPROVED: ["承認済み", "ok"], CHANGES_REQUESTED: ["変更要求", "bad"], REVIEW_REQUIRED: ["レビュー待ち", "warn"] };
  const CHECKS = { SUCCESS: ["✓ チェック成功", "ok"], FAILURE: ["✗ チェック失敗", "bad"], ERROR: ["✗ チェックエラー", "bad"], PENDING: ["… チェック実行中", "warn"], EXPECTED: ["… チェック待ち", "warn"] };
  function prBadges(t) {
    if (!t || t.kind !== "pr" || !t.pr) return [];
    const out = [{ text: t.pr.draft ? "PR(ドラフト)" : "PR", cls: "pr", title: "プルリクエスト" }];
    if (t.pr.author) out.push({ text: "@" + t.pr.author, cls: "author", title: "作者" });
    if (t.review_sync && t.review_sync.label) out.push({ text: t.review_sync.label, cls: t.review_sync.phase === "waiting_author" ? "wait" : "need", title: "あなたのレビュー状況(自動判定)" });
    const d = DECISION[t.pr.review_decision]; if (d) out.push({ text: d[0], cls: d[1], title: "GitHub上のレビュー判定" });
    const c = CHECKS[t.pr.checks]; if (c) out.push({ text: c[0], cls: c[1], title: "チェック(CI)の状態" });
    return out;
  }

  const api = { WORKFLOW, SIDE, norm, same, hint, nextStep, parseDay, dueInfo, ageDays, ageLabel, repoShort, enrich,
    needsAttention, attentionCounts, wipSummary, wouldExceed, filterTasks, scope, columns, catHue, prBadges };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.WaniTasks = api;
})(typeof window !== "undefined" ? window : globalThis);
