import {
  getDashboard,
  getUserInterviews,
  listAdminUsers,
  getAdminUserDetail,
  banAdminUser,
  unbanAdminUser,
  getAdminSettings,
  saveAdminSettings,
  resetAdminPassword,
  updateAdminUser,
  listAdminPositions,
  createAdminPosition,
  updateAdminPosition,
  deleteAdminPosition,
  listAdminQuestions,
  createAdminQuestion,
  updateAdminQuestion,
  deleteAdminQuestion,
  reviewAdminQuestion,
  importAdminQuestions,
  exportAdminQuestionsUrl,
  listAdminKnowledge,
  createAdminKnowledge,
  updateAdminKnowledge,
  deleteAdminKnowledge,
  listAdminTemplates,
  createAdminTemplate,
  updateAdminTemplate,
  publishAdminTemplate,
  offlineAdminTemplate,
  deleteAdminTemplate,
  listAdminScoring,
  createAdminScoring,
  updateAdminScoring,
  activateAdminScoring,
  listAdminSensitiveWords,
  createAdminSensitiveWord,
  deleteAdminSensitiveWord,
  listAdminAuditLogs,
  listAdminFeedback,
  replyAdminFeedback,
  getAdminFunnel,
  getAdminHealth,
  listAdminBackups,
  createAdminBackup,
  listAdminDimensions,
  createAdminDimension,
  updateAdminDimension,
  deleteAdminDimension,
  listAdminCapabilityModels,
  createAdminCapabilityModel,
  updateAdminCapabilityModel,
  publishAdminCapabilityModel,
  offlineAdminCapabilityModel,
  deleteAdminCapabilityModel,
  listAdminDicts,
  createAdminDict,
  updateAdminDict,
  deleteAdminDict,
  listAdminJobs,
  toggleAdminJob,
  runAdminJob,
  listAdminJobRuns,
  listAdminAiLogs,
  listAdminTemplateVersions,
  rollbackAdminTemplate,
  previewAdminTemplate,
  listAdminModerationQueue,
  reviewAdminModeration,
  listAdminRbacRoles,
  listAdminRbacPermissions,
  createAdminRbacRole,
  updateAdminRbacRole,
  deleteAdminRbacRole,
  listAdminRbacUsers,
  assignAdminRbacUserRole,
  listAdminRbacAuditLogs,
} from "../api.js";
import { getToken, getUser } from "../auth.js";
import {
  esc,
  formatDate,
  renderTags,
  CATEGORY_NAMES,
  DIFFICULTY_NAMES,
  DIFFICULTY_LABELS,
  DIMENSION_NAMES,
} from "../utils.js";

const PAGE_SIZE = 20;

/* ---------------- 轻量 toast ---------------- */

let toastTimer = null;
function toast(message) {
  let el = document.querySelector(".toast.admin-toast");
  if (!el) {
    el = document.createElement("div");
    el.className = "toast admin-toast";
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.classList.remove("hidden");
  if (toastTimer) {
    clearTimeout(toastTimer);
  }
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2200);
}

/* ---------------- 角色与状态徽章 ---------------- */

function statusBadge(status) {
  const active = status !== "disabled";
  const label = active ? "正常" : "已封禁";
  const cls = active ? "status-active" : "status-disabled";
  return `<span class="badge ${cls}">${label}</span>`;
}

function roleBadge(role) {
  const admin = role === "admin";
  const label = admin ? "管理员" : "普通用户";
  const cls = admin ? "role-admin" : "role-candidate";
  return `<span class="badge ${cls}">${label}</span>`;
}

/* ---------------- 通用小组件 ---------------- */

function paginationHtml(prefix) {
  return `
    <div class="admin-pagination">
      <button type="button" class="btn btn-secondary btn-small" id="${prefix}-prev">上一页</button>
      <span id="${prefix}-page-info" class="muted"></span>
      <button type="button" class="btn btn-secondary btn-small" id="${prefix}-next">下一页</button>
    </div>`;
}

function bindPager(scope, prefix, state, reload) {
  scope.querySelector(`#${prefix}-prev`).addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      reload();
    }
  });
  scope.querySelector(`#${prefix}-next`).addEventListener("click", () => {
    state.page += 1;
    reload();
  });
}

function paintPager(scope, prefix, state, total) {
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  scope.querySelector(`#${prefix}-page-info`).textContent = `第 ${state.page} / ${totalPages} 页`;
  scope.querySelector(`#${prefix}-prev`).disabled = state.page <= 1;
  scope.querySelector(`#${prefix}-next`).disabled = state.page >= totalPages;
}

function loadingRow(colspan) {
  return `<tr><td colspan="${colspan}"><div class="loading">加载中…</div></td></tr>`;
}

function emptyRow(colspan, text = "暂无数据") {
  return `<tr><td colspan="${colspan}"><div class="empty-state"><p class="empty-text">${esc(text)}</p></div></td></tr>`;
}

function errorRow(colspan, message) {
  return `<tr><td colspan="${colspan}"><div class="alert alert-error" role="alert">加载失败：${esc(message)}</div></td></tr>`;
}

function field(label, inner, { required = false, hint = "" } = {}) {
  return `
    <div class="field">
      <label class="label">${esc(label)}${required ? '<span class="required-mark">*</span>' : ""}</label>
      ${inner}
      ${hint ? `<div class="field-hint muted">${esc(hint)}</div>` : ""}
    </div>`;
}

function openViewModal(title, bodyHtml) {
  const overlay = document.createElement("div");
  overlay.className = "admin-modal-overlay";
  overlay.setAttribute("role", "dialog");
  overlay.setAttribute("aria-modal", "true");
  overlay.innerHTML = `
    <div class="admin-modal">
      <div class="admin-modal-head">
        <h3 class="admin-modal-title">${esc(title)}</h3>
        <button type="button" class="btn btn-ghost btn-small" data-modal-close>关闭</button>
      </div>
      <div class="admin-modal-body">${bodyHtml}</div>
    </div>`;
  document.body.appendChild(overlay);
  const close = () => overlay.remove();
  overlay.querySelector("[data-modal-close]").addEventListener("click", close);
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close();
  });
  return { overlay, close };
}

function openFormModal({ title, bodyHtml, submitLabel = "保存", onSubmit }) {
  const overlay = document.createElement("div");
  overlay.className = "admin-modal-overlay";
  overlay.setAttribute("role", "dialog");
  overlay.setAttribute("aria-modal", "true");
  overlay.innerHTML = `
    <div class="admin-modal">
      <div class="admin-modal-head">
        <h3 class="admin-modal-title">${esc(title)}</h3>
        <button type="button" class="btn btn-ghost btn-small" data-modal-close>关闭</button>
      </div>
      <div class="admin-modal-body">
        <form class="admin-modal-form" novalidate>
          ${bodyHtml}
          <div class="admin-modal-actions">
            <button type="button" class="btn btn-secondary" data-modal-close>取消</button>
            <button type="submit" class="btn btn-primary">${esc(submitLabel)}</button>
          </div>
        </form>
      </div>
    </div>`;
  document.body.appendChild(overlay);
  const close = () => overlay.remove();
  overlay.querySelectorAll("[data-modal-close]").forEach((btn) => {
    btn.addEventListener("click", close);
  });
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close();
  });
  const form = overlay.querySelector("form");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submitBtn = form.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    try {
      await onSubmit(form, close);
    } catch (error) {
      toast(error.message || "操作失败");
    } finally {
      submitBtn.disabled = false;
    }
  });
  return { overlay, close, form };
}

function splitTags(raw) {
  return String(raw || "")
    .split(/[,，]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function parseJsonField(raw, label, { expectObject = false } = {}) {
  const text = String(raw || "").trim();
  if (!text) {
    return { ok: true, value: undefined };
  }
  try {
    const value = JSON.parse(text);
    if (expectObject && (typeof value !== "object" || value === null || Array.isArray(value))) {
      return { ok: false, message: `${label}需为 JSON 对象` };
    }
    return { ok: true, value };
  } catch (_error) {
    return { ok: false, message: `${label}不是合法 JSON` };
  }
}

function dimensionLabel(key) {
  return DIMENSION_NAMES[key] || key;
}

/* ---------------- 数据看板 ---------------- */

const TABS = [
  { id: "dashboard", label: "数据看板" },
  { id: "users", label: "用户管理", init: bindUsers },
  { id: "positions", label: "岗位", init: initPositions },
  { id: "questions", label: "题库", init: initQuestions },
  { id: "knowledge", label: "知识点", init: initKnowledge },
  { id: "templates", label: "面试模板", init: initTemplates },
  { id: "scoring", label: "评分规则", init: initScoring },
  { id: "moderation", label: "内容审核", init: initModeration },
  { id: "feedback", label: "反馈", init: initFeedback },
  { id: "funnel", label: "漏斗", init: initFunnel },
  { id: "ops", label: "运维", init: initOps },
  { id: "dimensions", label: "能力维度", init: initDimensions },
  { id: "capmodels", label: "能力模型", init: initCapModels },
  { id: "settings", label: "系统参数", init: initSettings },
  { id: "dicts", label: "字典参数", init: initDicts },
  { id: "jobs", label: "定时任务", init: initJobs },
  { id: "ailogs", label: "AI 日志", init: initAiLogs },
  { id: "rbac", label: "角色权限", init: initRbac },
];

// 按当前用户 RBAC 权限过滤可见 Tab：permissions 含 "*" 全部可见，
// 否则仅显示模块本身或其 :view 权限命中的 Tab。
function permittedTabs() {
  const user = getUser() || {};
  const perms = Array.isArray(user.permissions) ? user.permissions : [];
  if (user.role === "admin" || perms.includes("*")) {
    return TABS;
  }
  return TABS.filter(
    (tab) => perms.includes(tab.id) || perms.includes(`${tab.id}:view`),
  );
}

function renderDashboard(container) {
  const tabs = permittedTabs();
  const tabButtons = tabs.map(
    (tab, index) => `
      <button type="button" class="tab-btn${index === 0 ? " active" : ""}" data-tab="${tab.id}" role="tab">${tab.label}</button>`,
  ).join("");
  const panels = tabs.map((tab, index) => {
    const hidden = index === 0 ? "" : " hidden";
    if (tab.id === "dashboard") {
      return `
      <div id="admin-dashboard" class="admin-tab-panel">
        <div id="dashboard-stats" class="admin-stats-grid">
          <div class="admin-stat-card"><div class="admin-stat-label">总用户数</div><div class="admin-stat-value">—</div></div>
          <div class="admin-stat-card"><div class="admin-stat-label">总面试数</div><div class="admin-stat-value">—</div></div>
          <div class="admin-stat-card"><div class="admin-stat-label">完成率</div><div class="admin-stat-value">—</div></div>
          <div class="admin-stat-card"><div class="admin-stat-label">平均分</div><div class="admin-stat-value">—</div></div>
          <div class="admin-stat-card"><div class="admin-stat-label">近 7 日新增用户</div><div class="admin-stat-value">—</div></div>
        </div>

        <div class="card">
          <div class="card-head"><h2 class="card-title">近 7 日面试趋势</h2></div>
          <div id="trend-chart" class="admin-bar-chart"><div class="loading">加载中…</div></div>
        </div>

        <div class="admin-two-col">
          <div class="card">
            <div class="card-head"><h2 class="card-title">薄弱知识点 Top10</h2></div>
            <div id="weak-points" class="admin-list"><div class="loading">加载中…</div></div>
          </div>
          <div class="card">
            <div class="card-head"><h2 class="card-title">岗位分布 Top5</h2></div>
            <div id="jobs-top" class="admin-list"><div class="loading">加载中…</div></div>
          </div>
        </div>
      </div>`;
    }
    if (tab.id === "users") {
      return `
      <div id="admin-users" class="admin-tab-panel hidden">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">用户管理</h2>
              <p class="muted">查看用户数据、封禁/解封、切换角色、重置密码、查看面试记录</p>
            </div>
          </div>

          <div class="admin-users-toolbar">
            <div class="admin-filter-group">
              <input type="text" id="admin-user-q" placeholder="搜索用户名 / 昵称 / 手机号" maxlength="50" />
              <button type="button" class="btn btn-secondary btn-small" id="admin-user-search">搜索</button>
            </div>
            <div class="admin-filter-group">
              <label class="label" for="admin-status-filter">状态</label>
              <select id="admin-status-filter">
                <option value="">全部</option>
                <option value="active">正常</option>
                <option value="disabled">已封禁</option>
              </select>
            </div>
            <div id="admin-users-total" class="muted"></div>
          </div>

          <div class="admin-table-wrap">
            <table class="admin-table">
              <thead>
                <tr>
                  <th>用户名</th>
                  <th>昵称</th>
                  <th>手机号</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th>面试数</th>
                  <th>简历数</th>
                  <th>平均分</th>
                  <th>最近登录</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody id="admin-users-body"><tr><td colspan="10"><div class="loading">加载中…</div></td></tr></tbody>
            </table>
          </div>

          <div class="admin-pagination">
            <button type="button" class="btn btn-secondary btn-small" id="admin-prev">上一页</button>
            <span id="admin-page-info" class="muted"></span>
            <button type="button" class="btn btn-secondary btn-small" id="admin-next">下一页</button>
          </div>
        </div>
      </div>`;
    }
    return `<div id="admin-${tab.id}" class="admin-tab-panel${hidden}"></div>`;
  }).join("");

  container.innerHTML = `
    <section class="page admin-page">
      <div class="page-head">
        <div>
          <h1>运营后台</h1>
          <p class="page-sub">平台运营数据与内容管理</p>
        </div>
      </div>

      <div class="tabs" role="tablist">${tabButtons}</div>
      ${panels}
    </section>
  `;

  bindTabs(container, tabs);
  const first = tabs[0];
  if (first && first.id === "dashboard") {
    loadDashboard(container);
  } else if (first && typeof first.init === "function") {
    first.init(container);
  }
}

function bindTabs(container, tabs = TABS) {
  const buttons = container.querySelectorAll(".tab-btn");
  const inited = new Set([tabs[0] ? tabs[0].id : "dashboard"]);
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.tab;
      buttons.forEach((b) => b.classList.toggle("active", b === btn));
      tabs.forEach((def) => {
        const panel = container.querySelector(`#admin-${def.id}`);
        if (panel) {
          panel.classList.toggle("hidden", def.id !== tab);
        }
      });
      const def = tabs.find((item) => item.id === tab);
      if (def && typeof def.init === "function" && !inited.has(tab)) {
        inited.add(tab);
        def.init(container);
      }
    });
  });
}

async function loadDashboard(container) {
  try {
    const data = await getDashboard();
    paintStats(container, data);
    paintTrend(container, Array.isArray(data.trend_7d) ? data.trend_7d : []);
    paintWeakPoints(container, Array.isArray(data.weak_points_top10) ? data.weak_points_top10 : []);
    paintJobs(container, Array.isArray(data.jobs_top5) ? data.jobs_top5 : []);
  } catch (error) {
    container.querySelector("#dashboard-stats").innerHTML =
      `<div class="alert alert-error" role="alert">加载看板失败：${esc(error.message)}</div>`;
  }
}

function paintStats(container, data) {
  const completion = data.completion_rate == null ? "—" : `${Math.round(Number(data.completion_rate) * 100)}%`;
  const avgScore = data.avg_score == null ? "—" : String(Math.round(Number(data.avg_score)));
  const cards = [
    { label: "总用户数", value: data.total_users },
    { label: "总面试数", value: data.total_interviews },
    { label: "完成率", value: completion },
    { label: "平均分", value: avgScore },
    { label: "近 7 日新增用户", value: data.new_users_7d },
  ];
  container.querySelector("#dashboard-stats").innerHTML = cards
    .map(
      (c) => `
      <div class="admin-stat-card">
        <div class="admin-stat-label">${esc(c.label)}</div>
        <div class="admin-stat-value">${esc(c.value == null ? "—" : c.value)}</div>
      </div>`,
    )
    .join("");
}

function paintTrend(container, trend) {
  const wrap = container.querySelector("#trend-chart");
  if (!trend.length) {
    wrap.innerHTML = '<div class="empty-state"><p class="empty-text">暂无数据</p></div>';
    return;
  }
  const max = Math.max(...trend.map((d) => Number(d.count) || 0), 1);
  wrap.innerHTML = `
    <div class="admin-bars">
      ${trend
        .map((d) => {
          const count = Number(d.count) || 0;
          const heightPct = Math.max(4, Math.round((count / max) * 100));
          const mmdd = formatMMDD(d.date);
          return `
            <div class="admin-bar-col" title="${esc(mmdd)}：${count}">
              <div class="admin-bar-value">${count}</div>
              <div class="admin-bar" style="height:${heightPct}%"></div>
              <div class="admin-bar-label">${esc(mmdd)}</div>
            </div>`;
        })
        .join("")}
    </div>`;
}

function formatMMDD(value) {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return String(value).slice(5, 10);
  }
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function paintWeakPoints(container, items) {
  const wrap = container.querySelector("#weak-points");
  if (!items.length) {
    wrap.innerHTML = '<div class="empty-state"><p class="empty-text">暂无数据</p></div>';
    return;
  }
  const max = Math.max(...items.map((i) => Number(i.count) || 0), 1);
  wrap.innerHTML = items
    .map((i, index) => {
      const count = Number(i.count) || 0;
      const pct = Math.round((count / max) * 100);
      return `
        <div class="admin-list-row">
          <div class="admin-list-head">
            <span class="admin-list-rank">${index + 1}</span>
            <span class="admin-list-name">${esc(i.name)}</span>
            <span class="admin-list-count">${count}</span>
          </div>
          <div class="admin-progress"><div class="admin-progress-bar" style="width:${pct}%"></div></div>
        </div>`;
    })
    .join("");
}

function paintJobs(container, items) {
  const wrap = container.querySelector("#jobs-top");
  if (!items.length) {
    wrap.innerHTML = '<div class="empty-state"><p class="empty-text">暂无数据</p></div>';
    return;
  }
  const max = Math.max(...items.map((i) => Number(i.count) || 0), 1);
  wrap.innerHTML = items
    .map((i, index) => {
      const count = Number(i.count) || 0;
      const pct = Math.round((count / max) * 100);
      return `
        <div class="admin-list-row">
          <div class="admin-list-head">
            <span class="admin-list-rank">${index + 1}</span>
            <span class="admin-list-name">${esc(i.job_title)}</span>
            <span class="admin-list-count">${count}</span>
          </div>
          <div class="admin-progress"><div class="admin-progress-bar" style="width:${pct}%"></div></div>
        </div>`;
    })
    .join("");
}

/* ---------------- 用户管理 ---------------- */

function bindUsers(container) {
  const state = { page: 1, status: "", q: "" };
  const statusFilter = container.querySelector("#admin-status-filter");
  const searchInput = container.querySelector("#admin-user-q");
  const prevBtn = container.querySelector("#admin-prev");
  const nextBtn = container.querySelector("#admin-next");

  statusFilter.addEventListener("change", () => {
    state.status = statusFilter.value;
    state.page = 1;
    loadUsers(container, state);
  });
  const doSearch = () => {
    state.q = searchInput.value.trim();
    state.page = 1;
    loadUsers(container, state);
  };
  container.querySelector("#admin-user-search").addEventListener("click", doSearch);
  searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      doSearch();
    }
  });
  prevBtn.addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      loadUsers(container, state);
    }
  });
  nextBtn.addEventListener("click", () => {
    state.page += 1;
    loadUsers(container, state);
  });

  const tbody = container.querySelector("#admin-users-body");
  tbody.addEventListener("click", (event) => handleUserAction(event, container, state));

  loadUsers(container, state);
}

async function loadUsers(container, state) {
  const tbody = container.querySelector("#admin-users-body");
  const totalEl = container.querySelector("#admin-users-total");
  const pageInfo = container.querySelector("#admin-page-info");
  const prevBtn = container.querySelector("#admin-prev");
  const nextBtn = container.querySelector("#admin-next");

  tbody.innerHTML = '<tr><td colspan="10"><div class="loading">加载中…</div></td></tr>';
  try {
    const data = await listAdminUsers(state.page, PAGE_SIZE, {
      q: state.q,
      status: state.status,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

    totalEl.textContent = `共 ${total} 位用户`;
    pageInfo.textContent = `第 ${state.page} / ${totalPages} 页`;
    prevBtn.disabled = state.page <= 1;
    nextBtn.disabled = state.page >= totalPages;

    if (!items.length) {
      tbody.innerHTML = '<tr><td colspan="10"><div class="empty-state"><p class="empty-text">暂无用户</p></div></td></tr>';
      return;
    }
    tbody.innerHTML = items.map((u) => userRow(u)).join("");
  } catch (error) {
    tbody.innerHTML = `<tr><td colspan="10"><div class="alert alert-error" role="alert">加载失败：${esc(error.message)}</div></td></tr>`;
  }
}

function userRow(u) {
  const me = getUser() || {};
  const isSelf = String(u.id) === String(me.id);
  const isLocal = u.username === "local";
  const banned = u.status === "disabled";
  const roleToggleLabel = u.role === "admin" ? "设为普通" : "设为管理员";
  const disableRole = isSelf || isLocal; // 不能改自己或 local 的角色
  const banHint = banned && u.ban_reason
    ? `<div class="admin-ban-note muted">${esc(u.ban_reason)}${u.banned_until ? ` · 至 ${esc(u.banned_until)}` : " · 永久"}</div>`
    : "";

  return `
    <tr data-user-id="${esc(u.id)}">
      <td>${esc(u.username)}${u.is_guest ? ' <span class="badge badge-neutral">游客</span>' : ""}</td>
      <td>${esc(u.nickname || "—")}</td>
      <td class="muted">${esc(u.phone_masked || "—")}</td>
      <td>${roleBadge(u.role)}</td>
      <td>${statusBadge(u.status)}${banHint}</td>
      <td>${esc(u.interview_count ?? 0)}</td>
      <td>${esc(u.resume_count ?? 0)}</td>
      <td>${u.avg_score == null ? "—" : esc(u.avg_score)}</td>
      <td class="muted">${u.last_login_at ? esc(formatDate(u.last_login_at)) : "—"}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="detail" data-id="${esc(u.id)}">详情</button>
        ${
          banned
            ? `<button type="button" class="btn btn-secondary btn-small" data-action="unban" data-id="${esc(u.id)}">解封</button>`
            : `<button type="button" class="btn btn-danger btn-small" data-action="ban" data-id="${esc(u.id)}" data-username="${esc(u.username)}" ${isSelf || isLocal ? "disabled" : ""}>封禁</button>`
        }
        <button type="button" class="btn btn-secondary btn-small" data-action="toggle-role" data-id="${esc(u.id)}" ${disableRole ? "disabled" : ""}>${roleToggleLabel}</button>
        <button type="button" class="btn btn-secondary btn-small" data-action="reset-password" data-id="${esc(u.id)}">重置密码</button>
        <button type="button" class="btn btn-secondary btn-small" data-action="view-interviews" data-id="${esc(u.id)}" data-username="${esc(u.username)}">查看面试</button>
      </td>
    </tr>`;
}

async function handleUserAction(event, container, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const action = trigger.dataset.action;

  if (action === "ban") {
    openBanModal(id, trigger.dataset.username, () => loadUsers(container, state));
    return;
  }

  if (action === "unban") {
    if (!window.confirm("确认解除该用户的封禁？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await unbanAdminUser(id);
      toast("已解封该用户");
      loadUsers(container, state);
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
    return;
  }

  if (action === "detail") {
    showUserDetailModal(id);
    return;
  }

  if (action === "toggle-role") {
    const isAdmin = trigger.textContent.trim() === "设为普通";
    const nextRole = isAdmin ? "candidate" : "admin";
    if (!window.confirm(`确认将该用户设为${nextRole === "admin" ? "管理员" : "普通用户"}？`)) {
      return;
    }
    trigger.disabled = true;
    try {
      await updateAdminUser(id, { role: nextRole });
      toast(nextRole === "admin" ? "已设为管理员" : "已设为普通用户");
      loadUsers(container, state);
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
    return;
  }

  if (action === "reset-password") {
    const newPassword = window.prompt("请输入新密码（至少 6 位）：");
    if (newPassword === null) {
      return;
    }
    if (newPassword.length < 6) {
      toast("密码至少 6 位");
      return;
    }
    trigger.disabled = true;
    try {
      await resetAdminPassword(id, newPassword);
      toast("密码已重置");
    } catch (error) {
      toast(error.message);
    } finally {
      trigger.disabled = false;
    }
    return;
  }

  if (action === "view-interviews") {
    showInterviewsModal(id, trigger.dataset.username);
    return;
  }
}

/* ---------------- 用户详情与封禁弹窗 ---------------- */

const CONSENT_LABELS = {
  terms: "用户协议",
  privacy: "隐私政策",
  av_capture: "音视频采集",
  ai_eval: "AI 评估",
};

function openBanModal(userId, username, onDone) {
  openFormModal({
    title: `封禁用户 ${username || ""}`,
    bodyHtml: `
      <div class="field">
        <label class="label">封禁原因<span class="required-mark">*</span></label>
        <input type="text" name="reason" maxlength="100" placeholder="如：发布违规内容 / 恶意刷面试" />
      </div>
      <div class="field">
        <label class="label">封禁时长</label>
        <select name="days">
          <option value="0">永久封禁</option>
          <option value="1">1 天</option>
          <option value="7">7 天</option>
          <option value="30">30 天</option>
          <option value="90">90 天</option>
        </select>
        <div class="field-hint muted">封禁后该用户全部登录会话立即失效，登录时会提示封禁原因。</div>
      </div>`,
    submitLabel: "确认封禁",
    onSubmit: async (form, close) => {
      const reasonInput = form.querySelector('[name="reason"]');
      const reason = reasonInput.value.trim();
      if (!reason) {
        toast("请填写封禁原因");
        reasonInput.focus();
        return;
      }
      const days = Number(form.querySelector('[name="days"]').value) || 0;
      await banAdminUser(userId, { reason, days });
      toast("已封禁该用户");
      close();
      if (typeof onDone === "function") {
        onDone();
      }
    },
  });
}

function showUserDetailModal(userId) {
  const { overlay } = openViewModal("用户详情", '<div class="loading">加载中…</div>');
  const body = overlay.querySelector(".admin-modal-body");
  getAdminUserDetail(userId)
    .then((data) => {
      const user = (data && data.user) || {};
      const stats = (data && data.stats) || {};
      const consents = Array.isArray(data && data.consents) ? data.consents : [];
      const recent = Array.isArray(data && data.recent_interviews)
        ? data.recent_interviews
        : [];
      const rows = [
        ["用户名", user.username || "—"],
        ["昵称", user.nickname || "—"],
        ["手机号", user.phone_masked || "—"],
        ["角色", user.role === "admin" ? "管理员" : "普通用户"],
        ["状态", user.status === "disabled" ? "已封禁" : "正常"],
        ["注册时间", user.created_at ? formatDate(user.created_at) : "—"],
        ["最近登录", user.last_login_at ? formatDate(user.last_login_at) : "—"],
        [
          "封禁信息",
          user.ban_reason
            ? `${user.ban_reason}${user.banned_until ? `（至 ${user.banned_until}）` : "（永久）"}`
            : "—",
        ],
      ];
      body.innerHTML = `
        <div class="admin-detail-grid">
          ${rows
            .map(
              ([label, value]) => `
            <div class="admin-detail-item">
              <span class="admin-detail-label">${esc(label)}</span>
              <span class="admin-detail-value">${esc(value)}</span>
            </div>`,
            )
            .join("")}
        </div>
        <div class="admin-stats-grid admin-detail-stats">
          <div class="admin-stat-card"><div class="admin-stat-label">面试数</div><div class="admin-stat-value">${esc(stats.interviews ?? 0)}</div></div>
          <div class="admin-stat-card"><div class="admin-stat-label">已完成</div><div class="admin-stat-value">${esc(stats.finished ?? 0)}</div></div>
          <div class="admin-stat-card"><div class="admin-stat-label">简历数</div><div class="admin-stat-value">${esc(stats.resumes ?? 0)}</div></div>
          <div class="admin-stat-card"><div class="admin-stat-label">平均分</div><div class="admin-stat-value">${stats.avg_score == null ? "—" : esc(stats.avg_score)}</div></div>
        </div>
        <h3 class="admin-detail-title">协议同意记录</h3>
        ${
          consents.length
            ? `<table class="admin-table">
                <thead><tr><th>协议</th><th>状态</th><th>版本</th><th>同意时间</th></tr></thead>
                <tbody>
                  ${consents
                    .map(
                      (item) => `
                    <tr>
                      <td>${esc(CONSENT_LABELS[item.consent_type] || item.consent_type)}</td>
                      <td>${item.granted ? '<span class="badge status-active">已同意</span>' : '<span class="badge status-disabled">未同意</span>'}</td>
                      <td class="muted">${esc(item.version || "—")}</td>
                      <td class="muted">${item.granted_at ? esc(formatDate(item.granted_at)) : "—"}</td>
                    </tr>`,
                    )
                    .join("")}
                </tbody>
              </table>`
            : '<div class="empty-state"><p class="empty-text">暂无同意记录</p></div>'
        }
        <h3 class="admin-detail-title">最近面试</h3>
        ${
          recent.length
            ? `<table class="admin-table">
                <thead><tr><th>岗位</th><th>状态</th><th>创建时间</th></tr></thead>
                <tbody>
                  ${recent
                    .map(
                      (item) => `
                    <tr>
                      <td>${esc(item.job_title || "—")}</td>
                      <td class="muted">${esc(item.status || "—")}</td>
                      <td class="muted">${item.created_at ? esc(formatDate(item.created_at)) : "—"}</td>
                    </tr>`,
                    )
                    .join("")}
                </tbody>
              </table>`
            : '<div class="empty-state"><p class="empty-text">暂无面试记录</p></div>'
        }`;
    })
    .catch((error) => {
      body.innerHTML = `<div class="alert alert-error" role="alert">加载失败：${esc(error.message)}</div>`;
    });
}

/* ---------------- 面试列表弹窗 ---------------- */

function showInterviewsModal(userId, username) {
  let page = 1;
  const overlay = document.createElement("div");
  overlay.className = "admin-modal-overlay";
  overlay.setAttribute("role", "dialog");
  overlay.setAttribute("aria-modal", "true");
  overlay.innerHTML = `
    <div class="admin-modal">
      <div class="admin-modal-head">
        <h3 class="admin-modal-title">${esc(username)} 的面试记录</h3>
        <button type="button" class="btn btn-ghost btn-small" data-modal-close>关闭</button>
      </div>
      <div class="admin-modal-body">
        <div id="admin-interviews-list"><div class="loading">加载中…</div></div>
        <div class="admin-pagination">
          <button type="button" class="btn btn-secondary btn-small" id="modal-prev">上一页</button>
          <span id="modal-page-info" class="muted"></span>
          <button type="button" class="btn btn-secondary btn-small" id="modal-next">下一页</button>
        </div>
      </div>
    </div>`;
  document.body.appendChild(overlay);

  const list = overlay.querySelector("#admin-interviews-list");
  const pageInfo = overlay.querySelector("#modal-page-info");
  const prevBtn = overlay.querySelector("#modal-prev");
  const nextBtn = overlay.querySelector("#modal-next");

  const close = () => overlay.remove();
  overlay.querySelector("[data-modal-close]").addEventListener("click", close);
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close();
  });

  async function load() {
    list.innerHTML = '<div class="loading">加载中…</div>';
    try {
      const data = await getUserInterviews(userId, page, 10);
      const items = Array.isArray(data.items) ? data.items : (Array.isArray(data) ? data : []);
      const total = Number(data.total) || items.length;
      const totalPages = Math.max(1, Math.ceil(total / 10));
      pageInfo.textContent = `第 ${page} / ${totalPages} 页`;
      prevBtn.disabled = page <= 1;
      nextBtn.disabled = page >= totalPages;
      if (!items.length) {
        list.innerHTML = '<div class="empty-state"><p class="empty-text">暂无面试记录</p></div>';
        return;
      }
      list.innerHTML = `
        <table class="admin-table">
          <thead><tr><th>岗位</th><th>状态</th><th>分数</th><th>创建时间</th></tr></thead>
          <tbody>
            ${items
              .map(
                (iv) => `
                <tr>
                  <td>${esc(iv.job_title || "—")}</td>
                  <td>${esc(iv.status || "—")}</td>
                  <td>${iv.score == null ? "—" : esc(iv.score)}</td>
                  <td class="muted">${esc(formatDate(iv.created_at))}</td>
                </tr>`,
              )
              .join("")}
          </tbody>
        </table>`;
    } catch (error) {
      list.innerHTML = `<div class="alert alert-error" role="alert">加载失败：${esc(error.message)}</div>`;
    }
  }

  prevBtn.addEventListener("click", () => {
    if (page > 1) {
      page -= 1;
      load();
    }
  });
  nextBtn.addEventListener("click", () => {
    page += 1;
    load();
  });

  load();
}

/* ---------------- 岗位管理 ---------------- */

function positionStatusBadge(status) {
  return status === "active"
    ? '<span class="badge status-active">已上架</span>'
    : '<span class="badge status-offline">已下架</span>';
}

function initPositions(container) {
  const panel = container.querySelector("#admin-positions");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">岗位管理</h2>
          <p class="muted">维护招聘岗位，支持搜索、上架/下架与删除</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" id="pos-create">新增岗位</button>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <input type="text" id="pos-q" placeholder="岗位关键词">
          <select id="pos-status">
            <option value="">全部状态</option>
            <option value="active">已上架</option>
            <option value="offline">已下架</option>
          </select>
          <button type="button" class="btn btn-secondary btn-small" id="pos-search">查询</button>
        </div>
        <div id="pos-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>岗位</th><th>公司</th><th>城市</th><th>经验 / 学历</th><th>技能</th><th>状态</th><th>创建时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="pos-body"></tbody>
        </table>
      </div>
      ${paginationHtml("pos")}
    </div>`;

  const state = { page: 1, q: "", status: "", cache: new Map() };
  const reload = () => loadPositions(panel, state);

  panel.querySelector("#pos-search").addEventListener("click", () => {
    state.q = panel.querySelector("#pos-q").value.trim();
    state.status = panel.querySelector("#pos-status").value;
    state.page = 1;
    reload();
  });
  panel.querySelector("#pos-q").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      panel.querySelector("#pos-search").click();
    }
  });
  bindPager(panel, "pos", state, reload);
  panel.querySelector("#pos-create").addEventListener("click", () => openPositionModal(null, reload));
  panel.querySelector("#pos-body").addEventListener("click", (event) => handlePositionAction(event, panel, state));

  reload();
}

async function loadPositions(panel, state) {
  const tbody = panel.querySelector("#pos-body");
  tbody.innerHTML = loadingRow(8);
  try {
    const data = await listAdminPositions({
      q: state.q,
      status: state.status,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    state.cache = new Map(items.map((p) => [String(p.id), p]));
    panel.querySelector("#pos-total").textContent = `共 ${total} 个岗位`;
    paintPager(panel, "pos", state, total);
    tbody.innerHTML = items.length ? items.map(positionRow).join("") : emptyRow(8, "暂无岗位");
  } catch (error) {
    tbody.innerHTML = errorRow(8, error.message);
  }
}

function positionRow(p) {
  const toggleLabel = p.status === "active" ? "下架" : "上架";
  const toggleCls = p.status === "active" ? "btn-danger" : "btn-secondary";
  return `
    <tr>
      <td>${esc(p.title)}</td>
      <td>${esc(p.company || "—")}</td>
      <td>${esc(p.city || "—")}</td>
      <td class="muted">${esc([p.experience, p.education].filter(Boolean).join(" / ") || "—")}</td>
      <td><div class="tag-list">${renderTags((p.skills || []).slice(0, 4))}</div></td>
      <td>${positionStatusBadge(p.status)}</td>
      <td class="muted">${esc(formatDate(p.created_at))}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="edit" data-id="${esc(p.id)}">编辑</button>
        <button type="button" class="btn btn-small ${toggleCls}" data-action="toggle" data-id="${esc(p.id)}">${toggleLabel}</button>
        <button type="button" class="btn btn-danger btn-small" data-action="delete" data-id="${esc(p.id)}">删除</button>
      </td>
    </tr>`;
}

async function handlePositionAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const action = trigger.dataset.action;
  const reload = () => loadPositions(panel, state);

  if (action === "edit") {
    const position = state.cache.get(String(id));
    if (position) {
      openPositionModal(position, reload);
    }
    return;
  }

  if (action === "toggle") {
    const position = state.cache.get(String(id));
    if (!position) {
      return;
    }
    const nextStatus = position.status === "active" ? "offline" : "active";
    trigger.disabled = true;
    try {
      await updateAdminPosition(id, { status: nextStatus });
      toast(nextStatus === "active" ? "岗位已上架" : "岗位已下架");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
    return;
  }

  if (action === "delete") {
    if (!window.confirm("确认删除该岗位？若存在相关面试记录将转为下架。")) {
      return;
    }
    trigger.disabled = true;
    try {
      const result = await deleteAdminPosition(id);
      toast(result && result.offlined ? "该岗位存在面试记录，已转为下架" : "岗位已删除");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
  }
}

function openPositionModal(position, onSaved) {
  const isEdit = Boolean(position);
  const p = position || {};
  const bodyHtml = `
    <div class="form-grid">
      ${field("岗位名称", `<input type="text" name="title" maxlength="100" value="${esc(p.title || "")}">`, { required: true })}
      ${field("公司", `<input type="text" name="company" value="${esc(p.company || "")}">`)}
      ${field("行业", `<input type="text" name="industry" value="${esc(p.industry || "")}">`)}
      ${field("城市", `<input type="text" name="city" value="${esc(p.city || "")}">`)}
      ${field("学历要求", `<input type="text" name="education" value="${esc(p.education || "")}" placeholder="如：本科">`)}
      ${field("经验要求", `<input type="text" name="experience" value="${esc(p.experience || "")}" placeholder="如：3-5 年">`)}
      ${field("领域", `<select name="domain">${domainOptions(p.domain || "it")}</select>`, { hint: "IT 类与水生医学类各用一套题库池" })}
      ${field("技能标签", `<input type="text" name="skills" value="${esc((p.skills || []).join(", "))}">`, { hint: "多个技能用逗号分隔" })}
    </div>
    ${field("岗位描述（JD）", `<textarea name="jd_text">${esc(p.jd_text || "")}</textarea>`)}
  `;
  openFormModal({
    title: isEdit ? "编辑岗位" : "新增岗位",
    bodyHtml,
    onSubmit: async (form, close) => {
      const fd = new FormData(form);
      const title = String(fd.get("title") || "").trim();
      if (!title) {
        toast("请填写岗位名称");
        return;
      }
      const payload = {
        title,
        company: String(fd.get("company") || "").trim(),
        industry: String(fd.get("industry") || "").trim(),
        city: String(fd.get("city") || "").trim(),
        education: String(fd.get("education") || "").trim(),
        experience: String(fd.get("experience") || "").trim(),
        domain: String(fd.get("domain") || "").trim() || "it",
        jd_text: String(fd.get("jd_text") || ""),
        skills: splitTags(fd.get("skills")),
      };
      if (isEdit) {
        await updateAdminPosition(position.id, payload);
        toast("岗位已更新");
      } else {
        await createAdminPosition(payload);
        toast("岗位已创建");
      }
      close();
      onSaved();
    },
  });
}

/* ---------------- 题库管理 ---------------- */

function questionStatusBadge(status) {
  const map = {
    pending: ["待审核", "status-pending"],
    approved: ["已通过", "status-active"],
    rejected: ["已拒绝", "status-rejected"],
    offline: ["已下架", "status-offline"],
  };
  const [label, cls] = map[status] || [status || "—", "badge-neutral"];
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}

function difficultyBadge(difficulty) {
  const cls = ["basic", "mid", "hard"].includes(difficulty) ? ` difficulty-${difficulty}` : "";
  const label = DIFFICULTY_NAMES[difficulty] || difficulty || "—";
  return `<span class="difficulty${cls}">${esc(label)}</span>`;
}

/** 抽题计划认得的类别；库里可能存着历史脏值，原样列出来让编辑时看得见。 */
function categoryOptions(current) {
  const values = Object.keys(CATEGORY_NAMES);
  if (current && !values.includes(current)) {
    values.push(current);
  }
  return values.map(
    (value) => `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(CATEGORY_NAMES[value] || value)}</option>`,
  ).join("");
}

const DOMAIN_NAMES = { it: "IT 类", aquatic: "水生医学类" };

function domainOptions(current) {
  const values = Object.keys(DOMAIN_NAMES);
  if (current && !values.includes(current)) {
    values.push(current);
  }
  return values.map(
    (value) => `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(DOMAIN_NAMES[value] || value)}</option>`,
  ).join("");
}

function reviewButtons(q) {
  const buttons = [];
  if (q.status !== "approved") {
    buttons.push('<button type="button" class="btn btn-secondary btn-small" data-action="review" data-status="approved">通过</button>');
  }
  if (q.status === "pending") {
    buttons.push('<button type="button" class="btn btn-secondary btn-small" data-action="review" data-status="rejected">拒绝</button>');
  }
  if (q.status === "approved") {
    buttons.push('<button type="button" class="btn btn-secondary btn-small" data-action="review" data-status="offline">下架</button>');
  }
  return buttons.join("");
}

function initQuestions(container) {
  const panel = container.querySelector("#admin-questions");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">题库管理</h2>
          <p class="muted">支持筛选、审核、删除与 CSV 导入导出；CSV 需含 text、type 两列，type 取 ${Object.values(CATEGORY_NAMES).join(" / ")}</p>
        </div>
        <div class="admin-filter-group">
          <button type="button" class="btn btn-secondary btn-small" id="q-import">导入 CSV</button>
          <button type="button" class="btn btn-secondary btn-small" id="q-export">导出 CSV</button>
          <button type="button" class="btn btn-primary btn-small" id="q-create">新增题目</button>
          <input type="file" id="q-import-file" accept=".csv,text/csv" class="hidden">
        </div>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <input type="text" id="q-q" placeholder="题干关键词">
          <select id="q-status">
            <option value="">全部状态</option>
            <option value="pending">待审核</option>
            <option value="approved">已通过</option>
            <option value="rejected">已拒绝</option>
            <option value="offline">已下架</option>
          </select>
          <select id="q-difficulty">
            <option value="">全部难度</option>
            <option value="basic">基础</option>
            <option value="mid">进阶</option>
            <option value="hard">困难</option>
          </select>
          <input type="text" id="q-type" placeholder="类型，如 technical" style="width:150px">
          <button type="button" class="btn btn-secondary btn-small" id="q-search">查询</button>
        </div>
        <div id="q-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>ID</th><th>题干</th><th>类型</th><th>难度</th><th>状态</th><th>来源</th><th>更新时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="q-body"></tbody>
        </table>
      </div>
      ${paginationHtml("q")}
    </div>`;

  const state = { page: 1, q: "", status: "", difficulty: "", type: "", cache: new Map() };
  const reload = () => loadQuestions(panel, state);

  panel.querySelector("#q-search").addEventListener("click", () => {
    state.q = panel.querySelector("#q-q").value.trim();
    state.status = panel.querySelector("#q-status").value;
    state.difficulty = panel.querySelector("#q-difficulty").value;
    state.type = panel.querySelector("#q-type").value.trim();
    state.page = 1;
    reload();
  });
  panel.querySelector("#q-q").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      panel.querySelector("#q-search").click();
    }
  });
  bindPager(panel, "q", state, reload);
  panel.querySelector("#q-create").addEventListener("click", () => openQuestionModal(null, reload));
  panel.querySelector("#q-body").addEventListener("click", (event) => handleQuestionAction(event, panel, state));

  const fileInput = panel.querySelector("#q-import-file");
  panel.querySelector("#q-import").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    fileInput.value = "";
    if (file) {
      importQuestionsCsv(file, reload);
    }
  });
  panel.querySelector("#q-export").addEventListener("click", (event) => {
    exportQuestionsCsv(state, event.currentTarget);
  });

  reload();
}

async function loadQuestions(panel, state) {
  const tbody = panel.querySelector("#q-body");
  tbody.innerHTML = loadingRow(8);
  try {
    const data = await listAdminQuestions({
      q: state.q,
      status: state.status,
      difficulty: state.difficulty,
      type: state.type,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    state.cache = new Map(items.map((q) => [String(q.id), q]));
    panel.querySelector("#q-total").textContent = `共 ${total} 道题目`;
    paintPager(panel, "q", state, total);
    tbody.innerHTML = items.length ? items.map(questionRow).join("") : emptyRow(8, "暂无题目");
  } catch (error) {
    tbody.innerHTML = errorRow(8, error.message);
  }
}

function questionRow(q) {
  return `
    <tr>
      <td class="muted">#${esc(q.id)}</td>
      <td><span class="admin-cell-text" title="${esc(q.text)}">${esc(q.text)}</span></td>
      <td>${esc(q.type || "—")}</td>
      <td>${difficultyBadge(q.difficulty)}</td>
      <td>${questionStatusBadge(q.status)}</td>
      <td class="muted">${esc(q.source || "—")}</td>
      <td class="muted">${esc(formatDate(q.updated_at))}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="edit" data-id="${esc(q.id)}">编辑</button>
        ${reviewButtons(q).replaceAll('data-action="review"', `data-action="review" data-id="${esc(q.id)}"`)}
        <button type="button" class="btn btn-danger btn-small" data-action="delete" data-id="${esc(q.id)}">删除</button>
      </td>
    </tr>`;
}

async function handleQuestionAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const action = trigger.dataset.action;
  const reload = () => loadQuestions(panel, state);

  if (action === "edit") {
    const question = state.cache.get(String(id));
    if (question) {
      openQuestionModal(question, reload);
    }
    return;
  }

  if (action === "review") {
    const status = trigger.dataset.status;
    const labelMap = { approved: "通过", rejected: "拒绝", offline: "下架" };
    trigger.disabled = true;
    try {
      await reviewAdminQuestion(id, { status });
      toast(`已${labelMap[status] || "处理"}`);
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
    return;
  }

  if (action === "delete") {
    if (!window.confirm("确认删除该题目？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await deleteAdminQuestion(id);
      toast("题目已删除");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
  }
}

function openQuestionModal(question, onSaved) {
  const isEdit = Boolean(question);
  const q = question || {};
  const difficulty = ["basic", "mid", "hard"].includes(q.difficulty) ? q.difficulty : "mid";
  const bodyHtml = `
    ${field("题干", `<textarea name="text">${esc(q.text || "")}</textarea>`, { required: true })}
    <div class="form-grid">
      ${field("类型", `<select name="type">${categoryOptions(q.type || "technical")}</select>`, { hint: "抽题按计划里的类别取题，选错类别的题目不会被抽到" })}
      ${field("难度", `
        <select name="difficulty">
          <option value="basic"${difficulty === "basic" ? " selected" : ""}>基础</option>
          <option value="mid"${difficulty === "mid" ? " selected" : ""}>进阶</option>
          <option value="hard"${difficulty === "hard" ? " selected" : ""}>困难</option>
        </select>`)}
      ${field("知识点 ID", `<input type="number" name="knowledge_point_id" min="1" value="${q.knowledge_point_id == null ? "" : esc(q.knowledge_point_id)}">`, { hint: "可选，关联知识点" })}
      ${field("领域", `<select name="domain"><option value="">按知识点推断</option>${domainOptions(q.domain)}</select>`, { hint: "IT 类与水生医学类各用一套题库池" })}
    </div>
    ${field("技能标签", `<input type="text" name="skill_tags" value="${esc((q.skill_tags || []).join(", "))}">`, { hint: "多个标签用逗号分隔" })}
    ${field("答题提示", `<textarea name="hint">${esc(q.hint || "")}</textarea>`)}
    ${field("参考答案", `<textarea name="reference_answer">${esc(q.reference_answer || "")}</textarea>`)}
  `;
  openFormModal({
    title: isEdit ? "编辑题目" : "新增题目",
    bodyHtml,
    onSubmit: async (form, close) => {
      const fd = new FormData(form);
      const text = String(fd.get("text") || "").trim();
      if (!text) {
        toast("请填写题干");
        return;
      }
      const kpRaw = String(fd.get("knowledge_point_id") || "").trim();
      const payload = {
        text,
        type: String(fd.get("type") || "").trim() || "technical",
        difficulty: String(fd.get("difficulty") || "mid"),
        hint: String(fd.get("hint") || ""),
        reference_answer: String(fd.get("reference_answer") || ""),
        skill_tags: splitTags(fd.get("skill_tags")),
      };
      if (kpRaw) {
        payload.knowledge_point_id = Number(kpRaw);
      }
      const domain = String(fd.get("domain") || "").trim();
      if (domain) {
        payload.domain = domain;
      }
      if (isEdit) {
        await updateAdminQuestion(question.id, payload);
        toast("题目已更新");
      } else {
        await createAdminQuestion(payload);
        toast("题目已创建，待审核");
      }
      close();
      onSaved();
    },
  });
}

async function importQuestionsCsv(file, onDone) {
  try {
    const result = await importAdminQuestions(file);
    const imported = Number(result && result.imported) || 0;
    const skipped = Number(result && result.skipped) || 0;
    const errors = result && Array.isArray(result.errors) ? result.errors : [];
    if (errors.length) {
      const lines = errors
        .slice(0, 10)
        .map((e) => `<li>第 ${esc(e.row)} 行：${esc(e.message)}</li>`)
        .join("");
      openViewModal(
        "导入结果",
        `
        <p>成功导入 <strong>${imported}</strong> 条，跳过 <strong>${skipped}</strong> 条。</p>
        <p class="muted">以下行未导入${errors.length > 10 ? `（仅展示前 10 条，共 ${errors.length} 条）` : ""}：</p>
        <ul>${lines}</ul>
      `,
      );
    } else {
      toast(`导入完成：成功 ${imported} 条，跳过 ${skipped} 条`);
    }
  } catch (error) {
    toast(error.message);
  } finally {
    onDone();
  }
}

async function exportQuestionsCsv(state, trigger) {
  trigger.disabled = true;
  try {
    const url = exportAdminQuestionsUrl({ status: state.status });
    const headers = { Accept: "text/csv" };
    const token = getToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
    const response = await fetch(url, { headers });
    if (!response.ok) {
      throw new Error(`导出失败（HTTP ${response.status}）`);
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = "question_bank.csv";
    anchor.target = "_blank";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
    toast("已开始导出 CSV");
  } catch (error) {
    toast(error.message);
  } finally {
    trigger.disabled = false;
  }
}

/* ---------------- 知识点管理 ---------------- */

function initKnowledge(container) {
  const panel = container.querySelector("#admin-knowledge");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">知识点管理</h2>
          <p class="muted">树状层级展示，支持新增子节点、编辑与删除</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" id="kn-create-root">新增根节点</button>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <label class="label" for="kn-domain">领域</label>
          <input type="text" id="kn-domain" placeholder="如：it" style="width:140px">
          <button type="button" class="btn btn-secondary btn-small" id="kn-search">查询</button>
        </div>
        <div id="kn-total" class="muted"></div>
      </div>
      <div id="kn-tree"><div class="loading">加载中…</div></div>
    </div>`;

  const state = { domain: "", cache: new Map() };
  const reload = () => loadKnowledge(panel, state);

  panel.querySelector("#kn-search").addEventListener("click", () => {
    state.domain = panel.querySelector("#kn-domain").value.trim();
    reload();
  });
  panel.querySelector("#kn-create-root").addEventListener("click", () => {
    openKnowledgeModal({ parent: null }, reload);
  });
  panel.querySelector("#kn-tree").addEventListener("click", (event) => handleKnowledgeAction(event, panel, state));

  reload();
}

async function loadKnowledge(panel, state) {
  const tree = panel.querySelector("#kn-tree");
  tree.innerHTML = '<div class="loading">加载中…</div>';
  try {
    const roots = await listAdminKnowledge(state.domain ? { domain: state.domain } : {});
    const list = Array.isArray(roots) ? roots : [];
    state.cache = new Map();
    const html = list.map((node) => knowledgeNodeHtml(node, 0, state.cache)).join("");
    const count = countKnowledgeNodes(list);
    panel.querySelector("#kn-total").textContent = `共 ${count} 个节点`;
    tree.innerHTML = html || '<div class="empty-state"><p class="empty-text">暂无知识点</p></div>';
  } catch (error) {
    tree.innerHTML = `<div class="alert alert-error" role="alert">加载失败：${esc(error.message)}</div>`;
  }
}

function countKnowledgeNodes(list) {
  return (list || []).reduce(
    (sum, node) => sum + 1 + countKnowledgeNodes(node.children || []),
    0,
  );
}

function knowledgeNodeHtml(node, depth, cache) {
  cache.set(String(node.id), node);
  const children = (node.children || [])
    .map((child) => knowledgeNodeHtml(child, depth + 1, cache))
    .join("");
  return `
    <div class="admin-tree-row" style="padding-left:${depth * 24 + 8}px">
      <span class="admin-tree-name">${esc(node.name)}</span>
      <span class="muted">#${esc(node.id)}</span>
      <span class="badge badge-neutral">${esc(node.domain || "it")}</span>
      ${renderTags(node.tags || [])}
      <span class="admin-tree-actions admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="add-child" data-id="${esc(node.id)}">新增子节点</button>
        <button type="button" class="btn btn-secondary btn-small" data-action="edit" data-id="${esc(node.id)}">编辑</button>
        <button type="button" class="btn btn-danger btn-small" data-action="delete" data-id="${esc(node.id)}">删除</button>
      </span>
    </div>${children}`;
}

async function handleKnowledgeAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const action = trigger.dataset.action;
  const node = state.cache.get(String(id));
  const reload = () => loadKnowledge(panel, state);

  if (action === "add-child") {
    if (node) {
      openKnowledgeModal({ parent: node }, reload);
    }
    return;
  }

  if (action === "edit") {
    if (node) {
      openKnowledgeModal({ node }, reload);
    }
    return;
  }

  if (action === "delete") {
    if (!node || !window.confirm(`确认删除知识点「${node.name}」？`)) {
      return;
    }
    trigger.disabled = true;
    try {
      await deleteAdminKnowledge(id);
      toast("知识点已删除");
      reload();
    } catch (error) {
      if (error.code === "KNOWLEDGE_IN_USE" || error.status === 409) {
        toast("该知识点存在子节点或被题目引用，无法删除");
      } else {
        toast(error.message);
      }
      trigger.disabled = false;
    }
  }
}

function openKnowledgeModal({ node = null, parent = null }, onSaved) {
  const isEdit = Boolean(node);
  const k = node || {};
  const parentLabel = isEdit
    ? (k.parent_id ? `#${k.parent_id}` : "根节点")
    : (parent ? parent.name : "根节点");
  const bodyHtml = `
    ${field("父节点", `<input type="text" value="${esc(parentLabel)}" disabled>`)}
    <div class="form-grid">
      ${field("名称", `<input type="text" name="name" maxlength="100" value="${esc(k.name || "")}">`, { required: true })}
      ${field("领域", `<select name="domain">${domainOptions(k.domain || "it")}</select>`, { hint: "IT 类与水生医学类各用一套题库池" })}
    </div>
    ${field("标签", `<input type="text" name="tags" value="${esc((k.tags || []).join(", "))}">`, { hint: "多个标签用逗号分隔" })}
    ${field("描述", `<textarea name="description">${esc(k.description || "")}</textarea>`)}
  `;
  openFormModal({
    title: isEdit ? "编辑知识点" : "新增知识点",
    bodyHtml,
    onSubmit: async (form, close) => {
      const fd = new FormData(form);
      const name = String(fd.get("name") || "").trim();
      if (!name) {
        toast("请填写知识点名称");
        return;
      }
      const payload = {
        name,
        domain: String(fd.get("domain") || "").trim() || "it",
        description: String(fd.get("description") || ""),
        tags: splitTags(fd.get("tags")),
      };
      if (isEdit) {
        await updateAdminKnowledge(node.id, payload);
        toast("知识点已更新");
      } else {
        payload.parent_id = parent ? parent.id : null;
        await createAdminKnowledge(payload);
        toast("知识点已创建");
      }
      close();
      onSaved();
    },
  });
}

/* ---------------- 面试模板 ---------------- */

function templateStatusBadge(status) {
  const map = {
    draft: ["草稿", "status-draft"],
    published: ["已发布", "status-published"],
    offline: ["已下架", "status-offline"],
  };
  const [label, cls] = map[status] || [status || "—", "badge-neutral"];
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}

function initTemplates(container) {
  const panel = container.querySelector("#admin-templates");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">面试模板</h2>
          <p class="muted">配置题量、时长、难度与追问策略；同一领域仅允许一条已发布模板</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" id="tpl-create">新增模板</button>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <label class="label" for="tpl-status">状态</label>
          <select id="tpl-status">
            <option value="">全部</option>
            <option value="draft">草稿</option>
            <option value="published">已发布</option>
            <option value="offline">已下架</option>
          </select>
        </div>
        <div id="tpl-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>名称</th><th>领域</th><th>题数</th><th>时长</th><th>难度</th><th>追问层数</th><th>状态</th><th>版本</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="tpl-body"></tbody>
        </table>
      </div>
    </div>`;

  const state = { status: "", cache: new Map() };
  const reload = () => loadTemplates(panel, state);

  panel.querySelector("#tpl-status").addEventListener("change", (event) => {
    state.status = event.target.value;
    reload();
  });
  panel.querySelector("#tpl-create").addEventListener("click", () => openTemplateModal(null, reload));
  panel.querySelector("#tpl-body").addEventListener("click", (event) => handleTemplateAction(event, panel, state));

  reload();
}

async function loadTemplates(panel, state) {
  const tbody = panel.querySelector("#tpl-body");
  tbody.innerHTML = loadingRow(9);
  try {
    const data = await listAdminTemplates(state.status ? { status: state.status } : {});
    const items = Array.isArray(data) ? data : (Array.isArray(data.items) ? data.items : []);
    state.cache = new Map(items.map((t) => [String(t.id), t]));
    panel.querySelector("#tpl-total").textContent = `共 ${items.length} 个模板`;
    tbody.innerHTML = items.length ? items.map(templateRow).join("") : emptyRow(9, "暂无模板");
  } catch (error) {
    tbody.innerHTML = errorRow(9, error.message);
  }
}

function templateRow(t) {
  const publishBtn = t.status !== "published"
    ? `<button type="button" class="btn btn-secondary btn-small" data-action="publish" data-id="${esc(t.id)}">发布</button>`
    : "";
  const offlineBtn = t.status === "published"
    ? `<button type="button" class="btn btn-secondary btn-small" data-action="offline" data-id="${esc(t.id)}">下架</button>`
    : "";
  const deleteBtn = t.status !== "published"
    ? `<button type="button" class="btn btn-danger btn-small" data-action="delete" data-id="${esc(t.id)}">删除</button>`
    : "";
  return `
    <tr>
      <td>${esc(t.name)}</td>
      <td>${esc(t.domain || "it")}</td>
      <td>${esc(t.question_count ?? "—")}</td>
      <td>${t.duration_minutes == null ? "—" : `${esc(t.duration_minutes)} 分钟`}</td>
      <td>${esc(DIFFICULTY_LABELS[t.difficulty] || t.difficulty || "—")}</td>
      <td>${esc(t.followup_layers ?? 0)}</td>
      <td>${templateStatusBadge(t.status)}</td>
      <td class="muted">v${esc(t.version ?? 1)}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="edit" data-id="${esc(t.id)}">编辑</button>
        ${publishBtn}${offlineBtn}
        <button type="button" class="btn btn-secondary btn-small" data-action="versions" data-id="${esc(t.id)}" data-name="${esc(t.name)}">版本</button>
        <button type="button" class="btn btn-secondary btn-small" data-action="preview" data-id="${esc(t.id)}" data-name="${esc(t.name)}">试跑</button>
        ${deleteBtn}
      </td>
    </tr>`;
}

async function handleTemplateAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const action = trigger.dataset.action;
  const reload = () => loadTemplates(panel, state);

  if (action === "edit") {
    const template = state.cache.get(String(id));
    if (template) {
      openTemplateModal(template, reload);
    }
    return;
  }

  if (action === "publish") {
    if (!window.confirm("发布后将自动下架同领域其他已发布模板，确认发布？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await publishAdminTemplate(id);
      toast("模板已发布");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
    return;
  }

  if (action === "offline") {
    if (!window.confirm("确认下架该模板？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await offlineAdminTemplate(id);
      toast("模板已下架");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
    return;
  }

  if (action === "versions") {
    openTemplateVersionsModal(id, trigger.dataset.name || "", reload);
    return;
  }

  if (action === "preview") {
    openTemplatePreviewModal(id, trigger.dataset.name || "");
    return;
  }

  if (action === "delete") {
    if (!window.confirm("确认删除该模板？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await deleteAdminTemplate(id);
      toast("模板已删除");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
  }
}

function openTemplatePreviewModal(templateId, templateName) {
  const overlay = document.createElement("div");
  overlay.className = "admin-modal-overlay";
  overlay.setAttribute("role", "dialog");
  overlay.setAttribute("aria-modal", "true");
  overlay.innerHTML = `
    <div class="admin-modal" style="max-width:720px;">
      <div class="admin-modal-head">
        <h3 class="admin-modal-title">「${esc(templateName)}」试跑预览（不落库）</h3>
        <button type="button" class="btn btn-ghost btn-small" data-modal-close>关闭</button>
      </div>
      <div class="admin-modal-body">
        <div id="tpl-preview-body"><div class="loading">加载中…</div></div>
      </div>
    </div>`;
  document.body.appendChild(overlay);
  const close = () => overlay.remove();
  overlay.querySelector("[data-modal-close]").addEventListener("click", close);
  overlay.addEventListener("click", (event) => {
    if (event.target === overlay) {
      close();
    }
  });

  const box = overlay.querySelector("#tpl-preview-body");
  previewAdminTemplate(templateId)
    .then((data) => {
      const questions = Array.isArray(data.questions) ? data.questions : [];
      const difficultyLabel = DIFFICULTY_LABELS[data.difficulty] || data.difficulty || "—";
      box.innerHTML = `
        <p class="muted">题量 ${esc(data.question_count)} · 时长 ${esc(data.duration_minutes ?? "—")} 分钟 · 难度 ${esc(difficultyLabel)} · 追问 ${esc(data.followup_layers ?? 0)} 层</p>
        ${data.opening_text ? `<p class="muted">开场白：${esc(data.opening_text)}</p>` : ""}
        <div class="admin-table-wrap">
          <table class="admin-table">
            <thead>
              <tr><th>#</th><th>题目</th><th>类型</th><th>难度</th><th>来源</th></tr>
            </thead>
            <tbody>
              ${questions.map((q) => `
                <tr>
                  <td>${esc(q.idx)}</td>
                  <td><span class="admin-cell-text" title="${esc(q.text)}">${esc(q.text)}</span></td>
                  <td class="muted">${esc(q.category || "—")}</td>
                  <td class="muted">${esc(DIFFICULTY_LABELS[q.difficulty] || q.difficulty || "—")}</td>
                  <td>${q.source === "bank" ? "题库" : "AI 占位"}</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
        ${data.closing_text ? `<p class="muted">结束语：${esc(data.closing_text)}</p>` : ""}`;
    })
    .catch((error) => {
      box.innerHTML = `<div class="alert alert-error" role="alert">加载失败：${esc(error.message)}</div>`;
    });
}

function openTemplateVersionsModal(templateId, templateName, onRollback) {
  const overlay = document.createElement("div");
  overlay.className = "admin-modal-overlay";
  overlay.setAttribute("role", "dialog");
  overlay.setAttribute("aria-modal", "true");
  overlay.innerHTML = `
    <div class="admin-modal" style="max-width:720px;">
      <div class="admin-modal-head">
        <h3 class="admin-modal-title">「${esc(templateName)}」版本历史</h3>
        <button type="button" class="btn btn-ghost btn-small" data-modal-close>关闭</button>
      </div>
      <div class="admin-modal-body">
        <div id="tpl-versions-list"><div class="loading">加载中…</div></div>
      </div>
    </div>`;
  document.body.appendChild(overlay);
  const close = () => overlay.remove();
  overlay.querySelector("[data-modal-close]").addEventListener("click", close);
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close();
  });

  async function load() {
    const box = overlay.querySelector("#tpl-versions-list");
    try {
      const rows = await listAdminTemplateVersions(templateId);
      if (!rows.length) {
        box.innerHTML = '<p class="muted">暂无版本记录</p>';
        return;
      }
      box.innerHTML = `
        <div class="admin-table-wrap">
          <table class="admin-table">
            <thead>
              <tr>
                <th>版本</th><th>名称</th><th>状态</th><th>快照时间</th><th>操作</th>
              </tr>
            </thead>
            <tbody>${rows.map((row) => `
              <tr>
                <td>v${esc(row.version)}</td>
                <td>${esc(row.name)}</td>
                <td>${templateStatusBadge(row.status)}</td>
                <td class="muted">${esc(formatDate(row.snapshot_at))}</td>
                <td>
                  <button type="button" class="btn btn-secondary btn-small"
                    data-rollback-version="${esc(row.version)}">回滚到此版本</button>
                </td>
              </tr>`).join("")}
            </tbody>
          </table>
        </div>`;
    } catch (error) {
      box.innerHTML = `<div class="alert alert-error">加载失败：${esc(error.message)}</div>`;
    }
  }

  overlay.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-rollback-version]");
    if (!btn) {
      return;
    }
    const version = Number(btn.dataset.rollbackVersion);
    if (!window.confirm(`确认将「${templateName}」回滚到 v${version}？`)) {
      return;
    }
    btn.disabled = true;
    try {
      await rollbackAdminTemplate(templateId, {
        version,
        change_note: `回滚至 v${version}`,
      });
      toast(`已回滚至 v${version}`);
      close();
      if (typeof onRollback === "function") {
        onRollback();
      }
    } catch (error) {
      toast(error.message);
      btn.disabled = false;
    }
  });

  load();
}

function openTemplateModal(template, onSaved) {
  const isEdit = Boolean(template);
  const t = template || {};
  const weightsText = t.dimension_weights && Object.keys(t.dimension_weights).length
    ? JSON.stringify(t.dimension_weights, null, 2)
    : "";
  const difficulty = typeof t.difficulty === "string" && t.difficulty ? t.difficulty : "adaptive";
  const bodyHtml = `
    <div class="form-grid">
      ${field("模板名称", `<input type="text" name="name" maxlength="100" value="${esc(t.name || "")}">`, { required: true })}
      ${field("领域", `<select name="domain">${domainOptions(t.domain || "it")}</select>`)}
      ${field("题目数量", `<input type="number" name="question_count" min="1" value="${esc(t.question_count ?? 6)}">`)}
      ${field("时长（分钟）", `<input type="number" name="duration_minutes" min="1" value="${esc(t.duration_minutes ?? 20)}">`)}
      ${field("难度", `<input type="text" name="difficulty" value="${esc(difficulty)}">`, { hint: "adaptive / basic / mid / hard" })}
      ${field("追问层数", `<input type="number" name="followup_layers" min="0" value="${esc(t.followup_layers ?? 1)}">`)}
    </div>
    ${field("维度权重（JSON）", `<textarea name="dimension_weights" placeholder='{"professional":20,"logic":20}'>${esc(weightsText)}</textarea>`, { hint: "可选，JSON 对象，键为维度、值为权重数值" })}
    ${field("开场白", `<textarea name="opening_text">${esc(t.opening_text || "")}</textarea>`)}
    ${field("结束语", `<textarea name="closing_text">${esc(t.closing_text || "")}</textarea>`)}
  `;
  openFormModal({
    title: isEdit ? "编辑模板" : "新增模板",
    bodyHtml,
    onSubmit: async (form, close) => {
      const fd = new FormData(form);
      const name = String(fd.get("name") || "").trim();
      if (!name) {
        toast("请填写模板名称");
        return;
      }
      const weights = parseJsonField(fd.get("dimension_weights"), "维度权重", { expectObject: true });
      if (!weights.ok) {
        toast(weights.message);
        return;
      }
      const payload = {
        name,
        domain: String(fd.get("domain") || "").trim() || "it",
        question_count: Number(fd.get("question_count")) || 6,
        duration_minutes: Number(fd.get("duration_minutes")) || 20,
        difficulty: String(fd.get("difficulty") || "").trim() || "adaptive",
        followup_layers: Number(fd.get("followup_layers")) || 0,
        opening_text: String(fd.get("opening_text") || ""),
        closing_text: String(fd.get("closing_text") || ""),
      };
      if (weights.value !== undefined) {
        payload.dimension_weights = weights.value;
      }
      if (isEdit) {
        await updateAdminTemplate(template.id, payload);
        toast("模板已更新");
      } else {
        await createAdminTemplate(payload);
        toast("模板已创建（草稿）");
      }
      close();
      onSaved();
    },
  });
}

/* ---------------- 评分规则 ---------------- */

function initScoring(container) {
  const panel = container.querySelector("#admin-scoring");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">评分规则</h2>
          <p class="muted">六维权重之和需为 100；启用新规则后全站生效</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" id="score-create">新增规则</button>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>名称</th><th>维度权重</th><th>版本</th><th>状态</th><th>创建时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="score-body"></tbody>
        </table>
      </div>
    </div>`;

  const state = { cache: new Map() };
  const reload = () => loadScoring(panel, state);

  panel.querySelector("#score-create").addEventListener("click", () => openScoringModal(null, reload));
  panel.querySelector("#score-body").addEventListener("click", (event) => handleScoringAction(event, panel, state));

  reload();
}

async function loadScoring(panel, state) {
  const tbody = panel.querySelector("#score-body");
  tbody.innerHTML = loadingRow(6);
  try {
    const data = await listAdminScoring();
    const items = Array.isArray(data) ? data : (Array.isArray(data.items) ? data.items : []);
    state.cache = new Map(items.map((r) => [String(r.id), r]));
    tbody.innerHTML = items.length ? items.map(scoringRow).join("") : emptyRow(6, "暂无评分规则");
  } catch (error) {
    tbody.innerHTML = errorRow(6, error.message);
  }
}

function weightsSummaryOf(weights) {
  const entries = Object.entries(weights || {});
  if (!entries.length) {
    return { short: "—", full: "" };
  }
  const parts = entries.map(([key, value]) => `${dimensionLabel(key)} ${value}`);
  const short = parts.slice(0, 3).join("、") + (parts.length > 3 ? ` 等 ${parts.length} 项` : "");
  return { short, full: parts.join("、") };
}

function scoringRow(r) {
  const summary = weightsSummaryOf(r.dimension_weights);
  return `
    <tr>
      <td>${esc(r.name)}</td>
      <td><span class="admin-cell-text" title="${esc(summary.full)}">${esc(summary.short)}</span></td>
      <td class="muted">v${esc(r.version ?? 1)}</td>
      <td>${r.is_active ? '<span class="badge status-active">当前启用</span>' : '<span class="badge badge-neutral">未启用</span>'}</td>
      <td class="muted">${esc(formatDate(r.created_at))}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="edit" data-id="${esc(r.id)}">编辑</button>
        ${r.is_active ? "" : `<button type="button" class="btn btn-primary btn-small" data-action="activate" data-id="${esc(r.id)}">启用</button>`}
      </td>
    </tr>`;
}

async function handleScoringAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const action = trigger.dataset.action;
  const reload = () => loadScoring(panel, state);

  if (action === "edit") {
    const rule = state.cache.get(String(id));
    if (rule) {
      openScoringModal(rule, reload);
    }
    return;
  }

  if (action === "activate") {
    if (!window.confirm("启用该规则后，其他规则将自动停用，确认启用？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await activateAdminScoring(id);
      toast("评分规则已启用");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
  }
}

const DEFAULT_WEIGHTS = {
  professional: 20,
  logic: 20,
  expression: 20,
  job_match: 20,
  adaptability: 10,
  professionalism: 10,
};

function openScoringModal(rule, onSaved) {
  const isEdit = Boolean(rule);
  const r = rule || {};
  const weightsSource = r.dimension_weights && Object.keys(r.dimension_weights).length
    ? r.dimension_weights
    : DEFAULT_WEIGHTS;
  const weightsText = JSON.stringify(weightsSource, null, 2);
  const gradeText = Array.isArray(r.grade_ranges) && r.grade_ranges.length
    ? JSON.stringify(r.grade_ranges, null, 2)
    : "";
  const modulesText = r.report_modules && Object.keys(r.report_modules).length
    ? JSON.stringify(r.report_modules, null, 2)
    : "";
  const bodyHtml = `
    ${field("规则名称", `<input type="text" name="name" maxlength="100" value="${esc(r.name || "")}">`, { required: true })}
    ${field("维度权重（JSON）", `<textarea name="dimension_weights">${esc(weightsText)}</textarea>`, {
      required: true,
      hint: "JSON 对象，键为维度、值为权重数值，总和需为 100（±0.5）",
    })}
    ${field("分数段（JSON，可选）", `<textarea name="grade_ranges" placeholder='[{"min":90,"grade":"S"}]'>${esc(gradeText)}</textarea>`)}
    ${field("报告模块（JSON，可选）", `<textarea name="report_modules" placeholder='{"summary":true}'>${esc(modulesText)}</textarea>`)}
  `;
  openFormModal({
    title: isEdit ? "编辑评分规则" : "新增评分规则",
    bodyHtml,
    onSubmit: async (form, close) => {
      const fd = new FormData(form);
      const name = String(fd.get("name") || "").trim();
      if (!name) {
        toast("请填写规则名称");
        return;
      }
      const weights = parseJsonField(fd.get("dimension_weights"), "维度权重", { expectObject: true });
      if (!weights.ok) {
        toast(weights.message);
        return;
      }
      if (!weights.value || !Object.keys(weights.value).length) {
        toast("请填写维度权重");
        return;
      }
      let total = 0;
      for (const value of Object.values(weights.value)) {
        if (typeof value !== "number" || Number.isNaN(value) || value < 0) {
          toast("权重必须为非负数值");
          return;
        }
        total += value;
      }
      if (Math.abs(total - 100) > 0.5) {
        toast(`权重之和需为 100（当前为 ${total}）`);
        return;
      }
      const gradeRanges = parseJsonField(fd.get("grade_ranges"), "分数段");
      if (!gradeRanges.ok) {
        toast(gradeRanges.message);
        return;
      }
      const reportModules = parseJsonField(fd.get("report_modules"), "报告模块", { expectObject: true });
      if (!reportModules.ok) {
        toast(reportModules.message);
        return;
      }
      const payload = { name, dimension_weights: weights.value };
      if (gradeRanges.value !== undefined) {
        payload.grade_ranges = gradeRanges.value;
      }
      if (reportModules.value !== undefined) {
        payload.report_modules = reportModules.value;
      }
      if (isEdit) {
        await updateAdminScoring(rule.id, payload);
        toast("评分规则已更新");
      } else {
        await createAdminScoring(payload);
        toast("评分规则已创建");
      }
      close();
      onSaved();
    },
  });
}

/* ---------------- 内容审核（敏感词 + 审计日志） ---------------- */

function initModeration(container) {
  const panel = container.querySelector("#admin-moderation");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">审核队列</h2>
          <p class="muted">待审题库题目与命中敏感词的近期报告</p>
        </div>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <select id="mq-kind">
            <option value="all">全部类型</option>
            <option value="question">题库题目</option>
            <option value="report">报告</option>
          </select>
        </div>
        <div id="mq-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>类型</th><th>摘要</th><th>命中词</th><th>时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="mq-body"></tbody>
        </table>
      </div>
      ${paginationHtml("mq")}
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div>
          <h2 class="card-title">敏感词库</h2>
          <p class="muted">命中敏感词的内容将被阻断（block）或打码（mask）</p>
        </div>
      </div>
      <div class="admin-chip-form">
        <input type="text" id="sw-word" placeholder="输入敏感词" maxlength="50">
        <select id="sw-action">
          <option value="block">阻断（block）</option>
          <option value="mask">打码（mask）</option>
        </select>
        <button type="button" class="btn btn-primary btn-small" id="sw-add">添加</button>
        <span id="sw-total" class="muted"></span>
      </div>
      <div id="sw-list" class="admin-chip-list"><div class="loading">加载中…</div></div>
      ${paginationHtml("sw")}
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div>
          <h2 class="card-title">审计日志</h2>
          <p class="muted">管理员操作记录（只读）</p>
        </div>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <input type="text" id="audit-action" placeholder="按动作筛选，如 question">
          <button type="button" class="btn btn-secondary btn-small" id="audit-search">查询</button>
        </div>
        <div id="audit-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>时间</th><th>操作人</th><th>动作</th><th>对象</th><th>详情</th>
            </tr>
          </thead>
          <tbody id="audit-body"></tbody>
        </table>
      </div>
      ${paginationHtml("audit")}
    </div>`;

  const swState = { page: 1 };
  const auditState = { page: 1, action: "" };
  const mqState = { page: 1, kind: "all" };

  const addBtn = panel.querySelector("#sw-add");
  const wordInput = panel.querySelector("#sw-word");
  addBtn.addEventListener("click", async () => {
    const word = wordInput.value.trim();
    if (!word) {
      toast("请输入敏感词");
      return;
    }
    addBtn.disabled = true;
    try {
      await createAdminSensitiveWord({ word, action: panel.querySelector("#sw-action").value });
      toast("敏感词已添加");
      wordInput.value = "";
      swState.page = 1;
      loadSensitiveWords(panel, swState);
    } catch (error) {
      toast(error.message);
    } finally {
      addBtn.disabled = false;
    }
  });
  panel.querySelector("#sw-list").addEventListener("click", (event) => {
    handleSensitiveWordAction(event, panel, swState);
  });
  bindPager(panel, "sw", swState, () => loadSensitiveWords(panel, swState));

  panel.querySelector("#audit-search").addEventListener("click", () => {
    auditState.action = panel.querySelector("#audit-action").value.trim();
    auditState.page = 1;
    loadAuditLogs(panel, auditState);
  });
  panel.querySelector("#audit-action").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      panel.querySelector("#audit-search").click();
    }
  });
  bindPager(panel, "audit", auditState, () => loadAuditLogs(panel, auditState));

  panel.querySelector("#mq-kind").addEventListener("change", (event) => {
    mqState.kind = event.target.value;
    mqState.page = 1;
    loadModerationQueue(panel, mqState);
  });
  panel.querySelector("#mq-body").addEventListener("click", (event) => {
    handleModerationReview(event, panel, mqState);
  });
  bindPager(panel, "mq", mqState, () => loadModerationQueue(panel, mqState));

  loadModerationQueue(panel, mqState);
  loadSensitiveWords(panel, swState);
  loadAuditLogs(panel, auditState);
}

async function loadModerationQueue(panel, state) {
  const body = panel.querySelector("#mq-body");
  body.innerHTML = loadingRow(5);
  try {
    const data = await listAdminModerationQueue({
      kind: state.kind,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    panel.querySelector("#mq-total").textContent = `共 ${total} 条待审`;
    paintPager(panel, "mq", state, total);
    if (!items.length) {
      body.innerHTML = emptyRow(5, "暂无待审内容");
      return;
    }
    body.innerHTML = items.map(moderationQueueRow).join("");
  } catch (error) {
    body.innerHTML = errorRow(5, error.message);
  }
}

function moderationQueueRow(item) {
  const kindLabel = item.kind === "question" ? "题库题目" : "报告";
  const hits =
    Array.isArray(item.hit_words) && item.hit_words.length
      ? esc(item.hit_words.join("、"))
      : '<span class="muted">—</span>';
  const excerpt = item.excerpt || item.title || "";
  return `
    <tr>
      <td>${esc(kindLabel)}</td>
      <td>${esc(excerpt)}</td>
      <td>${hits}</td>
      <td>${esc(formatDate(item.created_at))}</td>
      <td>
        <button type="button" class="btn btn-secondary btn-small"
          data-mq-action="approve" data-mq-kind="${esc(item.kind)}" data-mq-id="${esc(item.id)}">通过</button>
        <button type="button" class="btn btn-danger btn-small"
          data-mq-action="remove" data-mq-kind="${esc(item.kind)}" data-mq-id="${esc(item.id)}">下架</button>
      </td>
    </tr>`;
}

async function handleModerationReview(event, panel, state) {
  const button = event.target.closest("[data-mq-action]");
  if (!button) {
    return;
  }
  const action = button.dataset.mqAction;
  const kind = button.dataset.mqKind;
  const id = Number(button.dataset.mqId);
  const label = action === "approve" ? "通过" : "下架";
  const target = kind === "question" ? "题目" : "报告";
  if (!window.confirm(`确定${label}该${target}？`)) {
    return;
  }
  button.disabled = true;
  try {
    await reviewAdminModeration(kind, id, { action });
    toast(`已${label}`);
    loadModerationQueue(panel, state);
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
}

async function loadSensitiveWords(panel, state) {
  const list = panel.querySelector("#sw-list");
  list.innerHTML = '<div class="loading">加载中…</div>';
  try {
    const data = await listAdminSensitiveWords({ page: state.page, page_size: PAGE_SIZE });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    panel.querySelector("#sw-total").textContent = `共 ${total} 个`;
    paintPager(panel, "sw", state, total);
    if (!items.length) {
      list.innerHTML = '<div class="empty-state"><p class="empty-text">暂无敏感词</p></div>';
      return;
    }
    list.innerHTML = items
      .map(
        (w) => `
        <span class="admin-chip">
          ${esc(w.word)}
          <span class="muted">${w.action === "mask" ? "打码" : "阻断"}</span>
          <button type="button" data-action="delete" data-id="${esc(w.id)}" title="删除">×</button>
        </span>`,
      )
      .join("");
  } catch (error) {
    list.innerHTML = `<div class="alert alert-error" role="alert">加载失败：${esc(error.message)}</div>`;
  }
}

async function handleSensitiveWordAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  if (!window.confirm("确认删除该敏感词？")) {
    return;
  }
  trigger.disabled = true;
  try {
    await deleteAdminSensitiveWord(trigger.dataset.id);
    toast("敏感词已删除");
    loadSensitiveWords(panel, state);
  } catch (error) {
    toast(error.message);
    trigger.disabled = false;
  }
}

async function loadAuditLogs(panel, state) {
  const tbody = panel.querySelector("#audit-body");
  tbody.innerHTML = loadingRow(5);
  try {
    const data = await listAdminAuditLogs({
      action: state.action,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    panel.querySelector("#audit-total").textContent = `共 ${total} 条记录`;
    paintPager(panel, "audit", state, total);
    tbody.innerHTML = items.length ? items.map(auditRow).join("") : emptyRow(5, "暂无日志");
  } catch (error) {
    tbody.innerHTML = errorRow(5, error.message);
  }
}

function auditRow(log) {
  const operator = log.nickname || log.username || (log.user_id ? `用户#${log.user_id}` : "系统");
  const detail = log.detail && Object.keys(log.detail).length ? JSON.stringify(log.detail) : "—";
  const target = [log.target_type, log.target_id].filter((v) => v != null && v !== "").join("#") || "—";
  return `
    <tr>
      <td class="muted">${esc(formatDate(log.created_at))}</td>
      <td>${esc(operator)}</td>
      <td><span class="badge badge-neutral">${esc(log.action || "—")}</span></td>
      <td class="muted">${esc(target)}</td>
      <td><span class="admin-cell-text" title="${esc(detail)}">${esc(detail)}</span></td>
    </tr>`;
}

/* ---------------- 反馈处理 ---------------- */

function feedbackStatusBadge(status) {
  return status === "resolved"
    ? '<span class="badge status-resolved">已处理</span>'
    : '<span class="badge status-pending">待处理</span>';
}

function initFeedback(container) {
  const panel = container.querySelector("#admin-feedback");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">反馈处理</h2>
          <p class="muted">查看用户反馈并回复，回复后自动标记为已处理</p>
        </div>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <label class="label" for="fb-status">状态</label>
          <select id="fb-status">
            <option value="">全部</option>
            <option value="pending">待处理</option>
            <option value="resolved">已处理</option>
          </select>
        </div>
        <div id="fb-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>用户</th><th>分类</th><th>内容</th><th>联系方式</th><th>状态</th><th>提交时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="fb-body"></tbody>
        </table>
      </div>
      ${paginationHtml("fb")}
    </div>`;

  const state = { page: 1, status: "", cache: new Map() };
  const reload = () => loadFeedback(panel, state);

  panel.querySelector("#fb-status").addEventListener("change", (event) => {
    state.status = event.target.value;
    state.page = 1;
    reload();
  });
  bindPager(panel, "fb", state, reload);
  panel.querySelector("#fb-body").addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-action]");
    if (!trigger) {
      return;
    }
    const item = state.cache.get(String(trigger.dataset.id));
    if (item) {
      openFeedbackModal(item, reload);
    }
  });

  reload();
}

async function loadFeedback(panel, state) {
  const tbody = panel.querySelector("#fb-body");
  tbody.innerHTML = loadingRow(7);
  try {
    const data = await listAdminFeedback({
      status: state.status,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    state.cache = new Map(items.map((f) => [String(f.id), f]));
    panel.querySelector("#fb-total").textContent = `共 ${total} 条反馈`;
    paintPager(panel, "fb", state, total);
    tbody.innerHTML = items.length ? items.map(feedbackRow).join("") : emptyRow(7, "暂无反馈");
  } catch (error) {
    tbody.innerHTML = errorRow(7, error.message);
  }
}

function feedbackRow(f) {
  const user = f.nickname || f.username || `用户#${f.user_id}`;
  return `
    <tr>
      <td>${esc(user)}</td>
      <td>${esc(f.category || "—")}</td>
      <td><span class="admin-cell-text" title="${esc(f.content)}">${esc(f.content || "—")}</span></td>
      <td class="muted">${esc(f.contact || "—")}</td>
      <td>${feedbackStatusBadge(f.status)}</td>
      <td class="muted">${esc(formatDate(f.created_at))}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="reply" data-id="${esc(f.id)}">${f.status === "resolved" ? "查看 / 再回复" : "回复"}</button>
      </td>
    </tr>`;
}

function openFeedbackModal(item, onSaved) {
  const bodyHtml = `
    <div class="field">
      <span class="label">用户 / 分类 / 时间</span>
      <div>${esc(item.nickname || item.username || `用户#${item.user_id}`)} · ${esc(item.category || "其他")} · ${esc(formatDate(item.created_at))}</div>
    </div>
    <div class="field">
      <span class="label">反馈内容</span>
      <div class="preview-box">${esc(item.content || "")}</div>
    </div>
    ${item.contact ? `<div class="field"><span class="label">联系方式</span><div>${esc(item.contact)}</div></div>` : ""}
    ${item.admin_reply ? `<div class="field"><span class="label">上次回复</span><div class="preview-box">${esc(item.admin_reply)}</div></div>` : ""}
    ${field("回复内容", `<textarea name="reply" placeholder="输入回复，提交后标记为已处理">${esc(item.admin_reply || "")}</textarea>`, { required: true })}
  `;
  openFormModal({
    title: "回复反馈",
    submitLabel: "提交回复",
    bodyHtml,
    onSubmit: async (form, close) => {
      const reply = String(new FormData(form).get("reply") || "").trim();
      if (!reply) {
        toast("请填写回复内容");
        return;
      }
      await replyAdminFeedback(item.id, { admin_reply: reply, status: "resolved" });
      toast("已回复并标记为已处理");
      close();
      onSaved();
    },
  });
}

/* ---------------- 漏斗分析 ---------------- */

const FUNNEL_COLORS = ["#4f46e5", "#0ea5e9", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6"];

function initFunnel(container) {
  const panel = container.querySelector("#admin-funnel");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">转化漏斗</h2>
          <p class="muted">从首页访问到再次练习的各环节转化（百分比相对首步）</p>
        </div>
        <div class="admin-filter-group" id="funnel-days">
          <button type="button" class="btn btn-primary btn-small" data-days="7">近 7 天</button>
          <button type="button" class="btn btn-secondary btn-small" data-days="30">近 30 天</button>
          <button type="button" class="btn btn-secondary btn-small" data-days="90">近 90 天</button>
        </div>
      </div>
      <div id="funnel-body"><div class="loading">加载中…</div></div>
    </div>`;

  const state = { days: 7 };
  panel.querySelector("#funnel-days").addEventListener("click", (event) => {
    const btn = event.target.closest("[data-days]");
    if (!btn) {
      return;
    }
    state.days = Number(btn.dataset.days) || 7;
    panel.querySelectorAll("#funnel-days .btn").forEach((b) => {
      b.classList.toggle("btn-primary", b === btn);
      b.classList.toggle("btn-secondary", b !== btn);
    });
    loadFunnel(panel, state);
  });

  loadFunnel(panel, state);
}

async function loadFunnel(panel, state) {
  const body = panel.querySelector("#funnel-body");
  body.innerHTML = '<div class="loading">加载中…</div>';
  try {
    const steps = await getAdminFunnel({ days: state.days });
    const list = Array.isArray(steps) ? steps : [];
    if (!list.length) {
      body.innerHTML = '<div class="empty-state"><p class="empty-text">暂无数据</p></div>';
      return;
    }
    body.innerHTML = list
      .map((step, index) => {
        const count = Number(step.count) || 0;
        const rate = step.rate == null ? 0 : Number(step.rate);
        const width = Math.max(2, Math.min(100, rate));
        const color = FUNNEL_COLORS[index % FUNNEL_COLORS.length];
        return `
          <div class="admin-funnel-row">
            <div class="admin-funnel-label">${esc(step.label || step.step)}</div>
            <div class="admin-funnel-track">
              <div class="admin-funnel-fill" style="width:${width}%;background:${color}"></div>
            </div>
            <div class="admin-funnel-value">${count} 次 · ${rate}%</div>
          </div>`;
      })
      .join("");
  } catch (error) {
    body.innerHTML = `<div class="alert alert-error" role="alert">加载失败：${esc(error.message)}</div>`;
  }
}

/* ---------------- 系统运维 ---------------- */

function formatUptime(seconds) {
  const total = Math.max(0, Number(seconds) || 0);
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days > 0) {
    return `${days} 天 ${hours} 小时`;
  }
  if (hours > 0) {
    return `${hours} 小时 ${minutes} 分`;
  }
  return `${minutes} 分 ${Math.floor(total % 60)} 秒`;
}

function formatBytes(bytes) {
  const value = Math.max(0, Number(bytes) || 0);
  if (value >= 1048576) {
    return `${(value / 1048576).toFixed(1)} MB`;
  }
  if (value >= 1024) {
    return `${(value / 1024).toFixed(1)} KB`;
  }
  return `${value} B`;
}

function initOps(container) {
  const panel = container.querySelector("#admin-ops");
  panel.innerHTML = `
    <div class="admin-two-col" style="margin-top:0">
      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">系统健康</h2>
            <p class="muted">运行指标（近 24 小时）</p>
          </div>
          <button type="button" class="btn btn-secondary btn-small" id="ops-health-refresh">刷新</button>
        </div>
        <div id="ops-health" class="admin-stats-grid admin-ops-stats"><div class="loading">加载中…</div></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">数据备份</h2>
            <p class="muted">数据库快照文件</p>
          </div>
          <div class="admin-filter-group">
            <button type="button" class="btn btn-primary btn-small" id="ops-backup-create">立即备份</button>
            <button type="button" class="btn btn-secondary btn-small" id="ops-backup-refresh">刷新</button>
          </div>
        </div>
        <div class="admin-table-wrap">
          <table class="admin-table">
            <thead><tr><th>文件</th><th>大小</th><th>创建时间</th></tr></thead>
            <tbody id="ops-backup-body"></tbody>
          </table>
        </div>
      </div>
    </div>`;

  panel.querySelector("#ops-health-refresh").addEventListener("click", () => loadHealth(panel));
  panel.querySelector("#ops-backup-refresh").addEventListener("click", () => loadBackups(panel));
  panel.querySelector("#ops-backup-create").addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    btn.disabled = true;
    try {
      const result = await createAdminBackup();
      toast(`备份完成：${result && result.file ? result.file : "已生成快照"}`);
      loadBackups(panel);
    } catch (error) {
      toast(error.message);
    } finally {
      btn.disabled = false;
    }
  });

  loadHealth(panel);
  loadBackups(panel);
}

async function loadHealth(panel) {
  const wrap = panel.querySelector("#ops-health");
  wrap.innerHTML = '<div class="loading">加载中…</div>';
  try {
    const data = await getAdminHealth();
    const latency = data.avg_answer_latency_ms == null ? "—" : `${Math.round(Number(data.avg_answer_latency_ms))} ms`;
    const cards = [
      { label: "运行时长", value: formatUptime(data.uptime_seconds) },
      { label: "24h 面试数", value: data.interviews_24h ?? "—" },
      { label: "24h 报告数", value: data.reports_24h ?? "—" },
      { label: "24h 错误数", value: data.errors_24h ?? "—" },
      { label: "24h 活跃用户", value: data.active_users_24h ?? "—" },
      { label: "数据库大小", value: formatBytes(data.db_size_bytes) },
      { label: "平均答题延迟", value: latency },
    ];
    wrap.innerHTML = cards
      .map(
        (c) => `
        <div class="admin-stat-card">
          <div class="admin-stat-label">${esc(c.label)}</div>
          <div class="admin-stat-value">${esc(c.value)}</div>
        </div>`,
      )
      .join("");
  } catch (error) {
    wrap.innerHTML = `<div class="alert alert-error" role="alert">加载失败：${esc(error.message)}</div>`;
  }
}

async function loadBackups(panel) {
  const tbody = panel.querySelector("#ops-backup-body");
  tbody.innerHTML = loadingRow(3);
  try {
    const data = await listAdminBackups();
    const items = Array.isArray(data) ? data : (Array.isArray(data.items) ? data.items : []);
    if (!items.length) {
      tbody.innerHTML = emptyRow(3, "暂无备份");
      return;
    }
    tbody.innerHTML = items
      .map(
        (b) => `
        <tr>
          <td>${esc(b.file || "—")}</td>
          <td class="muted">${esc(formatBytes(b.size))}</td>
          <td class="muted">${esc(formatDate(b.created_at))}</td>
        </tr>`,
      )
      .join("");
  } catch (error) {
    tbody.innerHTML = errorRow(3, error.message);
  }
}

/* ---------------- 能力维度 ---------------- */

function initDimensions(container) {
  const panel = container.querySelector("#admin-dimensions");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">能力维度</h2>
          <p class="muted">维护评估维度，供能力模型与评分规则引用</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" id="dim-create">新增维度</button>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <label class="label" for="dim-status">状态</label>
          <select id="dim-status">
            <option value="">全部</option>
            <option value="active">正常</option>
            <option value="disabled">已禁用</option>
          </select>
        </div>
        <div id="dim-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>名称</th><th>说明</th><th>评分标准</th><th>权重范围</th><th>状态</th><th>创建时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="dim-body"></tbody>
        </table>
      </div>
      ${paginationHtml("dim")}
    </div>`;

  const state = { page: 1, status: "", cache: new Map() };
  const reload = () => loadDimensions(panel, state);

  panel.querySelector("#dim-status").addEventListener("change", () => {
    state.status = panel.querySelector("#dim-status").value;
    state.page = 1;
    reload();
  });
  bindPager(panel, "dim", state, reload);
  panel.querySelector("#dim-create").addEventListener("click", () => openDimensionModal(null, reload));
  panel.querySelector("#dim-body").addEventListener("click", (event) => handleDimensionAction(event, panel, state));

  reload();
}

async function loadDimensions(panel, state) {
  const tbody = panel.querySelector("#dim-body");
  tbody.innerHTML = loadingRow(7);
  try {
    const data = await listAdminDimensions({
      status: state.status,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    state.cache = new Map(items.map((d) => [String(d.id), d]));
    panel.querySelector("#dim-total").textContent = `共 ${total} 个维度`;
    paintPager(panel, "dim", state, total);
    tbody.innerHTML = items.length ? items.map(dimensionRow).join("") : emptyRow(7, "暂无维度");
  } catch (error) {
    tbody.innerHTML = errorRow(7, error.message);
  }
}

function dimensionRow(d) {
  const description = d.description || "—";
  const standard = d.scoring_standard || "—";
  const range = d.weight_min != null && d.weight_max != null ? `${d.weight_min} ~ ${d.weight_max}` : "—";
  return `
    <tr>
      <td>${esc(d.name)}</td>
      <td><span class="admin-cell-text" title="${esc(description)}">${esc(description)}</span></td>
      <td><span class="admin-cell-text" title="${esc(standard)}">${esc(standard)}</span></td>
      <td class="muted">${esc(range)}</td>
      <td>${statusBadge(d.status)}</td>
      <td class="muted">${esc(formatDate(d.created_at))}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="edit" data-id="${esc(d.id)}">编辑</button>
        <button type="button" class="btn btn-danger btn-small" data-action="delete" data-id="${esc(d.id)}">删除</button>
      </td>
    </tr>`;
}

async function handleDimensionAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const reload = () => loadDimensions(panel, state);

  if (trigger.dataset.action === "edit") {
    const dimension = state.cache.get(String(id));
    if (dimension) {
      openDimensionModal(dimension, reload);
    }
    return;
  }

  if (trigger.dataset.action === "delete") {
    if (!window.confirm("确认删除该维度？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await deleteAdminDimension(id);
      toast("维度已删除");
      reload();
    } catch (error) {
      if (error.status === 409 || error.code === "DIMENSION_IN_USE") {
        toast("该维度已被能力模型或评分规则引用，无法删除");
      } else {
        toast(error.message);
      }
      trigger.disabled = false;
    }
  }
}

function openDimensionModal(dimension, onSaved) {
  const isEdit = Boolean(dimension);
  const d = dimension || {};
  const bodyHtml = `
    ${field("维度名称", `<input type="text" name="name" maxlength="50" value="${esc(d.name || "")}">`, { required: true })}
    ${field("说明", `<textarea name="description">${esc(d.description || "")}</textarea>`)}
    ${field("评分标准", `<textarea name="scoring_standard">${esc(d.scoring_standard || "")}</textarea>`)}
    <div class="form-grid">
      ${field("权重下限", `<input type="number" name="weight_min" min="0" max="100" step="0.5" value="${esc(d.weight_min ?? 0)}">`, { required: true })}
      ${field("权重上限", `<input type="number" name="weight_max" min="0" max="100" step="0.5" value="${esc(d.weight_max ?? 100)}">`, { required: true })}
    </div>
  `;
  openFormModal({
    title: isEdit ? "编辑维度" : "新增维度",
    bodyHtml,
    onSubmit: async (form, close) => {
      const fd = new FormData(form);
      const name = String(fd.get("name") || "").trim();
      if (!name) {
        toast("请填写维度名称");
        return;
      }
      const weightMin = Number(fd.get("weight_min"));
      const weightMax = Number(fd.get("weight_max"));
      if (Number.isNaN(weightMin) || Number.isNaN(weightMax)) {
        toast("请填写有效的权重范围");
        return;
      }
      if (weightMin > weightMax) {
        toast("权重下限不能大于上限");
        return;
      }
      const payload = {
        name,
        description: String(fd.get("description") || "").trim(),
        scoring_standard: String(fd.get("scoring_standard") || "").trim(),
        weight_min: weightMin,
        weight_max: weightMax,
      };
      if (isEdit) {
        await updateAdminDimension(dimension.id, payload);
        toast("维度已更新");
      } else {
        await createAdminDimension(payload);
        toast("维度已创建");
      }
      close();
      onSaved();
    },
  });
}

/* ---------------- 能力模型 ---------------- */

function capModelStatusBadge(status) {
  const map = {
    draft: ["草稿", "badge-neutral"],
    published: ["已发布", "status-active"],
    offline: ["已下架", "status-offline"],
  };
  const [label, cls] = map[status] || [status || "—", "badge-neutral"];
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}

function initCapModels(container) {
  const panel = container.querySelector("#admin-capmodels");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">能力模型</h2>
          <p class="muted">按岗位族组合能力维度与权重，权重之和需为 100</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" id="cm-create">新增模型</button>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <input type="text" id="cm-job-family" placeholder="岗位族，如 tech">
          <select id="cm-status">
            <option value="">全部状态</option>
            <option value="draft">草稿</option>
            <option value="published">已发布</option>
            <option value="offline">已下架</option>
          </select>
          <button type="button" class="btn btn-secondary btn-small" id="cm-search">查询</button>
        </div>
        <div id="cm-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>名称</th><th>岗位族</th><th>能力项数</th><th>版本</th><th>状态</th><th>更新时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="cm-body"></tbody>
        </table>
      </div>
      ${paginationHtml("cm")}
    </div>`;

  const state = { page: 1, job_family: "", status: "", cache: new Map() };
  const reload = () => loadCapModels(panel, state);

  panel.querySelector("#cm-search").addEventListener("click", () => {
    state.job_family = panel.querySelector("#cm-job-family").value.trim();
    state.status = panel.querySelector("#cm-status").value;
    state.page = 1;
    reload();
  });
  panel.querySelector("#cm-job-family").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      panel.querySelector("#cm-search").click();
    }
  });
  bindPager(panel, "cm", state, reload);
  panel.querySelector("#cm-create").addEventListener("click", () => openCapModelModal(null, reload));
  panel.querySelector("#cm-body").addEventListener("click", (event) => handleCapModelAction(event, panel, state));

  reload();
}

async function loadCapModels(panel, state) {
  const tbody = panel.querySelector("#cm-body");
  tbody.innerHTML = loadingRow(7);
  try {
    const data = await listAdminCapabilityModels({
      job_family: state.job_family,
      status: state.status,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    state.cache = new Map(items.map((m) => [String(m.id), m]));
    panel.querySelector("#cm-total").textContent = `共 ${total} 个模型`;
    paintPager(panel, "cm", state, total);
    tbody.innerHTML = items.length ? items.map(capModelRow).join("") : emptyRow(7, "暂无能力模型");
  } catch (error) {
    tbody.innerHTML = errorRow(7, error.message);
  }
}

function capModelRow(m) {
  const itemCount = Array.isArray(m.items) ? m.items.length : 0;
  const id = esc(m.id);
  const actions = [
    `<button type="button" class="btn btn-secondary btn-small" data-action="edit" data-id="${id}">编辑</button>`,
  ];
  if (m.status === "draft") {
    actions.push(`<button type="button" class="btn btn-primary btn-small" data-action="publish" data-id="${id}">发布</button>`);
  }
  if (m.status === "published") {
    actions.push(`<button type="button" class="btn btn-secondary btn-small" data-action="offline" data-id="${id}">下架</button>`);
  }
  if (m.status !== "published") {
    actions.push(`<button type="button" class="btn btn-danger btn-small" data-action="delete" data-id="${id}">删除</button>`);
  }
  return `
    <tr>
      <td>${esc(m.name)}</td>
      <td class="muted">${esc(m.job_family || "—")}</td>
      <td class="muted">${itemCount} 项</td>
      <td class="muted">v${esc(m.version ?? 1)}</td>
      <td>${capModelStatusBadge(m.status)}</td>
      <td class="muted">${esc(formatDate(m.updated_at || m.created_at))}</td>
      <td class="admin-actions">${actions.join("")}</td>
    </tr>`;
}

async function handleCapModelAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const action = trigger.dataset.action;
  const model = state.cache.get(String(id));
  const reload = () => loadCapModels(panel, state);

  if (action === "edit") {
    if (model) {
      openCapModelModal(model, reload);
    }
    return;
  }

  if (action === "publish") {
    if (!window.confirm("确认发布该能力模型？发布后将对相关面试生效。")) {
      return;
    }
    trigger.disabled = true;
    try {
      await publishAdminCapabilityModel(id);
      toast("能力模型已发布");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
    return;
  }

  if (action === "offline") {
    if (!window.confirm("确认下架该能力模型？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await offlineAdminCapabilityModel(id);
      toast("能力模型已下架");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
    return;
  }

  if (action === "delete") {
    if (!window.confirm("确认删除该能力模型？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await deleteAdminCapabilityModel(id);
      toast("能力模型已删除");
      reload();
    } catch (error) {
      if (error.status === 409 || error.code === "MODEL_PUBLISHED") {
        toast("已发布的模型不可删除，请先下架");
      } else {
        toast(error.message);
      }
      trigger.disabled = false;
    }
  }
}

async function openCapModelModal(model, onSaved) {
  const isEdit = Boolean(model);
  const m = model || {};
  let dimensions = [];
  try {
    const data = await listAdminDimensions({ status: "active", page_size: 100 });
    dimensions = Array.isArray(data.items) ? data.items : [];
  } catch (error) {
    toast(error.message);
    return;
  }
  if (!dimensions.length) {
    toast("暂无可用能力维度，请先在「能力维度」中创建");
    return;
  }

  const items = (Array.isArray(m.items) ? m.items : []).map((item) => ({
    dimension_id: item.dimension_id != null ? String(item.dimension_id) : "",
    weight: item.weight ?? "",
    target_level: item.target_level || "",
  }));
  if (!items.length) {
    items.push({ dimension_id: "", weight: "", target_level: "" });
  }

  const bodyHtml = `
    <div class="form-grid">
      ${field("模型名称", `<input type="text" name="name" maxlength="100" value="${esc(m.name || "")}">`, { required: true })}
      ${field("岗位族", `<input type="text" name="job_family" maxlength="50" value="${esc(m.job_family || "")}" placeholder="如：tech">`, { required: true })}
    </div>
    <div class="field">
      <label class="label">能力项<span class="required-mark">*</span></label>
      <div id="cm-items"></div>
      <button type="button" class="btn btn-secondary btn-small" id="cm-add-item">添加能力项</button>
      <div class="field-hint" id="cm-weight-total"></div>
    </div>
  `;
  const { overlay, form } = openFormModal({
    title: isEdit ? "编辑能力模型" : "新增能力模型",
    bodyHtml,
    onSubmit: async (formEl, close) => {
      const fd = new FormData(formEl);
      const name = String(fd.get("name") || "").trim();
      if (!name) {
        toast("请填写模型名称");
        return;
      }
      const jobFamily = String(fd.get("job_family") || "").trim();
      if (!jobFamily) {
        toast("请填写岗位族");
        return;
      }
      const rows = items.filter((item) => item.dimension_id);
      if (!rows.length) {
        toast("请至少添加一个能力项");
        return;
      }
      let sum = 0;
      const payloadItems = [];
      for (const item of rows) {
        const weight = Number(item.weight);
        if (Number.isNaN(weight) || weight <= 0) {
          toast("请为每个能力项填写有效权重");
          return;
        }
        const dim = dimensions.find((d) => String(d.id) === String(item.dimension_id));
        sum += weight;
        payloadItems.push({
          dimension_id: dim ? dim.id : item.dimension_id,
          name: dim ? dim.name : "",
          weight,
          target_level: String(item.target_level || "").trim(),
        });
      }
      if (Math.abs(sum - 100) > 0.5) {
        toast(`权重之和需为 100（当前为 ${sum}）`);
        return;
      }
      const payload = { name, job_family: jobFamily, items: payloadItems };
      if (isEdit) {
        await updateAdminCapabilityModel(model.id, payload);
        toast("能力模型已更新");
      } else {
        await createAdminCapabilityModel(payload);
        toast("能力模型已创建");
      }
      close();
      onSaved();
    },
  });

  const submitBtn = form.querySelector('button[type="submit"]');
  const itemsWrap = overlay.querySelector("#cm-items");
  const totalEl = overlay.querySelector("#cm-weight-total");

  const paintTotal = () => {
    const sum = items.reduce((acc, item) => acc + (Number(item.weight) || 0), 0);
    const valid = Math.abs(sum - 100) <= 0.5;
    totalEl.textContent = `权重合计：${sum}${valid ? "" : "（需为 100）"}`;
    totalEl.style.color = valid ? "" : "var(--danger)";
    submitBtn.disabled = !valid;
  };

  const dimOptions = (selected) => dimensions
    .map((d) => `<option value="${esc(d.id)}"${String(d.id) === String(selected) ? " selected" : ""}>${esc(d.name)}</option>`)
    .join("");

  const renderItems = () => {
    itemsWrap.innerHTML = items
      .map((item, index) => `
        <div class="admin-filter-group" style="margin-bottom:8px">
          <select data-field="dimension_id" data-index="${index}" style="flex:2">
            <option value="">选择维度</option>
            ${dimOptions(item.dimension_id)}
          </select>
          <input type="number" data-field="weight" data-index="${index}" min="0" max="100" step="0.5" placeholder="权重" value="${esc(item.weight)}" style="flex:1">
          <input type="text" data-field="target_level" data-index="${index}" maxlength="20" placeholder="目标等级" value="${esc(item.target_level)}" style="flex:1">
          <button type="button" class="btn btn-ghost btn-small" data-remove="${index}" title="移除">×</button>
        </div>`)
      .join("");
    paintTotal();
  };

  const syncItem = (target) => {
    const index = Number(target.dataset.index);
    const fieldName = target.dataset.field;
    if (!fieldName || Number.isNaN(index) || !items[index]) {
      return;
    }
    items[index][fieldName] = target.value;
    if (fieldName === "weight") {
      paintTotal();
    }
  };
  itemsWrap.addEventListener("input", (event) => syncItem(event.target));
  itemsWrap.addEventListener("change", (event) => syncItem(event.target));
  itemsWrap.addEventListener("click", (event) => {
    const removeBtn = event.target.closest("[data-remove]");
    if (!removeBtn) {
      return;
    }
    const index = Number(removeBtn.dataset.remove);
    if (!Number.isNaN(index)) {
      items.splice(index, 1);
      renderItems();
    }
  });
  overlay.querySelector("#cm-add-item").addEventListener("click", () => {
    items.push({ dimension_id: "", weight: "", target_level: "" });
    renderItems();
  });

  renderItems();
}

/* ---------------- 字典参数 ---------------- */

const DICT_TYPE_SUGGESTIONS = ["question_type", "difficulty", "job_family", "score_level", "system_switch"];

function dictTypeDatalist(id) {
  return `<datalist id="${id}">${DICT_TYPE_SUGGESTIONS.map((t) => `<option value="${esc(t)}">`).join("")}</datalist>`;
}

/* ---------------- 系统参数 ---------------- */

function initSettings(container) {
  const panel = container.querySelector("#admin-settings");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">系统参数</h2>
          <p class="muted">保存后立即生效：注册与游客开关、每人每日面试上限（0 表示不限制）</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" id="settings-save">保存参数</button>
      </div>
      <div id="settings-form" class="admin-settings-form"><div class="loading">加载中…</div></div>
    </div>`;
  panel.querySelector("#settings-save").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await saveAdminSettings(collectSettings(panel));
      toast("参数已保存");
      await loadSettings(panel);
    } catch (error) {
      toast(error.message);
    } finally {
      button.disabled = false;
    }
  });
  loadSettings(panel);
}

function collectSettings(panel) {
  const values = {};
  panel.querySelectorAll("[data-setting-key]").forEach((input) => {
    const key = input.getAttribute("data-setting-key");
    values[key] = input.type === "checkbox" ? (input.checked ? "1" : "0") : input.value;
  });
  return values;
}

async function loadSettings(panel) {
  const box = panel.querySelector("#settings-form");
  box.innerHTML = '<div class="loading">加载中…</div>';
  try {
    const data = await getAdminSettings();
    const items = Array.isArray(data.items) ? data.items : [];
    box.innerHTML = items.map(settingField).join("") || '<div class="empty-state"><p class="empty-text">暂无可配置参数</p></div>';
  } catch (error) {
    box.innerHTML = `<div class="alert alert-error" role="alert">加载失败：${esc(error.message)}</div>`;
  }
}

function settingField(item) {
  if (item.type === "bool") {
    const checked = item.value === "1" || item.value === "true";
    return `
      <label class="admin-switch-row">
        <input type="checkbox" data-setting-key="${esc(item.key)}" ${checked ? "checked" : ""} />
        <span class="admin-switch-text">
          <strong>${esc(item.label)}</strong>
          <span class="muted">${esc(item.description || "")}</span>
        </span>
      </label>`;
  }
  return `
    <div class="field">
      <label class="label">${esc(item.label)}</label>
      <input type="number" min="0" max="1000" step="1" data-setting-key="${esc(item.key)}" value="${esc(item.value)}" />
      <div class="field-hint muted">${esc(item.description || "")}</div>
    </div>`;
}

function initDicts(container) {
  const panel = container.querySelector("#admin-dicts");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">字典参数</h2>
          <p class="muted">维护题型、难度、岗位族等下拉选项与系统开关</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" id="dict-create">新增字典项</button>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <input type="text" id="dict-type" list="dict-type-list" placeholder="字典类型，如 question_type">
          ${dictTypeDatalist("dict-type-list")}
          <button type="button" class="btn btn-secondary btn-small" id="dict-search">查询</button>
        </div>
        <div id="dict-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>类型</th><th>键</th><th>标签</th><th>值</th><th>排序</th><th>状态</th><th>创建时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="dict-body"></tbody>
        </table>
      </div>
      ${paginationHtml("dict")}
    </div>`;

  const state = { page: 1, dict_type: "", cache: new Map() };
  const reload = () => loadDicts(panel, state);

  panel.querySelector("#dict-search").addEventListener("click", () => {
    state.dict_type = panel.querySelector("#dict-type").value.trim();
    state.page = 1;
    reload();
  });
  panel.querySelector("#dict-type").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      panel.querySelector("#dict-search").click();
    }
  });
  bindPager(panel, "dict", state, reload);
  panel.querySelector("#dict-create").addEventListener("click", () => openDictModal(null, reload));
  panel.querySelector("#dict-body").addEventListener("click", (event) => handleDictAction(event, panel, state));

  reload();
}

async function loadDicts(panel, state) {
  const tbody = panel.querySelector("#dict-body");
  tbody.innerHTML = loadingRow(8);
  try {
    const data = await listAdminDicts({
      dict_type: state.dict_type,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    state.cache = new Map(items.map((d) => [String(d.id), d]));
    panel.querySelector("#dict-total").textContent = `共 ${total} 个字典项`;
    paintPager(panel, "dict", state, total);
    tbody.innerHTML = items.length ? items.map(dictRow).join("") : emptyRow(8, "暂无字典项");
  } catch (error) {
    tbody.innerHTML = errorRow(8, error.message);
  }
}

function dictRow(d) {
  return `
    <tr>
      <td><span class="badge badge-neutral">${esc(d.dict_type)}</span></td>
      <td>${esc(d.dict_key)}</td>
      <td>${esc(d.label || "—")}</td>
      <td class="muted">${esc(d.value ?? "—")}</td>
      <td class="muted">${esc(d.sort ?? 0)}</td>
      <td>${statusBadge(d.status)}</td>
      <td class="muted">${esc(formatDate(d.created_at))}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="edit" data-id="${esc(d.id)}">编辑</button>
        <button type="button" class="btn btn-danger btn-small" data-action="delete" data-id="${esc(d.id)}">删除</button>
      </td>
    </tr>`;
}

async function handleDictAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const reload = () => loadDicts(panel, state);

  if (trigger.dataset.action === "edit") {
    const dict = state.cache.get(String(id));
    if (dict) {
      openDictModal(dict, reload);
    }
    return;
  }

  if (trigger.dataset.action === "delete") {
    if (!window.confirm("确认删除该字典项？")) {
      return;
    }
    trigger.disabled = true;
    try {
      await deleteAdminDict(id);
      toast("字典项已删除");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
  }
}

function openDictModal(dict, onSaved) {
  const isEdit = Boolean(dict);
  const d = dict || {};
  const bodyHtml = `
    <div class="form-grid">
      ${field("字典类型", `<input type="text" name="dict_type" list="dict-modal-types" maxlength="50" value="${esc(d.dict_type || "")}"${isEdit ? " disabled" : ""}>`, { required: true })}
      ${field("键（dict_key）", `<input type="text" name="dict_key" maxlength="50" value="${esc(d.dict_key || "")}">`, { required: true })}
      ${field("标签", `<input type="text" name="label" maxlength="50" value="${esc(d.label || "")}">`, { required: true })}
      ${field("值", `<input type="text" name="value" maxlength="100" value="${esc(d.value ?? "")}">`)}
      ${field("排序", `<input type="number" name="sort" step="1" value="${esc(d.sort ?? 0)}">`)}
      ${isEdit ? field("状态", `<select name="status">
          <option value="active"${d.status !== "disabled" ? " selected" : ""}>正常</option>
          <option value="disabled"${d.status === "disabled" ? " selected" : ""}>已禁用</option>
        </select>`) : ""}
    </div>
    ${dictTypeDatalist("dict-modal-types")}
  `;
  openFormModal({
    title: isEdit ? "编辑字典项" : "新增字典项",
    bodyHtml,
    onSubmit: async (form, close) => {
      const fd = new FormData(form);
      const dictKey = String(fd.get("dict_key") || "").trim();
      const label = String(fd.get("label") || "").trim();
      if (!dictKey || !label) {
        toast("请填写键与标签");
        return;
      }
      const sortValue = Number(fd.get("sort"));
      const base = {
        dict_key: dictKey,
        label,
        value: String(fd.get("value") || "").trim(),
        sort: Number.isNaN(sortValue) ? 0 : sortValue,
      };
      if (isEdit) {
        await updateAdminDict(dict.id, { ...base, status: String(fd.get("status") || "active") });
        toast("字典项已更新");
      } else {
        const dictType = String(fd.get("dict_type") || "").trim();
        if (!dictType) {
          toast("请填写字典类型");
          return;
        }
        await createAdminDict({ dict_type: dictType, ...base });
        toast("字典项已创建");
      }
      close();
      onSaved();
    },
  });
}

/* ---------------- 定时任务 ---------------- */

function jobResultBadge(result) {
  const map = {
    success: ["成功", "status-active"],
    failed: ["失败", "status-rejected"],
    running: ["运行中", "status-pending"],
  };
  const [label, cls] = map[result] || [result || "—", "badge-neutral"];
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}

function initJobs(container) {
  const panel = container.querySelector("#admin-jobs");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">定时任务</h2>
          <p class="muted">后台周期任务的启停、手动执行与执行记录</p>
        </div>
        <button type="button" class="btn btn-secondary btn-small" id="jobs-refresh">刷新</button>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>任务</th><th>类型</th><th>状态</th><th>执行间隔</th><th>最近执行</th><th>最近结果</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="jobs-body"></tbody>
        </table>
      </div>
    </div>`;

  const state = { cache: new Map() };
  const reload = () => loadJobs(panel, state);

  panel.querySelector("#jobs-refresh").addEventListener("click", reload);
  panel.querySelector("#jobs-body").addEventListener("click", (event) => handleJobAction(event, panel, state));

  reload();
}

async function loadJobs(panel, state) {
  const tbody = panel.querySelector("#jobs-body");
  tbody.innerHTML = loadingRow(7);
  try {
    const data = await listAdminJobs();
    const items = Array.isArray(data) ? data : (Array.isArray(data.items) ? data.items : []);
    state.cache = new Map(items.map((j) => [String(j.id), j]));
    tbody.innerHTML = items.length ? items.map(jobRow).join("") : emptyRow(7, "暂无任务");
  } catch (error) {
    tbody.innerHTML = errorRow(7, error.message);
  }
}

function jobRow(j) {
  const enabled = Boolean(j.enabled);
  const lastRun = j.last_run || null;
  const lastResult = j.last_result || (lastRun && lastRun.result) || "";
  const lastTime = j.last_run_at || (lastRun && (lastRun.finished_at || lastRun.started_at));
  const interval = j.interval_minutes != null ? `${j.interval_minutes} 分钟` : "—";
  return `
    <tr>
      <td>${esc(j.name)}</td>
      <td class="muted">${esc(j.job_type || "—")}</td>
      <td>${enabled ? '<span class="badge status-active">已启用</span>' : '<span class="badge status-disabled">已停用</span>'}</td>
      <td class="muted">${esc(interval)}</td>
      <td class="muted">${esc(formatDate(lastTime))}</td>
      <td>${lastResult ? jobResultBadge(lastResult) : '<span class="muted">—</span>'}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="toggle" data-id="${esc(j.id)}">${enabled ? "停用" : "启用"}</button>
        <button type="button" class="btn btn-primary btn-small" data-action="run" data-id="${esc(j.id)}">立即执行</button>
        <button type="button" class="btn btn-secondary btn-small" data-action="runs" data-id="${esc(j.id)}">执行记录</button>
      </td>
    </tr>`;
}

async function handleJobAction(event, panel, state) {
  const trigger = event.target.closest("[data-action]");
  if (!trigger) {
    return;
  }
  const id = trigger.dataset.id;
  const job = state.cache.get(String(id));
  const reload = () => loadJobs(panel, state);

  if (trigger.dataset.action === "toggle") {
    trigger.disabled = true;
    try {
      await toggleAdminJob(id);
      toast(job && job.enabled ? "任务已停用" : "任务已启用");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
    }
    return;
  }

  if (trigger.dataset.action === "run") {
    trigger.disabled = true;
    trigger.textContent = "执行中…";
    try {
      await runAdminJob(id);
      toast("任务已触发执行");
      reload();
    } catch (error) {
      toast(error.message);
      trigger.disabled = false;
      trigger.textContent = "立即执行";
    }
    return;
  }

  if (trigger.dataset.action === "runs" && job) {
    openJobRunsModal(job);
  }
}

function openJobRunsModal(job) {
  const bodyHtml = `
    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>开始时间</th><th>结束时间</th><th>结果</th><th>详情</th></tr>
        </thead>
        <tbody id="jobruns-body"></tbody>
      </table>
    </div>
    ${paginationHtml("jobruns")}`;
  const { overlay } = openViewModal(`执行记录：${job.name}`, bodyHtml);
  const state = { page: 1 };
  const reload = () => loadJobRuns(overlay, job.id, state);
  bindPager(overlay, "jobruns", state, reload);
  reload();
}

async function loadJobRuns(overlay, jobId, state) {
  const tbody = overlay.querySelector("#jobruns-body");
  tbody.innerHTML = loadingRow(4);
  try {
    const data = await listAdminJobRuns(jobId, { page: state.page, page_size: PAGE_SIZE });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    paintPager(overlay, "jobruns", state, total);
    tbody.innerHTML = items.length ? items.map(jobRunRow).join("") : emptyRow(4, "暂无执行记录");
  } catch (error) {
    tbody.innerHTML = errorRow(4, error.message);
  }
}

function jobRunRow(run) {
  const detail = run.detail == null
    ? "—"
    : (typeof run.detail === "string" ? run.detail : JSON.stringify(run.detail));
  return `
    <tr>
      <td class="muted">${esc(formatDate(run.started_at))}</td>
      <td class="muted">${esc(formatDate(run.finished_at))}</td>
      <td>${jobResultBadge(run.result)}</td>
      <td><span class="admin-cell-text" title="${esc(detail)}">${esc(detail)}</span></td>
    </tr>`;
}

/* ---------------- AI 日志 ---------------- */

function aiLogStatusBadge(status) {
  return status === "success"
    ? '<span class="badge status-active">成功</span>'
    : '<span class="badge status-rejected">失败</span>';
}

function initAiLogs(container) {
  const panel = container.querySelector("#admin-ailogs");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">AI 日志</h2>
          <p class="muted">模型调用的输入输出摘要、耗时与 Token 用量（只读）</p>
        </div>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <input type="text" id="ailog-scene" placeholder="场景，如 answer">
          <select id="ailog-status">
            <option value="">全部状态</option>
            <option value="success">成功</option>
            <option value="failed">失败</option>
          </select>
          <input type="number" id="ailog-days" min="1" max="90" step="1" value="7" title="近 N 天" style="width:90px">
          <button type="button" class="btn btn-secondary btn-small" id="ailog-search">查询</button>
        </div>
        <div id="ailog-total" class="muted"></div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>时间</th><th>场景</th><th>模型</th><th>Prompt 版本</th><th>耗时</th><th>Token</th><th>状态</th><th>输入摘要</th><th>输出摘要</th>
            </tr>
          </thead>
          <tbody id="ailog-body"></tbody>
        </table>
      </div>
      ${paginationHtml("ailog")}
    </div>`;

  const state = { page: 1, scene: "", status: "", days: 7 };
  const reload = () => loadAiLogs(panel, state);

  panel.querySelector("#ailog-search").addEventListener("click", () => {
    state.scene = panel.querySelector("#ailog-scene").value.trim();
    state.status = panel.querySelector("#ailog-status").value;
    const days = Number(panel.querySelector("#ailog-days").value);
    state.days = Number.isNaN(days) || days <= 0 ? 7 : Math.floor(days);
    state.page = 1;
    reload();
  });
  panel.querySelector("#ailog-scene").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      panel.querySelector("#ailog-search").click();
    }
  });
  bindPager(panel, "ailog", state, reload);

  reload();
}

async function loadAiLogs(panel, state) {
  const tbody = panel.querySelector("#ailog-body");
  tbody.innerHTML = loadingRow(9);
  try {
    const data = await listAdminAiLogs({
      scene: state.scene,
      status: state.status,
      days: state.days,
      page: state.page,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    panel.querySelector("#ailog-total").textContent = `共 ${total} 条日志`;
    paintPager(panel, "ailog", state, total);
    tbody.innerHTML = items.length ? items.map(aiLogRow).join("") : emptyRow(9, "暂无日志");
  } catch (error) {
    tbody.innerHTML = errorRow(9, error.message);
  }
}

function aiLogRow(log) {
  const inputSummary = log.input_summary || "—";
  const outputSummary = log.output_summary || "—";
  const duration = log.duration_ms != null ? `${log.duration_ms} ms` : "—";
  return `
    <tr>
      <td class="muted">${esc(formatDate(log.created_at))}</td>
      <td>${esc(log.scene || "—")}</td>
      <td class="muted">${esc(log.model || "—")}</td>
      <td class="muted">${esc(log.prompt_version || "—")}</td>
      <td class="muted">${esc(duration)}</td>
      <td class="muted">${esc(log.tokens ?? "—")}</td>
      <td>${aiLogStatusBadge(log.status)}</td>
      <td><span class="admin-cell-text" title="${esc(inputSummary)}">${esc(inputSummary)}</span></td>
      <td><span class="admin-cell-text" title="${esc(outputSummary)}">${esc(outputSummary)}</span></td>
    </tr>`;
}

/* ---------------- RBAC 角色权限 ---------------- */

function initRbac(container) {
  const panel = container.querySelector("#admin-rbac");
  panel.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">角色权限</h2>
          <p class="muted">管理角色、分配用户角色、查看越权审计</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" id="rbac-create-role">新增角色</button>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>编码</th><th>名称</th><th>权限</th><th>内置</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="rbac-role-body"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">用户角色分配</h2>
          <p class="muted">为用户绑定角色，控制运营后台可见范围</p>
        </div>
      </div>
      <div class="admin-users-toolbar">
        <div class="admin-filter-group">
          <input type="text" id="rbac-user-keyword" placeholder="用户名 / 昵称">
          <button type="button" class="btn btn-secondary btn-small" id="rbac-user-search">查询</button>
        </div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>ID</th><th>用户名</th><th>昵称</th><th>当前角色</th><th>新角色</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="rbac-user-body"></tbody>
        </table>
      </div>
      ${paginationHtml("rbac-user")}
    </div>

    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">越权访问审计</h2>
          <p class="muted">记录权限不足的访问尝试</p>
        </div>
      </div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>时间</th><th>用户</th><th>动作</th><th>目标</th><th>详情</th>
            </tr>
          </thead>
          <tbody id="rbac-audit-body"></tbody>
        </table>
      </div>
      ${paginationHtml("rbac-audit")}
    </div>`;

  const state = { userPage: 1, userKeyword: "", auditPage: 1 };
  const reloadRoles = () => loadRbacRoles(panel);
  const reloadUsers = () => loadRbacUsers(panel, state);
  const reloadAudit = () => loadRbacAudit(panel, state);

  panel.querySelector("#rbac-create-role").addEventListener("click", () => {
    openRbacRoleModal(null, reloadRoles);
  });
  panel.querySelector("#rbac-user-search").addEventListener("click", () => {
    state.userKeyword = panel.querySelector("#rbac-user-keyword").value.trim();
    state.userPage = 1;
    reloadUsers();
  });
  panel.querySelector("#rbac-user-keyword").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      panel.querySelector("#rbac-user-search").click();
    }
  });
  bindPager(panel, "rbac-user", state, reloadUsers);
  bindPager(panel, "rbac-audit", state, reloadAudit);

  panel.querySelector("#rbac-role-body").addEventListener("click", (event) => {
    const btn = event.target.closest("[data-action]");
    if (!btn) return;
    const id = btn.dataset.id;
    const action = btn.dataset.action;
    if (action === "edit") {
      openRbacRoleModal(id, reloadRoles);
    } else if (action === "delete") {
      if (!window.confirm("确认删除该角色？")) return;
      btn.disabled = true;
      deleteAdminRbacRole(id).then(() => {
        toast("角色已删除");
        reloadRoles();
      }).catch((error) => {
        toast(error.message);
        btn.disabled = false;
      });
    }
  });

  panel.querySelector("#rbac-user-body").addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-assign-role]");
    if (!btn) return;
    const userId = btn.dataset.assignRole;
    const select = panel.querySelector(`select[data-role-select="${userId}"]`);
    if (!select) return;
    const roleId = Number(select.value);
    if (!roleId) {
      toast("请选择角色");
      return;
    }
    btn.disabled = true;
    try {
      await assignAdminRbacUserRole(userId, { role_id: roleId });
      toast("角色已更新");
      reloadUsers();
      reloadRoles();
    } catch (error) {
      toast(error.message);
      btn.disabled = false;
    }
  });

  reloadRoles();
  reloadUsers();
  reloadAudit();
}

async function loadRbacRoles(panel) {
  const tbody = panel.querySelector("#rbac-role-body");
  tbody.innerHTML = loadingRow(5);
  try {
    const rows = await listAdminRbacRoles();
    tbody.innerHTML = rows.length ? rows.map(rbacRoleRow).join("") : emptyRow(5, "暂无角色");
  } catch (error) {
    tbody.innerHTML = errorRow(5, error.message);
  }
}

function rbacRoleRow(role) {
  const perms = Array.isArray(role.permissions) ? role.permissions : [];
  const permText = perms.includes("*") ? "全部权限" : perms.join("、");
  const builtin = role.builtin ? '<span class="badge badge-neutral">内置</span>' : "";
  return `
    <tr>
      <td>${esc(role.code)}</td>
      <td>${esc(role.name)}</td>
      <td><span class="admin-cell-text" title="${esc(permText)}">${esc(permText.length > 30 ? permText.slice(0, 30) + "…" : permText)}</span></td>
      <td>${builtin}</td>
      <td class="admin-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="edit" data-id="${esc(role.id)}">编辑</button>
        ${role.builtin ? "" : `<button type="button" class="btn btn-danger btn-small" data-action="delete" data-id="${esc(role.id)}">删除</button>`}
      </td>
    </tr>`;
}

async function openRbacRoleModal(roleId, onSaved) {
  const isEdit = Boolean(roleId);
  let role = { code: "", name: "", description: "", permissions: [], builtin: false };
  if (isEdit) {
    const rows = await listAdminRbacRoles();
    role = rows.find((r) => String(r.id) === String(roleId)) || role;
  }
  let modules = [];
  try {
    modules = await listAdminRbacPermissions();
  } catch (_error) {
    modules = [];
  }
  const currentPerms = new Set(Array.isArray(role.permissions) ? role.permissions : []);
  const checkboxHtml = modules.map((m) => `
    <label class="checkbox-label" style="display:inline-flex;align-items:center;margin-right:12px;margin-bottom:8px;">
      <input type="checkbox" name="perm" value="${esc(m.code)}" ${currentPerms.has(m.code) || currentPerms.has("*") ? "checked" : ""} ${role.builtin ? "disabled" : ""}>
      <span>${esc(m.name)}</span>
    </label>`).join("");
  const bodyHtml = `
    ${field("角色编码", `<input type="text" name="code" maxlength="50" value="${esc(role.code)}" ${isEdit ? "disabled" : ""}>`, { required: true })}
    ${field("角色名称", `<input type="text" name="name" maxlength="100" value="${esc(role.name)}">`, { required: true })}
    ${field("描述", `<textarea name="description">${esc(role.description || "")}</textarea>`)}
    ${field("权限模块", `<div class="permission-grid">${checkboxHtml}</div>`, { hint: "勾选可访问的模块；内置角色不可修改" })}
  `;
  openFormModal({
    title: isEdit ? "编辑角色" : "新增角色",
    bodyHtml,
    onSubmit: async (form, close) => {
      const fd = new FormData(form);
      const code = String(fd.get("code") || "").trim();
      const name = String(fd.get("name") || "").trim();
      if (!code || !name) {
        toast("请填写角色编码与名称");
        return;
      }
      const permissions = [...form.querySelectorAll('input[name="perm"]:checked')].map((el) => el.value);
      if (isEdit) {
        await updateAdminRbacRole(roleId, {
          name,
          description: String(fd.get("description") || ""),
          permissions,
        });
        toast("角色已更新");
      } else {
        await createAdminRbacRole({
          code,
          name,
          description: String(fd.get("description") || ""),
          permissions,
        });
        toast("角色已创建");
      }
      close();
      onSaved();
    },
  });
}

async function loadRbacUsers(panel, state) {
  const tbody = panel.querySelector("#rbac-user-body");
  tbody.innerHTML = loadingRow(6);
  try {
    const data = await listAdminRbacUsers({
      page: state.userPage,
      page_size: PAGE_SIZE,
      keyword: state.userKeyword,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    paintPager(panel, "rbac-user", state, total);
    let roles = [];
    try {
      roles = await listAdminRbacRoles();
    } catch (_error) {
      roles = [];
    }
    tbody.innerHTML = items.length
      ? items.map((user) => rbacUserRow(user, roles)).join("")
      : emptyRow(6, "暂无用户");
  } catch (error) {
    tbody.innerHTML = errorRow(6, error.message);
  }
}

function rbacUserRow(user, roles) {
  const roleOptions = roles.map((role) => `
    <option value="${esc(role.id)}" ${user.role_id === role.id ? "selected" : ""}>${esc(role.name)}</option>
  `).join("");
  return `
    <tr>
      <td>${esc(user.id)}</td>
      <td>${esc(user.username)}</td>
      <td>${esc(user.nickname || "—")}</td>
      <td>${esc(user.role_name || user.role || "—")}</td>
      <td>
        <select data-role-select="${esc(user.id)}" style="min-width:120px;">
          <option value="">— 选择角色 —</option>
          ${roleOptions}
        </select>
      </td>
      <td>
        <button type="button" class="btn btn-primary btn-small" data-assign-role="${esc(user.id)}">保存</button>
      </td>
    </tr>`;
}

async function loadRbacAudit(panel, state) {
  const tbody = panel.querySelector("#rbac-audit-body");
  tbody.innerHTML = loadingRow(5);
  try {
    const data = await listAdminRbacAuditLogs({
      page: state.auditPage,
      page_size: PAGE_SIZE,
    });
    const items = Array.isArray(data.items) ? data.items : [];
    const total = Number(data.total) || 0;
    paintPager(panel, "rbac-audit", state, total);
    tbody.innerHTML = items.length ? items.map(rbacAuditRow).join("") : emptyRow(5, "暂无审计记录");
  } catch (error) {
    tbody.innerHTML = errorRow(5, error.message);
  }
}

function rbacAuditRow(log) {
  const detail = log.detail && typeof log.detail === "object"
    ? JSON.stringify(log.detail)
    : String(log.detail || "—");
  return `
    <tr>
      <td class="muted">${esc(formatDate(log.created_at))}</td>
      <td>${esc(log.user_id ?? "—")}</td>
      <td>${esc(log.action || "—")}</td>
      <td>${esc(log.target_type || "—")} #${esc(log.target_id || "—")}</td>
      <td><span class="admin-cell-text" title="${esc(detail)}">${esc(detail.length > 40 ? detail.slice(0, 40) + "…" : detail)}</span></td>
    </tr>`;
}

export async function render(container) {
  renderDashboard(container);
}
