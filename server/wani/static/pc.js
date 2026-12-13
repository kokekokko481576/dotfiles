// ワニ博士 PC画面(タスク / お金 / 接続)。素のJS。表示するデータはAPI経由のみ(秘密値はここに置かない)。
// ユーザー入力由来の文字列は textContent で描画する(innerHTMLは使わない)。
const $ = (id) => document.getElementById(id);
const yen = (n) => (n < 0 ? "-" : "") + "¥" + Math.abs(Math.round(n)).toLocaleString("ja-JP");
const WEEK = ["日", "月", "火", "水", "木", "金", "土"];
const dateLabel = (s) => { const d = new Date(s + "T00:00:00"); return `${s}(${WEEK[d.getDay()]})`; };
let fc = null;            // 最新の予測レスポンス
let accounts = [];
let hoverIdx = null;
const summary = { tasks: null, money: null };

async function api(path, opts) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = res.status;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch (e) {}
    throw new Error(msg);
  }
  return res.json();
}
function el(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }
function setMoney(node, n) { node.textContent = yen(n); node.className = "value " + (n < 0 ? "neg" : "pos"); }
function fill(tbody, rows) { tbody.replaceChildren(...rows); }

// ---------------- ナビゲーション(リボン)
const VIEWS = ["tasks", "money", "sleep", "activity", "connections"];
function show(view) {
  if (!VIEWS.includes(view)) view = "tasks";
  for (const v of VIEWS) $("view-" + v).hidden = v !== view;
  for (const a of document.querySelectorAll(".tabs a")) a.classList.toggle("active", a.dataset.view === view);
  document.querySelector("main").classList.toggle("wide", view === "tasks");
  if (view === "activity") drawActivity();
  if (view === "sleep") { drawSleepChart(); drawHyp(); }
  if (view === "money") drawChart();   // 非表示中は幅が0のため、表示時に描き直す
}
window.addEventListener("hashchange", () => show(location.hash.slice(1)));

// ---------------- 要約(余白がある幅のときだけCSSで表示)
function renderSummary() {
  const chips = [];
  if (summary.tasks) {
    const c = el("span", null, "chip"); c.append("未完了 ", el("b", summary.tasks.open + "件"), " / 進行中 ", el("b", summary.tasks.doing + "件")); chips.push(c);
  }
  if (summary.money) {
    const c = el("span", null, "chip"), b = el("b", yen(summary.money.cons)); if (summary.money.cons < 0) b.className = "neg";
    c.append("確定支出控除後 ", b); chips.push(c);
    const m = el("span", null, "chip"), b2 = el("b", yen(summary.money.min)); if (summary.money.min < 0) b2.className = "neg";
    m.append("最低予測 ", b2, " (" + summary.money.minDate.slice(5) + ")"); chips.push(m);
  }
  $("summary").replaceChildren(...chips);
}

// ---------------- タスク(ボード): 状態変更・クイック追加・今日の目安。共通ロジックは task-board.js
const W = window.WaniTasks;
const TB = { state: null, cap: null, exclude: [], q: "", attention: false, sel: null, gh: null };
{ const f = W.loadFilter(W.defaultStorage()); TB.exclude = f.exclude; TB.q = f.q; } // 端末ごとに保存した絞り込み(無ければ「バイト以外」)
const saveFilter = () => W.saveFilter(W.defaultStorage(), { exclude: TB.exclude, q: TB.q });
const fScope = () => ({ exclude: TB.exclude, query: TB.q });
const NOW = () => new Date();
async function post(path, body) {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  let j = null; try { j = await res.json(); } catch (e) {}
  return { ok: res.ok, status: res.status, json: j };
}
const errText = (r) => (r.json && (typeof r.json.detail === "string" ? r.json.detail : r.json.detail && r.json.detail.message)) || "HTTP " + r.status;
function tbMsg(text, kind) { const m = $("tb-msg"); m.hidden = !text; m.textContent = text || ""; m.className = "banner" + (kind === "err" ? " err" : ""); }
function enriched() { return TB.state.tasks.map((t) => W.enrich(t, NOW(), TB.state.rules)); }

// 汎用ダイアログ(<dialog>)。ボタンの value を返す。本文ノードは呼び出し側が保持して値を読む
function openDlg(title, nodes, buttons, onClick) {
  const f = $("tb-dlg-form"), d = $("tb-dlg");
  const h = el("h3", title); h.style.marginTop = "0";
  const row = el("div", null, "dlg-actions");
  for (const b of buttons) { const bt = el("button", b.label, "btn " + (b.cls || "")); bt.value = b.value; bt.type = "submit"; if (onClick) bt.addEventListener("click", (e) => onClick(b.value, e)); row.append(bt); }
  f.replaceChildren(h, ...nodes, row);
  return new Promise((resolve) => { d.addEventListener("close", () => resolve(d.returnValue), { once: true }); d.returnValue = "cancel"; d.showModal(); });
}
function labeled(text, input) { const l = el("label", null, "dlg-f"); l.append(el("span", text), input); return l; }
function selectOf(options, value) { const s = el("select"); for (const [v, t] of options) { const o = el("option", t); o.value = v; s.append(o); } s.value = value == null ? "" : value; return s; }

async function loadTasks(fresh) {
  try {
    TB.state = await api("api/state" + (fresh ? "?fresh=1" : ""));
    tbMsg(TB.state.error ? "タスク取得エラー: " + TB.state.error : (TB.state.mock ? "モックデータを表示しています(GitHub未接続)" : ""), TB.state.error ? "err" : "");
    api("api/capacity").then((c) => { TB.cap = c; renderCap(); }).catch(() => { TB.cap = null; renderCap(); });
    renderTasks(); if (TB.sel) renderDrawer();
  } catch (e) { tbMsg("タスクを取得できません: " + e.message, "err"); }
}

function renderTasks() {
  const items = enriched(), open = items.filter((t) => !W.same(t.status, "done"));
  summary.tasks = { open: open.length, doing: open.filter((t) => ["in progress", "review"].includes(W.norm(t.status))).length };
  renderSummary(); renderCap();
  // 要対応のカウンタ
  const ac = W.attentionCounts(W.scope(items, fScope())), at = $("tb-attn");
  const badge = (n, label, cls) => { const b = el("button", null, "attn " + cls + (n ? "" : " zero")); b.type = "button"; b.append(el("b", String(n)), " " + label); b.addEventListener("click", () => { TB.attention = !TB.attention; renderTasks(); }); return b; };
  at.replaceChildren(badge(ac.overdue, "期限切れ", "bad"), badge(ac.dueSoon, "期限間近", "warn"), badge(ac.staleReview, "Review放置", "warn"));
  at.classList.toggle("on", TB.attention);
  // カテゴリ絞り込み: プリセット + チェックボックス(チェック=表示)
  const cats = $("tb-cats"), keys = TB.state.categories.concat([W.NONE]);
  const apply = (ex) => { TB.exclude = ex; saveFilter(); renderTasks(); };
  const pre = el("span", null, "tb-presets");
  for (const p of W.presets(TB.state.categories)) { const on = W.describeFilter(TB.exclude, TB.state.categories) === p.label; const b = el("button", p.label, "chipbtn" + (on ? " on" : "")); b.type = "button"; b.setAttribute("aria-pressed", on); b.addEventListener("click", () => apply(p.exclude)); pre.append(b); }
  const boxes = el("span", null, "tb-checks"); boxes.setAttribute("role", "group"); boxes.setAttribute("aria-label", "表示するカテゴリ(⠿をドラッグで並び替え)");
  for (const k of W.orderKeys(keys, W.loadOrder(W.defaultStorage()))) {
    const item = el("span", null, "catitem"); item.dataset.key = k;
    const grip = el("button", "⠿", "cat-grip"); grip.type = "button"; grip.title = "ドラッグで並び替え(←→でも移動)"; grip.setAttribute("aria-label", (k === W.NONE ? "未分類" : k) + "の位置を変更");
    const lab = el("label", null, "catcheck"), cb = Object.assign(el("input"), { type: "checkbox", checked: !TB.exclude.includes(k) }); cb.addEventListener("change", () => apply(W.toggleCategory(TB.exclude, k)));
    if (k !== W.NONE) item.style.setProperty("--h", W.catHue(k)); lab.append(cb, el("span", k === W.NONE ? "未分類" : k)); item.append(grip, lab); boxes.append(item);
  }
  WaniCatSort.attach(boxes, (order, focusKey) => { W.saveOrder(W.defaultStorage(), order); renderTasks(); if (focusKey) { const g = [...document.querySelectorAll("#tb-cats .catitem")].find((x) => x.dataset.key === focusKey); if (g) g.querySelector(".cat-grip").focus(); } });
  const none = W.allHidden(TB.exclude, TB.state.categories) ? el("span", "すべてのカテゴリが非表示です。見たいカテゴリにチェックを入れてください(「すべて」で全表示)", "tb-none-note") : null; if (none) none.setAttribute("role", "status");
  cats.replaceChildren(...[pre, boxes, none].filter(Boolean));
  // ボード
  const shown = W.filterTasks(items, { exclude: TB.exclude, query: TB.q, attention: TB.attention });
  const keep = {}; for (const c of document.querySelectorAll("#tb-board .col-body")) keep[c.dataset.status] = c.scrollTop;
  const wip = W.wipSummary(items, TB.state.rules, TB.state.categories);
  const board = $("tb-board");
  board.replaceChildren(...W.columns(shown, TB.state.statuses).map((col) => colEl(col, items, wip)));
  for (const c of board.querySelectorAll(".col-body")) if (keep[c.dataset.status]) c.scrollTop = keep[c.dataset.status];
  const hiddenN = items.filter((t) => !W.categoryVisible(t, TB.exclude)).length;
  $("tb-foot").textContent = `全${items.length}件 / 表示${shown.length}件` + (hiddenN ? `(カテゴリで非表示 ${hiddenN}件)` : "") + ` ・ 更新 ${new Date(TB.state.now).toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" })}`;
}

function colEl(col, all, wip) {
  const box = el("section", null, "col"); box.dataset.status = col.status;
  const total = all.filter((t) => W.same(t.status, col.status)).length;
  const head = el("header", null, "col-head"); const h = el("div"); h.append(el("b", col.status), " ", el("span", col.items.length === total ? String(total) : `${col.items.length}/${total}`, "count")); head.append(h, el("div", col.hint, "muted col-hint"));
  if (W.same(col.status, "in progress")) {
    const w = el("div", null, "wips");
    for (const s of wip) { const c = el("span", `${s.category || "未分類"} ${s.count}${s.limit != null ? "/" + s.limit : ""}`, "wip " + s.state); if (s.category) c.style.setProperty("--h", W.catHue(s.category)); c.title = s.limit != null ? `${s.category}の上限 ${s.limit}件` + (s.state === "over" ? "(超過中)" : s.state === "full" ? "(上限に達しています)" : "") : "上限なし"; w.append(c); }
    head.append(w);
  }
  const body = el("div", null, "col-body"); body.dataset.status = col.status;
  if (!col.items.length) body.append(el("div", W.isFiltered({ exclude: TB.exclude, query: TB.q, attention: TB.attention }) ? "該当なし" : "なし", "empty"));
  for (const t of col.items) body.append(cardEl(t));
  box.addEventListener("dragover", (e) => { e.preventDefault(); box.classList.add("over"); });
  box.addEventListener("dragleave", (e) => { if (!box.contains(e.relatedTarget)) box.classList.remove("over"); });
  box.addEventListener("drop", (e) => { e.preventDefault(); box.classList.remove("over"); const id = e.dataTransfer.getData("text/plain"); const t = TB.state.tasks.find((x) => x.item_id === id); if (t) changeStatus(t, col.status); });
  box.append(head, body); return box;
}

// PRのバッジ行(PR・作者・同期フェーズ・レビュー判定・チェック)。PR以外は null
function prBadgeRow(t, cls) {
  const bs = W.prBadges(t); if (!bs.length) return null;
  const r = el("div", null, cls + "-row prb-row"); for (const b of bs) { const e = el("span", b.text, cls + " prb-" + b.cls); e.title = b.title; r.append(e); } return r;
}
function cardEl(t) {
  const c = el("article", null, "tcard" + (t.urgent ? " urgent" : t.soon ? " soon" : "") + (t.staleReview ? " stale" : "") + (TB.sel === t.item_id ? " sel" : "")); c.draggable = true; c.dataset.id = t.item_id; c.tabIndex = 0; c.setAttribute("role", "button");
  c.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/plain", t.item_id); e.dataTransfer.effectAllowed = "move"; c.classList.add("dragging"); });
  c.addEventListener("dragend", () => c.classList.remove("dragging"));
  c.addEventListener("click", () => openDrawer(t.item_id));
  c.addEventListener("keydown", (e) => { if (e.key === "Enter") openDrawer(t.item_id); });
  const sub = el("div", null, "tsub"); if (t.repoName) sub.append(el("span", t.repoName + (t.number ? " #" + t.number : ""), "repo")); if (t.ageText) sub.append(el("span", t.ageText, "age" + (t.staleReview ? " stale" : "")));
  c.append(sub, el("span", t.title, "ttl"));
  const pb = prBadgeRow(t, "prb"); if (pb) c.append(pb);
  const meta = el("div", null, "tmeta");
  if (t.category) { const k = el("span", t.category, "cat"); k.style.setProperty("--h", W.catHue(t.category)); meta.append(k); } else meta.append(el("span", "未分類", "cat none"));
  if (t.dueInfo.kind !== "none") meta.append(el("span", t.dueInfo.kind === "later" ? "期限 " + t.dueInfo.md : `${t.dueInfo.label}(${t.dueInfo.md})`, "due " + t.dueInfo.kind));
  if (t.staleReview) meta.append(el("span", "放置 " + t.age + "日", "due overdue"));
  c.append(meta); return c;
}

// 詳細サイドピーク(右ドロワー)。カテゴリ・期限はここで編集する。状態はドラッグでのみ変える
function openDrawer(id) {
  TB.sel = id; renderDrawer();
  for (const c of document.querySelectorAll("#tb-board .tcard")) c.classList.toggle("sel", c.dataset.id === id);
}
function closeDrawer() { TB.sel = null; $("tb-drawer").hidden = true; document.body.classList.remove("drawer-open"); for (const c of document.querySelectorAll("#tb-board .tcard.sel")) c.classList.remove("sel"); }
function renderDrawer() {
  const d = $("tb-drawer"), t0 = TB.state && TB.state.tasks.find((x) => x.item_id === TB.sel);
  if (!t0) { closeDrawer(); return; }
  const t = W.enrich(t0, NOW(), TB.state.rules);
  const head = el("div", null, "dr-head"); const x = el("button", "×", "btn sm"); x.type = "button"; x.setAttribute("aria-label", "閉じる"); x.addEventListener("click", closeDrawer);
  head.append(el("span", (t.repoName ? t.repoName + (t.number ? " #" + t.number : "") : "ドラフト"), "muted"), x);
  const h = el("h3", t.title); h.className = "dr-title";
  const kids = [head, h];
  { const pb = prBadgeRow(t, "prb"); if (pb) kids.push(pb); }
  if (t.url) kids.push(Object.assign(el("a", "GitHubで開く ↗", "dr-link"), { href: t.url, target: "_blank", rel: "noopener" }));
  const row = (k, v) => { const r = el("div", null, "dr-row"); r.append(el("span", k, "dr-k")); if (typeof v === "string") r.append(el("span", v)); else r.append(v); return r; };
  const st = el("span", t.status); st.append(el("span", "  ドラッグで移動", "muted"));
  const cat = selectOf([["", "未分類"], ...TB.state.categories.map((c) => [c, c])], t.category || ""); cat.setAttribute("aria-label", "カテゴリ");
  const due = Object.assign(el("input"), { type: "date", value: t.due || "" }); due.setAttribute("aria-label", "期限");
  const clr = el("button", "クリア", "btn sm"); clr.type = "button"; const dw = el("span", null, "dr-due"); dw.append(due, clr);
  const note = el("div", null, "muted dr-note");
  cat.addEventListener("change", async () => {
    const r = await post(`api/tasks/${encodeURIComponent(t.item_id)}/category`, { category: cat.value || null });
    if (!r.ok) { tbMsg("カテゴリを変更できませんでした: " + errText(r), "err"); cat.value = t0.category || ""; return; }
    t0.category = cat.value || null; renderTasks(); renderDrawer();
    const w = W.wipSummary(TB.state.tasks, TB.state.rules, TB.state.categories).find((s) => s.category === t0.category && s.state === "over");
    if (w) $("tb-drawer").querySelector(".dr-note").textContent = `注意: ${w.category} の In Progress が上限(${w.limit}件)を超えています`;
    loadTasks(true);
  });
  const saveDue = async (v) => { const r = await post(`api/tasks/${encodeURIComponent(t.item_id)}/due`, { due: v || null }); if (!r.ok) { tbMsg("期限を変更できませんでした: " + errText(r), "err"); due.value = t0.due || ""; return; } t0.due = v || null; renderTasks(); renderDrawer(); loadTasks(true); };
  due.addEventListener("change", () => saveDue(due.value)); clr.addEventListener("click", () => saveDue(null));
  kids.push(row("状態", st), row("カテゴリ", cat), row("期限", dw), row("更新", t.updated_at ? new Date(t.updated_at).toLocaleDateString("ja-JP") + (t.ageText ? "(" + t.ageText + ")" : "") : "—"), note);
  // GitHub の情報(本文全文・コメント・参照・関連コミット)。同じタスクを開いている間は描画済みの要素を使い回す
  if (!TB.gh || TB.gh.id !== t0.item_id) { const el0 = el("div"); TB.gh = { id: t0.item_id, el: el0 }; window.WaniDetail.mount(el0, t0); }
  kids.push(TB.gh.el);
  d.replaceChildren(...kids); d.hidden = false; document.body.classList.add("drawer-open");
}

// 状態変更。In Progress 上限を超えるなら警告し、承知されない限り動かさない
async function changeStatus(t, to) {
  if (W.same(t.status, to)) return;
  let force = false;
  const loc = W.wouldExceed(TB.state.tasks, t, to, TB.state.rules);
  if (loc) { if (!(await confirmWip(t, loc))) return; force = true; }
  let r = await post(`api/tasks/${encodeURIComponent(t.item_id)}/status`, { status: to, check_wip: true, force });
  if (r.status === 409 && r.json && r.json.detail && r.json.detail.code === "wip_limit") {
    if (!(await confirmWip(t, r.json.detail))) return;
    r = await post(`api/tasks/${encodeURIComponent(t.item_id)}/status`, { status: to, check_wip: true, force: true });
  }
  if (!r.ok) { tbMsg("状態を変更できませんでした: " + errText(r), "err"); return; }
  t.status = r.json.task.status; t.updated_at = new Date().toISOString(); tbMsg(`「${t.title}」を ${t.status} にしました`, ""); renderTasks(); if (TB.sel) renderDrawer(); loadTasks(true);
}
async function confirmWip(t, w) {
  const v = await openDlg("In Progress の上限を超えます", [el("p", `「${w.category}」の In Progress は上限 ${w.limit} 件で、いま ${w.current} 件です。「${t.title}」を進めると ${w.current + 1} 件になります。`), el("p", "先に今ある In Progress を Review/Done にするか、後回しにすることをおすすめします。", "muted")],
    [{ label: "やめる", value: "cancel", cls: "primary" }, { label: "それでも進める", value: "go" }]);
  return v === "go";
}

// クイック追加: タイトル・カテゴリ・初期列・期限だけ
async function quickAdd() {
  const title = Object.assign(el("input"), { type: "text", maxLength: 200, placeholder: "例: モータドライバの発注", autocomplete: "off" }); title.required = false;
  const cat = selectOf([["", "未分類"], ...TB.state.categories.map((c) => [c, c])], W.singleCategory(TB.exclude, TB.state.categories) || "");
  const col = selectOf(TB.state.statuses.filter((s) => !W.same(s, "done")).map((s) => [s, s]), "Todo");
  const due = Object.assign(el("input"), { type: "date" });
  const quick = el("div", null, "dlg-quick"); for (const [lab, add] of [["今日", 0], ["明日", 1], ["+1週", 7]]) { const b = el("button", lab, "btn sm"); b.type = "button"; b.addEventListener("click", () => { const d = new Date(); d.setDate(d.getDate() + add); due.value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }); quick.append(b); }
  const warn = el("p", "", "neg"); warn.hidden = true;
  const v = await openDlg("タスクを追加", [labeled("タイトル", title), labeled("カテゴリ", cat), labeled("初期列", col), labeled("期限", due), quick, warn],
    [{ label: "追加", value: "ok", cls: "primary" }, { label: "キャンセル", value: "cancel" }], (val, e) => { if (val === "ok" && !title.value.trim()) { e.preventDefault(); warn.hidden = false; warn.textContent = "タイトルを入力してください"; title.focus(); } });
  if (v !== "ok") return;
  const r = await post("api/tasks", { title: title.value.trim(), category: cat.value || null, status: col.value, due: due.value || null });
  if (!r.ok) { tbMsg("追加できませんでした: " + errText(r), "err"); return; }
  tbMsg(`「${r.json.task.title}」を ${r.json.task.status} に追加しました` + (r.json.warnings && r.json.warnings.length ? "(一部未設定: " + r.json.warnings.join(" / ") + ")" : ""), r.json.warnings && r.json.warnings.length ? "err" : "");
  loadTasks(true);
}

// 今日やる量の目安(計算方法を必ず併記する)
function renderCap() {
  const box = $("tb-cap"), c = TB.cap; if (!box) return;
  const head = el("div", null, "cap-head"); const items = TB.state ? enriched() : [];
  if (!c) { box.replaceChildren(el("div", "今日の目安を取得できません", "muted")); return; }
  if (c.target != null) {
    const big = el("div", null, "cap-big"); big.append("今日の目安 ", el("b", c.target + "件"), el("span", c.manual ? "(手動の暫定値)" : "", "muted"));
    head.append(big, el("div", `完了 ${c.done_today}件 ・ 残り ${c.remaining}件`, "cap-sub"));
    const bar = el("div", null, "capbar"), fill = el("i"); fill.style.width = Math.min(100, c.done_today / c.target * 100) + "%"; bar.append(fill); head.append(bar);
  } else head.append(el("div", "今日の目安: 実績が足りないため出していません", "cap-big muted"));
  const facts = el("div", null, "cap-facts");
  facts.append(el("span", `期限切れ ${c.hints.overdue}件`, c.hints.overdue ? "neg" : "muted"), el("span", `今日まで ${c.hints.due_today}件`, c.hints.due_today ? "warnc" : "muted"), el("span", `In Progress ${c.hints.in_progress}件`, "muted"));
  if (c.sleep) facts.append(el("span", `昨夜の睡眠 ${Math.floor(c.sleep.total_min / 60)}時間${c.sleep.total_min % 60}分(必要量の${Math.round(c.sleep.ratio * 100)}%)`, c.sleep.ratio < 0.9 ? "warnc" : "muted"));
  const det = el("details", null, "cap-how"); det.append(el("summary", "計算方法"), ...c.method.map((m) => el("div", "・" + m)), el("div", c.caveat, "muted"));
  box.replaceChildren(head, facts, det);
}

$("tb-add").addEventListener("click", () => TB.state && quickAdd());
$("tb-refresh").addEventListener("click", () => loadTasks(true));
// レビュー依頼PRの手動同期(新規対象PRの追加・列の自動更新)。定期同期とは別にいつでも押せる
$("tb-sync").addEventListener("click", async () => {
  const b = $("tb-sync"); b.disabled = true; b.textContent = "同期中…";
  try {
    const r = await post("api/review-sync", {});
    const j = r.json || {};
    if (r.ok && j.ok) { const n = j.added.length + j.moved.length + j.done.length; tbMsg(`PR同期: 対象${j.targets}件 / 追加${j.added.length}・移動${j.moved.length}・完了${j.done.length}` + (j.errors && j.errors.length ? ` / 一部失敗: ${j.errors.join("; ")}` : ""), j.errors && j.errors.length ? "err" : "info"); if (n) loadTasks(true); }
    else tbMsg("PR同期に失敗しました: " + (j.error || errText(r)), "err");
  } catch (e) { tbMsg("PR同期に失敗しました: " + e.message, "err"); }
  b.disabled = false; b.textContent = "PR同期";
});
$("tb-q").value = TB.q;
$("tb-q").addEventListener("input", (e) => { TB.q = e.target.value; saveFilter(); if (TB.state) renderTasks(); });
// サイドピーク以外の「何でもない部分」をクリックしたら閉じる(カード・ボタン・入力・リンク・ダイアログ上のクリックは除く)
document.addEventListener("click", (e) => {
  const d = $("tb-drawer"); if (d.hidden || !e.target.isConnected) return;
  if (e.target.closest("#tb-drawer, .tcard, #tb-dlg, button, a, input, select, textarea, label, summary, .col-head")) return;
  closeDrawer();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("tb-drawer").hidden && !$("tb-dlg").open) closeDrawer(); if (e.key === "/" && document.activeElement === document.body && !$("view-tasks").hidden) { e.preventDefault(); $("tb-q").focus(); } });

// ---------------- お金
function opts() {
  return new URLSearchParams({
    days: $("c-days").value,
    include_income: $("t-income").checked, include_recurring: $("t-recurring").checked,
    include_planned: $("t-planned").checked, include_reimbursement: $("t-reimb").checked,
  });
}
async function loadMoney() {
  accounts = (await api("api/money/accounts")).accounts;
  $("money-empty").hidden = accounts.length > 0;
  for (const sel of document.querySelectorAll(".acct-select")) {
    const keep = sel.options[0] && sel.options[0].value === "" ? [sel.options[0]] : [];
    sel.replaceChildren(...keep, ...accounts.map((a) => { const o = el("option", payLabel(a)); o.value = a.id; return o; }));
  }
  const [cons, f, conns, src] = await Promise.all([api("api/money/conservative"), api("api/money/forecast?" + opts()), api("api/money/connections"), api("api/money/sources").catch(() => null)]);
  { const t = W2.attentionText(src), bs = W2.basisLine(src); $("fresh-banner").hidden = !t; $("fresh-banner").textContent = t; $("fresh-basis").hidden = !bs; $("fresh-basis").textContent = bs; }
  fc = f; hoverIdx = null;
  setMoney($("m-cons"), cons.conservative_total);
  $("m-actual").textContent = "実残高 " + yen(cons.actual_total) + (cons.warnings.length ? " ⚠ " + cons.warnings[0] : "");
  setMoney($("m-min"), f.min_balance.total);
  $("m-min-date").textContent = f.min_balance.date;
  summary.money = { cons: cons.conservative_total, min: f.min_balance.total, minDate: f.min_balance.date };
  renderSummary();
  const slider = $("c-slider");
  slider.max = f.points.length - 1;
  if (+slider.value > +slider.max) slider.value = slider.max;
  $("c-date").min = f.start; $("c-date").max = f.end;
  renderBanner(conns.connections);
  await loadRecurring();
  renderSelected();
  renderEvents();
  const w = [];
  if (f.first_negative_date) w.push(`合計が ${f.first_negative_date} にマイナスになります(請求日前に確実な収入が入るかを確認)。`);
  for (const b of f.below_safety) {
    w.push(b.safety_level > 0
      ? `「${b.name}」が ${b.date} に ${yen(b.min_balance)} まで下がり、残したい金額 ${yen(b.safety_level)} を割ります。`
      : `「${b.name}」が ${b.date} にマイナス(${yen(b.min_balance)})になります。`);
  }
  $("warn").hidden = !w.length; $("warn").textContent = w.join(" ");
}
function renderBanner(list) {
  const auto = list.filter((c) => c.key !== "manual" && c.status !== "disabled");
  const connected = auto.filter((c) => c.status === "connected");
  const bad = auto.filter((c) => c.needs_reauth || c.status === "error" || (c.status === "connected" && c.maybe_unreflected));
  const b = $("sync-banner");
  b.hidden = !(bad.length || !connected.length);
  b.textContent = !connected.length
    ? "自動取り込みの接続がまだありません。カード利用などの最新分は未反映の可能性があります(「接続」画面を参照)。"
    : "再認証が必要/同期が古い接続があります。最新の利用が未反映の可能性があります: " + bad.map((c) => c.label).join(", ");
}
function selIndex() { return +$("c-slider").value; }
function renderSelected() {
  if (!fc) return;
  const p = fc.points[selIndex()];
  $("c-date").value = p.date; $("m-sel-date").textContent = p.date;
  setMoney($("m-sel"), p.total);
  // 安全水準(任意設定)は、設定している口座があるときだけ列を出す
  const showSafety = fc.accounts_min.some((a) => a.safety_level > 0);
  $("acct-table").tHead.replaceChildren((() => {
    const tr = el("tr"); tr.append(el("th", "口座"), el("th", "予測", "r"));
    if (showSafety) tr.append(el("th", "残したい金額", "r")); return tr;
  })());
  fill($("acct-table").tBodies[0], fc.accounts_min.map((a) => {
    const v = p.accounts[a.account_id]; const tr = el("tr");
    const c = el("td", yen(v), "r"); if (v < (a.safety_level || 0)) c.className = "r neg";
    tr.append(el("td", a.name), c);
    if (showSafety) tr.append(el("td", a.safety_level > 0 ? yen(a.safety_level) : "—", "r"));
    return tr;
  }));
  drawChart();
}
function renderEvents() {
  $("ev-count").textContent = fc.events.length;
  fill($("ev-table").tBodies[0], fc.events.slice(0, 200).map((e) => {
    const tr = el("tr"); const t = el("td", e.title);
    if (e.source === "recurring") t.append(el("span", "定期", "est"));
    const d = el("td", (e.delta_total >= 0 ? "+" : "") + yen(e.delta_total).replace("-", "−"), "r");
    if (e.delta_total < 0) d.className = "r neg";
    tr.append(el("td", e.date), t, d); return tr;
  }));
}

// ---- 予測グラフ(実ピクセル幅で描画。カーソルで日付と残高の吹き出し)
const CH = { H: 260, padL: 8, padR: 8, padT: 14, padB: 18 };
function chartGeom() {
  const W = Math.max($("chart-wrap").clientWidth - 12, 200);
  const pts = fc.points, n = pts.length;
  const vals = pts.map((p) => p.total).concat([0]);
  const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
  return { W, n, pts, lo, hi,
    x: (i) => CH.padL + (i / Math.max(n - 1, 1)) * (W - CH.padL - CH.padR),
    y: (v) => CH.H - CH.padB - ((v - lo) / span) * (CH.H - CH.padT - CH.padB) };
}
function drawChart() {
  const svg = $("chart"); if (!fc || !svg.parentElement.clientWidth) return;
  const g = chartGeom(), css = getComputedStyle(document.documentElement);
  const col = (n) => css.getPropertyValue(n).trim();
  svg.setAttribute("viewBox", `0 0 ${g.W} ${CH.H}`); svg.setAttribute("width", g.W);
  const ns = "http://www.w3.org/2000/svg";
  const mk = (t, a, txt) => { const n = document.createElementNS(ns, t); for (const k in a) n.setAttribute(k, a[k]); if (txt != null) n.textContent = txt; return n; };
  const nodes = [];
  nodes.push(mk("line", { x1: CH.padL, x2: g.W - CH.padR, y1: g.y(0), y2: g.y(0), stroke: col("--red"), "stroke-dasharray": "4 4", "stroke-width": 1 }));
  nodes.push(mk("polyline", { points: g.pts.map((p, i) => `${g.x(i)},${g.y(p.total)}`).join(" "), fill: "none", stroke: col("--green"), "stroke-width": 2, "stroke-linejoin": "round" }));
  nodes.push(mk("text", { x: CH.padL, y: CH.H - 4, fill: col("--muted"), "font-size": 11 }, g.pts[0].date));
  nodes.push(mk("text", { x: g.W - CH.padR, y: CH.H - 4, fill: col("--muted"), "font-size": 11, "text-anchor": "end" }, g.pts[g.n - 1].date));
  nodes.push(mk("text", { x: CH.padL + 2, y: CH.padT - 3, fill: col("--muted"), "font-size": 11 }, yen(g.hi)));
  const mi = g.pts.findIndex((p) => p.date === fc.min_balance.date);
  nodes.push(mk("circle", { cx: g.x(mi), cy: g.y(fc.min_balance.total), r: 5, fill: col("--amber") }));
  const si = selIndex();
  nodes.push(mk("line", { x1: g.x(si), x2: g.x(si), y1: CH.padT, y2: CH.H - CH.padB, stroke: col("--fg"), "stroke-width": 1, opacity: 0.55 }));
  if (hoverIdx != null) {
    nodes.push(mk("line", { x1: g.x(hoverIdx), x2: g.x(hoverIdx), y1: CH.padT, y2: CH.H - CH.padB, stroke: col("--green"), "stroke-width": 1, "stroke-dasharray": "2 3" }));
    nodes.push(mk("circle", { cx: g.x(hoverIdx), cy: g.y(g.pts[hoverIdx].total), r: 4, fill: col("--card"), stroke: col("--green"), "stroke-width": 2 }));
  }
  svg.replaceChildren(...nodes);
}
function idxFromEvent(ev) {
  const g = chartGeom(), r = $("chart").getBoundingClientRect();
  const t = (ev.clientX - r.left - CH.padL) / (g.W - CH.padL - CH.padR);
  return Math.min(g.n - 1, Math.max(0, Math.round(t * (g.n - 1))));
}
$("chart").addEventListener("mousemove", (ev) => {
  if (!fc) return;
  const i = idxFromEvent(ev), g = chartGeom(), p = g.pts[i];
  hoverIdx = i; drawChart();
  const tip = $("tip");
  const dayEv = fc.events.filter((e) => e.date === p.date);
  const kids = [el("div", dateLabel(p.date), "t-date"), el("div", yen(p.total), "t-val" + (p.total < 0 ? " neg" : ""))];
  for (const e of dayEv.slice(0, 3)) kids.push(el("div", `${e.title} ${e.delta_total >= 0 ? "+" : "−"}${yen(Math.abs(e.delta_total))}`, "t-ev"));
  if (dayEv.length > 3) kids.push(el("div", `ほか${dayEv.length - 3}件`, "t-ev"));
  tip.replaceChildren(...kids); tip.hidden = false;
  const wrap = $("chart-wrap").getBoundingClientRect();
  const half = tip.offsetWidth / 2;
  const left = Math.min(Math.max(ev.clientX - wrap.left, half + 4), wrap.width - half - 4);
  tip.style.left = left + "px";
  tip.style.top = Math.max(g.y(p.total) + 6 - 12, tip.offsetHeight + 4) + "px";
});
$("chart").addEventListener("mouseleave", () => { hoverIdx = null; $("tip").hidden = true; drawChart(); });
$("chart").addEventListener("click", (ev) => { if (!fc) return; $("c-slider").value = idxFromEvent(ev); renderSelected(); });
let rz; window.addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(drawChart, 120); });

// ---------------- 接続(状態の確認。認証情報は扱わない)
const STATUS_LABEL = { not_configured: "未設定", connected: "接続済み", needs_reauth: "再認証が必要", error: "エラー", disabled: "無効" };
const W2 = window.WaniMoneySync;
let csvMounted = false;
async function loadConnections() {
  const { connections } = await api("api/money/connections");
  api("api/money/sources").then((d) => $("conn-sources").replaceChildren(W2.sourcesCard(d, false))).catch((e) => $("conn-sources").replaceChildren(el("div", "同期状態を読めません: " + e.message, "banner err")));
  if (!csvMounted) { csvMounted = true; W2.csvCard($("conn-csv"), { mobile: false, onDone: () => { loadConnections(); } }); }
  fill($("conn-table").tBodies[0], connections.map((c) => {
    const tr = el("tr");
    const name = el("td", c.label); if (c.note) name.append(el("div", c.note, "muted"));
    const st = el("td"); st.append(el("span", STATUS_LABEL[c.status] || c.status, "badge " + c.status));
    if (c.maybe_unreflected && c.status === "connected") st.append(el("span", "未反映の可能性", "est"));
    const sync = el("td", c.last_sync_at ? c.last_sync_at.replace("T", " ") : "—"); if (c.last_error) sync.append(el("div", c.last_error, "muted"));
    const act = el("td");
    if (c.auth === "oauth" && c.status !== "connected") {
      const b = el("button", c.provider === "google" ? "Googleでログイン" : "ログイン");
      b.disabled = !c.login_available;
      b.title = "OAuthログインは、認証情報の保存方法を決めてから対応します(ADR 0006)";
      act.append(b);
    }
    tr.append(name, el("td", c.import_method), st, sync, el("td", c.needs_reauth ? "要" : "—"), act);
    return tr;
  }));
}

// ---------------- 定期イベント(支払い元は登録済みの銀行口座・カードから選ぶ。ADR 0017)
const KIND_JA = { bank: "銀行", card: "カード", cash: "現金", other: "その他" };
const payLabel = (a) => `${a.name}(${KIND_JA[a.kind] || a.kind})`;
let recList = [], recEditId = null;
function fillPaySelect(selected) {
  const kind = $("rec-kind").value, sel = $("rec-pay"), act = accounts.filter((a) => a.active !== 0);
  const group = (label, xs) => { const g = document.createElement("optgroup"); g.label = label; for (const a of xs) {
    const bad = a.kind === "card" && (kind !== "expense" || !(a.closing_day && a.payment_day && a.payment_account_id));
    const o = el("option", payLabel(a) + (a.kind === "card" && !(a.closing_day && a.payment_day && a.payment_account_id) ? " — 締め日/引落口座が未設定" : a.kind === "card" && kind !== "expense" ? " — 支出のみ" : ""));
    o.value = a.id; o.disabled = bad; g.append(o); } return g; };
  const nonCard = act.filter((a) => a.kind !== "card"), cards = act.filter((a) => a.kind === "card");
  const ph = el("option", "支払い元を選んでください"); ph.value = ""; ph.disabled = true;
  sel.replaceChildren(ph, ...(nonCard.length ? [group("銀行・現金など", nonCard)] : []), ...(cards.length ? [group("クレジットカード", cards)] : []));
  const want = String(selected == null ? sel.value : selected);
  sel.value = [...sel.options].some((o) => o.value === want && !o.disabled) ? want : "";
  const empty = !act.length; $("rec-empty").hidden = !empty; $("rec-submit").disabled = empty; sel.disabled = empty;
  recHint();
}
function recHint() {
  const a = accounts.find((x) => String(x.id) === $("rec-pay").value), h = $("rec-hint");
  if (!a) { h.textContent = ""; return; }
  if (a.kind === "card") { const pa = accounts.find((x) => x.id === a.payment_account_id); h.textContent = `カード払い: 毎月の日付を利用日として、締め日${a.closing_day}日・引落日${a.payment_day}日から引き落とし日を計算し、${pa ? pa.name : "引落口座"}から出ます。`; }
  else h.textContent = `${a.name}から、毎月の指定日に出ます(月末を超える日は月末)。`;
}
const splitAliases = (v) => v.split(/[、,\n]/).map((x) => x.trim()).filter(Boolean);
const CAND_PAGE = 20;  // 候補は全件返る。初期表示は20件、「もっと見る」で20件ずつ(件数が多いときは枠内スクロール)
let candShown = CAND_PAGE, candData = [];
const candSort = () => { try { return localStorage.getItem("wani.cand.sort") === "next" ? "next" : "count"; } catch { return "count"; } };
function renderCandidates() {
  const hc = $("rec-cands");
  if (!candData.length) { hc.replaceChildren(el("div", "過去明細から見つかった定期の候補はありません(同じ支払い元・同じ金額・似た店名で、別の月に2回以上出た支出・収入が候補になります)。", "muted")); return; }
  const sel = document.createElement("select"); sel.id = "cand-sort"; sel.setAttribute("aria-label", "候補の並び順");
  for (const [v, t] of [["count", "回数順"], ["next", "日程の近さ順(次回発生日)"]]) { const o = el("option", t); o.value = v; sel.append(o); }
  sel.value = candSort(); sel.addEventListener("change", () => { try { localStorage.setItem("wani.cand.sort", sel.value); } catch {} candShown = CAND_PAGE; loadCandidates(); });
  const head = el("div", null, "cand-head"); head.append(el("h3", `定期の候補(過去明細から・${candData.length}件)`), sel);
  const list = el("div", null, "cand-list");
  list.append(...candData.slice(0, candShown).map((c) => {
    const row = el("div", null, "rec-cand"), txt = el("div", null, "grow"); const inc = c.kind === "income"; row.classList.add(inc ? "income" : "expense");
    txt.append(el("span", inc ? "収入" : "支出", "kind-tag " + (inc ? "inc" : "exp")), " ", el("b", `${yen(c.amount)}`), ` ${inc ? "入金先" : "支払い元"} ${c.pay_name}(${KIND_JA[c.pay_kind] || ""})・毎月${c.day_of_month}日ごろ(次回 ${c.next_date})・${c.count}回・直近の${inc ? "入金日" : "請求日"} ${c.last_date}`, el("div", "明細表記: " + c.aliases.join(" / "), "alias"));
    const b = el("button", "この候補で登録", "btn"); b.type = "button"; b.addEventListener("click", () => fillFromCandidate(c)); row.append(txt, b); return row; }));
  hc.replaceChildren(head, list);
  if (candData.length > candShown) { const m = el("button", `もっと見る(残り${candData.length - candShown}件)`, "btn"); m.type = "button"; m.addEventListener("click", () => { candShown += CAND_PAGE; renderCandidates(); }); hc.append(m); }
}
async function loadCandidates() {
  const [cd, rv] = await Promise.all([api("api/money/recurring/candidates?sort=" + candSort()).catch(() => ({ candidates: [] })), api("api/money/recurring/reviews").catch(() => ({ reviews: [] }))]);
  candData = cd.candidates; renderCandidates();
  const hr = $("rec-reviews");
  if (!rv.reviews.length) { hr.replaceChildren(); return; }
  hr.replaceChildren(el("h3", `定期の確認待ち(${rv.reviews.length}件)`), ...rv.reviews.map((r) => {
    const row = el("div", null, "rec-review"), txt = el("div", null, "grow"), e = r.event;
    txt.append(el("b", `${e.cashflow_at} ${e.title} ${yen(e.amount)}`), ` ${r.source_name || ""}`, el("div", e.review_note || "", "why")); row.append(txt);
    for (const c of r.candidates) { const b = el("button", `「${c.title}」の実績にする`, "btn"); b.type = "button"; b.addEventListener("click", () => resolveRec(e.id, c.id)); row.append(b); }
    const no = el("button", "別物(外す)", "btn"); no.type = "button"; no.addEventListener("click", () => resolveRec(e.id, null)); row.append(no); return row; }));
}
async function resolveRec(eventId, recId) {
  try { await api(`api/money/events/${eventId}/resolve-recurring`, { method: "POST", headers: { "Content-Type": "application/json", "X-Wani-Actor": "pc-ui" }, body: JSON.stringify({ recurring_id: recId }) }); $("form-msg").textContent = recId == null ? "確認待ちを外しました" : "定期の実績として紐づけました(明細表記も保存)"; await loadMoney(); }
  catch (err) { $("form-msg").textContent = "失敗: " + err.message; }
}
// 別名を過去明細から選ぶ(1回だけの明細も検索できる)。選ぶと別名・金額・日・支払い元/入金先を自動で埋める
let stmtTimer = null;
async function searchStatements() {
  const box = $("rec-stmt-res"), q = $("rec-stmt-q").value.trim(), kind = $("rec-kind").value;
  const r = await api(`api/money/recurring/statements?kind=${kind}&limit=30&q=${encodeURIComponent(q)}`).catch(() => ({ statements: [] }));
  if (!r.statements.length) { box.replaceChildren(el("div", "該当する過去明細がありません", "muted")); return; }
  box.replaceChildren(...r.statements.map((c) => { const b = el("button", null, "stmt-item"); b.type = "button";
    b.append(el("b", c.title), ` ${yen(c.amount)} ${c.pay_name}(${KIND_JA[c.pay_kind] || ""}) ・${c.count}回・直近 ${c.last_date}`); b.addEventListener("click", () => pickStatement(c)); return b; }));
}
function pickStatement(c) {
  const f = $("f-recurring"), cur = splitAliases(f.elements.aliases.value);
  if (!cur.includes(c.title)) cur.push(c.title);
  f.elements.aliases.value = cur.join("、"); f.elements.amount.value = c.amount; f.elements.day_of_month.value = c.day_of_month;
  $("rec-kind").value = c.kind; fillPaySelect(c.pay_account_id); recHint(); if (!f.elements.title.value.trim()) f.elements.title.value = c.title;
  $("rec-stmt-res").replaceChildren(el("div", `「${c.title}」を明細表記に追加し、金額・日・${c.kind === "income" ? "入金先" : "支払い元"}を入力しました(表示名は付け直せます)`, "muted"));
}
$("rec-stmt-q").addEventListener("input", () => { clearTimeout(stmtTimer); stmtTimer = setTimeout(searchStatements, 250); });
$("rec-stmt-q").addEventListener("focus", () => { if (!$("rec-stmt-res").children.length) searchStatements(); });
function fillFromCandidate(c) {
  endRecEdit(); const f = $("f-recurring"); document.querySelector("details.forms").open = true;
  f.elements.title.value = c.title; f.elements.amount.value = c.amount; f.elements.day_of_month.value = c.day_of_month; f.elements.aliases.value = c.aliases.join("、");
  $("rec-kind").value = c.kind || "expense"; fillPaySelect(c.pay_account_id); recHint();
  $("rec-hint").textContent += " 表示名は分かりやすい名前に変えられます(明細表記は照合用の別名として別に保存されます)。";
  f.scrollIntoView({ block: "center" }); f.elements.title.focus(); f.elements.title.select();
}
async function loadRecurring() {
  recList = (await api("api/money/recurring")).recurring;
  loadCandidates();
  fillPaySelect();
  const byId = Object.fromEntries(accounts.map((a) => [a.id, a]));
  const rows = recList.map((r) => {
    const src = byId[r.card_account_id || r.account_id], tr = el("tr", null, r.active ? "" : "off");
    const act = el("td"), e = el("button", "編集", "btn rec-edit"), t = el("button", r.active ? "停止" : "再開", "btn"); e.type = t.type = "button";
    e.addEventListener("click", () => startRecEdit(r));
    t.addEventListener("click", async () => { try { await recPatch(r.id, { active: !r.active }); await loadMoney(); } catch (err) { $("form-msg").textContent = "失敗: " + err.message; } });
    act.append(e, t);
    const nm = el("td", r.title); if (r.aliases.length) nm.append(el("div", "明細表記: " + r.aliases.join(" / "), "muted"));
    tr.append(nm, el("td", r.kind === "income" ? "収入" : "支出"), el("td", yen(r.amount), "r"), el("td", src ? payLabel(src) : "—", "pay"), el("td", `毎月${r.day_of_month}日`), act);
    return tr;
  });
  const host = $("rec-list");
  if (!rows.length) { host.replaceChildren(el("div", "登録済みの定期イベントはありません。", "muted")); return; }
  const tbl = el("table"), th = el("tr"); for (const h of ["内容", "種別", "金額", "支払い元", "日", ""]) th.append(el("th", h)); tbl.append(el("thead")); tbl.tHead.append(th);
  const tb = el("tbody"); tb.append(...rows); tbl.append(tb); host.replaceChildren(el("h3", "登録済みの定期イベント"), tbl);
}
function recPatch(id, body) { return api("api/money/recurring/" + id, { method: "PATCH", headers: { "Content-Type": "application/json", "X-Wani-Actor": "pc-ui" }, body: JSON.stringify(body) }); }
function startRecEdit(r) {
  const f = $("f-recurring"); recEditId = r.id; f.classList.add("editing"); document.querySelector("details.forms").open = true;
  f.elements.title.value = r.title; $("rec-kind").value = r.kind; f.elements.amount.value = r.amount; f.elements.day_of_month.value = r.day_of_month;
  f.elements.start_date.value = r.start_date; f.elements.end_date.value = r.end_date || ""; f.elements.aliases.value = (r.aliases || []).join("、");
  fillPaySelect(r.card_account_id || r.account_id);  // 現在の支払い元を選択済みにする
  $("rec-kind").disabled = true; $("rec-title").textContent = `定期イベントを編集(#${r.id})`; $("rec-submit").textContent = "更新"; $("rec-cancel").hidden = false; f.scrollIntoView({ block: "center" });
}
function endRecEdit() { recEditId = null; const f = $("f-recurring"); f.reset(); f.classList.remove("editing"); $("rec-kind").disabled = false; $("rec-title").textContent = "定期イベント"; $("rec-submit").textContent = "追加"; $("rec-cancel").hidden = true; f.elements.start_date.value = todayISO(); fillPaySelect(""); }
const todayISO = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
$("rec-kind").addEventListener("change", () => fillPaySelect());
$("rec-pay").addEventListener("change", recHint);
$("rec-cancel").addEventListener("click", endRecEdit);
$("rec-goto-account").addEventListener("click", () => { const f = $("f-account"); f.scrollIntoView({ block: "center" }); f.elements.name.focus(); });
$("f-recurring").elements.start_date.value = todayISO();
$("f-recurring").addEventListener("submit", async (ev) => {
  ev.preventDefault(); const f = ev.target, a = accounts.find((x) => String(x.id) === $("rec-pay").value);
  if (!a) { $("form-msg").textContent = "支払い元を選んでください"; return; }
  const body = { title: f.elements.title.value.trim(), kind: $("rec-kind").value, amount: +f.elements.amount.value, day_of_month: +f.elements.day_of_month.value, start_date: f.elements.start_date.value, cost_class: "fixed" };
  if (f.elements.end_date.value) body.end_date = f.elements.end_date.value;
  body.aliases = splitAliases(f.elements.aliases.value);
  if (!body.aliases.length && !confirm("明細表記(別名)が未設定です。\n取り込んだ明細と照合できず、予測と実績が二重にカウントされるおそれがあります。\n(過去明細から選ぶと安全です)\n\nこのまま登録しますか?")) { $("form-msg").textContent = "明細表記を設定してから登録してください(任意で、そのまま登録も可能)"; return; }
  if (a.kind === "card") body.card_account_id = a.id; else body.account_id = a.id;
  try {
    if (recEditId != null) { const { cost_class, ...patch } = body; if (!patch.end_date) patch.end_date = null; if (a.kind !== "card") patch.card_account_id = null; await recPatch(recEditId, patch); $("form-msg").textContent = "更新しました"; endRecEdit(); }
    else { await api("api/money/recurring", { method: "POST", headers: { "Content-Type": "application/json", "X-Wani-Actor": "pc-ui" }, body: JSON.stringify(body) }); $("form-msg").textContent = "登録しました"; endRecEdit(); }
    await loadMoney();
  } catch (e) { $("form-msg").textContent = "失敗: " + e.message; }
});

// ---------------- 登録フォーム(最小)
function formData(form) {
  const o = {};
  for (const [k, v] of new FormData(form)) if (v !== "") o[k] = v;
  for (const k of ["amount", "safety_level", "closing_day", "payment_day", "payment_account_id", "account_id", "to_account_id", "card_account_id", "day_of_month"]) if (k in o) o[k] = +o[k];
  if (form.id === "f-event" && "to_account_id" in o) { o.from_account_id = o.account_id; delete o.account_id; }
  return o;
}
const ENDPOINT = { "f-account": "accounts", "f-snapshot": "snapshots", "f-event": "events", "f-recurring": "recurring" };
for (const form of document.querySelectorAll(".forms form:not(#f-recurring)")) {
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api("api/money/" + ENDPOINT[form.id], { method: "POST", headers: { "Content-Type": "application/json", "X-Wani-Actor": "pc-ui" }, body: JSON.stringify(formData(form)) });
      $("form-msg").textContent = "登録しました"; form.reset(); await loadMoney();
    } catch (e) { $("form-msg").textContent = "失敗: " + e.message; }
  });
}

$("c-slider").addEventListener("input", renderSelected);
$("c-date").addEventListener("change", () => {
  const i = fc.points.findIndex((p) => p.date === $("c-date").value);
  if (i >= 0) { $("c-slider").value = i; renderSelected(); }
});
for (const id of ["c-days", "t-income", "t-recurring", "t-planned", "t-reimb"]) $(id).addEventListener("change", () => loadMoney().catch(showErr));
function showErr(e) { $("warn").hidden = false; $("warn").textContent = "取得に失敗: " + e.message; }

// ---------------- 睡眠
const SL = { deep:["深い","--st-deep"], light:["浅い","--st-light"], rem:["レム","--st-rem"], awake:["覚醒","--st-awake"] };
const hm = (m) => m == null ? "—" : m < 60 ? `${Math.round(m)}分` : `${Math.floor(m / 60)}時間${String(Math.round(m % 60)).padStart(2, "0")}分`;
const hmShort = (m) => m == null ? "—" : `${Math.floor(m / 60)}:${String(Math.round(m % 60)).padStart(2, "0")}`;
let sleep = null, selNight = -1;
function legend(node) {
  node.replaceChildren(...Object.values(SL).map(([name, v]) => { const s = el("span"); const b = el("b"); b.style.background = `var(${v})`; s.append(b, name); return s; }));
}
async function loadSleep() {
  sleep = await api("api/sleep/summary?days=7");
  $("sl-off").hidden = sleep.available;
  if (!sleep.available) return;
  $("sl-meta").textContent = `目標起床 ${sleep.target_wake} / 必要量の目安 ${hm(sleep.need_sleep_min)}`;
  const last = sleep.nights[sleep.nights.length - 1], ln = sleep.last_night;
  const ref = last.total_min != null ? last : null;
  $("sl-last").textContent = ref ? hm(ref.total_min) : "記録なし";
  $("sl-last-sub").textContent = ref ? "昨夜" : (ln ? `最新 ${ln.wake_date}` : "");
  const pct = ref ? Math.min(ref.total_min / sleep.need_sleep_min, 1) : 0;
  $("sl-arc").style.strokeDashoffset = 314.16 * (1 - pct);
  $("sl-times").textContent = ref ? `${ref.bed_time} → ${ref.wake_time}` : "—";
  const debt = ref ? sleep.need_sleep_min - ref.total_min : null;
  const d = $("sl-debt"); d.textContent = debt == null ? "—" : debt > 0 ? `不足 ${hm(debt)}` : `+${hm(-debt)}`; d.className = "value " + (debt > 0 ? "neg" : "pos");
  $("sl-rec").textContent = sleep.advice.recommended_bed_time;
  const wr = sleep.advice.wake_rank; $("sl-rank").textContent = wr ? `${wr.rank}(${wr.wake_time})` : "—";
  selNight = ref ? sleep.nights.length - 1 : sleep.nights.map((n) => n.total_min != null).lastIndexOf(true);
  renderNight();
  legend($("sl-legend2"));
  const got = sleep.nights.filter((n) => n.total_min != null);
  $("sl-avg").textContent = got.length ? `平均 ${hm(got.reduce((a, n) => a + n.total_min, 0) / got.length)}(${got.length}/7夜)` : "";
  const W = { "7d": "直近7日", "14d": "14日", "28d": "28日", all: "全期間" };
  fill($("sl-stats"), Object.keys(W).map((k) => {
    const w = sleep.stats[k], tr = document.createElement("tr");
    const cells = w.total_sleep_min ? [W[k], w.n_nights, hm(w.total_sleep_min.mean), w.bed_time.median, w.wake_time.median, w.stage_ratio ? Math.round(w.stage_ratio.deep * 100) + "%" : "—"] : [W[k], w.n_nights, "—", "—", "—", "—"];
    cells.forEach((c) => tr.append(el("td", String(c)))); return tr;
  }));
  drawSleepChart();
}
const HY = { H: 170, padL: 44, padR: 10, padT: 8, padB: 22 }, HROWS = ["awake", "rem", "light", "deep"];
let hypGeom = null;
function renderNight() {
  const n = sleep.nights[selNight];
  const isLast = selNight === sleep.nights.length - 1;
  $("sl-hyp-title").textContent = n ? `${isLast ? "昨夜" : dateLabel(n.date)}のステージ(睡眠の深さ)` : "ステージ";
  if (n && n.stages) $("sl-legend").replaceChildren(...Object.keys(SL).map((k) => { const s = el("span"); const b = el("b"); b.style.background = `var(${SL[k][1]})`; s.append(b, `${SL[k][0]} ${hm(n.stages[k] || 0)}`); return s; }));
  else $("sl-legend").replaceChildren();
  $("sl-times").textContent = n && n.total_min != null ? `${n.bed_time} → ${n.wake_time}` : "—";
  drawHyp(); drawSleepChart();
}
function drawHyp() {
  const svg = $("sl-hyp"), n = sleep && sleep.nights[selNight];
  if (!n || !n.segments || !n.segments.length || !svg.parentElement.clientWidth) { svg.replaceChildren(); hypGeom = null; return; }
  const W = svg.parentElement.clientWidth, css = getComputedStyle(document.documentElement), col = (v) => css.getPropertyValue(v).trim();
  svg.setAttribute("viewBox", `0 0 ${W} ${HY.H}`); svg.setAttribute("width", W);
  const ns = "http://www.w3.org/2000/svg", mk = (t, a) => { const e = document.createElementNS(ns, t); for (const k in a) e.setAttribute(k, a[k]); return e; };
  // 各セグメントの開始を「就寝からの分」に直す(日付またぎは+1440)
  let prev = null, base = null, off = 0; const segs = [];
  for (const g of n.segments) {
    const [h, m] = g.t.split(":").map(Number); let t = h * 60 + m;
    if (base == null) base = t; else while (t < prev) t += 1440;
    prev = t; segs.push({ ...g, a: t - base, b: t - base + g.m });
  }
  const total = segs[segs.length - 1].b, rowH = (HY.H - HY.padT - HY.padB) / 4;
  const x = (min) => HY.padL + (min / total) * (W - HY.padL - HY.padR);
  const kids = [];
  HROWS.forEach((k, i) => {
    const yy = HY.padT + rowH * i;
    kids.push(mk("line", { x1: HY.padL, x2: W - HY.padR, y1: yy + rowH, y2: yy + rowH, stroke: col("--line") }));
    const t = mk("text", { x: HY.padL - 6, y: yy + rowH / 2 + 4, "text-anchor": "end", "font-size": 11, fill: col("--muted") }); t.textContent = SL[k][0]; kids.push(t);
  });
  for (const g of segs) {
    const i = Math.max(HROWS.indexOf(g.k), 0), yy = HY.padT + rowH * i;
    kids.push(mk("rect", { x: x(g.a), y: yy + 3, width: Math.max(x(g.b) - x(g.a) - 0.5, 1), height: rowH - 6, rx: 3, fill: col(SL[g.k] ? SL[g.k][1] : "--muted") }));
  }
  const first = base; // 1時間ごとの目盛り
  for (let t = Math.ceil(first / 60) * 60; t < first + total; t += 60) {
    const tx = x(t - first), lb = mk("text", { x: tx, y: HY.H - 6, "text-anchor": "middle", "font-size": 11, fill: col("--muted") });
    lb.textContent = String(Math.floor(t / 60) % 24).padStart(2, "0") + ":00"; kids.push(lb);
    kids.push(mk("line", { x1: tx, x2: tx, y1: HY.H - HY.padB, y2: HY.H - HY.padB + 3, stroke: col("--muted") }));
  }
  const guide = mk("line", { y1: HY.padT, y2: HY.H - HY.padB, stroke: col("--fg"), "stroke-width": 1, "stroke-dasharray": "3 3", visibility: "hidden" }); kids.push(guide);
  const hit = mk("rect", { x: HY.padL, y: HY.padT, width: W - HY.padL - HY.padR, height: HY.H - HY.padT - HY.padB, fill: "transparent" });
  hit.addEventListener("mousemove", (e) => {
    const r = svg.getBoundingClientRect(), px = e.clientX - r.left;
    const min = Math.min(Math.max((px - HY.padL) / (W - HY.padL - HY.padR) * total, 0), total - 0.01);
    const g = segs.find((s) => min >= s.a && min < s.b); if (!g) return;
    const clock = (m) => { const v = Math.floor(base + m) % 1440; return `${String(Math.floor(v / 60)).padStart(2, "0")}:${String(v % 60).padStart(2, "0")}`; };
    guide.setAttribute("x1", px); guide.setAttribute("x2", px); guide.setAttribute("visibility", "visible");
    const tip = $("sl-hyp-tip");
    const sw = el("b"); sw.style.cssText = `display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;background:var(${SL[g.k] ? SL[g.k][1] : "--muted"})`;
    const head = el("div"); head.append(sw, `${clock(min)}  ${SL[g.k] ? SL[g.k][0] : g.k}`);
    tip.replaceChildren(head, el("div", `${hm(g.m)}(${clock(g.a)}〜${clock(g.b)})`)); tip.hidden = false;
    const wr = svg.parentElement.getBoundingClientRect();
    tip.style.left = Math.min(Math.max(px + 12, 0), wr.width - tip.offsetWidth - 4) + "px"; tip.style.top = "0px";
  });
  hit.addEventListener("mouseleave", () => { $("sl-hyp-tip").hidden = true; guide.setAttribute("visibility", "hidden"); });
  kids.push(hit); svg.replaceChildren(...kids);
}
const SC = { H: 220, padL: 34, padR: 8, padT: 12, padB: 24 };
function drawSleepChart() {
  const svg = $("sl-chart"); if (!sleep || !sleep.available || !svg.parentElement.clientWidth) return;
  const W = svg.parentElement.clientWidth, css = getComputedStyle(document.documentElement), col = (n) => css.getPropertyValue(n).trim();
  svg.setAttribute("viewBox", `0 0 ${W} ${SC.H}`); svg.setAttribute("width", W);
  const ns = "http://www.w3.org/2000/svg", mk = (t, a) => { const e = document.createElementNS(ns, t); for (const k in a) e.setAttribute(k, a[k]); return e; };
  const N = sleep.nights, maxH = Math.max(10, Math.ceil(Math.max(...N.map((n) => n.total_min || 0), sleep.need_sleep_min) / 60) + 1);
  const y = (min) => SC.H - SC.padB - (min / 60 / maxH) * (SC.H - SC.padT - SC.padB);
  const slot = (W - SC.padL - SC.padR) / N.length, bw = Math.min(slot * 0.55, 46);
  const kids = [];
  for (let h = 0; h <= maxH; h += 2) { kids.push(mk("line", { x1: SC.padL, x2: W - SC.padR, y1: y(h * 60), y2: y(h * 60), stroke: col("--line") })); const t = mk("text", { x: SC.padL - 6, y: y(h * 60) + 4, "text-anchor": "end", "font-size": 11, fill: col("--muted") }); t.textContent = h + "h"; kids.push(t); }
  N.forEach((n, i) => {
    const cx = SC.padL + slot * (i + 0.5), d = new Date(n.date + "T00:00:00");
    const lb = mk("text", { x: cx, y: SC.H - 6, "text-anchor": "middle", "font-size": 12, fill: col("--muted") }); lb.textContent = `${d.getMonth() + 1}/${d.getDate()}(${WEEK[d.getDay()]})`; kids.push(lb);
    if (n.total_min == null) return;
    let acc = 0; const st = n.stages;
    const parts = st ? ["deep", "light", "rem", "awake"].map((k) => [k, st[k] || 0]) : [["light", n.total_min]];
    for (const [k, v] of parts) { if (!v) continue; kids.push(mk("rect", { x: cx - bw / 2, width: bw, y: y(acc + v), height: y(acc) - y(acc + v), fill: col(SL[k][1]) })); acc += v; }
    const hit = mk("rect", { x: cx - slot / 2, width: slot, y: SC.padT, height: SC.H - SC.padT - SC.padB, fill: "transparent" });
    hit.style.cursor = "pointer"; hit.addEventListener("click", () => { selNight = i; renderNight(); });
    if (i === selNight) kids.unshift(mk("rect", { x: cx - slot / 2 + 2, width: slot - 4, y: SC.padT, height: SC.H - SC.padT - SC.padB, fill: col("--line"), opacity: 0.45, rx: 6 }));
    hit.addEventListener("mousemove", (e) => showSleepTip(e, n)); hit.addEventListener("mouseleave", () => ($("sl-tip").hidden = true)); kids.push(hit);
  });
  const g = mk("line", { x1: SC.padL, x2: W - SC.padR, y1: y(sleep.need_sleep_min), y2: y(sleep.need_sleep_min), stroke: col("--green"), "stroke-dasharray": "5 4", "stroke-width": 1.5 }); kids.push(g);
  const gt = mk("text", { x: W - SC.padR, y: y(sleep.need_sleep_min) - 4, "text-anchor": "end", "font-size": 11, fill: col("--green") }); gt.textContent = `目安 ${hm(sleep.need_sleep_min)}`; kids.push(gt);
  svg.replaceChildren(...kids);
}
function showSleepTip(e, n) {
  const tip = $("sl-tip"), wrap = $("sl-chart-wrap").getBoundingClientRect();
  const st = n.stages ? Object.keys(SL).filter((k) => n.stages[k]).map((k) => `${SL[k][0]} ${hm(n.stages[k])}`).join(" / ") : "";
  tip.replaceChildren(el("div", dateLabel(n.date)), el("div", `${hm(n.total_min)}  (${n.bed_time}→${n.wake_time})`), ...(st ? [el("div", st)] : []));
  tip.hidden = false;
  tip.style.left = Math.min(e.clientX - wrap.left + 12, wrap.width - tip.offsetWidth - 4) + "px"; tip.style.top = Math.max(e.clientY - wrap.top - tip.offsetHeight - 8, 0) + "px";
}
window.addEventListener("resize", () => { drawSleepChart(); drawHyp(); });

// ---------------- 活動
let act = null;
const nf = (n) => n == null ? "—" : Math.round(n).toLocaleString("ja-JP");
async function loadActivity() {
  act = await api("api/activity/summary?days=" + $("ac-days").value);
  $("ac-off").hidden = act.available; if (!act.available) return;
  const t = act.days[act.days.length - 1], got = (k) => act.days.filter((d) => d[k] != null);
  const avg = (k) => got(k).length ? got(k).reduce((a, d) => a + d[k], 0) / got(k).length : null;
  $("ac-steps").textContent = nf(t.steps); $("ac-kcal").textContent = t.kcal == null ? "—" : nf(t.kcal) + " kcal";
  $("ac-dist").textContent = t.meters == null ? "—" : (t.meters / 1000).toFixed(1) + " km";
  $("ac-avg-steps").textContent = nf(avg("steps")); $("ac-avg-kcal").textContent = avg("kcal") == null ? "—" : nf(avg("kcal")) + " kcal";
  $("ac-arc").style.strokeDashoffset = 314.16 * (1 - Math.min((t.steps || 0) / act.step_goal, 1));
  $("ac-meta").textContent = `歩数の目安 ${nf(act.step_goal)}歩`;
  $("ac-note").textContent = act.note;
  const hrDays = act.days.filter((d) => d.hr);
  $("ac-hr-meta").textContent = act.heart_rate_last ? `最終受信 ${act.heart_rate_last.replace("T", " ").slice(0, 16)}` : "受信なし";
  drawActivity();
}
function bars(id, rows, fmt, color, opts = {}) {
  const wrap = $(id), W = wrap.clientWidth; if (!W) return;
  const H = 170, pl = 40, pr = 8, pt = 10, pb = 22, ns = "http://www.w3.org/2000/svg";
  const mk = (t, a) => { const e = document.createElementNS(ns, t); for (const k in a) e.setAttribute(k, a[k]); return e; };
  const css = getComputedStyle(document.documentElement), col = (v) => css.getPropertyValue(v).trim();
  let svg = wrap.querySelector("svg"); if (!svg) { svg = mk("svg", {}); wrap.prepend(svg); }
  let tip = wrap.querySelector(".sl-tip"); if (!tip) { tip = el("div", null, "sl-tip"); tip.hidden = true; wrap.append(tip); }
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("width", W); svg.setAttribute("height", H);
  const hi = opts.range ? Math.max(...rows.map((r) => (r.v ? r.v.max : 0)), 1) : Math.max(...rows.map((r) => r.v || 0), 1);
  const lo = opts.range ? Math.min(...rows.filter((r) => r.v).map((r) => r.v.min), hi) - 5 : 0;
  const step = niceStep((hi - lo) / 4), top = Math.ceil(hi / step) * step, base = opts.range ? Math.floor(lo / step) * step : 0;
  const y = (v) => H - pb - ((v - base) / (top - base || 1)) * (H - pt - pb);
  const slot = (W - pl - pr) / rows.length, bw = Math.min(slot * 0.6, 38), kids = [];
  for (let v = base; v <= top + 1e-9; v += step) { kids.push(mk("line", { x1: pl, x2: W - pr, y1: y(v), y2: y(v), stroke: col("--line") })); const t = mk("text", { x: pl - 5, y: y(v) + 4, "text-anchor": "end", "font-size": 11, fill: col("--muted") }); t.textContent = opts.axis ? opts.axis(v) : nf(v); kids.push(t); }
  rows.forEach((r, i) => {
    const cx = pl + slot * (i + 0.5), d = new Date(r.date + "T00:00:00");
    if (rows.length <= 14 || i % 2 === 0) { const lb = mk("text", { x: cx, y: H - 6, "text-anchor": "middle", "font-size": 11, fill: col("--muted") }); lb.textContent = `${d.getMonth() + 1}/${d.getDate()}`; kids.push(lb); }
    if (r.v != null) {
      if (opts.range) { kids.push(mk("rect", { x: cx - bw / 2, width: bw, y: y(r.v.max), height: Math.max(y(r.v.min) - y(r.v.max), 2), rx: 4, fill: col(color) })); }
      else kids.push(mk("rect", { x: cx - bw / 2, width: bw, y: y(r.v), height: Math.max(y(0) - y(r.v), 1), rx: 3, fill: col(color) }));
    }
    const hit = mk("rect", { x: cx - slot / 2, width: slot, y: pt, height: H - pt - pb, fill: "transparent" });
    hit.addEventListener("mousemove", (e) => { const wr = wrap.getBoundingClientRect(); tip.replaceChildren(el("div", dateLabel(r.date)), el("div", r.v == null ? "記録なし" : fmt(r.v))); tip.hidden = false; tip.style.left = Math.min(e.clientX - wr.left + 12, wr.width - tip.offsetWidth - 4) + "px"; tip.style.top = Math.max(e.clientY - wr.top - tip.offsetHeight - 8, 0) + "px"; });
    hit.addEventListener("mouseleave", () => (tip.hidden = true)); kids.push(hit);
  });
  svg.replaceChildren(...kids);
}
function niceStep(x) { const p = Math.pow(10, Math.floor(Math.log10(x || 1))), f = x / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; }
function drawActivity() {
  if (!act || !act.available) return;
  const D = act.days;
  bars("ac-c-steps", D.map((d) => ({ date: d.date, v: d.steps })), (v) => `${nf(v)} 歩`, "--green");
  bars("ac-c-kcal", D.map((d) => ({ date: d.date, v: d.kcal })), (v) => `${nf(v)} kcal`, "--amber");
  bars("ac-c-km", D.map((d) => ({ date: d.date, v: d.meters == null ? null : d.meters / 1000 })), (v) => `${v.toFixed(1)} km`, "--st-light", { axis: (v) => String(Math.round(v * 10) / 10) });
  const hrRows = D.map((d) => ({ date: d.date, v: d.hr }));
  if (hrRows.some((r) => r.v)) bars("ac-c-hr", hrRows, (v) => `平均 ${v.avg} / 最小 ${v.min} / 最大 ${v.max} bpm`, "--red", { range: true });
  else { $("ac-c-hr").replaceChildren(el("div", "この期間の心拍データはありません(Mi Fitness → Health Connect の心拍が止まっている可能性)。", "muted")); }
}
$("ac-days").addEventListener("change", () => loadActivity().catch(() => {}));
const rzA = () => { clearTimeout(rzA.t); rzA.t = setTimeout(drawActivity, 120); }; window.addEventListener("resize", rzA);

show(location.hash.slice(1));
loadActivity().catch(() => {});
loadSleep().catch(() => {});
loadTasks();
loadMoney().catch(showErr);
loadConnections().catch(() => {});
