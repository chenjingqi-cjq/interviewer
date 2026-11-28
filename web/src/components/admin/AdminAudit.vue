<script setup>
import { ref } from "vue";
import { listAdminAuditTrail } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show } = useNotice();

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
    listAdminAuditTrail({
      q: p.q || "",
      action: p.action || "",
      page: p.page,
      page_size: p.page_size,
    }),
  { pageSize: PAGE_SIZE },
);

filters.q = "";
filters.action = "";

const searchInput = ref("");
const actionInput = ref("");

function doSearch() {
  filters.q = searchInput.value.trim();
  filters.action = actionInput.value.trim();
  resetAndReload();
}
function resetFilters() {
  searchInput.value = "";
  actionInput.value = "";
  filters.q = "";
  filters.action = "";
  resetAndReload();
}

reload();

function operatorText(log) {
  if (!log.user_id) return "系统";
  return log.nickname || log.username || `用户#${log.user_id}`;
}
function detailText(log) {
  const detail = log.detail && typeof log.detail === "object" ? log.detail : {};
  const keys = Object.keys(detail);
  if (!keys.length) return "—";
  return JSON.stringify(detail);
}

function csvCell(value) {
  const text = value === null || value === undefined ? "" : String(value);
  return `"${text.replace(/"/g, '""')}"`;
}

function exportCsv() {
  if (!items.value.length) {
    show("当前没有可导出的数据", "warning");
    return;
  }
  const header = ["时间", "操作人", "动作", "对象类型", "对象ID", "详情"];
  const lines = [header.map(csvCell).join(",")];
  items.value.forEach((log) => {
    lines.push(
      [
        formatDate(log.created_at),
        operatorText(log),
        log.action,
        log.target_type,
        log.target_id == null ? "" : log.target_id,
        detailText(log),
      ]
        .map(csvCell)
        .join(","),
    );
  });
  // 加 BOM 让 Excel 正确识别 UTF-8。
  const blob = new Blob([`\uFEFF${lines.join("\r\n")}`], {
    type: "text/csv;charset=utf-8;",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `audit-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
  show("已导出当前页审计记录", "success");
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">审计日志</h2>
        <p class="muted">追踪敏感操作：按操作人 / 动作检索，支持导出当前页 CSV。</p>
      </div>
      <button type="button" class="btn btn-secondary btn-small" @click="exportCsv">导出 CSV</button>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input
          v-model="searchInput"
          type="text"
          placeholder="搜索操作人 / 对象类型"
          maxlength="50"
          @keydown.enter.prevent="doSearch"
        />
      </div>
      <div class="admin-filter-group">
        <input
          v-model="actionInput"
          type="text"
          placeholder="动作关键字，如 delete"
          maxlength="50"
          @keydown.enter.prevent="doSearch"
        />
      </div>
      <div class="admin-filter-group">
        <button type="button" class="btn btn-primary btn-small" @click="doSearch">检索</button>
        <button type="button" class="btn btn-secondary btn-small" @click="resetFilters">重置</button>
      </div>
      <div class="muted">共 {{ total }} 条记录</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>时间</th>
            <th>操作人</th>
            <th>动作</th>
            <th>对象</th>
            <th>对象 ID</th>
            <th>详情</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="6"><div class="loading">加载中…</div></td>
          </tr>
          <tr v-else-if="!items.length">
            <td colspan="6"><div class="empty-state"><p class="empty-text">暂无审计记录</p></div></td>
          </tr>
          <tr v-else v-for="log in items" :key="log.id">
            <td class="muted">{{ formatDate(log.created_at) }}</td>
            <td>{{ operatorText(log) }}</td>
            <td><code class="admin-code">{{ log.action }}</code></td>
            <td class="muted">{{ log.target_type || "—" }}</td>
            <td class="muted">{{ log.target_id == null ? "—" : log.target_id }}</td>
            <td><span class="admin-cell-text" :title="detailText(log)">{{ detailText(log) }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>
</template>

<style scoped>
.admin-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  background: rgba(0, 0, 0, 0.05);
  padding: 1px 6px;
  border-radius: 4px;
}
</style>
