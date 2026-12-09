/**
 * 前端行为埋点：统一上报到 POST /api/analytics/event。
 *
 * 约束（与后端事件白名单保持一致）：
 * - 登录用户上报全部事件；匿名访客只上报曝光与浅层入口事件，
 *   并携带 localStorage 中的匿名 id，便于后端做人数去重；
 * - 单次页面加载最多 10 条，防止异常循环刷量；
 * - props 只保留行为相关白名单键，且绝不包含姓名 / 手机号 / 简历原文等 PII；
 * - 失败静默，埋点不能影响业务主流程。
 */
import { getToken } from "@/api/token.js";
import { request } from "@/api/http.js";

const ALLOWED_PROP_KEYS = ["page", "mode", "step", "index", "seconds", "source", "job", "logged_in"];
const ANON_EVENT_NAMES = ["page_view", "home_view", "sample_report_view", "entry_click"];
const ANON_ID_KEY = "teae_anon_id";
const MAX_EVENTS_PER_LOAD = 10;

let sentCount = 0;
let anonIdCache = "";

function createAnonId() {
  try {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
  } catch (_error) {
    // 旧浏览器兜底到随机串
  }
  const rand = () => Math.random().toString(16).slice(2, 10);
  return `${Date.now().toString(16)}-${rand()}-${rand()}`;
}

export function getAnonId() {
  if (anonIdCache) return anonIdCache;
  try {
    const stored = localStorage.getItem(ANON_ID_KEY);
    if (stored && /^[A-Za-z0-9_-]{8,64}$/.test(stored)) {
      anonIdCache = stored;
      return anonIdCache;
    }
    anonIdCache = createAnonId();
    localStorage.setItem(ANON_ID_KEY, anonIdCache);
  } catch (_error) {
    // 隐私模式或存储受限时退化为内存内匿名 id，不影响上报
    anonIdCache = anonIdCache || createAnonId();
  }
  return anonIdCache;
}

export function track(name, props = {}, options = {}) {
  if (!name) return;
  const authed = Boolean(getToken());
  if (!authed && !ANON_EVENT_NAMES.includes(name)) return;
  if (sentCount >= MAX_EVENTS_PER_LOAD) return;

  const clean = {};
  for (const key of ALLOWED_PROP_KEYS) {
    const value = props[key];
    if (value === null || value === undefined) continue;
    clean[key] = value;
  }

  sentCount += 1;
  // 始终携带匿名 id：登录后同一浏览器的事件仍可归并到匿名阶段的人数口径。
  const body = { name, props: clean, anon_id: getAnonId() };
  if (options.interviewId) body.interview_id = options.interviewId;
  request("/api/analytics/event", {
    method: "POST",
    body,
    skipAuthRedirect: true,
  }).catch(() => {});
}

export default track;
