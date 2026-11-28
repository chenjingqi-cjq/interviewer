<script setup>
import { ref } from "vue";
import { listAdminFeedback, replyAdminFeedback } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

const { items, total, page, loading, errorText, filters, totalPages, reload, setPage, resetAndReload } =
  useAdminList((p) => listAdminFeedback({ status: p.status || "", page: p.page, page_size: p.page_size }), {
    pageSize: PAGE_SIZE,
  });
filters.status = "";
const statusSelect = ref("");
function onStatusChange() {
  filters.status = statusSelect.value;
  resetAndReload();
}
reload();

function feedbackUser(f) {
  return f.nickname || f.username || `用户#${f.user_id}`;
}

/* ---- 反馈墙授权 ---- */
async function toggleWall(f) {
  try {
    await replyAdminFeedback(f.id, { show_on_wall: f.show_on_wall ? 0 : 1 });
    show("已更新反馈墙状态", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}

/* ---- 回复弹窗 ---- */
const modalOpen = ref(false);
const current = ref(null);
const reply = ref("");
function openReply(f) {
  current.value = f;
  reply.value = f.admin_reply || "";
  modalOpen.value = true;
}
async function submitReply() {
  const text = String(reply.value || "").trim();
  if (!text) {
    showError({ message: "请填写回复内容" });
    return;
  }
  try {
    await replyAdminFeedback(current.value.id, { admin_reply: text, status: "resolved" });
    show("已回复并标记为已处理", "success");
    modalOpen.value = false;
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
        <h2 class="card-title">反馈处理</h2>
        <p class="muted">查看用户反馈并回复，回复后自动标记为已处理</p>
      </div>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <label class="label" for="fb-status">状态</label>
        <select id="fb-status" v-model="statusSelect" @change="onStatusChange">
          <option value="">全部</option>
          <option value="pending">待处理</option>
          <option value="resolved">已处理</option>
        </select>
      </div>
      <div class="muted">共 {{ total }} 条反馈</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>用户</th><th>分类</th><th>内容</th><th>联系方式</th><th>状态</th><th>反馈墙</th><th>提交时间</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="8"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="8"><div class="empty-state"><p class="empty-text">暂无反馈</p></div></td></tr>
          <tr v-else v-for="f in items" :key="f.id">
            <td>{{ feedbackUser(f) }}</td>
            <td>{{ f.category || "—" }}</td>
            <td><span class="admin-cell-text" :title="f.content">{{ f.content || "—" }}</span></td>
            <td class="muted">{{ f.contact || "—" }}</td>
            <td>
              <span v-if="f.status === 'resolved'" class="badge status-resolved">已处理</span>
              <span v-else class="badge status-pending">待处理</span>
            </td>
            <td>
              <button type="button" class="btn btn-secondary btn-small" @click="toggleWall(f)">{{ f.show_on_wall ? "已上墙" : "上墙" }}</button>
            </td>
            <td class="muted">{{ formatDate(f.created_at) }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openReply(f)">{{ f.status === "resolved" ? "查看 / 再回复" : "回复" }}</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>

  <AdminModal v-model="modalOpen" title="回复反馈" width="640px">
    <div v-if="current" class="admin-modal-form">
      <div class="field">
        <span class="label">用户 / 分类 / 时间</span>
        <div>{{ feedbackUser(current) }} · {{ current.category || "其他" }} · {{ formatDate(current.created_at) }}</div>
      </div>
      <div class="field">
        <span class="label">反馈内容</span>
        <div class="preview-box">{{ current.content || "" }}</div>
      </div>
      <div v-if="current.contact" class="field">
        <span class="label">联系方式</span>
        <div>{{ current.contact }}</div>
      </div>
      <div v-if="current.admin_reply" class="field">
        <span class="label">上次回复</span>
        <div class="preview-box">{{ current.admin_reply }}</div>
      </div>
      <div class="field">
        <label class="label">回复内容<span class="required-mark">*</span></label>
        <textarea v-model="reply" rows="4" placeholder="输入回复，提交后标记为已处理"></textarea>
      </div>
    </div>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" @click="submitReply">提交回复</button>
    </template>
  </AdminModal>
</template>
