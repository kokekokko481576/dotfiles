// 安全な Markdown 描画(GitHub の issue/コメント表示用の簡易版)。
// 方針: 入力を一度 AST にし、DOM は createElement/textContent だけで組み立てる(innerHTML は使わない)ので、
// 本文中の <script> や onerror= などは「文字」として表示されるだけで実行されない。
// リンクは http/https のみ許可(javascript: などは文字として表示)。画像は読み込まず、リンクとして出す。
// ブラウザでは window.WaniMd、Node(テスト)では module.exports。
(function (root) {
  "use strict";

  const safeUrl = (u) => (/^https?:\/\/[^\s]+$/i.test(u || "") ? u : null);

  // ---- インライン ----
  const INLINE = new RegExp([
    "(`+)([\\s\\S]*?[^`])\\1(?!`)",                       // 1,2: code
    "(!?)\\[([^\\]\\n]*)\\]\\(\\s*([^)\\s]+)(?:\\s+\"[^\"]*\")?\\s*\\)", // 3,4,5: [text](url) / ![alt](url)
    "(https?:\\/\\/[^\\s<>()\\[\\]]*[^\\s<>()\\[\\].,;:!?'\"])", // 6: autolink
    "\\*\\*([^*\\n]+)\\*\\*",                              // 7: bold
    "__([^_\\n]+)__",                                      // 8: bold
    "~~([^~\\n]+)~~",                                      // 9: strike
    "(?<![\\w*])\\*([^*\\n]+)\\*(?!\\*)",                  // 10: italic
    "(?<![\\w_])_([^_\\n]+)_(?![\\w_])",                   // 11: italic
    "(?<![\\w@])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)", // 12: mention
    "(?<![\\w&/])((?:[\\w.-]+\\/[\\w.-]+)?)#(\\d+)\\b",    // 13,14: #123 / owner/repo#123
    "\\n",                                                  // (no group) 改行
  ].join("|"), "g");

  function inline(text, opts) {
    const out = [], repo = (opts && opts.repo) || ""; let last = 0, m;
    const re = new RegExp(INLINE.source, "g"); // 再帰呼び出しで lastIndex が壊れないよう呼び出しごとに作る
    const push = (n) => out.push(n);
    while ((m = re.exec(text))) {
      if (m.index > last) push({ t: "text", v: text.slice(last, m.index) });
      last = m.index + m[0].length;
      if (m[0] === "\n") push({ t: "br" });
      else if (m[1]) push({ t: "code", v: m[2].replace(/^ (.*) $/, "$1") });
      else if (m[5] !== undefined) {
        const url = safeUrl(m[5]);
        if (m[3] === "!") push(url ? { t: "link", href: url, c: [{ t: "text", v: "🖼 " + (m[4] || "画像") }] } : { t: "text", v: m[0] });
        else if (url) push({ t: "link", href: url, c: inline(m[4] || url, opts) });
        else push({ t: "text", v: m[0] });
      } else if (m[6]) push({ t: "link", href: m[6], c: [{ t: "text", v: m[6] }] });
      else if (m[7] || m[8]) push({ t: "strong", c: inline(m[7] || m[8], opts) });
      else if (m[9]) push({ t: "del", c: inline(m[9], opts) });
      else if (m[10] || m[11]) push({ t: "em", c: inline(m[10] || m[11], opts) });
      else if (m[12]) push({ t: "mention", v: "@" + m[12], href: "https://github.com/" + m[12] });
      else if (m[14]) { const r = m[13] || repo; push({ t: "ref", v: m[0], href: r ? `https://github.com/${r}/issues/${m[14]}` : null }); }
      else push({ t: "text", v: m[0] });
    }
    if (last < text.length) push({ t: "text", v: text.slice(last) });
    return out;
  }

  // ---- ブロック ----
  const LIST = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
  const isTableSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l || "") && (l || "").includes("-");
  const cells = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());

  function parse(src, opts) {
    const text = String(src || "").replace(/\r\n?/g, "\n").replace(/<!--[\s\S]*?-->/g, "").replace(/<br\s*\/?>/gi, "\n");
    const lines = text.split("\n"), blocks = []; let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      let m;
      if ((m = /^\s*(`{3,}|~{3,})\s*([\w+-]*)\s*$/.exec(line))) {
        const fence = m[1], buf = []; i++;
        while (i < lines.length && !lines[i].trim().startsWith(fence)) buf.push(lines[i++]);
        i++; blocks.push({ t: "codeblock", lang: m[2], v: buf.join("\n") }); continue;
      }
      if ((m = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line))) { blocks.push({ t: "h", n: m[1].length, c: inline(m[2], opts) }); i++; continue; }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { blocks.push({ t: "hr" }); i++; continue; }
      if (/^\s*>/.test(line)) {
        const buf = []; while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
        blocks.push({ t: "quote", c: parse(buf.join("\n"), opts) }); continue;
      }
      if (line.includes("|") && isTableSep(lines[i + 1])) {
        const head = cells(line), rows = []; i += 2;
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(cells(lines[i++]).map((c) => inline(c, opts)));
        blocks.push({ t: "table", head: head.map((c) => inline(c, opts)), rows }); continue;
      }
      if (LIST.test(line)) {
        const items = [], ordered = /^\s*\d/.test(line); const baseIndent = LIST.exec(line)[1].length;
        while (i < lines.length && (m = LIST.exec(lines[i])) && m[1].length >= baseIndent - 1) {
          const depth = m[1].length > baseIndent + 1 ? 1 : 0; let body = m[3], task = null;
          const tk = /^\[([ xX])\]\s+(.*)$/.exec(body); if (tk) { task = tk[1] !== " "; body = tk[2]; }
          items.push({ depth, task, c: inline(body, opts) }); i++;
        }
        blocks.push({ t: "list", ordered, items }); continue;
      }
      const buf = [];
      while (i < lines.length && lines[i].trim() && !/^\s*(`{3,}|~{3,}|#{1,6}\s|>)/.test(lines[i]) && !(buf.length && LIST.test(lines[i]))) buf.push(lines[i++]);
      if (!buf.length) { buf.push(lines[i++]); }
      blocks.push({ t: "p", c: inline(buf.join("\n"), opts) });
    }
    return blocks;
  }

  // ---- DOM(textContent のみ) ----
  function toDom(nodes, doc, opts) {
    const frag = doc.createDocumentFragment();
    const mk = (tag, cls) => { const e = doc.createElement(tag); if (cls) e.className = cls; return e; };
    const inl = (list, parent) => {
      for (const n of list) {
        let e;
        switch (n.t) {
          case "text": parent.append(doc.createTextNode(n.v)); continue;
          case "br": parent.append(mk("br")); continue;
          case "code": e = mk("code"); e.textContent = n.v; break;
          case "strong": e = mk("strong"); inl(n.c, e); break;
          case "em": e = mk("em"); inl(n.c, e); break;
          case "del": e = mk("del"); inl(n.c, e); break;
          case "link": e = mk("a"); e.href = n.href; e.target = "_blank"; e.rel = "noopener noreferrer nofollow"; inl(n.c, e); break;
          case "mention": e = mk("a", "md-mention"); e.textContent = n.v; e.href = n.href; e.target = "_blank"; e.rel = "noopener noreferrer nofollow"; break;
          case "ref": if (n.href) { e = mk("a", "md-ref"); e.href = n.href; e.target = "_blank"; e.rel = "noopener noreferrer nofollow"; } else e = mk("span", "md-ref"); e.textContent = n.v; break;
          default: continue;
        }
        parent.append(e);
      }
    };
    const blk = (list, parent) => {
      for (const b of list) {
        let e;
        if (b.t === "p") { e = mk("p"); inl(b.c, e); }
        else if (b.t === "h") { e = mk("h" + Math.min(b.n + 2, 6), "md-h"); inl(b.c, e); }
        else if (b.t === "hr") e = mk("hr");
        else if (b.t === "codeblock") { e = mk("pre"); const c = mk("code"); c.textContent = b.v; e.append(c); }
        else if (b.t === "quote") { e = mk("blockquote"); blk(b.c, e); }
        else if (b.t === "list") {
          e = mk(b.ordered ? "ol" : "ul"); let sub = null;
          for (const it of b.items) {
            const li = mk("li", it.task == null ? "" : "md-task");
            if (it.task != null) { const cb = mk("input"); cb.type = "checkbox"; cb.disabled = true; cb.checked = it.task; li.append(cb, doc.createTextNode(" ")); }
            inl(it.c, li);
            if (it.depth) { if (!sub) { sub = mk(b.ordered ? "ol" : "ul"); e.lastElementChild ? e.lastElementChild.append(sub) : e.append(sub); } sub.append(li); } else { sub = null; e.append(li); }
          }
        } else if (b.t === "table") {
          e = mk("table"); const th = mk("thead"), tr = mk("tr");
          for (const c of b.head) { const x = mk("th"); inl(c, x); tr.append(x); } th.append(tr); e.append(th);
          const tb = mk("tbody"); for (const r of b.rows) { const t2 = mk("tr"); for (const c of r) { const x = mk("td"); inl(c, x); t2.append(x); } tb.append(t2); } e.append(tb);
        } else continue;
        parent.append(e);
      }
    };
    blk(nodes, frag); return frag;
  }

  function render(text, doc, opts) {
    const wrap = doc.createElement("div"); wrap.className = "md";
    wrap.append(toDom(parse(text, opts), doc, opts)); return wrap;
  }

  const api = { parse, inline, toDom, render, safeUrl };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.WaniMd = api;
})(typeof window !== "undefined" ? window : globalThis);
