/**
 * 通用格式化辅助。Vue 模板默认转义，esc 仅在必须输出 HTML 片段（SVG、富文本）时保留。
 */

export function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function formatDate(value) {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return String(value).replace("T", " ").slice(0, 16);
  }
  const pad = (number) => String(number).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function clamp(value, min, max) {
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return min;
  }
  return Math.min(max, Math.max(min, number));
}

/** 标签数组 -> 统一 tone 的标签列表；空数组给占位文案。 */
export function tagList(items, tone = "neutral") {
  return (Array.isArray(items) ? items : []).filter(Boolean).map((item) => ({
    text: String(item),
    tone,
  }));
}

export function isEmptyText(value) {
  return !String(value ?? "").trim();
}
