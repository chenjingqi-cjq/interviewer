/**
 * 后端 API 封装：与原生版逐条对应，只把传输层换成 Axios（见 ./http.js）。
 *
 * 统一解析业务数据与 {"error": {"code", "message"}} 错误结构；
 * 401 由传输层跳登录，403 TERMS_REQUIRED 派发 legal-consent-required 事件。
 */

import { getToken } from "./token.js";
import { request } from "./http.js";

/* ---------------- 账号与登录态 ---------------- */

export function register(payload) {
  return request("/api/auth/register", { method: "POST", body: payload });
}

export function login(payload) {
  return request("/api/auth/login", { method: "POST", body: payload });
}

export function loginAsGuest(payload = { agree_terms: true }) {
  return request("/api/auth/guest", { method: "POST", body: payload });
}

export function claimGuest(guestToken) {
  return request("/api/auth/claim", {
    method: "POST",
    body: { guest_token: guestToken },
  });
}

export function logout() {
  return request("/api/auth/logout", { method: "POST" });
}

export function logoutAll() {
  return request("/api/auth/logout-all", { method: "POST" });
}

export function getMe() {
  return request("/api/auth/me");
}

/* ---------------- 用户协议 / 隐私政策 ---------------- */

export function getLegalMeta() {
  return request("/api/auth/legal", { skipAuthRedirect: true });
}

export function acceptLegal(termsVersion = "") {
  return request("/api/auth/legal/accept", {
    method: "POST",
    body: { agree: true, terms_version: termsVersion },
  });
}

export function updateProfile(payload) {
  return request("/api/auth/profile", { method: "PATCH", body: payload });
}

export function requestPhoneCode(payload) {
  return request("/api/auth/phone/code", { method: "POST", body: payload });
}

export function phoneLogin(payload) {
  return request("/api/auth/phone/login", { method: "POST", body: payload });
}

export function wechatLogin(payload) {
  return request("/api/auth/wechat", { method: "POST", body: payload });
}

/* ---------------- 微信登录（登录前接口，不触发 401 跳转） ---------------- */

export function getWechatConfig() {
  return request("/api/auth/wechat/config", { skipAuthRedirect: true });
}

export function getWechatOpenUrl(redirect) {
  const params = new URLSearchParams();
  if (redirect) {
    params.set("redirect", redirect);
  }
  const query = params.toString();
  return request(`/api/auth/wechat/open/url${query ? `?${query}` : ""}`, {
    skipAuthRedirect: true,
  });
}

export function exchangeWechatTicket(ticket) {
  return request("/api/auth/wechat/exchange", {
    method: "POST",
    body: { ticket },
    skipAuthRedirect: true,
  });
}

export function wechatMiniLogin(code) {
  return request("/api/auth/wechat", {
    method: "POST",
    body: { code },
    skipAuthRedirect: true,
  });
}

export function listSessions() {
  return request("/api/auth/sessions");
}

export function revokeSession(sessionId) {
  return request(`/api/auth/sessions/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
}

export function deleteAccount() {
  return request("/api/auth/account", {
    method: "DELETE",
    body: { confirm: true },
  });
}

export function requestAccountDeletion() {
  return request("/api/auth/account", {
    method: "DELETE",
    body: { confirm: true },
  });
}

export function cancelAccountDeletion() {
  return request("/api/auth/account/cancel-delete", { method: "POST" });
}

export function exportMyData() {
  return request("/api/me/export");
}

/* ---------------- 岗位库 ---------------- */

export function listPositions(params = {}) {
  const search = new URLSearchParams({
    page: String(params.page || 1),
    page_size: String(params.page_size || params.pageSize || 20),
  });
  ["q", "industry", "city", "education", "experience"].forEach((key) => {
    const value = params[key];
    if (value !== undefined && value !== null && String(value).trim() !== "") {
      search.set(key, String(value).trim());
    }
  });
  return request(`/api/positions?${search.toString()}`);
}

export function getPosition(id) {
  return request(`/api/positions/${encodeURIComponent(id)}`);
}

export function autocompletePositions(q, limit = 15) {
  const params = new URLSearchParams({ q: String(q).trim(), limit: String(limit) });
  return request(`/api/positions/autocomplete?${params.toString()}`);
}

/* ---------------- 简历诊断 ---------------- */

export function diagnoseResume(resumeId, payload = null) {
  const options = { method: "POST", timeout: 180000 };
  if (payload) {
    options.body = payload;
  }
  return request(`/api/resumes/${encodeURIComponent(resumeId)}/diagnose`, options);
}

export function getResumeAnalysis(resumeId, lang = "") {
  const query = lang ? `?lang=${encodeURIComponent(lang)}` : "";
  return request(`/api/resumes/${encodeURIComponent(resumeId)}/analysis${query}`);
}

/* ---------------- 消息中心 ---------------- */

export function listNotifications(params = {}) {
  const search = new URLSearchParams({
    page: String(params.page || 1),
    page_size: String(params.page_size || params.pageSize || 20),
  });
  if (params.unread_only) {
    search.set("unread_only", "true");
  }
  if (params.lang) {
    search.set("lang", params.lang);
  }
  return request(`/api/notifications?${search.toString()}`);
}

export function getUnreadCount() {
  return request("/api/notifications/unread-count");
}

export function readNotification(id) {
  return request(`/api/notifications/${encodeURIComponent(id)}/read`, {
    method: "POST",
  });
}

export function readAllNotifications() {
  return request("/api/notifications/read-all", { method: "POST" });
}

export function getConsents() {
  return request("/api/auth/consents");
}

export function grantConsents(types) {
  return request("/api/auth/consents", {
    method: "POST",
    body: { consents: types },
  });
}

export function revokeConsent(type) {
  return request(`/api/auth/consents/${encodeURIComponent(type)}/revoke`, {
    method: "POST",
  });
}

/* ---------------- 意见反馈 ---------------- */

export function submitFeedback(payload) {
  return request("/api/feedback", { method: "POST", body: payload });
}

export function uploadResume(formData) {
  // 大文件解析 + 可能的 LLM 结构化，给足超时但必须有上限。
  return request("/api/resumes", { method: "POST", body: formData, timeout: 180000 });
}

export function listResumes(page = 1, pageSize = 20) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  return request(`/api/resumes?${params.toString()}`);
}

export function getResume(resumeId) {
  return request(`/api/resumes/${resumeId}`);
}

export function deleteResume(resumeId) {
  return request(`/api/resumes/${resumeId}`, { method: "DELETE" });
}

export function screenResume(resumeId, payload) {
  return request(`/api/resumes/${resumeId}/screen`, {
    method: "POST",
    body: payload,
    timeout: 180000,
  });
}

export function createInterview(payload) {
  return request("/api/interviews", { method: "POST", body: payload, timeout: 180000 });
}

export function previewInterview(payload) {
  return request("/api/interviews/preview", {
    method: "POST",
    body: payload,
    timeout: 120000,
  });
}

/* ---------------- 班级 / 训练营 ---------------- */

export function listClasses() {
  return request("/api/classes");
}

export function createClass(payload) {
  return request("/api/classes", { method: "POST", body: payload });
}

export function getClass(classId) {
  return request(`/api/classes/${classId}`);
}

export function joinClass(code) {
  return request("/api/classes/join", { method: "POST", body: { code } });
}

export function removeClassMember(classId, memberId) {
  return request(`/api/classes/${classId}/members/${memberId}`, { method: "DELETE" });
}

export function getClassReport(classId) {
  return request(`/api/classes/${classId}/report`);
}

/* ---------------- Web Push ---------------- */

export function getPushConfig() {
  return request("/api/push/config", { skipAuthRedirect: true });
}

export function getPushStatus() {
  return request("/api/push/status");
}

export function subscribePush(payload) {
  return request("/api/push/subscribe", { method: "POST", body: payload });
}

export function unsubscribePush(endpoint) {
  return request("/api/push/unsubscribe", { method: "POST", body: { endpoint } });
}

export function sendTestPush() {
  return request("/api/push/test", { method: "POST" });
}

export function createNextRound(interviewId) {
  return request(`/api/interviews/${interviewId}/next-round`, { method: "POST" });
}

export function getInterviewRounds(interviewId) {
  return request(`/api/interviews/${interviewId}/rounds`);
}

export function getPracticeStreak() {
  return request("/api/interviews/insights/streak");
}

export function regenerateReport(interviewId) {
  return request(`/api/interviews/${interviewId}/report/regenerate`, {
    method: "POST",
  });
}

export function submitReportFeedback(interviewId, payload) {
  return request(`/api/interviews/${interviewId}/report/feedback`, {
    method: "POST",
    body: payload,
  });
}

export function submitQuestionFeedback(interviewId, questionIdx, type) {
  return request(
    `/api/interviews/${encodeURIComponent(interviewId)}/questions/${encodeURIComponent(questionIdx)}/feedback`,
    { method: "POST", body: { type } },
  );
}

export function listWeakPoints(limit = 5) {
  return request(`/api/interviews/insights/weak-points?limit=${limit}`);
}

export function compareInterviews(leftId, rightId) {
  const params = new URLSearchParams({
    left_id: String(leftId),
    right_id: String(rightId),
  });
  return request(`/api/interviews/compare?${params.toString()}`);
}

export function getInterview(interviewId) {
  return request(`/api/interviews/${interviewId}`);
}

export function retakeInterview(interviewId, payload = null) {
  const options = { method: "POST" };
  if (payload) options.body = payload;
  return request(`/api/interviews/${interviewId}/retake`, options);
}

export function createShare(interviewId) {
  return request(`/api/interviews/${interviewId}/share`, { method: "POST" });
}

export function revokeShare(interviewId) {
  return request(`/api/interviews/${interviewId}/share`, { method: "DELETE" });
}

export function getShare(token) {
  return request(`/api/share/${encodeURIComponent(token)}`);
}

export function submitAnswer(interviewId, payload) {
  return request(`/api/interviews/${interviewId}/answers`, {
    method: "POST",
    body: payload,
  });
}

// payload 为环境事件等可选请求体；为空时不携带 body（与旧无 body 调用兼容）。
export function finishInterview(interviewId, payload = null) {
  const options = { method: "POST" };
  if (payload) {
    options.body = payload;
  }
  return request(`/api/interviews/${interviewId}/finish`, options);
}

export function skipInterview(interviewId, payload = null) {
  const options = { method: "POST" };
  if (payload) options.body = payload;
  return request(`/api/interviews/${interviewId}/skip`, options);
}

export function clearInterviews() {
  return request("/api/interviews", { method: "DELETE" });
}

export function listTraining() {
  return request("/api/training");
}

export function markTrainingDone(planId) {
  return request(`/api/training/${planId}/done`, { method: "POST" });
}

export function listInterviews(page = 1, pageSize = 20, filters = {}) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  if (filters.jobTitle) {
    params.set("job_title", filters.jobTitle);
  }
  if (filters.status) {
    params.set("status", filters.status);
  }
  if (filters.minScore !== undefined && filters.minScore !== null && filters.minScore !== "") {
    params.set("min_score", String(filters.minScore));
  }
  if (filters.maxScore !== undefined && filters.maxScore !== null && filters.maxScore !== "") {
    params.set("max_score", String(filters.maxScore));
  }
  if (filters.days) {
    params.set("days", String(filters.days));
  }
  return request(`/api/interviews?${params.toString()}`);
}

/** 历史出现过的岗位名，用于筛选框的全量选项。 */
export function listInterviewJobTitles() {
  return request("/api/interviews/job-titles");
}

export function listScoreTrend(jobTitle = "", limit = 10) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (jobTitle) {
    params.set("job_title", jobTitle);
  }
  return request(`/api/interviews/insights/trend?${params.toString()}`);
}

/** 同岗位成长：最近 N 场的总分曲线、六维变化、薄弱点状态与下一步建议。 */
export function getGrowth(jobTitle = "", limit = 10) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (jobTitle) {
    params.set("job_title", jobTitle);
  }
  return request(`/api/interviews/insights/growth?${params.toString()}`);
}

/** 跨岗位技能画像：按岗位聚合六维，再汇总共性短板。 */
export function getSkillProfile() {
  return request("/api/interviews/insights/skill-profile");
}

export function getReport(interviewId) {
  return request(`/api/interviews/${interviewId}/report`);
}

export function getReportStatus(interviewId) {
  return request(`/api/interviews/${interviewId}/report/status`);
}

export function deleteInterview(interviewId) {
  return request(`/api/interviews/${interviewId}`, { method: "DELETE" });
}

/* ---------------- 作答录像（服务端存储） ---------------- */

export function uploadRecording(interviewId, questionIndex, blob, mime, options = {}) {
  const { duration = 0, transcript = "" } = options;
  const form = new FormData();
  form.append("file", blob, `q${questionIndex}.webm`);
  form.append("duration", String(Math.round(Number(duration) || 0)));
  form.append("transcript", String(transcript || ""));
  return request(`/api/interviews/${interviewId}/recordings/${questionIndex}`, {
    method: "POST",
    body: form,
  });
}

export function listServerRecordings(interviewId) {
  return request(`/api/interviews/${interviewId}/recordings`);
}

/** 回放需要 Authorization 头，<video src> 发不出去，故取回 blob 再 createObjectURL。 */
export async function fetchRecordingBlob(interviewId, questionIndex) {
  const response = await fetch(
    `/api/interviews/${interviewId}/recordings/${questionIndex}`,
    { headers: { Authorization: `Bearer ${getToken()}` } },
  );
  if (!response.ok) {
    const error = new Error(`录像获取失败（HTTP ${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return response.blob();
}

/** CSV 导出需要 Authorization 头，<a href download> 发不出去，故取回 blob 再触发下载。 */
export async function downloadBatchCsv(batchId) {
  const response = await fetch(`/api/batches/${encodeURIComponent(batchId)}/csv`, {
    headers: { Authorization: `Bearer ${getToken()}` },
  });
  if (!response.ok) {
    const error = new Error(`CSV 导出失败（HTTP ${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return response.blob();
}

/** 报告 PDF 导出需要 Authorization 头，<a href download> 发不出去，故取回 blob 再触发下载。 */
export async function downloadReportPdf(interviewId) {
  const response = await fetch(`/api/interviews/${encodeURIComponent(interviewId)}/report.pdf`, {
    headers: { Authorization: `Bearer ${getToken()}` },
  });
  if (!response.ok) {
    const error = new Error(`报告导出失败（HTTP ${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return response.blob();
}

export function listTemplates() {
  return request("/api/templates");
}

export function createTemplate(payload) {
  return request("/api/templates", { method: "POST", body: payload });
}

export function updateTemplate(templateId, payload) {
  return request(`/api/templates/${templateId}`, { method: "PUT", body: payload });
}

export function deleteTemplate(templateId) {
  return request(`/api/templates/${templateId}`, { method: "DELETE" });
}

export function createBatch(formData) {
  return request("/api/batches", { method: "POST", body: formData });
}

export function listBatches() {
  return request("/api/batches");
}

export function getBatch(batchId) {
  return request(`/api/batches/${batchId}`);
}

export function deleteBatch(batchId) {
  return request(`/api/batches/${batchId}`, { method: "DELETE" });
}

/* ---------------- 运营后台（需 admin 角色） ---------------- */

export function getDashboard() {
  return request("/api/admin/dashboard");
}

export function listAdminUsers(page = 1, pageSize = 20, options = {}) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  if (options.q) {
    params.set("q", options.q);
  }
  if (options.status) {
    params.set("status", options.status);
  }
  return request(`/api/admin/users?${params.toString()}`);
}

export function getAdminUserDetail(id) {
  return request(`/api/admin/users/${encodeURIComponent(id)}`);
}

export function banAdminUser(id, payload) {
  return request(`/api/admin/users/${encodeURIComponent(id)}/ban`, {
    method: "POST",
    body: payload,
  });
}

export function unbanAdminUser(id) {
  return request(`/api/admin/users/${encodeURIComponent(id)}/unban`, {
    method: "POST",
  });
}

export function getAdminSettings() {
  return request("/api/admin/settings");
}

export function saveAdminSettings(values) {
  return request("/api/admin/settings", {
    method: "PUT",
    body: { values },
  });
}

export function updateAdminUser(id, payload) {
  return request(`/api/admin/users/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: payload,
  });
}

export function resetAdminPassword(id, newPassword) {
  return request(`/api/admin/users/${encodeURIComponent(id)}/reset-password`, {
    method: "POST",
    body: { new_password: newPassword },
  });
}

export function getUserInterviews(id, page = 1, pageSize = 20) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  return request(
    `/api/admin/users/${encodeURIComponent(id)}/interviews?${params.toString()}`,
  );
}

/* ---------------- 运营后台：内容与配置（需 admin 角色） ---------------- */

function adminQuery(params = {}, keys = []) {
  const search = new URLSearchParams();
  keys.forEach((key) => {
    const value = params[key];
    if (value !== undefined && value !== null && String(value) !== "") {
      search.set(key, String(value));
    }
  });
  return search.toString();
}

export function listAdminPositions(params = {}) {
  const query = adminQuery(params, ["q", "status", "page", "page_size"]);
  return request(`/api/admin/positions${query ? `?${query}` : ""}`);
}

export function createAdminPosition(payload) {
  return request("/api/admin/positions", { method: "POST", body: payload });
}

export function updateAdminPosition(id, payload) {
  return request(`/api/admin/positions/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function deleteAdminPosition(id) {
  return request(`/api/admin/positions/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function listPositionSources() {
  return request("/api/admin/positions/sources");
}

export function listPositionSyncRuns(limit = 10) {
  return request(`/api/admin/positions/runs?limit=${encodeURIComponent(limit)}`);
}

export function syncAdminPositions(payload) {
  return request("/api/admin/positions/sync", { method: "POST", body: payload });
}

export function importAdminPositions({ file, source = "dataset", replaceGenerated = false }) {
  const form = new FormData();
  form.append("file", file);
  form.append("source", source);
  form.append("replace_generated", replaceGenerated ? "true" : "false");
  return request("/api/admin/positions/import", { method: "POST", body: form });
}

export function listAdminQuestions(params = {}) {
  const query = adminQuery(params, [
    "q",
    "domain",
    "status",
    "category",
    "difficulty",
    "type",
    "industry",
    "job_family",
    "page",
    "page_size",
  ]);
  return request(`/api/admin/questions${query ? `?${query}` : ""}`);
}

export function getAdminQuestionQuality(params = {}) {
  const query = adminQuery(params, ["days", "signal", "limit"]);
  return request(`/api/admin/questions/quality${query ? `?${query}` : ""}`);
}

export function createAdminQuestion(payload) {
  return request("/api/admin/questions", { method: "POST", body: payload });
}

export function updateAdminQuestion(id, payload) {
  return request(`/api/admin/questions/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function deleteAdminQuestion(id) {
  return request(`/api/admin/questions/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function reviewAdminQuestion(id, payload) {
  return request(`/api/admin/questions/${encodeURIComponent(id)}/review`, {
    method: "POST",
    body: payload,
  });
}

export function importAdminQuestions(file) {
  const formData = new FormData();
  formData.append("file", file);
  return request("/api/admin/questions/import", { method: "POST", body: formData });
}

export function exportAdminQuestionsUrl(params = {}) {
  const query = adminQuery(params, ["status", "domain"]);
  return `/api/admin/questions/export${query ? `?${query}` : ""}`;
}

export function listAdminKnowledge(params = {}) {
  const query = adminQuery(params, ["domain", "parent_id", "page", "page_size"]);
  return request(`/api/admin/knowledge${query ? `?${query}` : ""}`);
}

export function createAdminKnowledge(payload) {
  return request("/api/admin/knowledge", { method: "POST", body: payload });
}

export function updateAdminKnowledge(id, payload) {
  return request(`/api/admin/knowledge/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function deleteAdminKnowledge(id) {
  return request(`/api/admin/knowledge/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function listAdminTemplates(params = {}) {
  const query = adminQuery(params, ["status", "page", "page_size"]);
  return request(`/api/admin/templates${query ? `?${query}` : ""}`);
}

export function createAdminTemplate(payload) {
  return request("/api/admin/templates", { method: "POST", body: payload });
}

export function updateAdminTemplate(id, payload) {
  return request(`/api/admin/templates/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function publishAdminTemplate(id) {
  return request(`/api/admin/templates/${encodeURIComponent(id)}/publish`, {
    method: "POST",
  });
}

export function offlineAdminTemplate(id) {
  return request(`/api/admin/templates/${encodeURIComponent(id)}/offline`, {
    method: "POST",
  });
}

export function deleteAdminTemplate(id) {
  return request(`/api/admin/templates/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function listAdminTemplateVersions(id) {
  return request(`/api/admin/templates/${encodeURIComponent(id)}/versions`);
}

export function rollbackAdminTemplate(id, payload) {
  return request(`/api/admin/templates/${encodeURIComponent(id)}/rollback`, {
    method: "POST",
    body: payload,
  });
}

export function previewAdminTemplate(id, payload = {}) {
  return request(`/api/admin/templates/${encodeURIComponent(id)}/preview`, {
    method: "POST",
    body: payload,
  });
}

export function listAdminScoring() {
  return request("/api/admin/scoring");
}

export function createAdminScoring(payload) {
  return request("/api/admin/scoring", { method: "POST", body: payload });
}

export function updateAdminScoring(id, payload) {
  return request(`/api/admin/scoring/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function activateAdminScoring(id) {
  return request(`/api/admin/scoring/${encodeURIComponent(id)}/activate`, {
    method: "POST",
  });
}

export function listAdminSensitiveWords(params = {}) {
  const query = adminQuery(params, ["q", "action", "page", "page_size"]);
  return request(`/api/admin/sensitive-words${query ? `?${query}` : ""}`);
}

export function createAdminSensitiveWord(payload) {
  return request("/api/admin/sensitive-words", { method: "POST", body: payload });
}

export function deleteAdminSensitiveWord(id) {
  return request(`/api/admin/sensitive-words/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function listAdminModerationQueue(params = {}) {
  const query = adminQuery(params, ["kind", "page", "page_size"]);
  return request(`/api/admin/moderation/queue${query ? `?${query}` : ""}`);
}

export function reviewAdminModeration(kind, id, payload) {
  return request(
    `/api/admin/moderation/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/review`,
    { method: "POST", body: payload }
  );
}

export function listAdminFeedback(params = {}) {
  const query = adminQuery(params, ["status", "page", "page_size"]);
  return request(`/api/admin/feedback${query ? `?${query}` : ""}`);
}

export function replyAdminFeedback(id, payload) {
  return request(`/api/admin/feedback/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: payload,
  });
}

export function listAdminAuditLogs(params = {}) {
  const query = adminQuery(params, [
    "action",
    "target_type",
    "page",
    "page_size",
  ]);
  return request(`/api/admin/audit-logs${query ? `?${query}` : ""}`);
}

/* ---------------- 运营后台：面试记录 / 简历 ---------------- */

export function listAdminInterviews(params = {}) {
  const query = adminQuery(params, ["q", "status", "page", "page_size"]);
  return request(`/api/admin/interviews${query ? `?${query}` : ""}`);
}

export function getAdminInterviewDetail(id) {
  return request(`/api/admin/interviews/${encodeURIComponent(id)}`);
}

export function deleteAdminInterview(id) {
  return request(`/api/admin/interviews/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function listAdminResumes(params = {}) {
  const query = adminQuery(params, ["q", "page", "page_size"]);
  return request(`/api/admin/resumes${query ? `?${query}` : ""}`);
}

export function deleteAdminResume(id) {
  return request(`/api/admin/resumes/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

/* ---------------- 运营后台：公告通知 ---------------- */

export function listAdminAnnouncements(params = {}) {
  const query = adminQuery(params, ["q", "status", "page", "page_size"]);
  return request(`/api/admin/announcements${query ? `?${query}` : ""}`);
}

export function createAdminAnnouncement(payload) {
  return request("/api/admin/announcements", { method: "POST", body: payload });
}

export function updateAdminAnnouncement(id, payload) {
  return request(`/api/admin/announcements/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function deleteAdminAnnouncement(id) {
  return request(`/api/admin/announcements/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

// 用户端公开公告：仅已发布且在展示有效期内的公告。
export function listAnnouncements() {
  return request("/api/announcements", { skipAuthRedirect: true });
}

/* ---------------- 运营后台：审计日志（独立页） ---------------- */

export function listAdminAuditTrail(params = {}) {
  const query = adminQuery(params, ["q", "action", "page", "page_size"]);
  return request(`/api/admin/audit-trail${query ? `?${query}` : ""}`);
}

export function getAdminFunnel(params = {}) {
  const query = adminQuery(params, ["days"]);
  return request(`/api/admin/funnel${query ? `?${query}` : ""}`);
}

export function getAdminHealth() {
  return request("/api/admin/health");
}

export function getAdminLatency() {
  return request("/api/admin/metrics/latency");
}

export function createAdminBackup() {
  return request("/api/admin/backup", { method: "POST" });
}

export function listAdminBackups() {
  return request("/api/admin/backups");
}

/* ---------------- RBAC 角色权限 ---------------- */

export function listAdminRbacRoles() {
  return request("/api/admin/rbac/roles");
}

export function listAdminRbacPermissions() {
  return request("/api/admin/rbac/permissions");
}

export function createAdminRbacRole(payload) {
  return request("/api/admin/rbac/roles", { method: "POST", body: payload });
}

export function updateAdminRbacRole(id, payload) {
  return request(`/api/admin/rbac/roles/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function deleteAdminRbacRole(id) {
  return request(`/api/admin/rbac/roles/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function listAdminRbacUsers(params = {}) {
  const query = adminQuery(params, ["page", "page_size", "keyword"]);
  return request(`/api/admin/rbac/users${query ? `?${query}` : ""}`);
}

export function assignAdminRbacUserRole(userId, payload) {
  return request(`/api/admin/rbac/users/${encodeURIComponent(userId)}/role`, {
    method: "PUT",
    body: payload,
  });
}

export function listAdminRbacAuditLogs(params = {}) {
  const query = adminQuery(params, ["page", "page_size", "action"]);
  return request(`/api/admin/rbac/audit-logs${query ? `?${query}` : ""}`);
}

/* ---------------- 运营后台：能力维度 / 能力模型 / 字典 / 定时任务 / AI 日志 ---------------- */

export function listAdminDimensions(params = {}) {
  const query = adminQuery(params, ["status", "page", "page_size"]);
  return request(`/api/admin/dimensions${query ? `?${query}` : ""}`);
}

export function createAdminDimension(payload) {
  return request("/api/admin/dimensions", { method: "POST", body: payload });
}

export function updateAdminDimension(id, payload) {
  return request(`/api/admin/dimensions/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function deleteAdminDimension(id) {
  return request(`/api/admin/dimensions/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function listAdminCapabilityModels(params = {}) {
  const query = adminQuery(params, ["job_family", "status", "page", "page_size"]);
  return request(`/api/admin/capability-models${query ? `?${query}` : ""}`);
}

export function createAdminCapabilityModel(payload) {
  return request("/api/admin/capability-models", { method: "POST", body: payload });
}

export function updateAdminCapabilityModel(id, payload) {
  return request(`/api/admin/capability-models/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function publishAdminCapabilityModel(id) {
  return request(`/api/admin/capability-models/${encodeURIComponent(id)}/publish`, {
    method: "POST",
  });
}

export function offlineAdminCapabilityModel(id) {
  return request(`/api/admin/capability-models/${encodeURIComponent(id)}/offline`, {
    method: "POST",
  });
}

export function deleteAdminCapabilityModel(id) {
  return request(`/api/admin/capability-models/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function listAdminDicts(params = {}) {
  const query = adminQuery(params, ["dict_type", "page", "page_size"]);
  return request(`/api/admin/dicts${query ? `?${query}` : ""}`);
}

export function createAdminDict(payload) {
  return request("/api/admin/dicts", { method: "POST", body: payload });
}

export function updateAdminDict(id, payload) {
  return request(`/api/admin/dicts/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: payload,
  });
}

export function deleteAdminDict(id) {
  return request(`/api/admin/dicts/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function listPublicDicts(dictType) {
  return request(`/api/dicts/${encodeURIComponent(dictType)}`);
}

export function listAdminJobs() {
  return request("/api/admin/jobs");
}

export function toggleAdminJob(id) {
  return request(`/api/admin/jobs/${encodeURIComponent(id)}/toggle`, {
    method: "POST",
  });
}

export function runAdminJob(id) {
  return request(`/api/admin/jobs/${encodeURIComponent(id)}/run`, {
    method: "POST",
  });
}

export function listAdminJobRuns(id, params = {}) {
  const query = adminQuery(params, ["page", "page_size"]);
  return request(
    `/api/admin/jobs/${encodeURIComponent(id)}/runs${query ? `?${query}` : ""}`,
  );
}

export function listAdminAiLogs(params = {}) {
  const query = adminQuery(params, [
    "scene",
    "status",
    "days",
    "page",
    "page_size",
  ]);
  return request(`/api/admin/ai-logs${query ? `?${query}` : ""}`);
}

/* ---------------- 竞争力增强：质量评测 / 健康度 / 行业覆盖 / 反馈墙 ---------------- */

/** 质量基准评测结果（固定题库 + 固定答案）。 */
export function getAdminQuality() {
  return request("/api/admin/quality");
}

/** 产品健康度 KPI 与趋势，days 仅支持 7 / 30。 */
export function getAdminMetrics(params = { days: 30 }) {
  const query = adminQuery(params, ["days"]);
  return request(`/api/admin/metrics${query ? `?${query}` : ""}`);
}

/** 被标记题目聚合，默认近 30 天。 */
export function getAdminQuestionFeedback(params = { days: 30 }) {
  const query = adminQuery(params, ["days"]);
  return request(`/api/admin/question-feedback${query ? `?${query}` : ""}`);
}

// 免登录公共接口：401 时不跳登录页，避免公开页被登录态干扰。
export function getCoverage() {
  return request("/api/public/coverage", { skipAuthRedirect: true });
}

// 仅返回已授权脱敏反馈，响应不包含联系方式与用户标识。
export function getFeedbackWall() {
  return request("/api/public/feedback-wall", { skipAuthRedirect: true });
}

// 岗位题目与评分点公开样例：只读，含来源分级与反馈处理时效。
export function getCatalogJobs(lang = "") {
  const query = lang ? `?lang=${encodeURIComponent(lang)}` : "";
  return request(`/api/catalog/jobs${query}`, { skipAuthRedirect: true });
}

export function getCatalogJob(jobId, lang = "") {
  const query = lang ? `?lang=${encodeURIComponent(lang)}` : "";
  return request(`/api/catalog/jobs/${encodeURIComponent(jobId)}${query}`, {
    skipAuthRedirect: true,
  });
}

/* ---------------- 错题本 ---------------- */

export function listWrongQuestions(params = {}) {
  const query = adminQuery(params, ["status", "q", "page", "page_size"]);
  return request(`/api/wrong-questions${query ? `?${query}` : ""}`);
}

export function updateWrongQuestion(id, status) {
  return request(`/api/wrong-questions/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: { status },
  });
}

export function getWeeklyReport() {
  return request("/api/weekly-report");
}

export function listCompanyPacks() {
  return request("/api/company-packs", { skipAuthRedirect: true });
}

export { request };
