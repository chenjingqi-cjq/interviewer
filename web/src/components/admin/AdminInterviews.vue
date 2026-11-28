<script setup>
import { ref } from "vue";
import {
  deleteAdminInterview,
  getAdminInterviewDetail,
  listAdminInterviews,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import { DIMENSION_NAMES } from "@/utils/labels.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

const STATUS_LABELS = {
  ongoing: "进行中",
  finished: "已完成",
  abandoned: "已放弃",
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
  (p) =>
    listAdminInterviews({
      q: p.q || "",
      status: p.status || "",
      page: p.page,
      page_size: p.page_size,
    }),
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

function userText(iv) {
  return iv.nickname || iv.username || `用户#${iv.user_id}`;
}
function statusLabel(status) {
  return STATUS_LABELS[status] || status || "—";
}

/* ---- 报告详情弹窗 ---- */
const detailOpen = ref(false);
const detailLoading = ref(false);
const detailError = ref("");
const detail = ref(null);

async function openDetail(iv) {
  detail.value = null;
  detailError.value = "";
  detailLoading.value = true;
  detailOpen.value = true;
  try {
    detail.value = await getAdminInterviewDetail(iv.id);
  } catch (error) {
    detailError.value = (error && error.message) || "加载失败";
  } finally {
    detailLoading.value = false;
  }
}

function dimensionEntries(scores) {
  if (!scores || typeof scores !== "object") return [];
  return Object.keys(scores)
    .filter((key) => scores[key] !== null && scores[key] !== undefined)
    .map((key) => ({ key, label: DIMENSION_NAMES[key] || key, value: scores[key] }));
}

/* ---- 删除 ---- */
async function remove(iv) {
  if (!window.confirm(`确认删除该面试记录（ID ${iv.id}）？相关报告与题目将一并删除，且不可恢复。`)) {
    return;
  }
  try {
    await deleteAdminInterview(iv.id);
    show("已删除面试记录", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">面试记录</h2>
        <p class="muted">跨用户查看全部面试记录，可检索用户/岗位、筛选状态并查看报告。</p>
      </div>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input
          v-model="searchInput"
          type="text"
          placeholder="搜索用户名 / 昵称 / 岗位"
          maxlength="50"
          @keydown.enter.prevent="doSearch"
        />
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">搜索</button>
      </div>
      <div class="admin-filter-group">
        <label class="label" for="iv-status-filter">状态</label>
        <select id="iv-status-filter" v-model="filters.status" @change="onStatusChange">
          <option value="">全部</option>
          <option value="ongoing">进行中</option>
          <option value="finished">已完成</option>
          <option value="abandoned">已放弃</option>
        </select>
      </div>
      <div class="muted">共 {{ total }} 条记录</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>用户</th>
            <th>岗位</th>
            <th>领域 / 模式</th>
            <th>状态</th>
            <th>题量</th>
            <th>分数</th>
            <th>创建时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="8"><div class="loading">加载中…</div></td>
          </tr>
          <tr v-else-if="!items.length">
            <td colspan="8"><div class="empty-state"><p class="empty-text">暂无面试记录</p></div></td>
          </tr>
          <tr v-else v-for="iv in items" :key="iv.id">
            <td>{{ userText(iv) }}</td>
            <td>{{ iv.job_title || "—" }}</td>
            <td class="muted">{{ iv.domain || "—" }} / {{ iv.mode || "—" }}</td>
            <td>
              <span :class="iv.status === 'finished' ? 'badge status-resolved' : 'badge status-pending'">
                {{ statusLabel(iv.status) }}
              </span>
            </td>
            <td>{{ iv.question_total }} 题</td>
            <td>{{ iv.score == null ? "—" : iv.score }}</td>
            <td class="muted">{{ formatDate(iv.created_at) }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openDetail(iv)">查看报告</button>
              <button type="button" class="btn btn-danger btn-small" @click="remove(iv)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>

  <AdminModal v-model="detailOpen" title="面试详情与报告" width="820px">
    <div v-if="detailLoading" class="loading">加载中…</div>
    <div v-else-if="detailError" class="alert-box error">加载失败：{{ detailError }}</div>
    <div v-else-if="detail">
      <div class="admin-detail-grid">
        <div class="admin-detail-item">
          <span class="admin-detail-label">用户</span>
          <span class="admin-detail-value">{{ userText(detail.interview) }}</span>
        </div>
        <div class="admin-detail-item">
          <span class="admin-detail-label">岗位</span>
          <span class="admin-detail-value">{{ detail.interview.job_title || "—" }}</span>
        </div>
        <div class="admin-detail-item">
          <span class="admin-detail-label">状态</span>
          <span class="admin-detail-value">{{ statusLabel(detail.interview.status) }}</span>
        </div>
        <div class="admin-detail-item">
          <span class="admin-detail-label">创建时间</span>
          <span class="admin-detail-value">{{ formatDate(detail.interview.created_at) }}</span>
        </div>
      </div>

      <template v-if="detail.report">
        <h3 class="admin-detail-title">报告总分：{{ detail.report.total_score }}</h3>
        <div class="admin-stats-grid admin-detail-stats">
          <div v-for="item in dimensionEntries(detail.report.dimension_scores)" :key="item.key" class="admin-stat-card">
            <div class="admin-stat-label">{{ item.label }}</div>
            <div class="admin-stat-value">{{ item.value }}</div>
          </div>
        </div>
        <div v-if="detail.report.hire_verdict" class="preview-box">{{ detail.report.hire_verdict }}</div>
        <template v-if="detail.report.strengths.length">
          <h3 class="admin-detail-title">亮点</h3>
          <ul class="admin-detail-list">
            <li v-for="(text, i) in detail.report.strengths" :key="`s${i}`">{{ text }}</li>
          </ul>
        </template>
        <template v-if="detail.report.weaknesses.length">
          <h3 class="admin-detail-title">不足</h3>
          <ul class="admin-detail-list">
            <li v-for="(text, i) in detail.report.weaknesses" :key="`w${i}`">{{ text }}</li>
          </ul>
        </template>
        <template v-if="detail.report.suggestions.length">
          <h3 class="admin-detail-title">建议</h3>
          <ul class="admin-detail-list">
            <li v-for="(text, i) in detail.report.suggestions" :key="`g${i}`">{{ text }}</li>
          </ul>
        </template>
      </template>
      <p v-else class="muted">该面试尚未生成报告。</p>

      <h3 class="admin-detail-title">题目与作答</h3>
      <div v-if="!detail.questions.length" class="empty-state"><p class="empty-text">暂无题目</p></div>
      <table v-else class="admin-table">
        <thead><tr><th>#</th><th>题目</th><th>维度</th><th>得分</th><th>作答</th></tr></thead>
        <tbody>
          <tr v-for="q in detail.questions" :key="q.idx">
            <td>{{ q.idx }}</td>
            <td><span class="admin-cell-text" :title="q.text">{{ q.text }}</span></td>
            <td class="muted">{{ q.dimension || "—" }}</td>
            <td>
              <span v-if="q.skipped" class="badge status-pending">已跳过</span>
              <span v-else>{{ q.answer_score == null ? "—" : q.answer_score }}</span>
            </td>
            <td><span class="admin-cell-text" :title="q.answer_text">{{ q.answer_text || "—" }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="detailOpen = false">关闭</button>
    </template>
  </AdminModal>
</template>

<style scoped>
.admin-detail-list {
  margin: 0 0 12px;
  padding-left: 20px;
  color: var(--text-secondary, #556);
  line-height: 1.7;
}
</style>
