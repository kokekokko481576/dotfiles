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

  // ---- 絞り込み(ADR 0014): カテゴリのチェックボックス(除外リスト方式) + 検索(NOT/-語/"句") ----
  const NONE = "__none__"; // 「未分類」を表す内部キー
  const FILTER_KEY = "wani.taskFilter.v1";
  const DEFAULT_EXCLUDE = ["バイト"]; // 初期状態: 普段バイトが入るのがだるいので外しておく(保存済みがあればそちら優先)
  const catKey = (t) => t.category || NONE;

  // 検索語の解析: 通常語はAND、`NOT 語` / `-語` / `-"句"` は除外。`"a b"` は句として扱う。全角スペース/全角マイナスも可
  function parseQuery(str) {
    const pos = [], neg = [], re = /([-－−])?"([^"]*)(?:"|$)|(\S+)/g;
    let m, pendingNot = false;
    const nf = (x) => (x || "").normalize("NFKC").trim().toLowerCase();
    while ((m = re.exec(str || ""))) {
      let tok, n = false;
      if (m[3] != null) {
        tok = m[3];
        if (tok === "NOT") { pendingNot = true; continue; }
        if (/^[-－−]/.test(tok) && tok.length > 1) { n = true; tok = tok.slice(1); }
      } else { tok = m[2]; n = !!m[1]; }
      if (pendingNot) { n = true; pendingNot = false; }
      tok = nf(tok); if (!tok || /^[-－−]+$/.test(tok)) continue;
      (n ? neg : pos).push(tok);
    }
    return { pos, neg };
  }
  // PR/issue/ドラフトの種別語。これらは「種別」だけに一致させる(例: -pr がタイトルの "improve" を巻き込まないように)
  const KIND_WORDS = { pr: "pr", "プルリク": "pr", "プルリクエスト": "pr", issue: "issue", "イシュー": "issue", draft: "draft", "ドラフト": "draft" };
  function searchInfo(t) {
    const nf = (x) => (x == null ? "" : String(x)).normalize("NFKC").toLowerCase();
    const pr = t.pr || null, kinds = [t.kind || (t.draft ? "draft" : "issue")];
    if (pr && pr.draft) kinds.push("draft");
    const dec = pr && DECISION[pr.review_decision], chk = pr && CHECKS[pr.checks];
    const fields = [t.title, t.repo, t.category || "未分類", (t.labels || []).join(" "), t.number ? "#" + t.number : "", t.number, t.status,
      pr && pr.author, pr && pr.author && "@" + pr.author, t.review_sync && t.review_sync.label, dec && dec[0], chk && chk[0]].map(nf);
    return { fields, kinds };
  }
  function matchesQuery(t, q) {
    const pq = typeof q === "string" ? parseQuery(q) : q;
    if (!pq.pos.length && !pq.neg.length) return true;
    const { fields, kinds } = searchInfo(t);
    const hit = (term) => (KIND_WORDS[term] ? kinds.includes(KIND_WORDS[term]) : fields.some((f) => f.includes(term)));
    return pq.pos.every(hit) && !pq.neg.some(hit);
  }

  // カテゴリ: exclude = 非表示にするカテゴリ名(未分類は NONE)。除外リスト方式なので、後から増えたカテゴリは既定で表示される
  const sameSet = (a, b) => a.length === b.length && a.every((x) => b.includes(x));
  const allKeys = (categories) => (categories || []).concat([NONE]);
  function presets(categories) {
    const keys = allKeys(categories);
    return [
      { key: "all", label: "すべて", exclude: [] },
      { key: "no-baito", label: "バイト以外", exclude: ["バイト"] },
      { key: "only-baito", label: "バイトのみ", exclude: keys.filter((k) => k !== "バイト") },
      { key: "none", label: "すべて解除", exclude: keys.slice() }, // 全解除 → 見たい1カテゴリだけチェックする(#21)
    ];
  }
  function toggleCategory(exclude, key) { return exclude.includes(key) ? exclude.filter((k) => k !== key) : exclude.concat([key]); }
  // 現在の選択の説明(スマホの折りたたみ表示用)
  function describeFilter(exclude, categories) {
    const keys = allKeys(categories), ex = (exclude || []).filter((k) => keys.includes(k)), shown = keys.filter((k) => !ex.includes(k));
    const nm = (k) => (k === NONE ? "未分類" : k);
    const p = presets(categories).find((x) => sameSet(x.exclude.filter((k) => keys.includes(k)), ex));
    if (p) return p.label;
    if (!shown.length) return "表示なし";
    return shown.length <= 2 ? shown.map(nm).join("・") + "のみ" : ex.map(nm).join("・") + "以外";
  }
  // すべてのカテゴリが非表示か(ボードが空になる理由を伝えるのに使う)
  function allHidden(exclude, categories) { const ex = exclude || []; return allKeys(categories).every((k) => ex.includes(k)); }
  function categoryVisible(t, exclude) { return !(exclude || []).includes(catKey(t)); }

  // 保存(端末ごと = localStorage)。壊れた値・使えない環境では既定値で動く
  function loadFilter(storage) {
    let f = null;
    try { f = storage ? JSON.parse(storage.getItem(FILTER_KEY)) : null; } catch (e) {}
    const ok = f && Array.isArray(f.exclude) && f.exclude.every((x) => typeof x === "string");
    return { exclude: ok ? f.exclude.slice() : DEFAULT_EXCLUDE.slice(), q: ok && typeof f.q === "string" ? f.q : "", saved: !!ok };
  }
  // 保存先はこのファイルだけが localStorage に触れる(保存するのは絞り込み設定のみ。金銭・健康・認証情報は保存しない)
  function defaultStorage() { try { return root.localStorage || null; } catch (e) { return null; } }
  function saveFilter(storage, f) { if (!storage) return; try { storage.setItem(FILTER_KEY, JSON.stringify({ exclude: f.exclude, q: f.q || "" })); } catch (e) {} }

  // カテゴリのチェックボックスの並び順(端末ごと = localStorage。絞り込み設定とは別キー)。
  // 保存するのはカテゴリ名の並びだけ。後から増えたカテゴリは末尾、消えたカテゴリは無視する
  const ORDER_KEY = "wani.cat.order";
  function orderKeys(keys, order) {
    const have = new Set(keys), seen = new Set(), out = [];
    for (const k of Array.isArray(order) ? order : []) if (typeof k === "string" && have.has(k) && !seen.has(k)) { seen.add(k); out.push(k); }
    for (const k of keys) if (!seen.has(k)) { seen.add(k); out.push(k); }
    return out;
  }
  function moveKey(keys, from, to) {
    const i = keys.indexOf(from); if (i < 0 || to < 0 || to >= keys.length || i === to) return keys.slice();
    const a = keys.slice(); a.splice(i, 1); a.splice(to, 0, from); return a;
  }
  function loadOrder(storage) { try { const v = storage ? JSON.parse(storage.getItem(ORDER_KEY)) : null; return Array.isArray(v) ? v.filter((x) => typeof x === "string") : []; } catch (e) { return []; } }
  function saveOrder(storage, order) { if (!storage) return; try { storage.setItem(ORDER_KEY, JSON.stringify(order)); } catch (e) {} }

  // 絞り込み(カテゴリ・検索)の範囲。要対応カウントはこの範囲で数える(要対応フィルタ自体は含めない)
  function scope(items, f) { return filterTasks(items, { exclude: f && f.exclude, category: f && f.category, query: f && f.query, attention: false }); }

  // f: { exclude?: [...], category?: "all"|"none"|名前(旧指定。単一選択), query, attention }
  function filterTasks(items, f) {
    const pq = parseQuery(f && f.query), cat = (f && f.category) || "all", ex = (f && f.exclude) || [];
    return items.filter((t) => {
      if (cat === "none" ? t.category : cat !== "all" && t.category !== cat) return false;
      if (!categoryVisible(t, ex)) return false;
      if (f && f.attention && !needsAttention(t)) return false;
      return matchesQuery(t, pq);
    });
  }
  const isFiltered = (f) => !!(f && ((f.exclude && f.exclude.length) || (f.query && f.query.trim()) || f.attention));
  // 新規追加の既定カテゴリ: 表示中のカテゴリがちょうど1つ(未分類を除く)ならそれ
  function singleCategory(exclude, categories) {
    const shown = allKeys(categories).filter((k) => !(exclude || []).includes(k));
    return shown.length === 1 && shown[0] !== NONE ? shown[0] : null;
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
    needsAttention, attentionCounts, wipSummary, wouldExceed, filterTasks, scope, columns, catHue, prBadges,
    NONE, DEFAULT_EXCLUDE, parseQuery, matchesQuery, presets, toggleCategory, describeFilter, allHidden, categoryVisible, loadFilter, saveFilter, defaultStorage, orderKeys, moveKey, loadOrder, saveOrder, isFiltered, singleCategory };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.WaniTasks = api;
})(typeof window !== "undefined" ? window : globalThis);
