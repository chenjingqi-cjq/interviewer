<script setup>
import { ref } from "vue";
import { deleteAdminResume, listAdminResumes } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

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
  (p) => listAdminResumes({ q: p.q || "", page: p.page, page_size: p.page_size }),
  { pageSize: PAGE_SIZE },
);

filters.q = "";

const searchInput = ref("");
function doSearch() {
  filters.q = searchInput.value.trim();
  resetAndReload();
}

reload();

function userText(r) {
  return r.nickname || r.username || `用户#${r.user_id}`;
}

async function remove(r) {
  const extra = r.interview_count ? `该简历关联的 ${r.interview_count} 场面试及报告将一并删除，` : "";
  if (!window.confirm(`确认删除简历「${r.filename || r.id}」？${extra}操作不可恢复。`)) {
    return;
  }
  try {
    await deleteAdminResume(r.id);
    show("已删除简历", "success");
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
        <h2 class="card-title">简历管理</h2>
        <p class="muted">跨用户查看与清理上传的简历，删除时会同步清理关联面试记录。</p>
      </div>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input
          v-model="searchInput"
          type="text"
          placeholder="搜索文件名 / 用户名 / 昵称"
          maxlength="50"
          @keydown.enter.prevent="doSearch"
        />
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">搜索</button>
      </div>
      <div class="muted">共 {{ total }} 份简历</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>用户</th>
            <th>文件名</th>
            <th>类型</th>
            <th>领域</th>
            <th>关联面试</th>
            <th>上传时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="7"><div class="loading">加载中…</div></td>
          </tr>
          <tr v-else-if="!items.length">
            <td colspan="7"><div class="empty-state"><p class="empty-text">暂无简历</p></div></td>
          </tr>
          <tr v-else v-for="r in items" :key="r.id">
            <td>{{ userText(r) }}</td>
            <td><span class="admin-cell-text" :title="r.filename">{{ r.filename || "—" }}</span></td>
            <td class="muted">{{ r.file_type || "—" }}</td>
            <td class="muted">{{ r.domain || "—" }}</td>
            <td>{{ r.interview_count }} 场</td>
            <td class="muted">{{ formatDate(r.created_at) }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-danger btn-small" @click="remove(r)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>
</template>
