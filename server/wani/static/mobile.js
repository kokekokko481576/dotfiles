// ワニ博士 スマホUI(ボトムタブ: ホーム / タスク / お金 / 健康 / 接続)。素のJS・ES module。
// - タスクは既存の #tasks-app(ぼうけん/リスト/マップ。app.js 側)をそのまま使い、ここでは触らない。
// - データは既存API(/api/state, /api/money/*, /api/sleep/summary, /api/activity/summary)を再利用する。
// - 表示する文字列はすべて textContent で描画(innerHTMLは使わない)。認証情報は扱わない。
const $ = (id) => document.getElementById(id);
const WEEK = ["日", "月", "火", "水", "木", "金", "土"];
const NS = "http://www.w3.org/2000/svg";
const yen = (n) => (n < 0 ? "-" : "") + "¥" + Math.abs(Math.round(n)).toLocaleString("ja-JP");
const nf = (n) => (n == null ? "—" : Math.round(n).toLocaleString("ja-JP"));
const hmc = (m) => (m == null ? "—" : `${Math.floor(m / 60)}:${String(Math.round(m % 60)).padStart(2, "0")}`);
const hm = (m) => (m == null ? "—" : m < 60 ? `${Math.round(m)}分` : `${Math.floor(m / 60)}時間${String(Math.round(m % 60)).padStart(2, "0")}分`);
const dlabel = (s) => { const d = new Date(s + "T00:00:00"); return `${d.getMonth() + 1}/${d.getDate()}(${WEEK[d.getDay()]})`; };
const todayStr = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const csscol = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

function el(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }
function svg(tag, attrs) { const e = document.createElementNS(NS, tag); for (const k in attrs || {}) e.setAttribute(k, attrs[k]); return e; }
function kv(k, v, cls) { const d = el("div", null, "m-kv"); d.append(el("div", k, "k"), el("div", v, "v" + (cls ? " " + cls : ""))); return d; }
async function api(path, opts) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = "HTTP " + res.status;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch (e) {}
    throw new Error(msg);
  }
  return res.json();
}
function toast(msg) { const t = el("div", msg, "m-toast"); document.body.append(t); setTimeout(() => t.remove(), 2600); }

// ======================================================= ナビゲーション
// "game" はナビに出さない隠しタブ(既存の ぼうけん/リスト/マップ)。ナビ上は「タスク」の配下として扱う
const TABS = ["home", "tasks", "money", "health", "conn", "game"];
let tab = null;
function setTab(next) {
  if (!TABS.includes(next)) next = "home";
  tab = next; document.body.dataset.tab = next;
  const navTab = next === "game" ? "tasks" : next;
  for (const b of document.querySelectorAll("#m-nav button")) { const on = b.dataset.tab === navTab; b.classList.toggle("active", on); b.setAttribute("aria-current", on ? "page" : "false"); }
  const pages = { home: "m-home", tasks: "m-tasks", money: "m-money", health: "m-health", conn: "m-conn" };
  for (const [t, id] of Object.entries(pages)) $(id).hidden = t !== next;
  $("m-app").hidden = next === "game";
  $("m-fab").hidden = next !== "tasks";
  window.scrollTo(0, 0);
  if (next === "tasks") loadTasksPage();
  if (next === "home") loadHome(); if (next === "money") loadMoney(); if (next === "health") loadHealth(); if (next === "conn") loadConn();
}
for (const b of document.querySelectorAll("#m-nav button")) b.addEventListener("click", () => setTab(b.dataset.tab));
document.addEventListener("visibilitychange", () => { if (!document.hidden && tab && tab !== "tasks") setTab(tab); });

// ======================================================= 共通: 描画部品
function ring(pct, color, big, label, sub) {
  const w = el("div", null, "m-ring" + (big ? " big" : ""));
  const s = svg("svg", { viewBox: "0 0 120 120" });
  s.append(svg("circle", { cx: 60, cy: 60, r: 50, class: "tr" }),
    svg("circle", { cx: 60, cy: 60, r: 50, class: "ar", stroke: color, transform: "rotate(-90 60 60)", "stroke-dashoffset": 314.16 * (1 - Math.max(0, Math.min(pct, 1))) }));
  const tx = el("div", null, "tx"); tx.append(el("div", label)); if (sub) tx.append(el("small", sub));
  w.append(s, tx); return w;
}
function card(title, right) { const c = el("section", null, "m-card"); if (title) { const h = el("h2"); h.append(el("span", title)); if (right != null) h.append(el("span", right)); c.append(h); } return c; }
function tapCard(title, right, go) { const c = el("button", null, "m-card tap"); c.type = "button"; c.addEventListener("click", () => go()); if (title) { const h = el("h2"); h.append(el("span", title)); if (right != null) h.append(el("span", right)); c.append(h); } return c; }
function legend(items) { const d = el("div", null, "m-legend"); for (const [name, color] of items) { const s = el("span"); const b = el("b"); b.style.background = `var(${color})`; s.append(b, name); d.append(s); } return d; }

// ポインタ(タッチのドラッグ/マウスのホバー)でインデックスを選ぶ共通処理
function scrub(wrap, svgEl, indexAt, onPick) {
  const pick = (e) => { const r = svgEl.getBoundingClientRect(); const i = indexAt(e.clientX - r.left, e.clientY - r.top, r.width); if (i != null) onPick(i, e.clientX - wrap.getBoundingClientRect().left); };
  svgEl.addEventListener("pointerdown", (e) => { try { svgEl.setPointerCapture(e.pointerId); } catch (x) {} pick(e); });
  svgEl.addEventListener("pointermove", pick);
  svgEl.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") onPick(null); });
}
function placeTip(tip, wrap, x) { tip.hidden = false; const w = wrap.clientWidth; tip.style.left = Math.max(0, Math.min(x - tip.offsetWidth / 2, w - tip.offsetWidth)) + "px"; }

// ======================================================= ホーム
const cache = {};   // name -> {ok, data, err}
async function fetchInto(name, path) {
  try { cache[name] = { ok: true, data: await api(path) }; } catch (e) { cache[name] = { ok: false, err: e.message }; }
  return cache[name];
}
async function loadHome() {
  renderHome();
  await Promise.all([fetchInto("state", "api/state"), fetchInto("sleep", "api/sleep/summary?days=7"), fetchInto("activity", "api/activity/summary?days=7"),
    fetchInto("cons", "api/money/conservative"), fetchInto("fc", "api/money/forecast?days=90&include_income=true&include_recurring=true&include_planned=true")]);
  if (tab === "home") renderHome();
}
function renderHome() {
  const p = $("m-home"), kids = [];
  const head = el("div", null, "m-head"); const t = el("div"); t.append(el("h1", "🐊 ワニ博士"), el("div", `${dlabel(todayStr())}`, "m-sub"));
  const rb = el("button", "更新", "m-btn ghost"); rb.type = "button"; rb.addEventListener("click", loadHome); head.append(t, rb); kids.push(head);

  const q = el("div", null, "m-quick");
  for (const [label, fn] of [["＋タスク", () => openTaskAdd()], ["＋支出", () => openMoneySheet({ kind: "expense" })], ["＋収入", () => openMoneySheet({ kind: "income" })]]) { const b = el("button", label, "m-btn ghost"); b.type = "button"; b.addEventListener("click", fn); q.append(b); }
  kids.push(q);

  // 昨夜の睡眠
  const sl = cache.sleep, sc = tapCard("昨夜の睡眠", "›", () => { healthSub = "sleep"; setTab("health"); });
  if (!sl) sc.append(el("div", "読み込み中…", "m-empty"));
  else if (!sl.ok || !sl.data.available) sc.append(el("div", "睡眠データを読めません", "m-empty"));
  else {
    const n = sl.data.nights[sl.data.nights.length - 1];
    if (n && n.total_min != null) {
      const r = el("div", null, "m-row"); r.append(ring(n.total_min / sl.data.need_sleep_min, "var(--st-deep)", false, hmc(n.total_min), "時間"));
      const g = el("div", null, "m-grid2"); g.style.flex = "1"; const debt = sl.data.need_sleep_min - n.total_min;
      g.append(kv("就寝→起床", `${n.bed_time}→${n.wake_time}`), kv("睡眠負債", debt > 0 ? `不足 ${hm(debt)}` : `+${hm(-debt)}`, debt > 0 ? "m-neg" : "m-pos"));
      r.append(g); sc.append(r);
    } else sc.append(el("div", "昨夜の記録はありません(バンド未装着・未送信)", "m-empty"));
  }
  kids.push(sc);

  // 今日のタスク
  const st = cache.state, tc = tapCard("今日のタスク", "›", () => setTab("tasks"));
  if (!st) tc.append(el("div", "読み込み中…", "m-empty"));
  else if (!st.ok) tc.append(el("div", "タスクを読めません", "m-empty"));
  else {
    const s = st.data, low = (x) => (x.status || "").toLowerCase();
    const active = s.tasks.filter((x) => !["done", "waiting", "wish list"].includes(low(x)));
    const doing = active.filter((x) => ["in progress", "review"].includes(low(x)));
    const picked = s.today && s.today.approved ? new Set(s.today.item_ids) : null;
    const list = picked ? active.filter((x) => picked.has(x.item_id)) : doing.length ? doing : active.filter((x) => x.due).sort((a, b) => a.due.localeCompare(b.due));
    const overdue = active.filter((x) => x.due && x.due < todayStr()).length;
    const g = el("div", null, "m-grid2"); g.append(kv("未完了", `${active.length}件`), kv("進行中", `${doing.length}件`)); tc.append(g);
    if (overdue) tc.append(el("div", `期限切れ ${overdue}件`, "m-warn"));
    const ul = el("ul", null, "m-list"); for (const x of list.slice(0, 3)) { const li = el("li"); li.append(el("span", x.title, "t"), el("span", x.due ? dlabel(x.due) : "", "a")); ul.append(li); }
    tc.append(el("div", picked ? "今日やる(作戦会議で承認済み)" : doing.length ? "進行中" : "期限が近い順", "m-note")); if (list.length) tc.append(ul); else tc.append(el("div", "対象のタスクはありません", "m-empty"));
    if (s.mock) tc.append(el("div", "モックデータ表示中(GitHub未接続)", "m-note"));
  }
  kids.push(tc);

  // お金
  const cs = cache.cons, fc = cache.fc, mc = tapCard("お金", "›", () => setTab("money"));
  if (!cs || !fc) mc.append(el("div", "読み込み中…", "m-empty"));
  else if (!cs.ok || !fc.ok) mc.append(el("div", "金銭データを読めません", "m-empty"));
  else {
    const g = el("div", null, "m-grid2");
    g.append(kv("確定支出控除後残高", yen(cs.data.conservative_total), cs.data.conservative_total < 0 ? "m-neg" : ""),
      kv(`最低予測 ${dlabel(fc.data.min_balance.date).replace(/\(.\)/, "")}`, yen(fc.data.min_balance.total), fc.data.min_balance.total < 0 ? "m-neg" : "")); mc.append(g);
    if (cs.data.actual_total === 0 && fc.data.accounts_min.length === 0) mc.append(el("div", "口座が未登録です(PC版の「お金」から登録)", "m-note"));
    if (fc.data.first_negative_date) mc.append(el("div", `合計が ${dlabel(fc.data.first_negative_date)} にマイナスになります`, "m-warn"));
  }
  kids.push(mc);

  // 活動
  const ac = cache.activity, hc = tapCard("今日の活動", "›", () => { healthSub = "activity"; setTab("health"); });
  if (!ac) hc.append(el("div", "読み込み中…", "m-empty"));
  else if (!ac.ok || !ac.data.available) hc.append(el("div", "活動データを読めません", "m-empty"));
  else {
    const d = ac.data.days[ac.data.days.length - 1], r = el("div", null, "m-row");
    r.append(ring((d.steps || 0) / ac.data.step_goal, "var(--green)", false, nf(d.steps), "歩"));
    const g = el("div", null, "m-grid2"); g.style.flex = "1"; g.append(kv("活動カロリー", d.kcal == null ? "—" : nf(d.kcal) + " kcal"), kv("距離", d.meters == null ? "—" : (d.meters / 1000).toFixed(1) + " km"));
    r.append(g); hc.append(r); hc.append(el("div", "歩数にはスマホの分が混ざる可能性があります", "m-note"));
  }
  kids.push(hc);
  p.replaceChildren(...kids);
}

// ======================================================= クイック入力シート
function openSheet(build) { const sh = $("m-sheet"); sh.replaceChildren(); build(sh); $("m-sheet-backdrop").hidden = false; }
function closeSheet() { $("m-sheet-backdrop").hidden = true; $("m-sheet").replaceChildren(); }
$("m-sheet-backdrop").addEventListener("click", (e) => { if (e.target === $("m-sheet-backdrop")) closeSheet(); });
function field(label, input) { const l = el("label"); l.append(el("span", label), input); return l; }
function input(attrs) { const i = el("input"); for (const k in attrs) i.setAttribute(k, attrs[k]); return i; }
function select(options, value) { const s = el("select"); for (const [v, t] of options) { const o = el("option", t); o.value = v; s.append(o); } if (value != null) s.value = value; return s; }

// お金のクイック登録: 単発イベント / 固定額の定期イベント
async function ensureAccounts() { if (!moneyState.accounts) moneyState.accounts = (await api("api/money/accounts")).accounts; return moneyState.accounts; }
// 支払い元は登録済みの銀行口座・カードから選ぶ(ADR 0017)。種別を日本語で併記し、使えないカードは選べなくする
const KIND_JA = { bank: "銀行", card: "カード", cash: "現金", other: "その他" };
const payLabel = (a) => `${a.name}(${KIND_JA[a.kind] || a.kind})`;
const cardReady = (a) => !!(a.closing_day && a.payment_day && a.payment_account_id);
function paySelect(accounts, kind, selected) {
  const sel = el("select"), act = accounts.filter((a) => a.active !== 0);
  const ph = el("option", "支払い元を選んでください"); ph.value = ""; ph.disabled = true; sel.append(ph);
  const group = (label, xs) => { const g = el("optgroup"); g.label = label; for (const a of xs) { const o = el("option", payLabel(a) + (a.kind === "card" && !cardReady(a) ? " — 締め日/引落口座が未設定" : a.kind === "card" && kind !== "expense" ? " — 支出のみ" : "")); o.value = a.id; o.disabled = a.kind === "card" && (!cardReady(a) || kind !== "expense"); g.append(o); } sel.append(g); };
  const nc = act.filter((a) => a.kind !== "card"), cd = act.filter((a) => a.kind === "card");
  if (nc.length) group("銀行・現金など", nc); if (cd.length) group("クレジットカード", cd);
  sel.required = true; const want = String(selected == null ? "" : selected); sel.value = [...sel.options].some((o) => o.value === want && !o.disabled) ? want : "";
  return sel;
}
function payHint(accounts, id) {
  const a = accounts.find((x) => String(x.id) === String(id)); if (!a) return "";
  if (a.kind === "card") { const pa = accounts.find((x) => x.id === a.payment_account_id); return `カード払い: 毎月の日付を利用日として、締め日${a.closing_day}日・引落日${a.payment_day}日から引き落とし日を計算し、${pa ? pa.name : "引落口座"}から出ます。`; }
  return `${a.name}から、毎月の指定日に出ます(月末を超える日は月末)。`;
}
async function openMoneySheet(preset = {}) {
  let accounts = [];
  try { accounts = await ensureAccounts(); } catch (e) { toast("口座を読めません: " + e.message); return; }
  openSheet((sh) => {
    const edit = preset.edit || null, pre = preset.prefill || null; let mode = preset.recurring || edit || pre ? "recurring" : "event";
    const body = el("div"), seg = el("div", null, "m-seg");
    const draw = () => {
      for (const b of seg.children) b.classList.toggle("active", b.dataset.m === mode);
      if (accounts.length) { body.replaceChildren(form()); return; }
      const w = el("div", null, "m-warn"); w.append(el("div", "登録済みの銀行口座・カードがありません。口座の登録はPC版の「お金」→「登録」で行います(スマホでは口座登録をしません)。"));
      const lk = el("a", "PC版で口座を登録する", "m-btn"); lk.href = "pc.html#money"; lk.style.display = "block"; lk.style.textDecoration = "none"; lk.style.color = "#fff"; lk.style.textAlign = "center"; lk.style.lineHeight = "44px"; lk.style.marginTop = "8px"; w.append(lk); body.replaceChildren(w);
    };
    for (const [m, t] of [["event", "単発"], ["recurring", "毎月(固定額)"]]) { const b = el("button", t); b.type = "button"; b.dataset.m = m; b.addEventListener("click", () => { mode = m; draw(); }); seg.append(b); }
    sh.append(el("div", edit ? "毎月の定期を編集" : "お金を登録", "sheet-title"), ...(edit ? [] : [seg]), body); draw();

    function form() {
      const f = el("form", null, "m-form"), msg = el("div", null, "m-note");
      const kind = select([["expense", "支出"], ["income", "収入"]], (edit && edit.kind) || (pre && pre.kind) || preset.kind || "expense"); if (edit) kind.disabled = true;
      const title = input({ type: "text", maxlength: "120", placeholder: mode === "recurring" ? "例: 家賃・サブスク" : "例: ランチ", required: "", autocomplete: "off" });
      const amount = input({ type: "number", inputmode: "numeric", min: "1", step: "1", placeholder: "円", required: "" });
      if (edit) { title.value = edit.title; amount.value = edit.amount; }
      if (pre) { title.value = pre.title; amount.value = pre.amount; }  // 過去明細からの候補。表示名は分かりやすい名前に変えられる
      const acct = select(accounts.map((a) => [a.id, `${a.name}(${{ bank: "銀行", cash: "現金", card: "カード", other: "その他" }[a.kind] || a.kind})`]));
      const go = el("button", "登録する", "m-btn"), cancel = el("button", "やめる", "m-btn ghost"); cancel.type = "button"; cancel.addEventListener("click", closeSheet);
      const act = el("div", null, "actions"); act.append(go, cancel);
      let extra;
      if (mode === "event") {
        const date = input({ type: "date", value: todayStr(), required: "" }), status = select([["committed", "確定"], ["planned", "予定(まだ確定でない)"]]);
        extra = [field("日付(カードは利用日)", date), field("状態", status)];
        f.append(field("種別", kind), field("内容", title), field("金額(円)", amount), field("口座", acct), ...extra, msg, act);
        f.addEventListener("submit", (e) => { e.preventDefault(); const a = accounts.find((x) => String(x.id) === acct.value), isCard = a && a.kind === "card";
          if (isCard && kind.value !== "expense") { msg.textContent = "カードは支出のみ登録できます"; return; }
          const body = { kind: kind.value, status: status.value, title: title.value.trim(), amount: +amount.value };
          if (isCard) { body.card_account_id = a.id; body.committed_at = date.value; } else { body.account_id = a.id; body.cashflow_at = date.value; }
          submit("events", body, go, msg); });
      } else {
        const day = input({ type: "number", inputmode: "numeric", min: "1", max: "31", placeholder: "1〜31", required: "" }), start = input({ type: "date", value: edit ? edit.start_date : todayStr(), required: "" });
        if (edit) day.value = edit.day_of_month; if (pre) day.value = pre.day_of_month;
        const alias = input({ type: "text", maxlength: "600", placeholder: "例: ﾃｽﾄﾍﾞﾝ ｺｳﾊﾞｲ(明細に出る表記)", autocomplete: "off" });
        alias.value = ((edit && edit.aliases) || (pre && pre.aliases) || []).join("、");
        function stmtPicker() {
          const box = el("div", null, "m-stmt"), q = input({ type: "search", placeholder: "過去明細から選ぶ(店名・摘要で検索。1回だけの明細もOK)", autocomplete: "off" }), res = el("div", null, "m-stmt-res"); let tm = null;
          async function run() { const r = await api(`api/money/recurring/statements?kind=${kind.value}&limit=30&q=${encodeURIComponent(q.value.trim())}`).catch(() => ({ statements: [] }));
            if (!r.statements.length) { res.replaceChildren(el("div", "該当する過去明細がありません", "m-note")); return; }
            res.replaceChildren(...r.statements.map((c) => { const b = el("button", null, "m-stmt-item"); b.type = "button"; b.append(el("b", c.title), el("div", `${yen(c.amount)} ${c.pay_name}(${KIND_JA[c.pay_kind] || ""}) ・${c.count}回・直近 ${c.last_date}`, "m-note"));
              b.addEventListener("click", () => { const cur = alias.value.split(/[、,\n]/).map((x) => x.trim()).filter(Boolean); if (!cur.includes(c.title)) cur.push(c.title); alias.value = cur.join("、"); amount.value = c.amount; day.value = c.day_of_month; kind.value = c.kind;
                const n = paySelect(accounts, kind.value, c.pay_account_id); pay.replaceChildren(...n.children); pay.value = n.value; hint.textContent = payHint(accounts, pay.value); if (!title.value.trim()) title.value = c.title;
                res.replaceChildren(el("div", `「${c.title}」を明細表記に追加し、金額・日・支払い元/入金先を入力しました(表示名は付け直せます)`, "m-note")); }); return b; })); }
          q.addEventListener("input", () => { clearTimeout(tm); tm = setTimeout(run, 250); }); q.addEventListener("focus", () => { if (!res.children.length) run(); });
          box.append(q, res); return box; }
        const pay = paySelect(accounts, kind.value, edit ? (edit.card_account_id || edit.account_id) : pre ? pre.pay_account_id : ""), hint = el("div", payHint(accounts, pay.value), "m-note");
        pay.addEventListener("change", () => { hint.textContent = payHint(accounts, pay.value); });
        kind.addEventListener("change", () => { const n = paySelect(accounts, kind.value, pay.value); pay.replaceChildren(...n.children); pay.value = n.value; hint.textContent = payHint(accounts, pay.value); });
        go.textContent = edit ? "更新する" : "登録する";
        const note = el("div", "固定額のものだけ登録できます(家賃・サブスクなど)。金額が変わるものは「単発」で予定として登録してください。", "m-info");
        f.append(note, field("種別", kind), field("内容", title), field("固定額(円)", amount), field("支払い元・入金先(銀行・カード)", pay), hint, field("毎月何日", day), field("開始日", start), field("明細表記(照合用の別名・「、」区切り)", alias), stmtPicker(), el("div", "表示名は分かりやすい名前でOK。明細表記は、取り込んだ明細と定期を照合するための別名です。", "m-note"), msg, act);
        f.addEventListener("submit", (e) => { e.preventDefault(); const a = accounts.find((x) => String(x.id) === pay.value);
          if (!a) { msg.textContent = "支払い元を選んでください"; return; }
          const body = { title: title.value.trim(), amount: +amount.value, day_of_month: +day.value, start_date: start.value, aliases: alias.value.split(/[、,\n]/).map((x) => x.trim()).filter(Boolean) };
          if (!body.aliases.length && !confirm("明細表記(別名)が未設定です。\n取り込んだ明細と照合できず、予測と実績が二重にカウントされるおそれがあります。\n(過去明細から選ぶと安全です)\n\nこのまま登録しますか?")) { msg.textContent = "明細表記を設定してから登録してください(そのまま登録も可能です)"; return; }
          if (a.kind === "card") body.card_account_id = a.id; else body.account_id = a.id;
          if (edit) { if (a.kind !== "card") body.card_account_id = null; submit("recurring/" + edit.id, body, go, msg, "PATCH"); }
          else submit("recurring", { ...body, kind: kind.value, cost_class: "fixed" }, go, msg); });
      }
      return f;
    }
    async function submit(path, body, go, msg, method = "POST") {
      if (!body.title || !(body.amount > 0)) { msg.textContent = "内容と金額を入力してください"; return; }
      go.disabled = true; msg.textContent = "登録中…";
      try { await api("api/money/" + path, { method, headers: { "Content-Type": "application/json", "X-Wani-Actor": "mobile-ui" }, body: JSON.stringify(body) }); closeSheet(); toast(method === "PATCH" ? "更新しました" : "登録しました"); if (path.startsWith("recurring")) moneyState.accounts = null; if (tab === "money") loadMoney(); if (tab === "home") loadHome(); }
      catch (err) { msg.textContent = "失敗: " + err.message; go.disabled = false; }
    }
  });
}

// ======================================================= お金
const MS = window.WaniMoneySync;
const moneyState = { accounts: null, days: 90, tog: { recurring: true, planned: true, income: true }, fc: null, cons: null, conns: null, sel: null };
async function loadMoney() {
  renderMoney();
  try {
    const t = moneyState.tog;
    const qs = new URLSearchParams({ days: moneyState.days, include_income: t.income, include_recurring: t.recurring, include_planned: t.planned, include_reimbursement: false });
    const [acc, cons, fc, conns, src, rec, cd, rv] = await Promise.all([api("api/money/accounts"), api("api/money/conservative"), api("api/money/forecast?" + qs), api("api/money/connections"), api("api/money/sources").catch(() => null), api("api/money/recurring").catch(() => ({ recurring: [] })), api("api/money/recurring/candidates?sort=" + candSortM()).catch(() => ({ candidates: [] })), api("api/money/recurring/reviews").catch(() => ({ reviews: [] }))]);
    Object.assign(moneyState, { accounts: acc.accounts, cons, fc, conns: conns.connections, src, rec: rec.recurring, cands: cd.candidates, revs: rv.reviews, err: null, sel: null });
  } catch (e) { moneyState.err = e.message; }
  if (tab === "money") renderMoney();
}
const candSortM = () => { try { return localStorage.getItem("wani.cand.sort") === "next" ? "next" : "count"; } catch { return "count"; } };
function renderMoney() {
  const p = $("m-money"), S = moneyState, kids = [];
  const head = el("div", null, "m-head"); head.append(el("h1", "お金")); const add = el("button", "＋ 登録", "m-btn"); add.type = "button"; add.addEventListener("click", () => openMoneySheet()); head.append(add); kids.push(head);
  if (S.err) { kids.push(el("div", "読み込めません: " + S.err, "m-err")); p.replaceChildren(...kids); return; }
  if (!S.fc) { kids.push(el("div", "読み込み中…", "m-empty")); p.replaceChildren(...kids); return; }
  const { cons, fc } = S;
  const auto = S.conns.filter((c) => c.key !== "manual" && c.status !== "disabled");
  if (!auto.some((c) => c.status === "connected")) { const w = el("div", null, "m-warn"); w.append("自動取り込みが未接続です。カード利用などの最新分は未反映の可能性があります。"); kids.push(w); }
  { const t = MS.attentionText(S.src); if (t) kids.push(el("div", t, "m-err")); }
  // 定期の確認待ち(照合が曖昧。勝手に統合していない)
  if ((S.revs || []).length) { const rv = card("定期の確認待ち", `${S.revs.length}件`);
    for (const r of S.revs) { const e = r.event, box = el("div", null, "m-rev"); box.append(el("div", `${dlabel(e.cashflow_at)} ${e.title} ${yen(e.amount)}`, "m-rev-t"), el("div", `${r.source_name || ""} ${e.review_note || ""}`, "m-note"));
      const act = el("div", null, "m-rev-act"); for (const c of r.candidates) { const b = el("button", `「${c.title}」の実績にする`, "m-btn"); b.type = "button"; b.addEventListener("click", () => resolveRec(e.id, c.id)); act.append(b); }
      const no = el("button", "別物(外す)", "m-btn ghost"); no.type = "button"; no.addEventListener("click", () => resolveRec(e.id, null)); act.append(no); box.append(act); rv.append(box); }
    kids.push(rv); }
  const top = card(); const g = el("div", null, "m-grid2");
  const c1 = el("div", null, "m-kv"); c1.append(el("div", "確定支出控除後残高", "k"), el("div", yen(cons.conservative_total), "m-big " + (cons.conservative_total < 0 ? "m-neg" : "")));
  const c2 = el("div", null, "m-kv"); c2.append(el("div", "実残高", "k"), el("div", yen(cons.actual_total), "m-mid"));
  g.append(c1, c2); top.append(g);
  const mn = el("div", null, "m-kv"); mn.style.marginTop = "10px"; mn.append(el("div", `最低予測残高 ${dlabel(fc.min_balance.date).replace(/\(.\)/, "")}`, "k"), el("div", yen(fc.min_balance.total), "m-mid " + (fc.min_balance.total < 0 ? "m-neg" : ""))); top.append(mn);
  if (cons.warnings && cons.warnings.length) top.append(el("div", "⚠ " + cons.warnings[0], "m-note"));
  { const bs = MS.basisLine(S.src); if (bs) top.append(el("div", bs, "m-note")); }
  kids.push(top);
  const warn = [];
  if (fc.first_negative_date) warn.push(`合計が ${dlabel(fc.first_negative_date)} にマイナスになります。`);
  for (const b of fc.below_safety) warn.push(b.safety_level > 0 ? `「${b.name}」が ${dlabel(b.date)} に ${yen(b.min_balance)} まで下がり、残したい金額 ${yen(b.safety_level)} を割ります。` : `「${b.name}」が ${dlabel(b.date)} にマイナス(${yen(b.min_balance)})になります。`);
  if (warn.length) kids.push(el("div", warn.join(" "), "m-warn"));

  // 予測グラフ
  const cg = card("日付別の予測残高"); const ctl = el("div", null, "m-seg");
  for (const d of [30, 60, 90]) { const b = el("button", d + "日"); b.type = "button"; b.classList.toggle("active", S.days === d); b.addEventListener("click", () => { S.days = d; loadMoney(); }); ctl.append(b); }
  cg.append(ctl);
  const tg = el("div", null, "m-seg"); tg.style.marginTop = "6px";
  for (const [k, t] of [["recurring", "定期"], ["planned", "計画"], ["income", "収入予定"]]) { const b = el("button", (S.tog[k] ? "✓ " : "") + t); b.type = "button"; b.classList.toggle("active", S.tog[k]); b.setAttribute("aria-pressed", S.tog[k]); b.addEventListener("click", () => { S.tog[k] = !S.tog[k]; loadMoney(); }); tg.append(b); }
  cg.append(tg);
  const ro = el("div", null, "m-note"); ro.id = "m-fc-readout"; ro.style.margin = "8px 0 2px"; cg.append(ro);
  const wrap = el("div", null, "m-chart"); wrap.id = "m-fc-wrap"; cg.append(wrap); kids.push(cg);

  // 直近イベント
  const ev = card("直近のイベント", fc.events.length ? `${fc.events.length}件` : null);
  if (!fc.events.length) ev.append(el("div", "期間内のイベントはありません", "m-empty"));
  else { const ul = el("ul", null, "m-list"); for (const e of fc.events.slice(0, 8)) { const li = el("li"), t = el("span", null, "t"); t.append(`${dlabel(e.date)} ${e.title}`); if (e.source === "recurring") t.append(el("span", "定期", "m-chip")); li.append(t, el("span", (e.delta_total >= 0 ? "+" : "−") + yen(Math.abs(e.delta_total)), "a " + (e.delta_total < 0 ? "m-neg" : "m-pos"))); ul.append(li); } ev.append(ul); }
  kids.push(ev);
  // 口座別
  if (fc.accounts_min.length) { const ac = card("口座別の最低予測"); const ul = el("ul", null, "m-list"); const showSafety = fc.accounts_min.some((a) => a.safety_level > 0);
    for (const a of fc.accounts_min) { const li = el("li"); li.append(el("span", a.name + (showSafety && a.safety_level > 0 ? `(残したい ${yen(a.safety_level)})` : ""), "t"), el("span", yen(a.min_balance), "a " + (a.min_balance < 0 ? "m-neg" : ""))); ul.append(li); } ac.append(ul); kids.push(ac); }
  // 過去明細からの定期候補(同じ支払い元・金額・似た店名で別の月に2回以上)
  if ((S.cands || []).length) { const shown = S.candShown || 20, cc = card("定期の候補(過去明細から)", `${S.cands.length}件`), ul = el("ul", null, "m-list");
    const sort = el("select"); sort.setAttribute("aria-label", "候補の並び順"); for (const [v, t] of [["count", "回数順"], ["next", "日程の近さ順(次回発生日)"]]) { const o = el("option", t); o.value = v; sort.append(o); }
    sort.value = candSortM(); sort.addEventListener("change", () => { try { localStorage.setItem("wani.cand.sort", sort.value); } catch {} S.candShown = 20; loadMoney(); }); cc.append(sort);
    for (const c of S.cands.slice(0, shown)) { const li = el("li"), t = el("span", null, "t"); const inc = c.kind === "income"; t.append(el("div", `【${inc ? "収入" : "支出"}】${yen(c.amount)} ${inc ? "入金先" : ""}${c.pay_name}(${KIND_JA[c.pay_kind] || ""})`, inc ? "m-inc" : "m-exp"), el("div", `毎月${c.day_of_month}日ごろ(次回 ${c.next_date})・${c.count}回・直近 ${c.last_date} ・明細表記: ${c.aliases.join(" / ")}`, "m-note"));
      const b = el("button", "登録", "m-btn ghost"); b.type = "button"; b.addEventListener("click", () => openMoneySheet({ prefill: c })); li.append(t, b); ul.append(li); }
    cc.append(ul); if (S.cands.length > shown) { const more = el("button", `もっと見る(残り${S.cands.length - shown}件)`, "m-btn ghost"); more.type = "button"; more.addEventListener("click", () => { S.candShown = shown + 20; renderMoney(); }); cc.append(more); }
    kids.push(cc); }
  // 毎月の定期(支払い元を表示。タップで編集=現在の支払い元が選択済みで開く)
  { const rc = card("毎月の定期(固定額)", (S.rec || []).length ? `${S.rec.length}件` : null), byId = Object.fromEntries((S.accounts || []).map((a) => [a.id, a]));
    if (!(S.rec || []).length) rc.append(el("div", "登録済みの定期はありません(「＋ 登録」→「毎月(固定額)」)", "m-empty"));
    else { const ul = el("ul", null, "m-list"); for (const r of S.rec) { const li = el("li"), src = byId[r.card_account_id || r.account_id], t = el("span", null, "t");
      t.append(el("div", r.title + (r.active ? "" : "(停止中)")), el("div", `${r.kind === "income" ? "収入" : "支出"} ${yen(r.amount)} ・毎月${r.day_of_month}日 ・${src ? payLabel(src) : "—"}` + (r.aliases && r.aliases.length ? ` ・明細表記: ${r.aliases.join(" / ")}` : ""), "m-note"));
      const b = el("button", "編集", "m-btn ghost"); b.type = "button"; b.addEventListener("click", () => openMoneySheet({ edit: r })); li.append(t, b); ul.append(li); } rc.append(ul); }
    kids.push(rc); }
  p.replaceChildren(...kids); drawForecast();
}
async function resolveRec(eventId, recId) {
  try { await api(`api/money/events/${eventId}/resolve-recurring`, { method: "POST", headers: { "Content-Type": "application/json", "X-Wani-Actor": "mobile-ui" }, body: JSON.stringify({ recurring_id: recId }) }); toast(recId == null ? "確認待ちを外しました" : "定期の実績として紐づけました"); loadMoney(); }
  catch (err) { toast("失敗: " + err.message); }
}
function drawForecast() {
  const S = moneyState, wrap = $("m-fc-wrap"); if (!wrap || !S.fc) return; const W = wrap.clientWidth; if (!W) return;
  const pts = S.fc.points, n = pts.length, H = 200, pl = 8, pr = 8, pt = 10, pb = 20;
  const vals = pts.map((p) => p.total).concat([0]), lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
  const x = (i) => pl + (i / Math.max(n - 1, 1)) * (W - pl - pr), y = (v) => H - pb - ((v - lo) / span) * (H - pt - pb);
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H }), kids = [];
  kids.push(svg("line", { x1: pl, x2: W - pr, y1: y(0), y2: y(0), stroke: csscol("--line"), "stroke-width": 1.5 }));
  let d = ""; pts.forEach((p, i) => { d += (i ? "L" : "M") + x(i).toFixed(1) + "," + y(p.total).toFixed(1); });
  kids.push(svg("path", { d, fill: "none", stroke: csscol("--green"), "stroke-width": 2.5, "stroke-linejoin": "round" }));
  for (const i of [0, Math.floor((n - 1) / 2), n - 1]) { const t = svg("text", { x: Math.max(Math.min(x(i), W - 26), 26), y: H - 4, "text-anchor": "middle", "font-size": 11, fill: csscol("--sub") }); t.textContent = dlabel(pts[i].date).replace(/\(.\)/, ""); kids.push(t); }
  const guide = svg("line", { y1: pt, y2: H - pb, stroke: csscol("--ink"), "stroke-dasharray": "3 3", visibility: "hidden" }), dot = svg("circle", { r: 5, fill: csscol("--green"), stroke: csscol("--panel"), "stroke-width": 2, visibility: "hidden" });
  kids.push(guide, dot); s.replaceChildren(...kids);
  let tip = wrap.querySelector(".m-tip"); wrap.replaceChildren(s); tip = el("div", null, "m-tip"); tip.hidden = true; wrap.append(tip);
  const show = (i, px) => {
    if (i == null) { tip.hidden = true; guide.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); return; }
    const p = pts[i], evs = S.fc.events.filter((e) => e.date === p.date);
    guide.setAttribute("x1", x(i)); guide.setAttribute("x2", x(i)); guide.setAttribute("visibility", "visible"); dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(p.total)); dot.setAttribute("visibility", "visible");
    tip.replaceChildren(el("div", dlabel(p.date)), el("div", yen(p.total))); for (const e of evs.slice(0, 3)) tip.append(el("div", `${e.title} ${(e.delta_total >= 0 ? "+" : "−") + yen(Math.abs(e.delta_total))}`)); if (evs.length > 3) tip.append(el("div", `ほか${evs.length - 3}件`));
    placeTip(tip, wrap, x(i));
    $("m-fc-readout").textContent = `${dlabel(p.date)}  ${yen(p.total)}`;
  };
  scrub(wrap, s, (px, py, w) => Math.max(0, Math.min(n - 1, Math.round(((px / w * W) - pl) / (W - pl - pr) * (n - 1)))), show);
  show(S.sel != null ? S.sel : 0, 0); if (S.sel == null) { tip.hidden = true; $("m-fc-readout").textContent = "グラフをタッチ/ドラッグすると日付と残高が出ます"; }
}

// ======================================================= 健康(睡眠 / 活動)
let healthSub = "sleep", sleepSel = null;
async function loadHealth() {
  renderHealth();
  await Promise.all([fetchInto("sleep", "api/sleep/summary?days=7"), fetchInto("activity", "api/activity/summary?days=" + actDays)]);
  if (tab === "health") renderHealth();
}
function renderHealth() {
  const p = $("m-health"), kids = [], head = el("div", null, "m-head"); head.append(el("h1", "健康")); kids.push(head);
  const seg = el("div", null, "m-seg"); for (const [k, t] of [["sleep", "睡眠"], ["activity", "活動"]]) { const b = el("button", t); b.type = "button"; b.classList.toggle("active", healthSub === k); b.addEventListener("click", () => { healthSub = k; renderHealth(); }); seg.append(b); } kids.push(seg);
  kids.push(...(healthSub === "sleep" ? sleepNodes() : activityNodes())); p.replaceChildren(...kids); drawHealthCharts();
}
const STAGES = { deep: ["深い", "--st-deep"], light: ["浅い", "--st-light"], rem: ["レム", "--st-rem"], awake: ["覚醒", "--st-awake"] };
function sleepNodes() {
  const c = cache.sleep, out = [];
  if (!c) return [el("div", "読み込み中…", "m-empty")];
  if (!c.ok || !c.data.available) return [el("div", "睡眠データを読めません(health-receiver が未接続の可能性)", "m-err")];
  const d = c.data, N = d.nights; if (sleepSel == null || !N[sleepSel] || N[sleepSel].total_min == null) { sleepSel = N.map((n) => n.total_min != null).lastIndexOf(true); }
  const n = N[sleepSel], isLast = sleepSel === N.length - 1;
  if (!n || n.total_min == null) return [el("div", "この期間の睡眠記録がありません", "m-empty")];
  const top = card(`${isLast ? "昨夜" : dlabel(n.date)}の睡眠`, `必要量の目安 ${hm(d.need_sleep_min)}`), r = el("div", null, "m-row");
  r.append(ring(n.total_min / d.need_sleep_min, "var(--st-deep)", true, hm(n.total_min)));
  const g = el("div"); g.style.flex = "1"; g.style.minWidth = "0"; g.style.display = "grid"; g.style.gap = "8px";
  const debt = d.need_sleep_min - n.total_min;
  g.append(kv("就寝 → 起床", `${n.bed_time} → ${n.wake_time}`), kv("睡眠負債", debt > 0 ? `不足 ${hm(debt)}` : `+${hm(-debt)}`, debt > 0 ? "m-neg" : "m-pos")); r.append(g); top.append(r);
  const g2 = el("div", null, "m-grid2"); g2.style.marginTop = "10px"; const wr = d.advice.wake_rank;
  g2.append(kv("今夜の推奨就寝", d.advice.recommended_bed_time), kv("起床ランク(最新)", wr ? `${wr.rank}(${wr.wake_time})` : "—")); top.append(g2); out.push(top);
  const hy = card("ステージ(睡眠の深さ)"); const hw = el("div", null, "m-chart"); hw.id = "m-hyp"; hy.append(hw);
  if (n.stages) { const lg = el("div", null, "m-legend"); for (const k of Object.keys(STAGES)) { const s = el("span"), b = el("b"); b.style.background = `var(${STAGES[k][1]})`; s.append(b, `${STAGES[k][0]} ${hm(n.stages[k] || 0)}`); lg.append(s); } hy.append(lg); }
  out.push(hy);
  const wk = card("週の睡眠時間", (() => { const got = N.filter((x) => x.total_min != null); return got.length ? `平均 ${hm(got.reduce((a, x) => a + x.total_min, 0) / got.length)}` : ""; })());
  const ww = el("div", null, "m-chart"); ww.id = "m-week"; wk.append(ww, legend(Object.values(STAGES)), el("div", "棒をタップすると、その夜のステージを表示します。", "m-note")); out.push(wk);
  const stt = card("傾向(起床日ベース)"); const ul = el("ul", null, "m-list"); const W = { "7d": "直近7日", "14d": "14日", "28d": "28日" };
  for (const k of Object.keys(W)) { const w = d.stats[k]; if (!w || !w.total_sleep_min) continue; const li = el("li"), t = el("span", null, "t"); t.append(`${W[k]}`, el("span", `${w.n_nights}夜`, "m-chip")); li.append(t, el("span", `${hm(w.total_sleep_min.mean)} ・ 就寝 ${w.bed_time.median}`, "a")); ul.append(li); }
  stt.append(ul); out.push(stt); return out;
}
let actDays = 7;
function activityNodes() {
  const c = cache.activity, out = [];
  if (!c) return [el("div", "読み込み中…", "m-empty")];
  if (!c.ok || !c.data.available) return [el("div", "活動データを読めません(health-receiver が未接続の可能性)", "m-err")];
  const d = c.data, D = d.days, t = D[D.length - 1], avg = (k) => { const g = D.filter((x) => x[k] != null); return g.length ? g.reduce((a, x) => a + x[k], 0) / g.length : null; };
  const top = card("今日", `歩数の目安 ${nf(d.step_goal)}歩`), r = el("div", null, "m-row"); r.append(ring((t.steps || 0) / d.step_goal, "var(--green)", true, nf(t.steps), "歩"));
  const g = el("div"); g.style.flex = "1"; g.style.minWidth = "0"; g.style.display = "grid"; g.style.gap = "8px";
  g.append(kv("活動カロリー", t.kcal == null ? "—" : nf(t.kcal) + " kcal"), kv("距離", t.meters == null ? "—" : (t.meters / 1000).toFixed(1) + " km"), kv("期間平均の歩数", nf(avg("steps")))); r.append(g); top.append(r); out.push(top);
  out.push(el("div", "歩数・距離・カロリーは日別合計で、データの出所が不明です。バンドを着けていない日でも、スマホの歩数が混ざることがあります。", "m-info"));
  const seg = el("div", null, "m-seg"); for (const k of [7, 14, 30]) { const b = el("button", k + "日"); b.type = "button"; b.classList.toggle("active", actDays === k); b.addEventListener("click", () => { actDays = k; loadHealth(); }); seg.append(b); } out.push(seg);
  for (const [id, title] of [["m-a-steps", "歩数"], ["m-a-kcal", "活動カロリー(kcal)"], ["m-a-km", "距離(km)"]]) { const cc = card(title), w = el("div", null, "m-chart"); w.id = id; cc.append(w); out.push(cc); }
  const hr = card("心拍", d.heart_rate_last ? `最終受信 ${d.heart_rate_last.slice(5, 16).replace("T", " ")}` : "受信なし"), hw = el("div", null, "m-chart"); hw.id = "m-a-hr";
  const has = D.some((x) => x.hr);
  if (has) hr.append(hw); else hr.append(el("div", "この期間の心拍データはありません。", "m-empty"));
  const stale = !d.heart_rate_last || (new Date(d.as_of) - new Date(d.heart_rate_last.slice(0, 10))) / 864e5 >= 2;
  if (stale) hr.append(el("div", d.heart_rate_last ? `心拍は ${d.heart_rate_last.slice(0, 10)} 以降、受信が止まっています(0ではなく未受信です)。Mi Fitness → Health Connect → 書き出しアプリの設定を確認してください。` : "心拍はまだ受信していません。", "m-warn"));
  out.push(hr); return out;
}
function drawHealthCharts() {
  if (healthSub === "sleep") { drawWeek(); drawHyp(); }
  else if (cache.activity && cache.activity.ok && cache.activity.data.available) {
    const D = cache.activity.data.days;
    bars("m-a-steps", D.map((d) => ({ date: d.date, v: d.steps })), (v) => `${nf(v)} 歩`, "--green");
    bars("m-a-kcal", D.map((d) => ({ date: d.date, v: d.kcal })), (v) => `${nf(v)} kcal`, "--m-amber");
    bars("m-a-km", D.map((d) => ({ date: d.date, v: d.meters == null ? null : d.meters / 1000 })), (v) => `${v.toFixed(1)} km`, "--st-light", { dec: 1 });
    if ($("m-a-hr")) bars("m-a-hr", D.map((d) => ({ date: d.date, v: d.hr })), (v) => `平均${v.avg} / 最小${v.min} / 最大${v.max} bpm`, "--m-red", { range: true });
  }
}
function niceStep(x) { const p = Math.pow(10, Math.floor(Math.log10(x || 1))), f = x / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; }
// 日別の棒グラフ(タップ/ドラッグで値の吹き出し)
function bars(id, rows, fmt, color, o = {}) {
  const wrap = $(id); if (!wrap) return; const W = wrap.clientWidth; if (!W) return;
  const H = 150, pl = 34, pr = 6, pt = 8, pb = 20;
  const hi = o.range ? Math.max(...rows.map((r) => (r.v ? r.v.max : 0)), 1) : Math.max(...rows.map((r) => r.v || 0), 1);
  const lo = o.range ? Math.min(...rows.filter((r) => r.v).map((r) => r.v.min), hi) - 5 : 0;
  const step = niceStep((hi - lo) / 3), top = Math.ceil(hi / step) * step, base = o.range ? Math.floor(lo / step) * step : 0;
  const y = (v) => H - pb - ((v - base) / (top - base || 1)) * (H - pt - pb), slot = (W - pl - pr) / rows.length, bw = Math.min(slot * 0.62, 30);
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H }), kids = [];
  for (let v = base; v <= top + 1e-9; v += step) { kids.push(svg("line", { x1: pl, x2: W - pr, y1: y(v), y2: y(v), stroke: csscol("--line") })); const t = svg("text", { x: pl - 4, y: y(v) + 4, "text-anchor": "end", "font-size": 10, fill: csscol("--sub") }); t.textContent = o.dec ? String(Math.round(v * 10) / 10) : nf(v); kids.push(t); }
  const every = rows.length > 14 ? Math.ceil(rows.length / 7) : 1;
  rows.forEach((r, i) => { const cx = pl + slot * (i + 0.5);
    if (i % every === 0) { const d = new Date(r.date + "T00:00:00"), t = svg("text", { x: cx, y: H - 5, "text-anchor": "middle", "font-size": 10, fill: csscol("--sub") }); t.textContent = `${d.getMonth() + 1}/${d.getDate()}`; kids.push(t); }
    if (r.v == null) return;
    if (o.range) kids.push(svg("rect", { x: cx - bw / 2, width: bw, y: y(r.v.max), height: Math.max(y(r.v.min) - y(r.v.max), 2), rx: 3, fill: csscol(color) }));
    else kids.push(svg("rect", { x: cx - bw / 2, width: bw, y: y(r.v), height: Math.max(y(0) - y(r.v), 1), rx: 2, fill: csscol(color) })); });
  const hl = svg("rect", { y: pt, height: H - pt - pb, width: slot, fill: csscol("--line"), opacity: 0.5, rx: 4, visibility: "hidden" }); kids.unshift(hl);
  s.replaceChildren(...kids); const tip = el("div", null, "m-tip"); tip.hidden = true; wrap.replaceChildren(s, tip);
  scrub(wrap, s, (px, py, w) => Math.max(0, Math.min(rows.length - 1, Math.floor((px / w * W - pl) / slot))), (i) => {
    if (i == null) { tip.hidden = true; hl.setAttribute("visibility", "hidden"); return; }
    const r = rows[i]; hl.setAttribute("x", pl + slot * i); hl.setAttribute("visibility", "visible");
    tip.replaceChildren(el("div", dlabel(r.date)), el("div", r.v == null ? "記録なし" : fmt(r.v))); placeTip(tip, wrap, pl + slot * (i + 0.5)); });
}
function drawWeek() {
  const wrap = $("m-week"); if (!wrap || !cache.sleep || !cache.sleep.ok) return; const d = cache.sleep.data, N = d.nights, W = wrap.clientWidth; if (!W) return;
  const H = 190, pl = 28, pr = 6, pt = 8, pb = 20, maxH = Math.max(10, Math.ceil(Math.max(...N.map((n) => n.total_min || 0), d.need_sleep_min) / 60) + 1);
  const y = (m) => H - pb - (m / 60 / maxH) * (H - pt - pb), slot = (W - pl - pr) / N.length, bw = Math.min(slot * 0.6, 34), kids = [];
  for (let h = 0; h <= maxH; h += 2) { kids.push(svg("line", { x1: pl, x2: W - pr, y1: y(h * 60), y2: y(h * 60), stroke: csscol("--line") })); const t = svg("text", { x: pl - 4, y: y(h * 60) + 4, "text-anchor": "end", "font-size": 10, fill: csscol("--sub") }); t.textContent = h + "h"; kids.push(t); }
  N.forEach((n, i) => { const cx = pl + slot * (i + 0.5), dt = new Date(n.date + "T00:00:00");
    if (i === sleepSel) kids.unshift(svg("rect", { x: cx - slot / 2 + 1, width: slot - 2, y: pt, height: H - pt - pb, fill: csscol("--line"), opacity: 0.55, rx: 5 }));
    const lb = svg("text", { x: cx, y: H - 5, "text-anchor": "middle", "font-size": 10, fill: csscol("--sub") }); lb.textContent = `${dt.getMonth() + 1}/${dt.getDate()}`; kids.push(lb);
    if (n.total_min == null) return; let acc = 0; const st = n.stages, parts = st ? ["deep", "light", "rem", "awake"].map((k) => [k, st[k] || 0]) : [["light", n.total_min]];
    for (const [k, v] of parts) { if (!v) continue; kids.push(svg("rect", { x: cx - bw / 2, width: bw, y: y(acc + v), height: y(acc) - y(acc + v), fill: csscol(STAGES[k][1]) })); acc += v; } });
  kids.push(svg("line", { x1: pl, x2: W - pr, y1: y(d.need_sleep_min), y2: y(d.need_sleep_min), stroke: csscol("--green"), "stroke-dasharray": "5 4", "stroke-width": 1.5 }));
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H }); s.append(...kids);
  const tip = el("div", null, "m-tip"); tip.hidden = true; wrap.replaceChildren(s, tip);
  s.addEventListener("pointerdown", (e) => { const r = s.getBoundingClientRect(), i = Math.max(0, Math.min(N.length - 1, Math.floor(((e.clientX - r.left) / r.width * W - pl) / slot))), n = N[i];
    if (n.total_min == null) { tip.replaceChildren(el("div", dlabel(n.date)), el("div", "記録なし")); placeTip(tip, wrap, pl + slot * (i + 0.5)); return; }
    sleepSel = i; renderHealth(); });
}
// ステージ時系列(ヒプノグラム): タッチ/ドラッグで時刻・段階・長さ
function drawHyp() {
  const wrap = $("m-hyp"); if (!wrap || !cache.sleep || !cache.sleep.ok) return; const n = cache.sleep.data.nights[sleepSel], W = wrap.clientWidth; if (!W) return;
  if (!n || !n.segments || !n.segments.length) { wrap.replaceChildren(el("div", "この夜のステージ詳細はありません", "m-empty")); return; }
  const H = 160, pl = 40, pr = 6, pt = 6, pb = 20, rows = ["awake", "rem", "light", "deep"]; let prev = null, base = null; const segs = [];
  for (const g of n.segments) { const [h, m] = g.t.split(":").map(Number); let t = h * 60 + m; if (base == null) base = t; else while (t < prev) t += 1440; prev = t; segs.push({ ...g, a: t - base, b: t - base + g.m }); }
  const total = segs[segs.length - 1].b, rh = (H - pt - pb) / 4, x = (m) => pl + (m / total) * (W - pl - pr), kids = [];
  rows.forEach((k, i) => { const yy = pt + rh * i; kids.push(svg("line", { x1: pl, x2: W - pr, y1: yy + rh, y2: yy + rh, stroke: csscol("--line") })); const t = svg("text", { x: pl - 4, y: yy + rh / 2 + 4, "text-anchor": "end", "font-size": 10, fill: csscol("--sub") }); t.textContent = STAGES[k][0]; kids.push(t); });
  for (const g of segs) { const i = Math.max(rows.indexOf(g.k), 0); kids.push(svg("rect", { x: x(g.a), y: pt + rh * i + 2, width: Math.max(x(g.b) - x(g.a) - 0.5, 1), height: rh - 4, rx: 2, fill: csscol(STAGES[g.k] ? STAGES[g.k][1] : "--sub") })); }
  const step = total > 360 ? 120 : 60; for (let t = Math.ceil(base / step) * step; t < base + total; t += step) { const tx = svg("text", { x: x(t - base), y: H - 5, "text-anchor": "middle", "font-size": 10, fill: csscol("--sub") }); tx.textContent = String(Math.floor(t / 60) % 24).padStart(2, "0") + ":00"; kids.push(tx); }
  const guide = svg("line", { y1: pt, y2: H - pb, stroke: csscol("--ink"), "stroke-dasharray": "3 3", visibility: "hidden" }); kids.push(guide);
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H }); s.append(...kids); const tip = el("div", null, "m-tip"); tip.hidden = true; wrap.replaceChildren(s, tip);
  const clock = (m) => { const v = Math.floor(base + m) % 1440; return `${String(Math.floor(v / 60)).padStart(2, "0")}:${String(v % 60).padStart(2, "0")}`; };
  scrub(wrap, s, (px, py, w) => { const m = Math.min(Math.max(((px / w * W) - pl) / (W - pl - pr) * total, 0), total - 0.01); return segs.findIndex((g) => m >= g.a && m < g.b); }, (i) => {
    if (i == null || i < 0) { tip.hidden = true; guide.setAttribute("visibility", "hidden"); return; }
    const g = segs[i], gx = x((g.a + g.b) / 2); guide.setAttribute("x1", gx); guide.setAttribute("x2", gx); guide.setAttribute("visibility", "visible");
    tip.replaceChildren(el("div", `${clock(g.a)}〜${clock(g.b)}  ${STAGES[g.k] ? STAGES[g.k][0] : g.k}`), el("div", hm(g.m))); placeTip(tip, wrap, gx); });
}
window.addEventListener("resize", () => { clearTimeout(window.__mrz); window.__mrz = setTimeout(() => { if (tab === "money") drawForecast(); if (tab === "health") drawHealthCharts(); }, 120); });

// ======================================================= 接続(状態の確認のみ。認証情報は扱わない)
const STATUS = { not_configured: "未設定", connected: "接続済み", needs_reauth: "再認証が必要", error: "エラー", disabled: "無効" };
async function loadConn() {
  $("m-conn").replaceChildren(el("div", "読み込み中…", "m-empty"));
  const r = await fetchInto("conns", "api/money/connections"); if (tab !== "conn") return;
  const kids = [], head = el("div", null, "m-head"); head.append(el("h1", "接続")); kids.push(head);
  if (!r.ok) { kids.push(el("div", "読み込めません: " + r.err, "m-err")); $("m-conn").replaceChildren(...kids); return; }
  kids.push(el("div", "ID・パスワードなどの認証情報は預かりません。マネーフォワードME(Muse経由)・CSV・手動入力を組み合わせて取り込みます(ADR 0006 / 0016)。", "m-info"));
  for (const c of r.data.connections) {
    const k = card(c.label, null); const b = el("span", STATUS[c.status] || c.status, "m-badge " + c.status); k.querySelector("h2").append(b);
    k.append(el("div", c.import_method, "m-note"));
    const g = el("div", null, "m-grid2"); g.style.marginTop = "8px"; g.append(kv("最終同期", c.last_sync_at ? c.last_sync_at.replace("T", " ").slice(0, 16) : "なし"), kv("再認証", c.needs_reauth ? "必要" : "不要", c.needs_reauth ? "m-neg" : "")); k.append(g);
    if (c.last_error) k.append(el("div", c.last_error, "m-err"));
    if (c.maybe_unreflected && c.status === "connected") k.append(el("div", "最新の利用が未反映の可能性があります(同期が古い)。", "m-warn"));
    if (c.note) k.append(el("div", c.note, "m-note"));
    if (c.auth === "oauth" && c.status !== "connected") {
      const lb = el("button", c.provider === "google" ? "Googleでログイン" : "ログイン", "m-btn"); lb.type = "button"; lb.disabled = !c.login_available; lb.style.marginTop = "10px"; lb.style.width = "100%"; lb.setAttribute("aria-describedby", "m-login-why-" + c.key);
      const why = el("div", c.login_available ? "" : "いまは押せません: ログイン連携は未実装です。認証情報(トークン)の保存方法を決めてから対応します(ADR 0006)。", "m-note"); why.id = "m-login-why-" + c.key; why.style.marginTop = "4px"; k.append(lb, why);
    }
    kids.push(k);
  }
  const srcHost = el("div"), csvHost = el("div"); kids.push(srcHost, csvHost);
  $("m-conn").replaceChildren(...kids);
  MS.csvCard(csvHost, { mobile: true, onDone: () => { MS.fetchSources().then((d) => srcHost.replaceChildren(MS.sourcesCard(d, true))).catch(() => {}); } });
  MS.fetchSources().then((d) => { if (tab === "conn") srcHost.replaceChildren(MS.sourcesCard(d, true)); }).catch((e) => srcHost.replaceChildren(el("div", "同期状態を読めません: " + e.message, "m-err")));
}

// ======================================================= タスク(ボード): 列切替・絞り込み・検索・状態変更・クイック追加
// 共通ロジックは task-board.js(window.WaniTasks)。既存の ぼうけん/リスト/マップ は「ゲーム表示」(隠しタブ game)に退避
const W = window.WaniTasks;
const TK = { state: null, cap: null, col: null, exclude: [], q: "", attention: false, err: null, msg: null, filterOpen: false };
{ const f = W.loadFilter(W.defaultStorage()); TK.exclude = f.exclude; TK.q = f.q; } // 端末ごとに保存した絞り込み(無ければ「バイト以外」)
const saveFilter = () => W.saveFilter(W.defaultStorage(), { exclude: TK.exclude, q: TK.q });
async function postJson(path, body) {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  let j = null; try { j = await res.json(); } catch (e) {}
  return { ok: res.ok, status: res.status, json: j };
}
const errOf = (r) => (r.json && (typeof r.json.detail === "string" ? r.json.detail : r.json.detail && r.json.detail.message)) || "HTTP " + r.status;
const enrichedTasks = () => TK.state.tasks.map((t) => W.enrich(t, new Date(), TK.state.rules));
async function loadTasksPage(fresh) {
  renderTasksPage();
  try {
    TK.state = await api("api/state" + (fresh ? "?fresh=1" : "")); TK.err = TK.state.error ? "タスク取得エラー: " + TK.state.error : null;
    if (TK.col == null) { const n = TK.state.tasks.filter((t) => W.same(t.status, "in progress")).length; TK.col = n ? "In Progress" : "Todo"; }
  } catch (e) { TK.err = "タスクを読めません: " + e.message; }
  if (tab === "tasks") renderTasksPage();
  api("api/capacity").then((c) => { TK.cap = c; }).catch(() => { TK.cap = null; }).then(() => { if (tab === "tasks") renderTasksPage(); });
}
function dayStr(add) { const d = new Date(); d.setDate(d.getDate() + add); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }
function chipBtn(text, on, onClick, hue) { const b = el("button", text, "m-chipbtn" + (on ? " on" : "")); b.type = "button"; b.setAttribute("aria-pressed", on); if (hue != null) b.style.setProperty("--h", hue); b.addEventListener("click", onClick); return b; }

function renderTasksPage() {
  const p = $("m-tasks"), kids = [];
  const head = el("div", null, "m-head"); head.append(el("h1", "タスク"));
  const hr = el("div", null, "m-row"); hr.style.gap = "6px";
  const game = el("button", "🎮", "m-btn ghost m-sq"); game.type = "button"; game.title = "ぼうけん・リスト・マップ(ゲーム表示)"; game.setAttribute("aria-label", "ゲーム表示(ぼうけん・リスト・マップ)"); game.addEventListener("click", () => setTab("game"));
  const rf = el("button", "更新", "m-btn ghost"); rf.type = "button"; rf.addEventListener("click", () => loadTasksPage(true));
  const sy = el("button", TK.syncing ? "同期中…" : "PR同期", "m-btn ghost"); sy.type = "button"; sy.disabled = !!TK.syncing; sy.title = "レビュー依頼されたPRをボードに取り込む";
  sy.addEventListener("click", async () => {
    TK.syncing = true; renderTasksPage();
    try {
      const r = await postJson("api/review-sync", {}), j = r.json || {};
      if (r.ok && j.ok) { TK.msg = `PR同期: 対象${j.targets}件 / 追加${j.added.length}・移動${j.moved.length}・完了${j.done.length}` + (j.errors && j.errors.length ? ` / 一部失敗: ${j.errors.join("; ")}` : ""); TK.err = null; }
      else TK.err = "PR同期に失敗しました: " + (j.error || errOf(r));
    } catch (e) { TK.err = "PR同期に失敗しました: " + e.message; }
    TK.syncing = false; loadTasksPage(true);
  });
  hr.append(sy, rf, game); head.append(hr); kids.push(head);
  if (TK.err) kids.push(el("div", TK.err, "m-err"));
  if (TK.msg) kids.push(el("div", TK.msg, "m-info"));
  if (!TK.state) { kids.push(el("div", TK.err ? "" : "読み込み中…", "m-empty")); p.replaceChildren(...kids); return; }
  const items = enrichedTasks(), S = TK.state;
  if (S.mock) kids.push(el("div", "モックデータ表示中(GitHub未接続)", "m-note"));

  // 今日やる量の目安(計算方法つき)
  const cc = card(), c = TK.cap;
  if (!c) cc.append(el("div", "今日の目安を取得中…", "m-note"));
  else {
    const r = el("div", null, "m-row"); r.style.justifyContent = "space-between";
    if (c.target != null) { const l = el("div"); l.append(el("div", "今日の目安" + (c.manual ? "(手動の暫定値)" : ""), "m-note"), el("div", `${c.target}件`, "m-big")); r.append(l); const rr = el("div"); rr.style.textAlign = "right"; rr.append(el("div", `完了 ${c.done_today}件`, "m-mid"), el("div", `残り ${c.remaining}件`, "m-note")); r.append(rr); }
    else { const l = el("div"); l.append(el("div", "今日の目安", "m-note"), el("div", "実績が足りないため出していません", "m-mid")); r.append(l); }
    cc.append(r);
    if (c.target != null) { const bar = el("div", null, "m-bar"), f = el("i"); f.style.width = Math.min(100, c.done_today / c.target * 100) + "%"; bar.append(f); bar.style.margin = "8px 0 4px"; cc.append(bar); }
    const facts = [`期限切れ ${c.hints.overdue}件`, `今日まで ${c.hints.due_today}件`, `進行中 ${c.hints.in_progress}件`];
    if (c.sleep) facts.push(`昨夜の睡眠 ${Math.round(c.sleep.ratio * 100)}%`);
    cc.append(el("div", facts.join(" ・ "), "m-note"));
    const det = el("details", null, "m-how"); det.append(el("summary", "計算方法"), ...c.method.map((m) => el("div", "・" + m, "m-note")), el("div", c.caveat, "m-note")); cc.append(det);
  }
  kids.push(cc);

  // 要対応
  const ac = W.attentionCounts(W.scope(items, { exclude: TK.exclude, query: TK.q })), at = el("div", null, "m-attn" + (TK.attention ? " on" : ""));
  for (const [n, label, cls] of [[ac.overdue, "期限切れ", "bad"], [ac.dueSoon, "期限間近", "warn"], [ac.staleReview, "Review放置", "warn"]]) { const b = el("button", null, "m-attn-b " + cls + (n ? "" : " zero")); b.type = "button"; b.append(el("b", String(n)), el("span", label)); b.addEventListener("click", () => { TK.attention = !TK.attention; renderTasksPage(); }); at.append(b); }
  kids.push(at);
  if (TK.attention) kids.push(el("div", "要対応のみ表示中(もう一度タップで解除)", "m-note"));

  // 検索・カテゴリ
  const q = input({ type: "search", placeholder: "検索(語 / NOT語 / -語 / \"句\")", autocomplete: "off", value: TK.q }); q.className = "m-search"; q.setAttribute("aria-label", "検索");
  q.addEventListener("input", () => { TK.q = q.value; saveFilter(); const pos = q.selectionStart; renderTasksPage(); const n = $("m-tasks").querySelector(".m-search"); n.focus(); n.setSelectionRange(pos, pos); });
  kids.push(q);
  // カテゴリ絞り込み: 折りたたみ(普段は1行)。開くとプリセット + チェックボックス。PCと同じ仕様
  const det = el("details", null, "m-filter"); det.open = TK.filterOpen; det.addEventListener("toggle", () => { TK.filterOpen = det.open; });
  const hidN = items.filter((t) => !W.categoryVisible(t, TK.exclude)).length;
  det.append(el("summary", `カテゴリ: ${W.describeFilter(TK.exclude, S.categories)}` + (hidN ? `(${hidN}件非表示)` : "")));
  const apply = (ex) => { TK.exclude = ex; saveFilter(); renderTasksPage(); };
  const pre = el("div", null, "m-chips");
  for (const p of W.presets(S.categories)) pre.append(chipBtn(p.label, W.describeFilter(TK.exclude, S.categories) === p.label, () => apply(p.exclude)));
  const grid = el("div", null, "m-checks"); grid.setAttribute("aria-label", "表示するカテゴリ(⠿をドラッグで並び替え)");
  for (const k of W.orderKeys(S.categories.concat([W.NONE]), W.loadOrder(W.defaultStorage()))) {
    const item = el("div", null, "m-checkitem"); item.dataset.key = k;
    const grip = el("button", "⠿", "cat-grip"); grip.type = "button"; grip.setAttribute("aria-label", (k === W.NONE ? "未分類" : k) + "の位置を変更");
    const lab = el("label", null, "m-check"), cb = input({ type: "checkbox" }); cb.checked = !TK.exclude.includes(k); cb.addEventListener("change", () => apply(W.toggleCategory(TK.exclude, k)));
    if (k !== W.NONE) item.style.setProperty("--h", W.catHue(k)); lab.append(cb, el("span", k === W.NONE ? "未分類" : k)); item.append(grip, lab); grid.append(item);
  }
  WaniCatSort.attach(grid, (order) => { W.saveOrder(W.defaultStorage(), order); renderTasksPage(); });
  det.append(pre, grid, el("div", "検索: 空白区切りはAND。NOT 語 / -語 で除外、\"a b\" で句。例: 研究 -PR", "m-note"));
  kids.push(det);
  if (W.allHidden(TK.exclude, S.categories)) { const n = el("div", "すべてのカテゴリが非表示です。「カテゴリ」を開いて見たいカテゴリにチェックを入れてください(「すべて」で全表示)", "m-none-note"); n.setAttribute("role", "status"); kids.push(n); }

  // PC と同じ6列ボード(横スクロール + スナップ)。列の見出しに件数・In Progress の上限を出す
  const filtered = W.filterTasks(items, { exclude: TK.exclude, query: TK.q, attention: TK.attention }), cols = W.columns(filtered, S.statuses);
  const wip = W.wipSummary(items, S.rules, S.categories), board = el("div", null, "m-board"); board.id = "m-board";
  for (const col of cols) {
    const total = items.filter((t) => W.same(t.status, col.status)).length, box = el("section", null, "m-bcol"); box.dataset.status = col.status;
    const head = el("header", null, "m-bhead"), line = el("div"); line.append(el("b", col.status), " ", el("span", col.items.length === total ? String(total) : `${col.items.length}/${total}`, "m-bcount")); head.append(line, el("div", col.hint, "m-note"));
    if (W.same(col.status, "in progress")) { const w = el("div", null, "m-chips"); for (const x of wip) w.append(el("span", `${x.category || "未分類"} ${x.count}${x.limit != null ? "/" + x.limit : ""}${x.state === "over" ? " 超過" : x.state === "full" ? " 上限" : ""}`, "m-wip " + x.state)); head.append(w); }
    box.append(head);
    if (!col.items.length) box.append(el("div", W.isFiltered({ exclude: TK.exclude, query: TK.q, attention: TK.attention }) ? "該当なし" : "なし", "m-empty"));
    for (const t of col.items) box.append(taskCard(t));
    board.append(box);
  }
  kids.push(el("div", "カードを長押ししてドラッグすると列を移せます。タップで詳細。", "m-note"), board);
  const keepX = TK.boardX || 0;
  p.replaceChildren(...kids);
  board.scrollLeft = keepX;
  board.addEventListener("scroll", () => { TK.boardX = board.scrollLeft; }, { passive: true });
}

function taskCard(t) {
  const c = el("article", null, "m-task" + (t.urgent ? " urgent" : t.soon ? " soon" : "") + (t.staleReview ? " stale" : "")); c.dataset.id = t.item_id; c.tabIndex = 0; c.setAttribute("role", "button");
  const sub = [t.repoName ? t.repoName + (t.number ? " #" + t.number : "") : null, t.ageText || null].filter(Boolean).join(" ・ ");
  if (sub) c.append(el("div", sub, "m-tsub" + (t.staleReview ? " stale" : "")));
  c.append(el("div", t.title, "ttl"));
  { const bs = W.prBadges(t); if (bs.length) { const r = el("div", null, "m-prb-row prb-row"); for (const b of bs) r.append(el("span", b.text, "m-prb prb-" + b.cls)); c.append(r); } }
  const meta = el("div", null, "m-tmeta");
  const k = el("span", t.category || "未分類", "m-cat" + (t.category ? "" : " none")); if (t.category) k.style.setProperty("--h", W.catHue(t.category)); meta.append(k);
  if (t.dueInfo.kind !== "none") meta.append(el("span", t.dueInfo.kind === "later" ? "期限 " + t.dueInfo.md : `${t.dueInfo.label}(${t.dueInfo.md})`, "m-due " + t.dueInfo.kind));
  if (t.staleReview) meta.append(el("span", "放置 " + t.age + "日", "m-due overdue"));
  c.append(meta);
  c.addEventListener("click", () => openTaskDetail(t.item_id));
  attachLongPressDrag(c, t); return c;
}

// 長押しドラッグ: 350ms 動かさずに押し続けるとカードを持ち上げ、画面上部に出る「列ゾーン」へドロップして状態を変える。
// 長押し前に指が動いたら通常のスクロールとして扱う。持ち上げ後は touchmove を止めてページを動かさない。
const LONGPRESS_MS = 350, MOVE_TOL = 8;
function attachLongPressDrag(card, t) {
  let timer = null, sx = 0, sy = 0, drag = null;
  const cancelTimer = () => { if (timer) { clearTimeout(timer); timer = null; } };
  card.addEventListener("contextmenu", (e) => e.preventDefault());
  card.addEventListener("touchstart", (e) => {
    if (e.touches.length !== 1) return; const p = e.touches[0]; sx = p.clientX; sy = p.clientY; cancelTimer();
    timer = setTimeout(() => { timer = null; drag = beginDrag(card, t, sx, sy); }, LONGPRESS_MS);
  }, { passive: true });
  card.addEventListener("touchmove", (e) => {
    const p = e.touches[0];
    if (drag) { e.preventDefault(); drag.move(p.clientX, p.clientY); return; }
    if (Math.abs(p.clientX - sx) > MOVE_TOL || Math.abs(p.clientY - sy) > MOVE_TOL) cancelTimer();
  }, { passive: false });
  const end = (e, ok) => { cancelTimer(); if (drag) { if (e.cancelable) e.preventDefault(); const d = drag; drag = null; d.finish(ok); } };
  card.addEventListener("touchend", (e) => end(e, true), { passive: false });
  card.addEventListener("touchcancel", (e) => end(e, false), { passive: false });
}
function beginDrag(card, t, x, y) {
  if (navigator.vibrate) try { navigator.vibrate(15); } catch (e) {}
  const board = $("m-board"), cols = [...board.querySelectorAll(".m-bcol")];
  const rect = card.getBoundingClientRect(), ghost = card.cloneNode(true); ghost.classList.add("m-ghost");
  const gw = Math.min(rect.width, 240); ghost.style.width = gw + "px";
  const dx = Math.min(x - rect.left, gw / 2), dy = Math.min(y - rect.top, 14); // 指がカードの上端付近に来るようにする
  const place = (px, py) => { ghost.style.left = px - dx + "px"; ghost.style.top = py - dy + "px"; };
  place(x, y); document.body.append(ghost); card.classList.add("lifted"); document.body.classList.add("m-dragging");
  let px = x, py = y, over = null, raf = 0;
  const EDGE = 56, MAXV = 16;
  const speed = (d) => Math.ceil(MAXV * Math.min(1, (EDGE - d) / EDGE));  // 端に近いほど速い
  const highlight = () => {
    const bt = board.getBoundingClientRect(); let z = null;
    if (py >= bt.top - 8 && py <= bt.bottom + 8) z = cols.find((c) => { const r = c.getBoundingClientRect(); return px >= r.left && px <= r.right; }) || null;
    if (z && W.same(z.dataset.status, t.status)) z = null;
    if (z !== over) { if (over) over.classList.remove("over"); over = z; if (z) z.classList.add("over"); }
  };
  // 端部の自動スクロール: 左右は列ボード、上下はページ。指が動かなくても列が流れるので毎フレーム判定し直す
  const tick = () => {
    const vw = window.innerWidth, vh = window.innerHeight;
    if (px < EDGE) board.scrollLeft -= speed(px); else if (px > vw - EDGE) board.scrollLeft += speed(vw - px);
    if (py < EDGE + 30) window.scrollBy(0, -speed(Math.max(py - 30, 0))); else if (py > vh - EDGE - 60) window.scrollBy(0, speed(Math.max(vh - 60 - py, 0)));
    highlight(); raf = requestAnimationFrame(tick);
  };
  raf = requestAnimationFrame(tick);
  const move = (mx, my) => { px = mx; py = my; place(mx, my); highlight(); };
  const finish = (ok) => {
    cancelAnimationFrame(raf); highlight();
    const target = ok && over ? over.dataset.status : null;
    if (over) over.classList.remove("over");
    ghost.remove(); card.classList.remove("lifted"); document.body.classList.remove("m-dragging");
    if (target && !W.same(target, t.status)) moveTask(t, target);
  };
  highlight(); return { move, finish };
}

async function moveTask(t, to) {
  if (W.same(t.status, to)) return;
  let force = false;
  const loc = W.wouldExceed(TK.state.tasks, t, to, TK.state.rules);
  if (loc) { if (!(await confirmWipSheet(t, loc))) return; force = true; }
  let r = await postJson(`api/tasks/${encodeURIComponent(t.item_id)}/status`, { status: to, check_wip: true, force });
  if (r.status === 409 && r.json && r.json.detail && r.json.detail.code === "wip_limit") { if (!(await confirmWipSheet(t, r.json.detail))) return; r = await postJson(`api/tasks/${encodeURIComponent(t.item_id)}/status`, { status: to, check_wip: true, force: true }); }
  if (!r.ok) { TK.msg = null; TK.err = "状態を変更できませんでした: " + errOf(r); renderTasksPage(); return; }
  t.status = r.json.task.status; t.updated_at = new Date().toISOString(); TK.err = null; TK.msg = `「${t.title}」を ${t.status} にしました`; setTimeout(() => { if (TK.msg && TK.msg.includes(t.title)) { TK.msg = null; if (tab === "tasks") renderTasksPage(); } }, 4000);
  renderTasksPage(); loadTasksPage(true);
}
function confirmWipSheet(t, w) {
  return new Promise((resolve) => openSheet((sh) => {
    sh.append(el("div", "In Progress の上限を超えます", "sheet-title"), el("p", `「${w.category}」の In Progress は上限 ${w.limit} 件で、いま ${w.current} 件です。「${t.title}」を進めると ${w.current + 1} 件になります。`, "m-note"), el("p", "先に今ある In Progress を Review/Done にするか、後回しにすることをおすすめします。", "m-note"));
    const f = el("div", null, "m-form"), act = el("div", null, "actions"), no = el("button", "やめる", "m-btn"), go = el("button", "それでも進める", "m-btn ghost"); no.type = go.type = "button";
    const done = (v) => { closeSheet(); resolve(v); };
    no.addEventListener("click", () => done(false)); go.addEventListener("click", () => done(true)); act.append(no, go); f.append(act); sh.append(f);
    $("m-sheet-backdrop").addEventListener("click", function h(e) { if (e.target === $("m-sheet-backdrop")) { $("m-sheet-backdrop").removeEventListener("click", h); resolve(false); } }, { once: false });
  }));
}

// 詳細(ほぼ全画面のシート)。カテゴリ・期限はここで編集。状態はドラッグでのみ変える
function openTaskDetail(id) {
  const t0 = TK.state && TK.state.tasks.find((x) => x.item_id === id); if (!t0) return;
  const t = W.enrich(t0, new Date(), TK.state.rules);
  openSheet((sh) => {
    sh.classList.add("tall");
    sh.append(el("div", t.title, "sheet-title"));
    { const bs = W.prBadges(t); if (bs.length) { const r = el("div", null, "m-prb-row prb-row"); for (const b of bs) r.append(el("span", b.text, "m-prb prb-" + b.cls)); sh.append(r); } }
    sh.append(el("div", [t.repoName ? t.repoName + (t.number ? " #" + t.number : "") : "ドラフト", t.status].join(" ・ "), "m-note"));
    if (t.url) sh.append(Object.assign(el("a", "GitHubで開く ↗", "m-btn ghost m-link"), { href: t.url, target: "_blank", rel: "noopener" }));
    sh.append(el("div", "状態: " + t.status + "(カードを長押ししてドラッグで移動)", "m-note"));
    const upd = t.updated_at ? new Date(t.updated_at).toLocaleDateString("ja-JP") + (t.ageText ? "(" + t.ageText + ")" : "") : "—"; sh.append(el("div", "更新: " + upd, "m-note"));
    sh.append(el("div", "カテゴリ", "m-sec")); const cg = el("div", null, "m-chips");
    for (const cn of [null, ...TK.state.categories]) cg.append(chipBtn(cn || "未分類", (t.category || null) === cn, async () => { const r = await postJson(`api/tasks/${encodeURIComponent(t.item_id)}/category`, { category: cn }); closeSheet(); if (!r.ok) { TK.err = "カテゴリを変更できませんでした: " + errOf(r); } else { t0.category = cn; TK.err = null; } renderTasksPage(); loadTasksPage(true); }, cn ? W.catHue(cn) : null));
    sh.append(cg);
    sh.append(el("div", "期限", "m-sec")); const dr = el("div", null, "m-row"); dr.style.gap = "8px";
    const di = input({ type: "date", value: t.due || "" }); di.style.flex = "1"; di.setAttribute("aria-label", "期限");
    const setDue = async (v) => { const r = await postJson(`api/tasks/${encodeURIComponent(t.item_id)}/due`, { due: v || null }); closeSheet(); if (!r.ok) TK.err = "期限を変更できませんでした: " + errOf(r); else { t0.due = v || null; TK.err = null; } renderTasksPage(); loadTasksPage(true); };
    const sv = el("button", "保存", "m-btn"); sv.type = "button"; sv.addEventListener("click", () => setDue(di.value)); dr.append(di, sv); sh.append(dr);
    const qd = el("div", null, "m-chips"); for (const [lab, n] of [["今日", 0], ["明日", 1], ["+1週", 7]]) qd.append(chipBtn(lab, false, () => setDue(dayStr(n)))); if (t.due) qd.append(chipBtn("期限をクリア", false, () => setDue(null))); sh.append(qd);
    sh.append(el("div", "GitHub", "m-sec")); const gh = el("div"); sh.append(gh); window.WaniDetail.mount(gh, t0);
    const close = el("button", "とじる", "m-btn ghost"); close.type = "button"; close.style.marginTop = "14px"; close.style.width = "100%"; close.addEventListener("click", closeSheet); sh.append(close);
  });
}

// クイック追加: タイトル・カテゴリ・初期列・期限(最小入力)。ホームの「＋タスク」からも使う
async function openTaskAdd() {
  if (!TK.state) { try { TK.state = await api("api/state"); } catch (e) { toast("タスク情報を読めません: " + e.message); return; } }
  const S = TK.state;
  openSheet((sh) => {
    sh.append(el("div", "タスクを追加", "sheet-title"));
    const f = el("form", null, "m-form"), msg = el("div", null, "m-note");
    const title = input({ type: "text", maxlength: "200", placeholder: "例: モータドライバの発注", autocomplete: "off", required: "" });
    const cat = select([["", "未分類"], ...S.categories.map((c) => [c, c])], W.singleCategory(TK.exclude, S.categories) || "");
    const col = select(S.statuses.filter((s) => !W.same(s, "done")).map((s) => [s, s]), "Todo");
    const due = input({ type: "date" });
    const qd = el("div", null, "m-chips"); for (const [lab, n] of [["今日", 0], ["明日", 1], ["+1週", 7]]) qd.append(chipBtn(lab, false, () => { due.value = dayStr(n); }));
    const go = el("button", "追加する", "m-btn"), cancel = el("button", "やめる", "m-btn ghost"); cancel.type = "button"; cancel.addEventListener("click", closeSheet);
    const act = el("div", null, "actions"); act.append(go, cancel);
    f.append(field("タイトル", title), field("カテゴリ", cat), field("初期列", col), field("期限(任意)", due), qd, msg, act);
    f.addEventListener("submit", async (e) => {
      e.preventDefault(); const t = title.value.trim(); if (!t) { msg.textContent = "タイトルを入力してください"; return; }
      go.disabled = true; msg.textContent = "追加中…";
      const r = await postJson("api/tasks", { title: t, category: cat.value || null, status: col.value, due: due.value || null });
      if (!r.ok) { msg.textContent = "失敗: " + errOf(r); go.disabled = false; return; }
      closeSheet(); toast(`「${r.json.task.title}」を ${r.json.task.status} に追加しました` + (r.json.warnings && r.json.warnings.length ? "(一部未設定)" : ""));
      TK.col = r.json.task.status; if (tab === "tasks") loadTasksPage(true); else { fetchInto("state", "api/state").then(() => tab === "home" && renderHome()); TK.state = null; }
    });
    sh.append(f); setTimeout(() => title.focus(), 50);
  });
}
$("m-fab").addEventListener("click", () => openTaskAdd());
// 既存の ぼうけん/リスト/マップ から戻る導線(既存ファイルは変更せず、ここで差し込む)
(() => { const back = el("button", "← タスクボードへ戻る", "m-back"); back.type = "button"; back.addEventListener("click", () => setTab("tasks")); const app = $("tasks-app"); app.insertBefore(back, app.firstChild); })();

// ======================================================= 起動
(() => {
  // 起動時はホームから。ただし ?mode=(ぼうけん等の既存の直接指定)や ?tab= があればそれに従う(既存の導線を壊さない)
  const sp = new URLSearchParams(location.search);
  setTab(sp.get("tab") || (sp.has("mode") ? "game" : "home"));
})();
