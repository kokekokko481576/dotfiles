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

// ---------------- タスク(読み取り専用: 既存の /api/state)
async function loadTasks() {
  try {
    const s = await api("api/state");
    const picked = new Set((s.today && s.today.item_ids) || []);
    const low = (t) => (t.status || "").toLowerCase();
    const open = s.tasks.filter((t) => low(t) !== "done");
    const doing = open.filter((t) => ["in progress", "review"].includes(low(t)));
    summary.tasks = { open: open.length, doing: doing.length };
    $("tasks-meta").textContent = `未完了 ${open.length}件 / 進行中 ${doing.length}件` + (s.mock ? "(モックデータ)" : "");
    const body = [];
    const row = (t) => {
      const li = el("li"); li.append(el("span", t.title));
      for (const l of t.labels || []) li.append(el("span", l, "tag"));
      if (t.due) li.append(el("span", "期限 " + t.due, "tag"));
      return li;
    };
    const group = (title, items, collapsed) => {
      if (!items.length) return;
      const wrap = collapsed ? document.createElement("details") : document.createElement("div");
      const head = collapsed ? el("summary", `${title} (${items.length})`) : el("h4", `${title} (${items.length})`);
      const ul = el("ul", null, "plain"); ul.append(...items.map(row));
      wrap.append(head, ul); body.push(wrap);
    };
    group("今日やる", s.tasks.filter((t) => picked.has(t.item_id) && low(t) !== "done"));
    for (const st of s.statuses) group(st, s.tasks.filter((t) => t.status === st), low({ status: st }) === "done");
    $("tasks-body").replaceChildren(...body);
  } catch (e) { $("tasks-meta").textContent = "取得できません: " + e.message; }
  renderSummary();
}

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
    sel.replaceChildren(...keep, ...accounts.map((a) => { const o = el("option", `${a.name}(${a.kind})`); o.value = a.id; return o; }));
  }
  const [cons, f, conns] = await Promise.all([api("api/money/conservative"), api("api/money/forecast?" + opts()), api("api/money/connections")]);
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
async function loadConnections() {
  const { connections } = await api("api/money/connections");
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

// ---------------- 登録フォーム(最小)
function formData(form) {
  const o = {};
  for (const [k, v] of new FormData(form)) if (v !== "") o[k] = v;
  for (const k of ["amount", "safety_level", "closing_day", "payment_day", "payment_account_id", "account_id", "to_account_id", "card_account_id", "day_of_month"]) if (k in o) o[k] = +o[k];
  if (form.id === "f-event" && "to_account_id" in o) { o.from_account_id = o.account_id; delete o.account_id; }
  return o;
}
const ENDPOINT = { "f-account": "accounts", "f-snapshot": "snapshots", "f-event": "events", "f-recurring": "recurring" };
for (const form of document.querySelectorAll(".forms form")) {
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
