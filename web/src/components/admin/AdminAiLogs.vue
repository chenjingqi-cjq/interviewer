<script setup>
import { computed, ref } from "vue";
import { localeState } from "@/i18n/index.js";
import { listAdminAiLogs } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { showError } = useNotice();
const english = computed(() => localeState.locale === "en");
const SUMMARY_PLACEHOLDER = "Raw AI log hidden in English mode";

function aiLogStatusBadge(status) {
  return status === "success" ? { label: "成功", cls: "status-active" } : { label: "失败", cls: "status-rejected" };
}

const { items, total, page, loading, errorText, filters, totalPages, reload, setPage, resetAndReload } =
  useAdminList(
    (p) =>
      listAdminAiLogs({
        scene: p.scene || "",
        status: p.status || "",
        days: p.days || 7,
        page: p.page,
        page_size: p.page_size,
      }),
    { pageSize: PAGE_SIZE },
  );
filters.scene = "";
filters.status = "";
filters.days = 7;

const sceneInput = ref("");
const statusSelect = ref("");
const daysInput = ref(7);
function doSearch() {
  const days = Number(daysInput.value);
  filters.scene = sceneInput.value.trim();
  filters.status = statusSelect.value;
  filters.days = Number.isNaN(days) || days <= 0 ? 7 : Math.floor(days);
  resetAndReload();
}
reload();

function durationOf(log) {
  // 后端字段为 latency_ms；duration_ms 仅兼容旧快照。
  const value = log.latency_ms != null ? log.latency_ms : log.duration_ms;
  return value != null ? `${value} ms` : "—";
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">AI 日志</h2>
        <p class="muted">模型调用的输入输出摘要、耗时与 Token 用量（只读）</p>
      </div>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input v-model="sceneInput" type="text" placeholder="场景，如 answer" @keydown.enter.prevent="doSearch" />
        <select v-model="statusSelect">
          <option value="">全部状态</option>
          <option value="success">成功</option>
          <option value="failed">失败</option>
        </select>
        <input v-model.number="daysInput" type="number" min="1" max="90" step="1" title="近 N 天" style="width:90px" />
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">查询</button>
      </div>
      <div class="muted">共 {{ total }} 条日志</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>时间</th><th>场景</th><th>模型</th><th>Prompt 版本</th><th>耗时</th><th>Token</th><th>状态</th><th>输入摘要</th><th>输出摘要</th></tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="9"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="9"><div class="empty-state"><p class="empty-text">暂无日志</p></div></td></tr>
          <tr v-else v-for="log in items" :key="log.id">
            <td class="muted">{{ formatDate(log.created_at) }}</td>
            <td>{{ log.scene || "—" }}</td>
            <td class="muted">{{ log.model || "—" }}</td>
            <td class="muted">{{ log.prompt_version || "—" }}</td>
            <td class="muted">{{ durationOf(log) }}</td>
            <td class="muted">{{ log.tokens ?? "—" }}</td>
            <td><span :class="['badge', aiLogStatusBadge(log.status).cls]">{{ aiLogStatusBadge(log.status).label }}</span></td>
            <td><span class="admin-cell-text" :title="english ? SUMMARY_PLACEHOLDER : (log.input_summary || '—')">{{ english ? SUMMARY_PLACEHOLDER : (log.input_summary || "—") }}</span></td>
            <td><span class="admin-cell-text" :title="english ? SUMMARY_PLACEHOLDER : (log.output_summary || '—')">{{ english ? SUMMARY_PLACEHOLDER : (log.output_summary || "—") }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>
</template>
