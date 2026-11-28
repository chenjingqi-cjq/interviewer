<script setup>
import { ref } from "vue";
import {
  createAdminSensitiveWord,
  deleteAdminSensitiveWord,
  listAdminAuditLogs,
  listAdminModerationQueue,
  listAdminSensitiveWords,
  reviewAdminModeration,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

/* ---- 审核队列 ---- */
const queue = useAdminList(
  (p) => listAdminModerationQueue({ kind: p.kind || "all", page: p.page, page_size: p.page_size }),
  { pageSize: PAGE_SIZE },
);
queue.filters.kind = "all";
const queueKind = ref("all");
function onQueueKindChange() {
  queue.filters.kind = queueKind.value;
  queue.resetAndReload();
}
function kindLabel(kind) {
  return kind === "question" ? "题库题目" : "报告";
}
async function reviewQueue(item, action) {
  const label = action === "approve" ? "通过" : "下架";
  const target = item.kind === "question" ? "题目" : "报告";
  if (!window.confirm(`确定${label}该${target}？`)) return;
  try {
    await reviewAdminModeration(item.kind, Number(item.id), { action });
    show(`已${label}`, "success");
    queue.reload();
  } catch (error) {
    showError(error);
  }
}

/* ---- 敏感词库 ---- */
const sw = useAdminList((p) => listAdminSensitiveWords({ page: p.page, page_size: p.page_size }), {
  pageSize: PAGE_SIZE,
});
const swWord = ref("");
const swAction = ref("block");
const swAdding = ref(false);
async function addSensitiveWord() {
  const word = swWord.value.trim();
  if (!word) {
    showError({ message: "请输入敏感词" });
    return;
  }
  swAdding.value = true;
  try {
    await createAdminSensitiveWord({ word, action: swAction.value });
    show("敏感词已添加", "success");
    swWord.value = "";
    sw.resetAndReload();
  } catch (error) {
    showError(error);
  } finally {
    swAdding.value = false;
  }
}
async function removeSensitiveWord(w) {
  if (!window.confirm("确认删除该敏感词？")) return;
  try {
    await deleteAdminSensitiveWord(w.id);
    show("敏感词已删除", "success");
    sw.reload();
  } catch (error) {
    showError(error);
  }
}

/* ---- 审计日志 ---- */
const audit = useAdminList(
  (p) => listAdminAuditLogs({ action: p.action || "", page: p.page, page_size: p.page_size }),
  { pageSize: PAGE_SIZE },
);
audit.filters.action = "";
const auditAction = ref("");
function doAuditSearch() {
  audit.filters.action = auditAction.value.trim();
  audit.resetAndReload();
}
function auditOperator(log) {
  return log.nickname || log.username || (log.user_id ? `用户#${log.user_id}` : "系统");
}
function auditDetail(log) {
  return log.detail && Object.keys(log.detail).length ? JSON.stringify(log.detail) : "—";
}
function auditTarget(log) {
  return [log.target_type, log.target_id].filter((v) => v != null && v !== "").join("#") || "—";
}

queue.reload();
sw.reload();
audit.reload();
</script>

<template>
  <!-- 审核队列 -->
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">审核队列</h2>
        <p class="muted">待审题库题目与命中敏感词的近期报告</p>
      </div>
    </div>
    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <select v-model="queueKind" @change="onQueueKindChange">
          <option value="all">全部类型</option>
          <option value="question">题库题目</option>
          <option value="report">报告</option>
        </select>
      </div>
      <div class="muted">共 {{ queue.total.value }} 条待审</div>
    </div>
    <div v-if="queue.errorText.value" class="alert-box error">加载失败：{{ queue.errorText.value }}</div>
    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>类型</th><th>摘要</th><th>命中词</th><th>时间</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="queue.loading.value"><td colspan="5"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!queue.items.value.length"><td colspan="5"><div class="empty-state"><p class="empty-text">暂无待审内容</p></div></td></tr>
          <tr v-else v-for="item in queue.items.value" :key="`${item.kind}-${item.id}`">
            <td>{{ kindLabel(item.kind) }}</td>
            <td>{{ item.excerpt || item.title || "" }}</td>
            <td>
              <span v-if="Array.isArray(item.hit_words) && item.hit_words.length">{{ item.hit_words.join("、") }}</span>
              <span v-else class="muted">—</span>
            </td>
            <td>{{ formatDate(item.created_at) }}</td>
            <td>
              <button type="button" class="btn btn-secondary btn-small" @click="reviewQueue(item, 'approve')">通过</button>
              <button type="button" class="btn btn-danger btn-small" @click="reviewQueue(item, 'remove')">下架</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <AdminPager :page="queue.page.value" :total-pages="queue.totalPages.value" :busy="queue.loading.value" @update:page="queue.setPage" />
  </div>

  <!-- 敏感词库 -->
  <div class="card" style="margin-top:16px">
    <div class="card-head">
      <div>
        <h2 class="card-title">敏感词库</h2>
        <p class="muted">命中敏感词的内容将被阻断（block）或打码（mask）</p>
      </div>
    </div>
    <div class="admin-chip-form">
      <input v-model="swWord" type="text" placeholder="输入敏感词" maxlength="50" @keydown.enter.prevent="addSensitiveWord" />
      <select v-model="swAction">
        <option value="block">阻断（block）</option>
        <option value="mask">打码（mask）</option>
      </select>
      <button type="button" class="btn btn-primary btn-small" :disabled="swAdding" @click="addSensitiveWord">添加</button>
      <span class="muted">共 {{ sw.total.value }} 个</span>
    </div>
    <div v-if="sw.errorText.value" class="alert-box error">加载失败：{{ sw.errorText.value }}</div>
    <div class="admin-chip-list">
      <div v-if="sw.loading.value" class="loading">加载中…</div>
      <div v-else-if="!sw.items.value.length" class="empty-state"><p class="empty-text">暂无敏感词</p></div>
      <template v-else>
        <span v-for="w in sw.items.value" :key="w.id" class="admin-chip">
          {{ w.word }}
          <span class="muted">{{ w.action === "mask" ? "打码" : "阻断" }}</span>
          <button type="button" title="删除" @click="removeSensitiveWord(w)">×</button>
        </span>
      </template>
    </div>
    <AdminPager :page="sw.page.value" :total-pages="sw.totalPages.value" :busy="sw.loading.value" @update:page="sw.setPage" />
  </div>

  <!-- 审计日志 -->
  <div class="card" style="margin-top:16px">
    <div class="card-head">
      <div>
        <h2 class="card-title">审计日志</h2>
        <p class="muted">管理员操作记录（只读）</p>
      </div>
    </div>
    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input v-model="auditAction" type="text" placeholder="按动作筛选，如 question" @keydown.enter.prevent="doAuditSearch" />
        <button type="button" class="btn btn-secondary btn-small" @click="doAuditSearch">查询</button>
      </div>
      <div class="muted">共 {{ audit.total.value }} 条记录</div>
    </div>
    <div v-if="audit.errorText.value" class="alert-box error">加载失败：{{ audit.errorText.value }}</div>
    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>时间</th><th>操作人</th><th>动作</th><th>对象</th><th>详情</th></tr>
        </thead>
        <tbody>
          <tr v-if="audit.loading.value"><td colspan="5"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!audit.items.value.length"><td colspan="5"><div class="empty-state"><p class="empty-text">暂无日志</p></div></td></tr>
          <tr v-else v-for="log in audit.items.value" :key="log.id">
            <td class="muted">{{ formatDate(log.created_at) }}</td>
            <td>{{ auditOperator(log) }}</td>
            <td><span class="badge badge-neutral">{{ log.action || "—" }}</span></td>
            <td class="muted">{{ auditTarget(log) }}</td>
            <td><span class="admin-cell-text" :title="auditDetail(log)">{{ auditDetail(log) }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <AdminPager :page="audit.page.value" :total-pages="audit.totalPages.value" :busy="audit.loading.value" @update:page="audit.setPage" />
  </div>
</template>
