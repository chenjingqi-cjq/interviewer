<script setup>
import { ref } from "vue";
import { createAdminBackup, getAdminHealth, getAdminLatency, listAdminBackups } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { formatDate } from "@/utils/format.js";

const { show, showError } = useNotice();

function formatUptime(seconds) {
  const total = Math.max(0, Number(seconds) || 0);
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days > 0) return `${days} 天 ${hours} 小时`;
  if (hours > 0) return `${hours} 小时 ${minutes} 分`;
  return `${minutes} 分 ${Math.floor(total % 60)} 秒`;
}
function formatBytes(bytes) {
  const value = Math.max(0, Number(bytes) || 0);
  if (value >= 1048576) return `${(value / 1048576).toFixed(1)} MB`;
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${value} B`;
}

/* ---- 系统健康 ---- */
const health = ref(null);
const healthLoading = ref(false);
const healthError = ref("");
async function loadHealth() {
  healthLoading.value = true;
  healthError.value = "";
  try {
    health.value = await getAdminHealth();
  } catch (error) {
    healthError.value = (error && error.message) || "加载失败";
    showError(error);
  } finally {
    healthLoading.value = false;
  }
}
const healthCards = ref([]);
import { watchEffect } from "vue";
watchEffect(() => {
  const data = health.value;
  if (!data) {
    healthCards.value = [];
    return;
  }
  const latency = data.avg_answer_latency_ms == null ? "—" : `${Math.round(Number(data.avg_answer_latency_ms))} ms`;
  healthCards.value = [
    { label: "运行时长", value: formatUptime(data.uptime_seconds) },
    { label: "24h 面试数", value: data.interviews_24h ?? "—" },
    { label: "24h 报告数", value: data.reports_24h ?? "—" },
    { label: "24h 错误数", value: data.errors_24h ?? "—" },
    { label: "24h 活跃用户", value: data.active_users_24h ?? "—" },
    { label: "数据库大小", value: formatBytes(data.db_size_bytes) },
    { label: "平均答题延迟", value: latency },
  ];
});

/* ---- 数据备份 ---- */
const backups = ref([]);
const backupsLoading = ref(false);
const backupsError = ref("");
const creating = ref(false);
async function loadBackups() {
  backupsLoading.value = true;
  backupsError.value = "";
  try {
    const data = await listAdminBackups();
    backups.value = Array.isArray(data) ? data : Array.isArray(data?.items) ? data.items : [];
  } catch (error) {
    backupsError.value = (error && error.message) || "加载失败";
    showError(error);
  } finally {
    backupsLoading.value = false;
  }
}
async function createBackup() {
  creating.value = true;
  try {
    const result = await createAdminBackup();
    show(`备份完成：${result && result.file ? result.file : "已生成快照"}`, "success");
    loadBackups();
  } catch (error) {
    showError(error);
  } finally {
    creating.value = false;
  }
}

/* ---- 接口耗时 ---- */
const latency = ref(null);
const latencyLoading = ref(false);
const latencyError = ref("");
async function loadLatency() {
  latencyLoading.value = true;
  latencyError.value = "";
  try {
    latency.value = await getAdminLatency();
  } catch (error) {
    latencyError.value = (error && error.message) || "加载失败";
  } finally {
    latencyLoading.value = false;
  }
}

loadHealth();
loadBackups();
loadLatency();
</script>

<template>
  <div class="admin-two-col" style="margin-top:0">
    <!-- 系统健康 -->
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">系统健康</h2>
          <p class="muted">运行指标（近 24 小时）</p>
        </div>
        <button type="button" class="btn btn-secondary btn-small" @click="loadHealth">刷新</button>
      </div>
      <div class="admin-stats-grid admin-ops-stats">
        <div v-if="healthLoading" class="loading">加载中…</div>
        <div v-else-if="healthError" class="alert-box error">加载失败：{{ healthError }}</div>
        <template v-else>
          <div v-for="c in healthCards" :key="c.label" class="admin-stat-card">
            <div class="admin-stat-label">{{ c.label }}</div>
            <div class="admin-stat-value">{{ c.value }}</div>
          </div>
        </template>
      </div>
    </div>

    <!-- 数据备份 -->
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">数据备份</h2>
          <p class="muted">数据库快照文件</p>
        </div>
        <div class="admin-filter-group">
          <button type="button" class="btn btn-primary btn-small" :disabled="creating" @click="createBackup">立即备份</button>
          <button type="button" class="btn btn-secondary btn-small" @click="loadBackups">刷新</button>
        </div>
      </div>
      <div v-if="backupsError" class="alert-box error">加载失败：{{ backupsError }}</div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead><tr><th>文件</th><th>大小</th><th>创建时间</th></tr></thead>
          <tbody>
            <tr v-if="backupsLoading"><td colspan="3"><div class="loading">加载中…</div></td></tr>
            <tr v-else-if="!backups.length"><td colspan="3"><div class="empty-state"><p class="empty-text">暂无备份</p></div></td></tr>
            <tr v-else v-for="b in backups" :key="b.file">
              <td>{{ b.file || "—" }}</td>
              <td class="muted">{{ formatBytes(b.size) }}</td>
              <td class="muted">{{ formatDate(b.created_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 接口耗时 -->
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">接口耗时</h2>
          <p class="muted">
            最近内存样本，按 P95 排序；慢 SQL 阈值 {{ (latency && latency.slow_sql_threshold_ms) || 300 }} ms
          </p>
        </div>
        <button type="button" class="btn btn-secondary btn-small" @click="loadLatency">刷新</button>
      </div>
      <div v-if="latencyError" class="alert-box error">加载失败：{{ latencyError }}</div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr><th>接口</th><th>次数</th><th>P50</th><th>P95</th><th>最大</th></tr>
          </thead>
          <tbody>
            <tr v-if="latencyLoading"><td colspan="5"><div class="loading">加载中…</div></td></tr>
            <tr v-else-if="!latency || !latency.routes || !latency.routes.length">
              <td colspan="5"><div class="empty-state"><p class="empty-text">暂无样本</p></div></td>
            </tr>
            <tr v-else v-for="item in latency.routes" :key="item.route">
              <td>{{ item.route }}</td>
              <td class="muted">{{ item.count }}</td>
              <td class="muted">{{ item.p50_ms }} ms</td>
              <td class="muted">{{ item.p95_ms }} ms</td>
              <td class="muted">{{ item.max_ms }} ms</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="latency && latency.slow_sql && latency.slow_sql.length" style="margin-top:12px">
        <p class="muted">慢 SQL</p>
        <ul class="muted" style="margin:0;padding-left:18px">
          <li v-for="(item, index) in latency.slow_sql" :key="index">{{ item.ms }} ms · {{ item.sql }}</li>
        </ul>
      </div>
    </div>
  </div>
</template>
