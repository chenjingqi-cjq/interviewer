<script setup>
import { reactive, ref, watch } from "vue";
import {
  banAdminUser,
  getAdminUserDetail,
  getUserInterviews,
  listAdminUsers,
  resetAdminPassword,
  unbanAdminUser,
  updateAdminUser,
} from "@/api/index.js";
import { useAuthStore } from "@/stores/auth.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const auth = useAuthStore();
const { show, showError } = useNotice();

const CONSENT_LABELS = {
  terms: "用户协议",
  privacy: "隐私政策",
  av_capture: "音视频采集",
  ai_eval: "AI 评估",
};

const {
  items,
  total,
  page,
  loading,
  errorText,
  filters,
  totalPages,
  reload,
  setPage,
  resetAndReload,
} = useAdminList(
  (p) => listAdminUsers(p.page, p.page_size, { q: p.q || "", status: p.status || "" }),
  { pageSize: PAGE_SIZE },
);

filters.q = "";
filters.status = "";

const searchInput = ref("");
function doSearch() {
  filters.q = searchInput.value.trim();
  resetAndReload();
}
function onStatusChange() {
  resetAndReload();
}

reload();

function roleLabel(role) {
  return role === "admin" ? "管理员" : "普通用户";
}
function statusLabel(status) {
  return status === "disabled" ? "已封禁" : "正常";
}
function isSelf(user) {
  return String(user.id) === String(auth.user?.id);
}
function isLocal(user) {
  return user.username === "local";
}

/* ---- 封禁弹窗 ---- */
const banOpen = ref(false);
const banUser = ref(null);
const banForm = reactive({ reason: "", days: 0 });
function openBan(user) {
  banUser.value = user;
  banForm.reason = "";
  banForm.days = 0;
  banOpen.value = true;
}
async function submitBan() {
  if (!banForm.reason.trim()) {
    showError({ message: "请填写封禁原因" });
    return;
  }
  try {
    await banAdminUser(banUser.value.id, { reason: banForm.reason.trim(), days: Number(banForm.days) || 0 });
    show("已封禁该用户", "success");
    banOpen.value = false;
    reload();
  } catch (error) {
    showError(error);
  }
}

/* ---- 解封 ---- */
async function unban(user) {
  if (!window.confirm("确认解除该用户的封禁？")) return;
  try {
    await unbanAdminUser(user.id);
    show("已解封该用户", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}

/* ---- 切换角色 ---- */
async function toggleRole(user) {
  const nextRole = user.role === "admin" ? "candidate" : "admin";
  if (!window.confirm(`确认将该用户设为${nextRole === "admin" ? "管理员" : "普通用户"}？`)) return;
  try {
    await updateAdminUser(user.id, { role: nextRole });
    show(nextRole === "admin" ? "已设为管理员" : "已设为普通用户", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}

/* ---- 重置密码 ---- */
async function resetPassword(user) {
  const newPassword = window.prompt("请输入新密码（至少 6 位）：");
  if (newPassword === null) return;
  if (newPassword.length < 6) {
    showError({ message: "密码至少 6 位" });
    return;
  }
  try {
    await resetAdminPassword(user.id, newPassword);
    show("密码已重置", "success");
  } catch (error) {
    showError(error);
  }
}

/* ---- 用户详情弹窗 ---- */
const detailOpen = ref(false);
const detailLoading = ref(false);
const detailError = ref("");
const detail = reactive({ user: {}, stats: {}, consents: [], recent: [] });
function openDetail(user) {
  detail.user = user;
  detail.stats = {};
  detail.consents = [];
  detail.recent = [];
  detailError.value = "";
  detailLoading.value = true;
  detailOpen.value = true;
  getAdminUserDetail(user.id)
    .then((data) => {
      detail.user = (data && data.user) || {};
      detail.stats = (data && data.stats) || {};
      detail.consents = Array.isArray(data && data.consents) ? data.consents : [];
      detail.recent = Array.isArray(data && data.recent_interviews) ? data.recent_interviews : [];
    })
    .catch((error) => {
      detailError.value = (error && error.message) || "加载失败";
    })
    .finally(() => {
      detailLoading.value = false;
    });
}
const detailRows = () => [
  ["用户名", detail.user.username || "—"],
  ["昵称", detail.user.nickname || "—"],
  ["手机号", detail.user.phone_masked || "—"],
  ["角色", roleLabel(detail.user.role)],
  ["状态", detail.user.status === "disabled" ? "已封禁" : "正常"],
  ["注册时间", detail.user.created_at ? formatDate(detail.user.created_at) : "—"],
  ["最近登录", detail.user.last_login_at ? formatDate(detail.user.last_login_at) : "—"],
  [
    "封禁信息",
    detail.user.ban_reason
      ? `${detail.user.ban_reason}${detail.user.banned_until ? `（至 ${detail.user.banned_until}）` : "（永久）"}`
      : "—",
  ],
];

/* ---- 面试记录弹窗 ---- */
const interviewsOpen = ref(false);
const interviewsUser = ref(null);
const interviews = ref([]);
const interviewsTotal = ref(0);
const interviewsPage = ref(1);
const interviewsLoading = ref(false);
const interviewsError = ref("");
const interviewsTotalPages = () => Math.max(1, Math.ceil(interviewsTotal.value / 10));
function openInterviews(user) {
  interviewsUser.value = user;
  interviews.value = [];
  interviewsTotal.value = 0;
  interviewsPage.value = 1;
  interviewsError.value = "";
  interviewsOpen.value = true;
  loadInterviews();
}
async function loadInterviews() {
  interviewsLoading.value = true;
  interviewsError.value = "";
  try {
    const data = await getUserInterviews(interviewsUser.value.id, interviewsPage.value, 10);
    interviews.value = Array.isArray(data.items) ? data.items : Array.isArray(data) ? data : [];
    interviewsTotal.value = Number(data.total) || interviews.value.length;
  } catch (error) {
    interviewsError.value = (error && error.message) || "加载失败";
  } finally {
    interviewsLoading.value = false;
  }
}
watch(interviewsPage, loadInterviews);
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">用户管理</h2>
        <p class="muted">查看与管理平台用户，支持封禁、角色调整与密码重置。</p>
      </div>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input
          v-model="searchInput"
          type="text"
          placeholder="搜索用户名 / 昵称 / 手机号"
          maxlength="50"
          @keydown.enter.prevent="doSearch"
        />
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">搜索</button>
      </div>
      <div class="admin-filter-group">
        <label class="label" for="admin-status-filter">状态</label>
        <select id="admin-status-filter" v-model="filters.status" @change="onStatusChange">
          <option value="">全部</option>
          <option value="active">正常</option>
          <option value="disabled">已封禁</option>
        </select>
      </div>
      <div class="muted">共 {{ total }} 位用户</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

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
        <tbody>
          <tr v-if="loading">
            <td colspan="10"><div class="loading">加载中…</div></td>
          </tr>
          <tr v-else-if="!items.length">
            <td colspan="10">
              <div class="empty-state"><p class="empty-text">暂无用户</p></div>
            </td>
          </tr>
          <tr v-else v-for="u in items" :key="u.id">
            <td>
              {{ u.username }}
              <span v-if="u.is_guest" class="badge badge-neutral">游客</span>
            </td>
            <td>{{ u.nickname || "—" }}</td>
            <td class="muted">{{ u.phone_masked || "—" }}</td>
            <td>
              <span :class="u.role === 'admin' ? 'badge role-admin' : 'badge role-candidate'">
                {{ roleLabel(u.role) }}
              </span>
            </td>
            <td>
              <span :class="u.status === 'disabled' ? 'badge status-disabled' : 'badge status-active'">
                {{ statusLabel(u.status) }}
              </span>
              <div v-if="u.status === 'disabled' && u.ban_reason" class="admin-ban-note muted">
                {{ u.ban_reason }}{{ u.banned_until ? ` · 至 ${u.banned_until}` : " · 永久" }}
              </div>
            </td>
            <td>{{ u.interview_count ?? 0 }}</td>
            <td>{{ u.resume_count ?? 0 }}</td>
            <td>{{ u.avg_score == null ? "—" : u.avg_score }}</td>
            <td class="muted">{{ u.last_login_at ? formatDate(u.last_login_at) : "—" }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openDetail(u)">详情</button>
              <button
                v-if="u.status === 'disabled'"
                type="button"
                class="btn btn-secondary btn-small"
                @click="unban(u)"
              >解封</button>
              <button
                v-else
                type="button"
                class="btn btn-danger btn-small"
                :disabled="isSelf(u) || isLocal(u)"
                @click="openBan(u)"
              >封禁</button>
              <button
                type="button"
                class="btn btn-secondary btn-small"
                :disabled="isSelf(u) || isLocal(u)"
                @click="toggleRole(u)"
              >{{ u.role === "admin" ? "设为普通" : "设为管理员" }}</button>
              <button type="button" class="btn btn-secondary btn-small" @click="resetPassword(u)">重置密码</button>
              <button type="button" class="btn btn-secondary btn-small" @click="openInterviews(u)">查看面试</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>

  <!-- 封禁弹窗 -->
  <AdminModal v-model="banOpen" :title="`封禁用户 ${banUser?.username || ''}`" width="520px">
    <form class="admin-modal-form" @submit.prevent="submitBan">
      <div class="field">
        <label class="label">封禁原因<span class="required-mark">*</span></label>
        <input v-model="banForm.reason" type="text" maxlength="100" placeholder="如：发布违规内容 / 恶意刷面试" />
      </div>
      <div class="field">
        <label class="label">封禁时长</label>
        <select v-model.number="banForm.days">
          <option :value="0">永久封禁</option>
          <option :value="1">1 天</option>
          <option :value="7">7 天</option>
          <option :value="30">30 天</option>
          <option :value="90">90 天</option>
        </select>
        <div class="field-hint muted">封禁后该用户全部登录会话立即失效，登录时会提示封禁原因。</div>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="banOpen = false">取消</button>
      <button type="button" class="btn btn-danger" @click="submitBan">确认封禁</button>
    </template>
  </AdminModal>

  <!-- 用户详情弹窗 -->
  <AdminModal v-model="detailOpen" title="用户详情" width="760px">
    <div v-if="detailLoading" class="loading">加载中…</div>
    <div v-else-if="detailError" class="alert-box error">加载失败：{{ detailError }}</div>
    <div v-else>
      <div class="admin-detail-grid">
        <div v-for="([label, value], i) in detailRows()" :key="i" class="admin-detail-item">
          <span class="admin-detail-label">{{ label }}</span>
          <span class="admin-detail-value">{{ value }}</span>
        </div>
      </div>
      <div class="admin-stats-grid admin-detail-stats">
        <div class="admin-stat-card"><div class="admin-stat-label">面试数</div><div class="admin-stat-value">{{ detail.stats.interviews ?? 0 }}</div></div>
        <div class="admin-stat-card"><div class="admin-stat-label">已完成</div><div class="admin-stat-value">{{ detail.stats.finished ?? 0 }}</div></div>
        <div class="admin-stat-card"><div class="admin-stat-label">简历数</div><div class="admin-stat-value">{{ detail.stats.resumes ?? 0 }}</div></div>
        <div class="admin-stat-card"><div class="admin-stat-label">平均分</div><div class="admin-stat-value">{{ detail.stats.avg_score == null ? "—" : detail.stats.avg_score }}</div></div>
      </div>
      <h3 class="admin-detail-title">协议同意记录</h3>
      <div v-if="!detail.consents.length" class="empty-state"><p class="empty-text">暂无同意记录</p></div>
      <table v-else class="admin-table">
        <thead><tr><th>协议</th><th>状态</th><th>版本</th><th>同意时间</th></tr></thead>
        <tbody>
          <tr v-for="(item, i) in detail.consents" :key="i">
            <td>{{ CONSENT_LABELS[item.consent_type] || item.consent_type }}</td>
            <td>
              <span :class="item.granted ? 'badge status-active' : 'badge status-disabled'">
                {{ item.granted ? "已同意" : "未同意" }}
              </span>
            </td>
            <td class="muted">{{ item.version || "—" }}</td>
            <td class="muted">{{ item.granted_at ? formatDate(item.granted_at) : "—" }}</td>
          </tr>
        </tbody>
      </table>
      <h3 class="admin-detail-title">最近面试</h3>
      <div v-if="!detail.recent.length" class="empty-state"><p class="empty-text">暂无面试记录</p></div>
      <table v-else class="admin-table">
        <thead><tr><th>岗位</th><th>状态</th><th>创建时间</th></tr></thead>
        <tbody>
          <tr v-for="(item, i) in detail.recent" :key="i">
            <td>{{ item.job_title || "—" }}</td>
            <td class="muted">{{ item.status || "—" }}</td>
            <td class="muted">{{ item.created_at ? formatDate(item.created_at) : "—" }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </AdminModal>

  <!-- 面试记录弹窗 -->
  <AdminModal v-model="interviewsOpen" :title="`${interviewsUser?.username || ''} 的面试记录`" width="720px">
    <div v-if="interviewsLoading" class="loading">加载中…</div>
    <div v-else-if="interviewsError" class="alert-box error">加载失败：{{ interviewsError }}</div>
    <div v-else-if="!interviews.length" class="empty-state"><p class="empty-text">暂无面试记录</p></div>
    <table v-else class="admin-table">
      <thead><tr><th>岗位</th><th>状态</th><th>分数</th><th>创建时间</th></tr></thead>
      <tbody>
        <tr v-for="(iv, i) in interviews" :key="i">
          <td>{{ iv.job_title || "—" }}</td>
          <td>{{ iv.status || "—" }}</td>
          <td>{{ iv.score == null ? "—" : iv.score }}</td>
          <td class="muted">{{ formatDate(iv.created_at) }}</td>
        </tr>
      </tbody>
    </table>
    <AdminPager
      v-if="interviewsOpen && interviews.length"
      :page="interviewsPage"
      :total-pages="interviewsTotalPages()"
      :busy="interviewsLoading"
      @update:page="(p) => (interviewsPage = p)"
    />
  </AdminModal>
</template>
