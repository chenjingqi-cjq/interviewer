/**
 * Web Push 订阅：注册 Service Worker、申请通知权限、把订阅同步到服务端。
 * 不支持 PushManager 的浏览器（如部分 iOS 旧版本）会直接抛错，由界面降级提示。
 */
import {
  getPushConfig,
  getPushStatus,
  sendTestPush,
  subscribePush,
  unsubscribePush,
} from "@/api/index.js";

export function pushSupported() {
  return (
    typeof window !== "undefined" &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  );
}

function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  const output = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) output[i] = raw.charCodeAt(i);
  return output;
}

function bufferToBase64Url(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i]);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function activeRegistration() {
  const registration = await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  return registration;
}

export async function status() {
  if (!pushSupported()) return { supported: false, subscribed: false };
  try {
    const data = await getPushStatus();
    return { supported: true, subscribed: Boolean(data && data.subscribed) };
  } catch (_error) {
    return { supported: true, subscribed: false };
  }
}

export async function enable() {
  if (!pushSupported()) throw new Error("当前浏览器不支持桌面提醒");
  const config = await getPushConfig();
  if (!config || !config.configured || !config.public_key) {
    throw new Error("服务端未启用 Web Push");
  }
  if (Notification.permission === "denied") {
    throw new Error("通知权限已被拒绝，请在浏览器设置里改回允许");
  }
  if (Notification.permission !== "granted") {
    const permission = await Notification.requestPermission();
    if (permission !== "granted") throw new Error("没有获得通知权限");
  }
  const registration = await activeRegistration();
  let subscription = await registration.pushManager.getSubscription();
  if (!subscription) {
    subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(config.public_key),
    });
  }
  await subscribePush({
    endpoint: subscription.endpoint,
    keys: {
      p256dh: bufferToBase64Url(subscription.getKey("p256dh")),
      auth: bufferToBase64Url(subscription.getKey("auth")),
    },
  });
  return true;
}

export async function disable() {
  if (!pushSupported()) return true;
  const registration = await activeRegistration();
  const subscription = await registration.pushManager.getSubscription();
  if (subscription) {
    try {
      await unsubscribePush(subscription.endpoint);
    } catch (_error) {
      // 服务端没记录也继续退订浏览器侧。
    }
    await subscription.unsubscribe();
  }
  return true;
}

export async function test() {
  return sendTestPush();
}

/**
 * 监听 Service Worker 推送订阅轮换：浏览器换掉旧订阅后，把新订阅重新上报服务端。
 * 仅在支持 Push 的环境生效，重复调用无副作用。
 */
export function listenSubscriptionRotation() {
  if (!pushSupported() || listenSubscriptionRotation.bound) return;
  listenSubscriptionRotation.bound = true;
  navigator.serviceWorker.addEventListener("message", async (event) => {
    const data = event.data || {};
    if (data.type !== "push-subscription-changed" || !data.subscription) return;
    const subscription = data.subscription;
    if (!subscription.endpoint) return;
    try {
      await subscribePush({
        endpoint: subscription.endpoint,
        keys: subscription.keys || {},
      });
    } catch (_error) {
      // 同步失败不阻塞页面，下次开启提醒时会重新上报订阅。
    }
  });
}
