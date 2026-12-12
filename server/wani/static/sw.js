// 静的ファイルのみキャッシュするService Worker。/api/は常にネットワーク。
// PWAのインストール要件を満たすための最小構成。
const CACHE = "wani-v24";
const ASSETS = ["./", "index.html", "style.css", "app.js", "sprites.js",
                "classic.js", "adventure.js", "map.js", "mobile.js", "mobile.css", "task-board.js", "cat-sort.js", "md.js", "task-detail.js", "task-detail.css", "money-sync.js", "money-sync.css",
                "manifest.json", "icon-192.png", "icon-512.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(ASSETS)));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.pathname.includes("/api/")) return; // APIはネットワーク直行
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
        return res;
      })
      .catch(() => caches.match(e.request))
  );
});
