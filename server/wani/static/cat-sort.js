// カテゴリ絞り込みチェックボックスの並び替え(PC・スマホ共通)。
// ドラッグはハンドル(⠿)だけで始まる。チェックのオン・オフ(ラベル)とは完全に分離する。
// Pointer Events なのでマウス・タッチ・ペンで同じ動き。キーボードはハンドルで ←↑→↓ 。
// 保存はしない: 並び替え後に onReorder(キー配列) を呼ぶだけ(保存は task-board.js 側)。
(function (root) {
  "use strict";
  function attach(container, onReorder) {
    const items = () => Array.from(container.querySelectorAll(":scope > [data-key]"));
    const keys = () => items().map((e) => e.dataset.key);
    let drag = null;

    function nearest(x, y, self) {
      let best = null, bd = Infinity;
      for (const it of items()) {
        if (it === self) continue;
        const r = it.getBoundingClientRect(), dx = x - (r.left + r.width / 2), dy = y - (r.top + r.height / 2), d = dx * dx + dy * dy;
        if (d < bd) { bd = d; best = it; }
      }
      return best;
    }
    function place(self, x, y) {
      const t = nearest(x, y, self); if (!t) return;
      const r = t.getBoundingClientRect(), sameRow = y >= r.top && y <= r.bottom;
      const after = sameRow ? x > r.left + r.width / 2 : y > r.top + r.height / 2;
      const ref = after ? t.nextElementSibling : t;
      if (ref !== self && (after ? t.nextElementSibling !== self : t.previousElementSibling !== self)) container.insertBefore(self, ref);
    }
    function end(commit) {
      if (!drag) return;
      const { item, before } = drag; drag = null;
      item.classList.remove("sorting"); container.classList.remove("sorting");
      const now = keys();
      if (commit && now.join("\u0000") !== before.join("\u0000")) onReorder(now);
    }

    container.addEventListener("pointerdown", (e) => {
      const h = e.target.closest && e.target.closest(".cat-grip"); if (!h || !container.contains(h)) return;
      if (e.pointerType === "mouse" && e.button !== 0) return;
      const item = h.closest("[data-key]"); if (!item) return;
      e.preventDefault();
      drag = { item, id: e.pointerId, before: keys() };
      try { h.setPointerCapture(e.pointerId); } catch (_) {}
      item.classList.add("sorting"); container.classList.add("sorting");
    });
    container.addEventListener("pointermove", (e) => { if (drag && e.pointerId === drag.id) { e.preventDefault(); place(drag.item, e.clientX, e.clientY); } });
    container.addEventListener("pointerup", (e) => { if (drag && e.pointerId === drag.id) end(true); });
    container.addEventListener("pointercancel", (e) => { if (drag && e.pointerId === drag.id) { const { item, before } = drag; end(false); for (const k of before) container.append(container.querySelector(`:scope > [data-key="${CSS.escape(k)}"]`) || item); } });
    container.addEventListener("keydown", (e) => {
      const h = e.target.closest && e.target.closest(".cat-grip"); if (!h) return;
      const d = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key]; if (!d) return;
      e.preventDefault();
      const ks = keys(), k = h.closest("[data-key]").dataset.key, i = ks.indexOf(k), j = i + d;
      if (j < 0 || j >= ks.length) return;
      ks.splice(i, 1); ks.splice(j, 0, k); onReorder(ks, k);
    });
  }
  const api = { attach };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.WaniCatSort = api;
})(typeof window !== "undefined" ? window : globalThis);
