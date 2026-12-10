/* Service Worker：只负责 Web Push 与通知点击，不缓存页面与接口响应。 */

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

// 浏览器可能主动轮换推送订阅，重新订阅后通知页面同步到服务端。
self.addEventListener("pushsubscriptionchange", (event) => {
  event.waitUntil(
    (async () => {
      let subscription = event.newSubscription || null;
      if (!subscription && event.oldSubscription) {
        try {
          subscription = await self.registration.pushManager.subscribe(
            event.oldSubscription.options,
          );
        } catch (_error) {
          subscription = null;
        }
      }
      if (!subscription) return;
      const payload = subscription.toJSON();
      const clients = await self.clients.matchAll({
        type: "window",
        includeUncontrolled: true,
      });
      clients.forEach((client) => {
        client.postMessage({ type: "push-subscription-changed", subscription: payload });
      });
    })(),
  );
});

self.addEventListener("push", (event) => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch (_error) {
    payload = { title: "面试排练提醒", body: event.data ? event.data.text() : "" };
  }
  const title = payload.title || "面试排练提醒";
  const options = {
    body: payload.body || "",
    icon: "/icons/icon-192.png",
    badge: "/icons/icon-192.png",
    data: { url: payload.url || "/#/notifications" },
    tag: "teae-reminder",
    renotify: false,
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  let target = (event.notification.data && event.notification.data.url) || "/#/notifications";
  // 只允许跳转同源地址，避免恶意推送把用户带到外部站点。
  try {
    target = new URL(target, self.location.origin).toString();
  } catch (_error) {
    target = new URL("/#/notifications", self.location.origin).toString();
  }
  if (new URL(target).origin !== self.location.origin) {
    target = new URL("/#/notifications", self.location.origin).toString();
  }
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      // 已有目标页面时只聚焦，不强制改写用户当前正在编辑的页面。
      const matched = clients.find((client) => client.url === target);
      if (matched && "focus" in matched) {
        return matched.focus();
      }
      return self.clients.openWindow(target);
    }),
  );
});
