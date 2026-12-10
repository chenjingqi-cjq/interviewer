/**
 * 服务端 TTS 客户端：音色状态缓存与按句合成。
 *
 * 未配置时 /api/tts/voices 返回 configured=false，面试页继续用浏览器播报；
 * 合成失败抛 TtsError，由调用方回退浏览器，不阻断作答。
 */
import { getToken } from "./token.js";

let statusCache = null;
let statusPromise = null;

// 统一超时：TTS 状态或合成请求悬挂时，播报链路必须能回退，不能一直等。
function withTimeout(signal, ms) {
  const controller = new AbortController();
  const timer = setTimeout(
    () => controller.abort(new DOMException("timeout", "TimeoutError")),
    ms,
  );
  const onAbort = () => controller.abort(signal.reason);
  if (signal) {
    if (signal.aborted) controller.abort(signal.reason);
    else signal.addEventListener("abort", onAbort, { once: true });
  }
  return {
    signal: controller.signal,
    cleanup() {
      clearTimeout(timer);
      if (signal) signal.removeEventListener("abort", onAbort);
    },
  };
}

function authHeaders(extra = {}) {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}`, ...extra } : { ...extra };
}

export function loadTtsStatus(force = false) {
  if (statusCache && !force) return Promise.resolve(statusCache);
  if (statusPromise && !force) return statusPromise;
  const guard = withTimeout(null, 8000);
  statusPromise = fetch("/api/tts/voices", {
    headers: authHeaders({ Accept: "application/json" }),
    signal: guard.signal,
  })
    .then(async (response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      statusCache = {
        provider: data.provider || "none",
        configured: Boolean(data.configured),
        voices: Array.isArray(data.voices) ? data.voices : [],
        profiles: data.profiles || {},
        maxChars: Number(data.max_chars) || 300,
      };
      return statusCache;
    })
    .catch(() => {
      statusCache = { provider: "none", configured: false, voices: [], profiles: {}, maxChars: 300 };
      return statusCache;
    })
    .finally(() => {
      guard.cleanup();
      statusPromise = null;
    });
  return statusPromise;
}

export class TtsError extends Error {
  constructor(message, code) {
    super(message);
    this.name = "TtsError";
    this.code = code || "TTS_UNAVAILABLE";
  }
}

export async function synthesizeSpeech(text, { voice, rate = 1, signal } = {}) {
  const guard = withTimeout(signal, 30000);
  let response;
  try {
    response = await fetch("/api/tts/synthesize", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json", Accept: "audio/mpeg" }),
      body: JSON.stringify({ text, voice: voice || null, rate }),
      signal: guard.signal,
    });
  } catch (error) {
    guard.cleanup();
    if (signal && signal.aborted) throw error;
    throw new TtsError("语音合成网络异常", "TTS_NETWORK");
  }
  guard.cleanup();
  if (!response.ok) {
    let code = "TTS_UNAVAILABLE";
    try {
      const data = await response.json();
      code = (data && data.error && data.error.code) || code;
    } catch (_error) {
      // 非 JSON 错误体，保持默认 code
    }
    throw new TtsError("语音合成暂不可用", code);
  }
  const blob = await response.blob();
  if (!blob || !blob.size) throw new TtsError("语音合成返回空音频", "TTS_EMPTY");
  return blob;
}

export function resetTtsStatus() {
  statusCache = null;
  statusPromise = null;
}
