<script setup>
import { ref } from "vue";
import {
  listAdminJobs,
  listAdminJobRuns,
  runAdminJob,
  toggleAdminJob,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

const JOB_RESULT = {
  success: ["成功", "status-active"],
  failed: ["失败", "status-rejected"],
  running: ["运行中", "status-pending"],
};
function jobResultBadge(result) {
  return JOB_RESULT[result] || [result || "—", "badge-neutral"];
}
function runDetail(run) {
  if (run.detail == null) return "—";
  return typeof run.detail === "string" ? run.detail : JSON.stringify(run.detail);
}

const { items, loading, errorText, reload } = useAdminList(
  async () => {
    const data = await listAdminJobs();
    const list = Array.isArray(data) ? data : Array.isArray(data?.items) ? data.items : [];
    return { items: list, total: list.length };
  },
  { pageSize: 9999 },
);
reload();

function lastTimeOf(j) {
  const lastRun = j.last_run || null;
  return j.last_run_at || (lastRun && (lastRun.finished_at || lastRun.started_at)) || null;
}
function lastResultOf(j) {
  const lastRun = j.last_run || null;
  return j.last_result || (lastRun && lastRun.result) || "";
}
function intervalOf(j) {
  return j.interval_minutes != null ? `${j.interval_minutes} 分钟` : "—";
}

const runningId = ref(null);
async function toggle(j) {
  try {
    await toggleAdminJob(j.id);
    show(j.enabled ? "任务已停用" : "任务已启用", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}
async function run(j) {
  runningId.value = j.id;
  try {
    await runAdminJob(j.id);
    show("任务已触发执行", "success");
    reload();
  } catch (error) {
    showError(error);
  } finally {
    runningId.value = null;
  }
}

/* ---- 执行记录弹窗 ---- */
const runsOpen = ref(false);
const runsJobName = ref("");
const runsJobId = ref(null);
const runs = useAdminList(
  (p) =>
    runsJobId.value
      ? listAdminJobRuns(runsJobId.value, { page: p.page, page_size: p.page_size })
      : Promise.resolve({ items: [], total: 0 }),
  { pageSize: PAGE_SIZE },
);
function openRuns(job) {
  runsJobId.value = job.id;
  runsJobName.value = job.name;
  runsOpen.value = true;
  runs.resetAndReload();
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">定时任务</h2>
        <p class="muted">后台周期任务的启停、手动执行与执行记录</p>
      </div>
      <button type="button" class="btn btn-secondary btn-small" @click="reload">刷新</button>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>任务</th><th>类型</th><th>状态</th><th>执行间隔</th><th>最近执行</th><th>最近结果</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="7"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="7"><div class="empty-state"><p class="empty-text">暂无任务</p></div></td></tr>
          <tr v-else v-for="j in items" :key="j.id">
            <td>{{ j.name }}</td>
            <td class="muted">{{ j.job_type || "—" }}</td>
            <td>
              <span v-if="j.enabled" class="badge status-active">已启用</span>
              <span v-else class="badge status-disabled">已停用</span>
            </td>
            <td class="muted">{{ intervalOf(j) }}</td>
            <td class="muted">{{ formatDate(lastTimeOf(j)) }}</td>
            <td>
              <span v-if="lastResultOf(j)" :class="['badge', jobResultBadge(lastResultOf(j))[1]]">{{ jobResultBadge(lastResultOf(j))[0] }}</span>
              <span v-else class="muted">—</span>
            </td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="toggle(j)">{{ j.enabled ? "停用" : "启用" }}</button>
              <button type="button" class="btn btn-primary btn-small" :disabled="runningId === j.id" @click="run(j)">{{ runningId === j.id ? "执行中…" : "立即执行" }}</button>
              <button type="button" class="btn btn-secondary btn-small" @click="openRuns(j)">执行记录</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>

  <AdminModal v-model="runsOpen" :title="`执行记录：${runsJobName}`" width="760px">
    <div v-if="runs.errorText.value" class="alert-box error">加载失败：{{ runs.errorText.value }}</div>
    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>开始时间</th><th>结束时间</th><th>结果</th><th>详情</th></tr>
        </thead>
        <tbody>
          <tr v-if="runs.loading.value"><td colspan="4"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!runs.items.value.length"><td colspan="4"><div class="empty-state"><p class="empty-text">暂无执行记录</p></div></td></tr>
          <tr v-else v-for="run in runs.items.value" :key="run.id">
            <td class="muted">{{ formatDate(run.started_at) }}</td>
            <td class="muted">{{ formatDate(run.finished_at) }}</td>
            <td><span :class="['badge', jobResultBadge(run.result)[1]]">{{ jobResultBadge(run.result)[0] }}</span></td>
            <td><span class="admin-cell-text" :title="runDetail(run)">{{ runDetail(run) }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <AdminPager :page="runs.page.value" :total-pages="runs.totalPages.value" :busy="runs.loading.value" @update:page="runs.setPage" />
  </AdminModal>
</template>
