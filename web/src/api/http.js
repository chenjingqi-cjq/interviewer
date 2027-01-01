/**
 * Axios 传输层：保持与原生 fetch 封装完全一致的调用约定与错误语义。
 *
 * 页面代码只依赖 request(path, options) 返回业务数据、失败抛出
 * Error{code,status}，因此迁移到框架时 100+ 个接口封装无需逐个改写。
 */
import axios from "axios";
import { clearToken, getToken, setUser } from "./token.js";

const client = axios.create({
  // 后端返回的 CSV/PDF 等非 JSON 内容也要原样拿到，故统一按文本收取再解析。
  responseType: "text",
  transformResponse: [(value) => value],
  // 由本层统一判定业务错误，不让 axios 对 4xx/5xx 直接抛异常。
  validateStatus: () => true,
  // 必须有超时：否则半开连接会让提交/结束等动作的 Promise 永不结束。
  // 一次同步 LLM 调用最坏约 63 秒（25+25+12 加退避）；默认给到 90 秒，
  // 避免前端先报超时而后端已把答案/报告落库。更长的接口在调用处单独覆盖。
  timeout: 90000,
});

export { client };

function handleUnauthorized() {
  clearToken();
  setUser(null);
  // Pinia 里的 token/user 是独立副本，只清 localStorage 会让路由守卫误判为仍已登录，
  // 把用户重新弹回业务页，形成 401 循环。这里通知路由层同步清空内存状态。
  window.dispatchEvent(new CustomEvent("auth-unauthorized"));
  const current = window.location.hash || "#/home";
  // 后台登录失败时留在后台登录页显示表单错误，不要弹到用户端。
  if (current.startsWith("#/admin/login")) {
    return;
  }
  // 后台会话失效时回后台登录页，不要弹到用户端。
  if (current.startsWith("#/admin")) {
    window.location.hash = `#/admin/login?next=${encodeURIComponent(current.slice(1))}`;
    return;
  }
  // 登录页与公开分享页不跳转，避免循环重定向。
  if (!current.startsWith("#/login") && !current.startsWith("#/share")) {
    window.location.hash = `#/login?next=${encodeURIComponent(current)}`;
  }
}

function parseJson(text) {
  if (!text) {
    return null;
  }
  try {
    return JSON.parse(text);
  } catch (_error) {
    return null;
  }
}

export async function request(path, options = {}) {
  const {
    body,
    headers,
    skipAuthRedirect = false,
    method = "GET",
    signal,
    ...rest
  } = options;

  const finalHeaders = { Accept: "application/json", ...(headers || {}) };
  const token = getToken();
  if (token && !finalHeaders.Authorization) {
    finalHeaders.Authorization = `Bearer ${token}`;
  }

  let payload;
  if (body instanceof FormData) {
    payload = body;
  } else if (body !== undefined) {
    finalHeaders["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }

  let response;
  try {
    response = await client.request({
      url: path,
      method,
      data: payload,
      headers: finalHeaders,
      signal,
      ...rest,
    });
  } catch (cause) {
    const timedOut =
      cause &&
      (cause.code === "ECONNABORTED" ||
        /timeout/i.test(String(cause.message || "")));
    const error = new Error(
      timedOut ? "请求超时，请检查网络后重试" : "网络请求失败，请确认后端服务已启动",
    );
    error.code = timedOut ? "REQUEST_TIMEOUT" : "NETWORK_ERROR";
    throw error;
  }

  if (response.status === 204) {
    return null;
  }

  const status = response.status;
  const ok = status >= 200 && status < 300;
  const data = parseJson(response.data);

  if (!ok) {
    if (status === 401 && !skipAuthRedirect) {
      handleUnauthorized();
    }
    const detail = data && data.error ? data.error : null;
    // 后端判定未同意当前版本《用户协议》《隐私政策》：通知路由重置协议状态并回退
    // 到 legal gate，避免页面停留在业务页反复报错。
    if (status === 403 && detail && detail.code === "TERMS_REQUIRED") {
      window.dispatchEvent(new CustomEvent("legal-consent-required"));
    }
    const error = new Error(
      (detail && detail.message) || `请求失败（HTTP ${status}）`
    );
    error.code = (detail && detail.code) || "HTTP_ERROR";
    error.status = status;
    throw error;
  }

  return data;
}
