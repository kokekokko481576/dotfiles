// タスク詳細の「GitHub の情報」部分(PC のドロワーとスマホのシートで共有)。閲覧専用。
// 本文・コメント・参照(他 issue/PR からの言及)・関連コミット・クローズに使われたコミット/PR を時系列で出す。
// 取得は GET api/tasks/{id}/detail。失敗してもボード操作は止めず、理由と再試行ボタンだけ出す。
(function (root) {
  "use strict";
  const CLIENT_TTL = 60 * 1000;
  const cache = new Map(); // item_id -> {at, data}

  const mk = (doc, tag, text, cls) => { const e = doc.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
  const fmt = (iso) => { if (!iso) return ""; const d = new Date(iso); return isNaN(d) ? "" : `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
  const link = (doc, text, href, cls) => { const a = mk(doc, "a", text, cls); if (/^https?:\/\//i.test(href || "")) { a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer"; } return a; };
  const hexOk = (c) => /^[0-9a-f]{6}$/i.test(c || "");

  async function fetchDetail(id, params) {
    const q = new URLSearchParams(params || {}).toString();
    const res = await fetch(`api/tasks/${encodeURIComponent(id)}/detail` + (q ? "?" + q : ""));
    let j = null; try { j = await res.json(); } catch (e) {}
    if (!res.ok) throw new Error((j && typeof j.detail === "string" && j.detail) || "HTTP " + res.status);
    return j;
  }

  function stateBadge(doc, d) {
    const label = { open: "Open", closed: "Closed", merged: "Merged", draft: "ドラフト" }[d.state] || d.state;
    return mk(doc, "span", label, "gh-state gh-" + d.state);
  }

  function eventRow(doc, e, repo) {
    const r = e.ref, row = mk(doc, "div", null, "gh-ev gh-ev-" + e.kind), actor = e.actor ? "@" + e.actor : "";
    const icon = { referenced_by: "🔗", commit: "💾", pr_commit: "💾", closed: "✅", reopened: "♻️", mentioned: "＠", connected: "🔗" }[e.kind] || "•";
    row.append(mk(doc, "span", icon, "gh-ev-i"));
    const body = mk(doc, "span", null, "gh-ev-t");
    const refEl = () => {
      if (!r) return null;
      if (r.type === "commit") return [link(doc, r.oid || "commit", r.url, "gh-sha"), " ", r.title || "", r.repo && r.repo !== repo ? ` (${r.repo})` : ""];
      return [link(doc, `${r.repo && r.repo !== repo ? r.repo : ""}#${r.number}`, r.url, "gh-refnum"), " ", r.title || "", r.state ? ` [${r.merged ? "merged" : r.state}]` : ""];
    };
    const put = (...xs) => { for (const x of xs) if (x != null && x !== "") body.append(typeof x === "string" ? doc.createTextNode(x) : x); };
    const tail = refEl() || [];
    if (e.kind === "referenced_by") put(actor ? actor + " が" : "", r && r.type === "pr" ? " PR " : " issue ", ...tail, " から参照されています");
    else if (e.kind === "commit") put(actor ? actor + " が" : "", " コミットで参照: ", ...tail);
    else if (e.kind === "pr_commit") put("PRのコミット: ", ...tail);
    else if (e.kind === "closed") put(actor ? actor + " が" : "", " クローズ", r ? (r.type === "commit" ? " (コミット " : " (PR ") : "", ...(r ? tail : []), r ? ")" : "");
    else if (e.kind === "reopened") put(actor ? actor + " が" : "", " 再オープン");
    else if (e.kind === "mentioned") put(actor ? actor + " がメンションされました" : "メンションされました");
    else if (e.kind === "connected") put(actor ? actor + " が" : "", " 関連づけ: ", ...tail);
    row.append(body, mk(doc, "span", fmt(e.at), "gh-time")); return row;
  }

  function commentBox(doc, who, at, url, bodyText, repo, cls) {
    const box = mk(doc, "div", null, "gh-cm " + (cls || "")), h = mk(doc, "div", null, "gh-cm-h");
    h.append(mk(doc, "b", who ? "@" + who : "(不明)"), mk(doc, "span", fmt(at), "gh-time"));
    if (url) h.append(link(doc, "↗", url, "gh-open"));
    box.append(h);
    const md = root.WaniMd.render(bodyText || "", doc, { repo }); if (!bodyText) md.classList.add("gh-none"), md.textContent = "(本文なし)";
    box.append(md); return box;
  }

  // container に詳細を描画する。task はボードの項目(取得前に出せる最低限の情報用)
  function mount(container, task, opts) {
    const doc = container.ownerDocument, id = task.item_id;
    let data = null, comments = [], events = [], cc = null, tc = null, hasMoreC = false, hasMoreT = false, busy = false;
    container.classList.add("gh-pane");
    const draw = () => {
      const kids = [];
      if (!data) { container.replaceChildren(mk(doc, "div", "GitHubの情報を読み込み中…", "gh-note")); return; }
      const meta = mk(doc, "div", null, "gh-meta");
      meta.append(stateBadge(doc, data));
      if (data.author && data.author.login) meta.append(mk(doc, "span", `@${data.author.login} が ${fmt(data.created_at)} に作成`, "gh-sub"));
      kids.push(meta);
      const facts = mk(doc, "div", null, "gh-facts");
      facts.append(mk(doc, "span", "更新 " + fmt(data.updated_at), "gh-sub"));
      if (data.closed_at) facts.append(mk(doc, "span", "クローズ " + fmt(data.closed_at), "gh-sub"));
      if (data.assignees && data.assignees.length) facts.append(mk(doc, "span", "担当 " + data.assignees.map((a) => "@" + a).join(", "), "gh-sub"));
      kids.push(facts);
      if (data.labels && data.labels.length) { const l = mk(doc, "div", null, "gh-labels"); for (const x of data.labels) { const s = mk(doc, "span", x.name, "gh-label"); if (hexOk(x.color)) s.style.setProperty("--lc", "#" + x.color); l.append(s); } kids.push(l); }
      kids.push(commentBox(doc, data.author && data.author.login, data.created_at, data.url, data.body, data.repo, "gh-main"));
      // 参照・関連コミットの要約(上にまとめて見えるようにする)
      const refs = events.filter((e) => ["referenced_by", "commit", "pr_commit", "connected"].includes(e.kind));
      if (refs.length) { const s = mk(doc, "details", null, "gh-refs"); s.open = true; s.append(mk(doc, "summary", `関連(参照・コミット・PR) ${refs.length}件`)); for (const e of refs) s.append(eventRow(doc, e, data.repo)); kids.push(s); }
      // 時系列(コメント + イベント)
      const tl = [...comments.map((c) => ({ at: c.created_at, c })), ...events.map((e) => ({ at: e.at, e }))].sort((a, b) => (a.at || "").localeCompare(b.at || ""));
      kids.push(mk(doc, "div", `コメント ${data.comments.total}件 / 関連イベント ${data.timeline.total}件`, "gh-h"));
      if (!tl.length) kids.push(mk(doc, "div", "コメントや関連イベントはまだありません", "gh-note"));
      for (const x of tl) kids.push(x.c ? commentBox(doc, x.c.author, x.c.created_at, x.c.url, x.c.body, data.repo) : eventRow(doc, x.e, data.repo));
      const more = (label, onClick) => { const b = mk(doc, "button", label, "gh-btn"); b.type = "button"; b.disabled = busy; b.addEventListener("click", onClick); return b; };
      if (hasMoreC) kids.push(more(`コメントをさらに読み込む(残り ${Math.max(data.comments.total - comments.length, 0)}件)`, () => loadMore("comments")));
      if (hasMoreT) kids.push(more("関連イベントをさらに読み込む", () => loadMore("timeline")));
      const foot = mk(doc, "div", null, "gh-foot"); foot.append(more("再読み込み", () => load(true)));
      if (data.url) foot.append(link(doc, "GitHubで開く(コメントの投稿はGitHubで) ↗", data.url, "gh-open"));
      kids.push(foot);
      container.replaceChildren(...kids);
    };
    const fail = (e) => {
      const box = mk(doc, "div", null, "gh-err"); box.append(mk(doc, "div", "GitHubの詳細を取得できませんでした: " + e.message));
      const b = mk(doc, "button", "再試行", "gh-btn"); b.type = "button"; b.addEventListener("click", () => load(true)); box.append(b);
      const parts = [box]; if (task.body) { parts.push(mk(doc, "div", "ボードに保存済みの本文(先頭部分):", "gh-note")); parts.push(root.WaniMd.render(task.body, doc, { repo: task.repo })); }
      container.replaceChildren(...parts);
    };
    const apply = (d, append) => {
      data = d; if (!append) { comments = d.comments.items.slice(); events = d.timeline.items.slice(); }
      cc = d.comments.cursor; tc = d.timeline.cursor; hasMoreC = d.comments.has_more; hasMoreT = d.timeline.has_more;
    };
    async function load(fresh) {
      if (!fresh) { const h = cache.get(id); if (h && Date.now() - h.at < CLIENT_TTL) { apply(h.data); draw(); return; } }
      data = null; draw();
      try { const d = await fetchDetail(id, fresh ? { fresh: 1 } : {}); cache.set(id, { at: Date.now(), data: d }); apply(d); draw(); }
      catch (e) { fail(e); }
    }
    async function loadMore(which) {
      if (busy) return; busy = true; draw();
      try {
        const d = await fetchDetail(id, which === "comments" ? { comments_after: cc } : { timeline_after: tc });
        if (which === "comments") { comments = comments.concat(d.comments.items); cc = d.comments.cursor; hasMoreC = d.comments.has_more; }
        else { events = events.concat(d.timeline.items); tc = d.timeline.cursor; hasMoreT = d.timeline.has_more; }
      } catch (e) { container.append(mk(doc, "div", "続きを取得できませんでした: " + e.message, "gh-err")); }
      busy = false; draw();
    }
    load(false);
    return { reload: () => load(true) };
  }

  const api = { mount, fmt };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.WaniDetail = api;
})(typeof window !== "undefined" ? window : globalThis);
