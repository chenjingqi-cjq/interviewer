/**
 * 本地会话存储：token、用户缓存、游客令牌与授权开关。
 *
 * key 与原生版完全一致，切换前端框架时既有登录态不会失效。
 */

const TOKEN_KEY = "teae.auth.token";
const USER_KEY = "teae.auth.user";
const GUEST_TOKEN_KEY = "teae.auth.guest_token";
const CONSENT_KEY = "teae.auth.consent";

export const DEFAULT_CONSENT = { media: true, ai_eval: true };

// 服务端授权类型与本机开关是两套 key：面试页只看本机，两处必须一起落，
// 否则会出现「服务端已撤回、本机仍请求摄像头」。
export const SERVER_TO_LOCAL_CONSENT = { av_capture: "media", ai_eval: "ai_eval" };

export { TOKEN_KEY, USER_KEY, GUEST_TOKEN_KEY, CONSENT_KEY };

function safeGet(key) {
  try {
    return localStorage.getItem(key);
  } catch (_error) {
    return null;
  }
}

function safeSet(key, value) {
  try {
    if (value) {
      localStorage.setItem(key, value);
    } else {
      localStorage.removeItem(key);
    }
  } catch (_error) {
    // 隐私模式下 localStorage 不可用时仅本次会话有效。
  }
}

export function getToken() {
  return safeGet(TOKEN_KEY) || null;
}

export function setToken(token) {
  safeSet(TOKEN_KEY, token || "");
}

export function clearToken() {
  setToken("");
}

export function getUser() {
  try {
    const raw = safeGet(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch (_error) {
    return null;
  }
}

export function setUser(user) {
  safeSet(USER_KEY, user ? JSON.stringify(user) : "");
}

export function isLoggedIn() {
  return Boolean(getToken());
}

export function getGuestToken() {
  return safeGet(GUEST_TOKEN_KEY) || null;
}

export function setGuestToken(token) {
  safeSet(GUEST_TOKEN_KEY, token || "");
}

/** 清空本地登录态（token、用户缓存与待认领游客令牌）。 */
export function clearSession(options = {}) {
  const keepGuestToken = Boolean(options.keepGuestToken);
  safeSet(TOKEN_KEY, "");
  safeSet(USER_KEY, "");
  if (!keepGuestToken) {
    safeSet(GUEST_TOKEN_KEY, "");
  }
}

export function getConsent() {
  try {
    const raw = safeGet(CONSENT_KEY);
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
  safeSet(CONSENT_KEY, JSON.stringify(value));
  return value;
}
