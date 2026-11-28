/**
 * 前端行为埋点：统一上报到 POST /api/analytics/event。
 *
 * 约束（与后端事件白名单保持一致）：
 * - 未登录不上报，避免匿名请求被 401 打断；
 * - 单次页面加载最多 10 条，防止异常循环刷量；
 * - props 只保留行为相关白名单键，且绝不包含姓名 / 手机号 / 简历原文等 PII；
 * - 失败静默，埋点不能影响业务主流程。
 */
import { getToken } from "@/api/token.js";
import { request } from "@/api/http.js";

const ALLOWED_PROP_KEYS = ["page", "mode", "step", "index", "seconds", "source"];
const MAX_EVENTS_PER_LOAD = 10;

let sentCount = 0;

export function track(name, props = {}) {
  if (!name) return;
  if (!getToken()) return;
  if (sentCount >= MAX_EVENTS_PER_LOAD) return;

  const clean = {};
  for (const key of ALLOWED_PROP_KEYS) {
    const value = props[key];
    if (value === null || value === undefined) continue;
    clean[key] = value;
  }

  sentCount += 1;
  request("/api/analytics/event", {
    method: "POST",
    body: { name, props: clean },
    skipAuthRedirect: true,
  }).catch(() => {});
}

export default track;
