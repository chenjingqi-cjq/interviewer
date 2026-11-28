/**
 * 登录态与本地授权偏好：token / 用户缓存、游客记录认领、授权开关。
 *
 * token 与用户信息存 localStorage，内存中同步缓存一份，页面刷新后仍可读。
 */

import {
  claimGuest as claimGuestRequest,
  getMe,
  logout as logoutRequest,
} from "./api.js";

const TOKEN_KEY = "teae.auth.token";
const USER_KEY = "teae.auth.user";
const GUEST_TOKEN_KEY = "teae.auth.guest_token";
const CONSENT_KEY = "teae.auth.consent";

export const AUTH_CHANGE_EVENT = "teae:auth-change";
export const DEFAULT_CONSENT = {
  media: true,
  ai_eval: true,
};

// 服务端授权类型与本机开关是两套 key：面试页只看本机，两处必须一起落，
// 否则会出现「服务端已撤回、本机仍请求摄像头」。
export const SERVER_TO_LOCAL_CONSENT = { av_capture: "media", ai_eval: "ai_eval" };

let cachedToken = null;
let cachedUser = null;

function readToken() {
  if (cachedToken !== null) {
    return cachedToken;
  }
  try {
    cachedToken = localStorage.getItem(TOKEN_KEY) || "";
  } catch (_error) {
    cachedToken = "";
  }
  return cachedToken;
}

function readUser() {
  if (cachedUser) {
    return cachedUser;
  }
  try {
    const raw = localStorage.getItem(USER_KEY);
    cachedUser = raw ? JSON.parse(raw) : null;
  } catch (_error) {
    cachedUser = null;
  }
  return cachedUser;
}

function emitChange() {
  try {
    window.dispatchEvent(new Event(AUTH_CHANGE_EVENT));
  } catch (_error) {
    // 非浏览器环境忽略。
  }
}

export function getToken() {
  return readToken() || null;
}

export function setToken(token) {
  cachedToken = token || "";
  try {
    if (cachedToken) {
      localStorage.setItem(TOKEN_KEY, cachedToken);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  } catch (_error) {
    // 隐私模式下 localStorage 不可用时仅本次会话有效。
  }
  emitChange();
}

export function clearToken() {
  setToken("");
}

export function getUser() {
  return readUser();
}

export function setUser(user) {
  cachedUser = user || null;
  try {
    if (cachedUser) {
      localStorage.setItem(USER_KEY, JSON.stringify(cachedUser));
    } else {
      localStorage.removeItem(USER_KEY);
    }
  } catch (_error) {
    // 忽略存储失败。
  }
  emitChange();
}

export function isLoggedIn() {
  return Boolean(getToken());
}

export function getGuestToken() {
  try {
    return localStorage.getItem(GUEST_TOKEN_KEY) || null;
  } catch (_error) {
    return null;
  }
}

export function setGuestToken(token) {
  try {
    if (token) {
      localStorage.setItem(GUEST_TOKEN_KEY, token);
    } else {
      localStorage.removeItem(GUEST_TOKEN_KEY);
    }
  } catch (_error) {
    // 忽略存储失败。
  }
}

/** 清空本地登录态（token、用户缓存与待认领游客令牌）。 */
export function clearSession(options = {}) {
  const keepGuestToken = Boolean(options.keepGuestToken);
  cachedToken = "";
  cachedUser = null;
  try {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    if (!keepGuestToken) {
      localStorage.removeItem(GUEST_TOKEN_KEY);
    }
  } catch (_error) {
    // 忽略存储失败。
  }
  emitChange();
}

/** 拉取当前用户信息并刷新本地缓存；返回 {user, auth}。 */
export async function refreshMe() {
  const data = await getMe();
  if (data && data.user) {
    setUser(data.user);
  }
  return data;
}

export async function logout() {
  try {
    await logoutRequest();
  } catch (_error) {
    // 令牌已失效或网络异常时仍按本地登出处理。
  }
  // 保留游客令牌：游客退出后登录正式账号时仍可认领此前记录。
  clearSession({ keepGuestToken: true });
}

/** 未登录时跳转登录页并返回 false，供路由守卫使用。 */
export function requireLogin() {
  if (isLoggedIn()) {
    return true;
  }
  const current = window.location.hash || "#/home";
  if (!current.startsWith("#/login")) {
    window.location.hash = `#/login?next=${encodeURIComponent(current)}`;
  }
  return false;
}

/**
 * 登录正式账号后，把此前游客令牌下的记录归入当前账号。
 * 仅当前有游客令牌且登录用户不是游客时调用，成功后清理游客令牌。
 */
export async function claimGuest() {
  const guestToken = getGuestToken();
  const user = getUser();
  if (!guestToken || !getToken() || !user || user.is_guest) {
    return null;
  }
  try {
    const data = await claimGuestRequest(guestToken);
    setGuestToken(null);
    return data ? data.claimed : null;
  } catch (_error) {
    // 认领失败保留游客令牌，下次登录时再试。
    return null;
  }
}

/* ---------------- 授权管理（音视频 / AI 评估） ---------------- */

export function getConsent() {
  try {
    const raw = localStorage.getItem(CONSENT_KEY);
    if (!raw) {
      return { ...DEFAULT_CONSENT };
    }
    const parsed = JSON.parse(raw) || {};
    return {
      media: parsed.media === undefined ? true : Boolean(parsed.media),
      ai_eval: parsed.ai_eval === undefined ? true : Boolean(parsed.ai_eval),
    };
  } catch (_error) {
    return { ...DEFAULT_CONSENT };
  }
}

export function saveConsent(consent) {
  const value = { ...DEFAULT_CONSENT, ...(consent || {}) };
  try {
    localStorage.setItem(CONSENT_KEY, JSON.stringify(value));
  } catch (_error) {
    // 忽略存储失败。
  }
  return value;
}

export { CONSENT_KEY };
