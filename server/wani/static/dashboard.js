// 自宅サーバーのタッチディスプレイ用ダッシュボード。waniの既存APIを読むだけ(書き込みなし)。
// 表示制御(消灯・減光)はホスト側の wani-display(127.0.0.1:8095)に任せ、ここでは状態の表示とタッチ操作だけを行う。
(() => {
  "use strict";
  const DISPLAY_URL = "http://127.0.0.1:8095";
  const REFRESH_MS = 60_000, STATUS_MS = 10_000;
  const $ = (id) => document.getElementById(id);
  const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
  const yen = (n) => (n < 0 ? "-" : "") + "¥" + Math.abs(Math.round(n)).toLocaleString("ja-JP");
  const hm = (min) => `${Math.floor(min / 60)}時間${String(Math.round(min % 60)).padStart(2, "0")}分`;
  const pad = (n) => String(n).padStart(2, "0");
  const WD = ["日", "月", "火", "水", "木", "金", "土"];
  async function get(path) { const r = await fetch(path, { cache: "no-store" }); if (!r.ok) throw new Error(path + " " + r.status); return r.json(); }
  const tile = (id, title, sub) => { const t = $(id), h = el("h2", title); if (sub) h.append(el("small", sub)); t.replaceChildren(h); return t; };
  const failed = (id, title) => { const t = tile(id, title); t.append(el("div", "取得できません(次の更新で再試行)", "sub warn")); };
  const todayStr = (d = new Date()) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

  // ---- 時計
  function tickClock() {
    const d = new Date(), t = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
    $("d-time").textContent = t; $("d-night-time").textContent = t;
    $("d-date").textContent = `${d.getMonth() + 1}月${d.getDate()}日(${WD[d.getDay()]})`;
  }

  // ---- タスク
  function renderTasks(s) {
    const t = tile("t-tasks", "タスク", s.mock ? "モックデータ" : null), today = todayStr();
    const open = s.tasks.filter((x) => !x.closed && !/^done$/i.test(x.status || "")), doing = open.filter((x) => /in progress|review/i.test(x.status || ""));
    const over = open.filter((x) => x.due && x.due < today), dueToday = open.filter((x) => x.due === today);
    const row = el("div", null, "row"); row.append(el("span", `未完了 ${open.length}`, "big"), el("span", `進行中 ${doing.length}`, "sub"));
    t.append(row);
    const chips = el("div"); if (over.length) chips.append(el("span", `期限切れ ${over.length}件`, "chip bad")); if (dueToday.length) chips.append(el("span", `今日が期限 ${dueToday.length}件`, "chip warn")); if (s.progress) chips.append(el("span", `今日の完了 ${s.mood ? s.mood.today_done : 0}件`, "chip"));
    t.append(chips);
    const pick = [...over, ...dueToday, ...doing.filter((x) => !over.includes(x) && !dueToday.includes(x))].slice(0, 5), ul = el("ul", null, "d-list");
    for (const x of pick) { const li = el("li"); li.append(el("span", x.title), el("span", x.due ? x.due.slice(5) : (x.status || ""), "a " + (x.due && x.due < today ? "neg" : "muted"))); ul.append(li); }
    if (!pick.length) ul.append(el("li", "今日の対応が必要なタスクはありません", "muted")); t.append(ul);
  }

  // ---- お金
  function renderMoney(cons, fc) {
    const t = tile("t-money", "お金", cons.today);
    const row = el("div", null, "row"), b = el("span", yen(cons.conservative_total), "big" + (cons.conservative_total < 0 ? " neg" : "")); row.append(b, el("span", `実残高 ${yen(cons.actual_total)}`, "sub")); t.append(row);
    t.append(el("div", "確定支出控除後の残高", "sub"));
    const mb = fc.min_balance; if (mb) { const c = el("div", `最低予測 ${yen(mb.total)}(${mb.date.slice(5)})`, "sub" + (mb.total < 0 ? " neg" : "")); t.append(c); }
    if (fc.first_negative_date) t.append(el("div", `残高がマイナスになる予測: ${fc.first_negative_date.slice(5)}`, "chip bad"));
    const ul = el("ul", null, "d-list");
    for (const e of fc.events.slice(0, 4)) { const li = el("li"); li.append(el("span", `${e.date.slice(5)} ${e.title}`), el("span", (e.delta_total >= 0 ? "+" : "-") + yen(Math.abs(e.delta_total)).replace("-", ""), "a " + (e.delta_total < 0 ? "neg" : "ok"))); ul.append(li); }
    t.append(ul);
  }

  // ---- 睡眠
  function renderSleep(s) {
    const t = tile("t-sleep", "睡眠", s.as_of);
    const ln = s.last_night; if (!s.available || !ln) { t.append(el("div", "睡眠データはまだありません", "sub")); return; }
    t.append(el("span", hm(ln.total_sleep_min), "big"));
    t.append(el("div", `${ln.bed_time} → ${ln.wake_time}`, "sub"));
    const debt = ln.sleep_debt_min; t.append(el("div", debt > 0 ? `睡眠負債 ${hm(debt)}` : `目標(${hm(s.need_sleep_min)})を達成`, "sub " + (debt > 0 ? "warn" : "ok")));
    const w = s.stats && s.stats["7d"]; if (w && !w.insufficient_data) t.append(el("div", `直近7日の平均 ${hm(w.total_sleep_min.mean)} ・就寝(中央値) ${w.bed_time.median}`, "sub"));
    if (s.target_wake) t.append(el("div", `目標の起床 ${s.target_wake}`, "sub"));
  }

  // ---- 活動
  function renderActivity(a) {
    const t = tile("t-activity", "活動", a.as_of);
    if (!a.available) { t.append(el("div", "活動データはまだありません", "sub")); return; }
    const days = a.days || [], today = days.find((d) => d.date === a.as_of) || {}, last = [...days].reverse().find((d) => d.steps != null) || {};
    const d = today.steps != null ? today : last, goal = a.step_goal || 8000, steps = d.steps || 0;
    t.append(el("span", `${steps.toLocaleString("ja-JP")}歩`, "big"));
    t.append(el("div", d.date === a.as_of ? `目標 ${goal.toLocaleString("ja-JP")}歩` : `${d.date ? d.date.slice(5) : "-"} の実績(今日はまだ未受信) ・目標 ${goal.toLocaleString("ja-JP")}歩`, "sub"));
    const bar = el("div", null, "bar"), i = el("i"); i.style.width = Math.min(100, Math.round((steps / goal) * 100)) + "%"; bar.append(i); t.append(bar);
    const row = el("div", null, "row"); if (d.kcal != null) row.append(el("span", `${d.kcal} kcal`, "sub")); if (d.meters != null) row.append(el("span", `${(d.meters / 1000).toFixed(1)} km`, "sub")); t.append(row);
    if (days.length) { const spark = el("div", days.slice(-7).map((x) => (x.steps == null ? "・" : Math.round(x.steps / 1000) + "k")).join("  "), "sub"); t.append(spark); }
  }

  let lastOk = 0;
  async function refresh() {
    const jobs = [
      ["t-tasks", "タスク", get("api/state").then(renderTasks)],
      ["t-money", "お金", Promise.all([get("api/money/conservative"), get("api/money/forecast")]).then(([c, f]) => renderMoney(c, f))],
      ["t-sleep", "睡眠", get("api/sleep/summary").then(renderSleep)],
      ["t-activity", "活動", get("api/activity/summary").then(renderActivity)],
    ];
    let ng = 0;
    await Promise.all(jobs.map(([id, title, p]) => p.catch(() => { ng++; if (!$(id).firstChild) failed(id, title); })));
    if (ng < jobs.length) lastOk = Date.now();
    const st = $("d-status"), age = Math.round((Date.now() - lastOk) / 60000);
    st.className = "d-status" + (ng === jobs.length ? " bad" : ""); st.textContent = ng === jobs.length ? "waniに接続できません(再試行中)" : `更新 ${todayStr().slice(5)} ${new Date().toTimeString().slice(0, 5)}${ng ? "(一部取得できません)" : ""}`;
    void age;
  }

  // ---- 表示制御(ホスト側 wani-display)。到達できなければ操作部を隠すだけで、ダッシュボード表示には影響しない
  async function dcall(path, method = "GET", body) {
    const r = await fetch(DISPLAY_URL + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    if (!r.ok) throw new Error("display " + r.status); return r.json();
  }
  const LABEL = { on: "点灯中", dim: "減光中", off: "消灯中" };
  async function pollDisplay() {
    try {
      const s = await dcall("/status");
      $("d-ctl").hidden = false;
      $("d-ctl-label").textContent = `画面: ${LABEL[s.state] || s.state}${s.mode === "auto" ? "(自動)" : "(手動)"}${s.wake_until ? "・一時表示中" : ""}`;
      for (const b of document.querySelectorAll("#d-ctl button")) b.classList.toggle("on", b.dataset.mode === s.mode);
      $("d-night").hidden = !(s.state === "dim" || s.state === "off");
    } catch { $("d-ctl").hidden = true; $("d-night").hidden = true; }
  }
  for (const b of document.querySelectorAll("#d-ctl button")) b.addEventListener("click", async () => { try { await dcall("/mode", "POST", { mode: b.dataset.mode }); } catch {} pollDisplay(); });
  const wake = async () => { try { await dcall("/wake", "POST", {}); } catch {} $("d-night").hidden = true; pollDisplay(); };
  $("d-night").addEventListener("pointerdown", wake);
  $("d-night").addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") wake(); });
  // 昼間に画面をさわったときも、一時復帰の延長(消灯前のカウントを延ばす)として扱う
  document.addEventListener("pointerdown", () => { if ($("d-night").hidden && !$("d-ctl").hidden) dcall("/touch", "POST", {}).catch(() => {}); }, { passive: true });

  tickClock(); setInterval(tickClock, 10_000);
  refresh(); setInterval(refresh, REFRESH_MS);
  pollDisplay(); setInterval(pollDisplay, STATUS_MS);
})();
