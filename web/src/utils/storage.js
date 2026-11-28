/**
 * localStorage / sessionStorage 的 JSON 读写：隐私模式或配额不足时静默降级，
 * 与原生版一致——偏好丢失只影响体验，不能阻断业务页面。
 */

export function readJson(storage, key, fallback = null) {
  try {
    const raw = storage.getItem(key);
    return raw ? JSON.parse(raw) ?? fallback : fallback;
  } catch (_error) {
    return fallback;
  }
}

export function writeJson(storage, key, value) {
  try {
    storage.setItem(key, JSON.stringify(value));
  } catch (_error) {
    // 忽略存储失败。
  }
  return value;
}

export function removeKey(storage, key) {
  try {
    storage.removeItem(key);
  } catch (_error) {
    // 忽略存储失败。
  }
}

/** 一次性消费：读出来后删除，避免刷新或返回时重复套用同一个预设。 */
export function takeJson(storage, key, fallback = {}) {
  const value = readJson(storage, key, null);
  removeKey(storage, key);
  return value || fallback;
}
