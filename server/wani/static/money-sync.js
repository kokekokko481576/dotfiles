// 口座連携のUI(PC・スマホ共通)。ADR 0016。
// - 口座ごとの同期状態カード(残高基準日・最終同期・再認証が必要そう・確認待ち)
// - CSV取り込み(アップロード → 文字コード/区切り/ヘッダー/列対応のプレビュー → 件数・期間・合計・重複候補 → 取り込み)
// 認証情報は扱わない。ファイルの内容はサーバーへ送るだけで、ブラウザのストレージには保存しない。
(function () {
  "use strict";
  const W = {};
  const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
  const yen = (n) => (n < 0 ? "−" : "") + "¥" + Math.abs(n).toLocaleString("ja-JP");
  const hm = (iso) => (iso ? iso.replace("T", " ").slice(5, 16) : "—");
  const KIND = { bank: "銀行", card: "カード", cash: "現金", other: "その他" };

  async function call(path, body) {
    const r = await fetch(path, body === undefined ? undefined : { method: "POST", headers: { "Content-Type": "application/json", "X-Wani-Actor": "ui" }, body: JSON.stringify(body) });
    let j = null; try { j = await r.json(); } catch (e) { /* 本文なし */ }
    if (!r.ok) throw new Error((j && (typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail))) || ("HTTP " + r.status));
    return j;
  }
  W.fetchSources = () => call("api/money/sources");

  // ---- 鮮度: 古い/再認証が必要そうな口座を、最新として扱わないために目立たせる
  W.attentionText = (d) => (d && d.needs_attention ? "最新として扱えない口座があります — " + d.summary.join(" / ") : "");
  W.basisLine = (d) => {
    const xs = (d ? d.accounts : []).filter((a) => a.kind !== "card" && a.snapshot_as_of);
    return xs.length ? "残高の基準日: " + xs.map((a) => `${a.name} ${a.snapshot_as_of.slice(5).replace("-", "/")}`).join(" / ") : "";
  };

  W.sourcesCard = (d, mobile) => {
    const box = el("div", null, "ms-box" + (mobile ? " ms-mobile" : ""));
    box.append(el("h3", "口座ごとの同期状態"));
    if (!d || !d.accounts.length) { box.append(el("div", "口座がまだありません(マネーフォワード同期かCSV取り込み、または手入力で作成されます)。", "ms-note")); }
    else {
      if (d.needs_attention) box.append(el("div", W.attentionText(d), "ms-alert"));
      for (const a of d.accounts) {
        const row = el("div", null, "ms-acct");
        const head = el("div", null, "ms-head"); head.append(el("b", a.name), el("span", KIND[a.kind] || a.kind, "ms-tag"));
        if (a.reauth_suspected) head.append(el("span", "再認証が必要そう", "ms-tag bad"));
        if (a.stale) head.append(el("span", "同期が古い", "ms-tag bad"));
        if (a.review_count) head.append(el("span", `確認待ち ${a.review_count}件`, "ms-tag warn"));
        row.append(head);
        if (a.kind !== "card") row.append(el("div", a.snapshot_as_of ? `残高の基準日 ${a.snapshot_as_of}(${a.snapshot_age_days}日前・${a.snapshot_source || "—"})` : "残高スナップショットなし", "ms-line"));
        for (const l of a.links) row.append(el("div", `同期元 ${l.source}: 最終同期 ${hm(l.last_success_at)} / 取得元の更新 ${hm(l.source_updated_at)}` + (l.last_error ? ` / ${l.last_error}` : ""), "ms-line" + (l.stale || l.reauth_suspected ? " bad" : "")));
        if (!a.links.length) row.append(el("div", "同期元なし(手入力・CSVのみ)", "ms-line"));
        if (a.ignored_count) row.append(el("div", `残高に影響させない明細(カード引落・振替・返金) ${a.ignored_count}件`, "ms-line"));
        box.append(row);
      }
    }
    const s = d && d.sync && d.sync.moneyforward;
    box.append(el("div", `マネーフォワード同期: 最終成功 ${hm(s && s.last_success_at)}` + (s && s.last_error ? ` / 直近の失敗: ${s.last_error}` : ""), "ms-line"));
    box.append(el("div", `Muse向け同期URL: ${location.origin}${location.pathname.replace(/[^/]*$/, "")}api/money/ingest/moneyforward (POST)`, "ms-note"));
    return box;
  };

  // ---- CSV取り込み
  async function toB64(file) {
    const bytes = new Uint8Array(await file.arrayBuffer()); let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }
  function select(opts, value, onChange) {
    const s = document.createElement("select");
    for (const [v, t] of opts) { const o = el("option", t); o.value = String(v); s.append(o); }
    s.value = String(value); s.addEventListener("change", () => onChange(s.value)); return s;
  }
  const field = (label, ctl) => { const f = el("label", null, "ms-field"); f.append(el("span", label), ctl); return f; };

  W.csvCard = (host, { mobile, onDone }) => {
    const box = el("div", null, "ms-box" + (mobile ? " ms-mobile" : ""));
    box.append(el("h3", "CSV取り込み(予備経路)"));
    box.append(el("div", "ゆうちょ・エポス・SMBC OliveなどのCSVを取り込みます。パスワード等は不要です。ゆうちょ/エポス/Oliveのプリセットは実CSVでの動作確認がまだ無いため、必ずプレビューの列対応を確認してください。", "ms-note"));
    const S = { file: null, b64: null, profiles: [], accounts: [], profile: "generic", account: "", newName: "", newKind: "bank", opts: {}, busy: false };
    const form = el("div", null, "ms-form"), out = el("div", null, "ms-out");
    box.append(form, out);

    const fi = document.createElement("input"); fi.type = "file"; fi.accept = ".csv,.txt,text/csv"; fi.className = "ms-file";
    fi.addEventListener("change", async () => {
      const f = fi.files[0]; if (!f) return;
      S.file = f; S.opts = {}; out.replaceChildren(el("div", "読み込み中…", "ms-note"));
      try { S.b64 = await toB64(f); } catch (e) { out.replaceChildren(el("div", "ファイルを読めません: " + e.message, "ms-alert")); return; }
      preview();
    });
    const body = (extra) => ({ filename: S.file && S.file.name, content_b64: S.b64, profile: S.profile,
      account_id: S.account && S.account !== "__new" ? +S.account : null,
      new_account: S.account === "__new" && S.newName ? { name: S.newName, kind: S.newKind } : null, ...S.opts, ...extra });

    async function init() {
      try { const [p, a] = await Promise.all([call("api/money/csv/profiles"), call("api/money/accounts")]); S.profiles = p.profiles; S.accounts = a.accounts; } catch (e) { form.append(el("div", "読み込めません: " + e.message, "ms-alert")); return; }
      draw();
    }
    function draw() {
      const pf = select(S.profiles.map((p) => [p.key, p.label + (p.verified ? "" : "(実CSV未確認)")]), S.profile, (v) => { S.profile = v; S.opts = {}; if (S.b64) preview(); });
      const ac = select([["", "取り込み先の口座を選ぶ"], ...S.accounts.filter((a) => a.active !== 0).map((a) => [a.id, `${a.name}(${KIND[a.kind] || a.kind})`]), ["__new", "新しい口座を作る…"]], S.account, (v) => { S.account = v; S.opts = { ...S.opts, invert_sign: undefined }; draw(); if (S.b64) preview(); });
      form.replaceChildren(field("CSVファイル", fi), field("形式(プリセット)", pf), field("取り込み先", ac));
      if (S.account === "__new") {
        const n = document.createElement("input"); n.placeholder = "口座名"; n.value = S.newName; n.addEventListener("change", () => { S.newName = n.value; if (S.b64) preview(); });
        form.append(field("新しい口座の名前", n), field("種別", select([["bank", "銀行"], ["card", "カード"]], S.newKind, (v) => { S.newKind = v; if (S.b64) preview(); })));
      }
    }
    async function run(kind) {
      S.busy = true;
      try { return await call("api/money/csv/" + kind, body()); } finally { S.busy = false; }
    }
    async function preview() {
      out.replaceChildren(el("div", "解析中…", "ms-note"));
      try { render(await run("preview")); } catch (e) { out.replaceChildren(el("div", "解析できません: " + e.message, "ms-alert")); }
    }
    function render(p) {
      const kids = [];
      kids.push(el("div", `文字コード ${p.encoding} / 区切り ${p.delimiter === "\t" ? "タブ" : p.delimiter} / ヘッダー行 ${p.header_row >= 0 ? p.header_row + 1 + "行目" : "なし"} / 列対応 ${{ header: "ヘッダーから", guess: "推定(要確認)", manual: "手動" }[p.mapping_source]}`, "ms-line"));
      if (!p.profile_verified) kids.push(el("div", "このプリセットは実CSVで未確認です。列対応が合っているか下の表で確認してください。", "ms-note"));
      for (const w of p.warnings) kids.push(el("div", w, "ms-alert"));
      // 検出の上書き
      const adv = el("div", null, "ms-form");
      adv.append(
        field("文字コード", select([["utf-8-sig", "UTF-8"], ["cp932", "Shift_JIS(CP932)"]], p.encoding === "utf-8" ? "utf-8-sig" : p.encoding, (v) => { S.opts = { ...S.opts, encoding: v }; preview(); })),
        field("区切り", select([[",", "カンマ"], ["\t", "タブ"], [";", "セミコロン"]], p.delimiter, (v) => { S.opts = { ...S.opts, delimiter: v }; preview(); })),
        field("ヘッダー行", select([[-1, "なし"], ...Array.from({ length: 10 }, (_, i) => [i, i + 1 + "行目"])], p.header_row, (v) => { S.opts = { ...S.opts, header_row: +v }; preview(); })));
      kids.push(adv);
      const cols = [["", "(使わない)"], ...p.columns.map((c) => [c.index, `列${c.index + 1}: ${c.header || "—"}(例 ${c.example || "—"})`])];
      const mp = el("div", null, "ms-form");
      for (const f of p.fields) mp.append(field(f.label, select(cols, p.mapping[f.key] == null ? "" : p.mapping[f.key], (v) => { const m = { ...p.mapping }; if (v === "") delete m[f.key]; else m[f.key] = +v; S.opts = { ...S.opts, mapping: m, header_row: p.header_row }; preview(); })));
      const inv = document.createElement("input"); inv.type = "checkbox"; inv.checked = !!p.invert_sign; inv.addEventListener("change", () => { S.opts = { ...S.opts, invert_sign: inv.checked }; preview(); });
      const il = el("label", null, "ms-check"); il.append(inv, el("span", "金額の符号を反転(カード明細は利用が正のためON)")); mp.append(il);
      kids.push(mp);
      // 生データの先頭
      const tbl = el("table", null, "ms-table"); const tb = document.createElement("tbody");
      for (const r of p.sample) { const tr = document.createElement("tr"); for (const c of r) tr.append(el("td", c)); tb.append(tr); } tbl.append(tb);
      const wrap = el("div", null, "ms-scroll"); wrap.append(tbl); kids.push(el("div", "CSVの先頭(生データ)", "ms-sub"), wrap);
      if (p.summary) {
        const s = p.summary;
        kids.push(el("div", "取り込み前の確認", "ms-sub"));
        kids.push(el("div", `${s.count}件 / 期間 ${s.date_from || "—"} 〜 ${s.date_to || "—"} / 入金 ${yen(s.sum_in)} / 出金・利用 ${yen(s.sum_out)}` + (p.account ? ` / 取り込み先 ${p.account.name}` : ""), "ms-line"));
        if (p.plan) {
          const pl = p.plan, ig = pl.ignored || {};
          kids.push(el("div", `新規 ${pl.inserted + pl.inserted_review}件(うち確認待ち ${pl.inserted_review}) / 取り込み済みの重複 ${pl.duplicate}件 / 他経路と同じ取引として統合 ${pl.matched}件 / 残高に影響させない ${p.plan.ignored_total}件(カード引落 ${ig.card_payment || 0}・振替 ${ig.transfer || 0}・返金 ${ig.refund || 0}) / 読めない行 ${p.failed_total}件`, "ms-line"));
        }
        for (const x of (p.samples || []).slice(0, 8)) kids.push(el("div", `${x.result === "matched" ? "統合" : "確認待ち"}: ${x.date} ${x.title} ${yen(x.amount)}`, "ms-line"));
        for (const f of (p.failures || []).slice(0, 8)) kids.push(el("div", `${f.ref || ""} ${f.reason}`, "ms-line bad"));
      }
      if (p.committed) {
        kids.push(el("div", "取り込みました。再取り込みしても重複しません。", "ms-ok"));
        if (onDone) onDone(p);
      } else {
        const go = el("button", "この内容で取り込む", "ms-btn"); go.type = "button"; go.disabled = !p.ready || S.busy;
        go.addEventListener("click", async () => { go.disabled = true; go.textContent = "取り込み中…"; try { render(await run("import")); } catch (e) { out.append(el("div", "取り込めません: " + e.message, "ms-alert")); go.disabled = false; go.textContent = "この内容で取り込む"; } });
        kids.push(go);
        if (!p.ready) kids.push(el("div", p.message || "列対応(日付と金額)と取り込み先を選ぶと取り込めます。", "ms-note"));
      }
      out.replaceChildren(...kids);
    }
    host.replaceChildren(box); init();
    return box;
  };

  window.WaniMoneySync = W;
})();
