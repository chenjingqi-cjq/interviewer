/**
 * 应用壳缓存：静态资源优先走缓存，/api/ 请求网络优先且不缓存。
 */

const CACHE_NAME = "teae-shell-v28";

const APP_SHELL = [
  "/",
  "/index.html",
  "/manifest.webmanifest",
  "/styles.css",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/js/app.js",
  "/js/api.js",
  "/js/auth.js",
  "/js/utils.js",
  "/js/qrcode.js",
  "/js/pages/home.js",
  "/js/pages/login.js",
  "/js/pages/profile.js",
  "/js/pages/upload.js",
  "/js/pages/screening.js",
  "/js/pages/prepare.js",
  "/js/pages/interview.js",
  "/js/pages/report.js",
  "/js/pages/share.js",
  "/js/pages/legal.js",
  "/js/pages/batches.js",
  "/js/pages/history.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(APP_SHELL))
      .catch(() => {
        // 个别资源缺失不影响 SW 安装，后续请求会按需缓存。
      }),
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") {
    return;
  }
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  if (url.pathname.startsWith("/api/")) {
    // 接口网络优先，成功响应也不写入缓存。
    event.respondWith(
      fetch(request).catch(
        () =>
          new Response(
            JSON.stringify({
              error: { code: "OFFLINE", message: "网络不可用，请检查连接后重试" },
            }),
            { status: 503, headers: { "Content-Type": "application/json" } },
          ),
      ),
    );
    return;
  }

  event.respondWith(
    caches.match(request).then((cached) => {
      // 先返回缓存（离线可用），同时后台拉取最新版本写回缓存，避免旧资源长期滞留。
      const network = fetch(request)
        .then((response) => {
          if (response && response.ok) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, clone));
          }
          return response;
        })
        .catch(() => {
          if (cached) {
            return cached;
          }
          if (request.mode === "navigate") {
            return caches.match("/index.html");
          }
          return new Response("", { status: 504 });
        });
      return cached || network;
    }),
  );
});
