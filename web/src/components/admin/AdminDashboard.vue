<script setup>
import { computed, onMounted, ref } from "vue";
import { getDashboard } from "@/api/index.js";

const loading = ref(true);
const errorText = ref("");
const stats = ref({});
const trend = ref([]);
const weakPoints = ref([]);
const jobs = ref([]);

async function load() {
  loading.value = true;
  errorText.value = "";
  try {
    const data = await getDashboard();
    stats.value = data || {};
    trend.value = Array.isArray(data?.trend_7d) ? data.trend_7d : [];
    weakPoints.value = Array.isArray(data?.weak_points_top10) ? data.weak_points_top10 : [];
    jobs.value = Array.isArray(data?.jobs_top5)
      ? data.jobs_top5.map((item) => ({ name: item.job_title, count: item.count }))
      : [];
  } catch (error) {
    errorText.value = (error && error.message) || "加载失败";
  } finally {
    loading.value = false;
  }
}

onMounted(load);

function statValue(value) {
  return value === null || value === undefined || value === "" ? "—" : String(value);
}
function rateValue(value) {
  return value === null || value === undefined ? "—" : `${value}%`;
}

const maxTrend = computed(() =>
  trend.value.reduce((max, item) => Math.max(max, Number(item.count) || 0), 0),
);
function barHeight(count) {
  const value = Number(count) || 0;
  return maxTrend.value > 0 ? Math.max(2, (value / maxTrend.value) * 100) : 2;
}
const maxWeak = computed(() =>
  weakPoints.value.reduce((max, item) => Math.max(max, Number(item.count) || 0), 0),
);
function weakWidth(count) {
  const value = Number(count) || 0;
  return maxWeak.value > 0 ? (value / maxWeak.value) * 100 : 0;
}
const maxJobs = computed(() =>
  jobs.value.reduce((max, item) => Math.max(max, Number(item.count) || 0), 0),
);
function jobWidth(count) {
  const value = Number(count) || 0;
  return maxJobs.value > 0 ? (value / maxJobs.value) * 100 : 0;
}
</script>

<template>
  <div>
    <div v-if="errorText" class="alert-box error">{{ errorText }}</div>

    <template v-else>
      <div v-if="loading" class="muted">数据加载中…</div>

      <template v-else>
        <div class="admin-stats-grid">
          <div class="admin-stat-card">
            <div class="admin-stat-label">总用户数</div>
            <div class="admin-stat-value">{{ statValue(stats.total_users) }}</div>
          </div>
          <div class="admin-stat-card">
            <div class="admin-stat-label">总面试数</div>
            <div class="admin-stat-value">{{ statValue(stats.total_interviews) }}</div>
          </div>
          <div class="admin-stat-card">
            <div class="admin-stat-label">完成率</div>
            <div class="admin-stat-value">{{ rateValue(stats.completion_rate) }}</div>
          </div>
          <div class="admin-stat-card">
            <div class="admin-stat-label">平均分</div>
            <div class="admin-stat-value">{{ statValue(stats.avg_score) }}</div>
          </div>
          <div class="admin-stat-card">
            <div class="admin-stat-label">近 7 日新增用户</div>
            <div class="admin-stat-value">{{ statValue(stats.new_users_7d) }}</div>
          </div>
        </div>

        <div class="admin-two-col">
          <div class="card">
            <h3>面试趋势（近 7 天）</h3>
            <div class="admin-bar-chart">
              <div class="admin-bars">
                <div v-for="(item, index) in trend" :key="index" class="admin-bar-col">
                  <div class="admin-bar-value">{{ Number(item.count) || 0 }}</div>
                  <div class="admin-bar" :style="{ height: barHeight(item.count) + '%' }"></div>
                  <div class="admin-bar-label">{{ (item.date || "").slice(5) }}</div>
                </div>
              </div>
            </div>
          </div>

          <div class="card">
            <h3>薄弱知识点 Top 10</h3>
            <div v-if="!weakPoints.length" class="muted">暂无数据</div>
            <div v-else class="admin-list">
              <div v-for="(item, index) in weakPoints" :key="index" class="admin-list-row">
                <div class="admin-list-head">
                  <span class="admin-list-rank">{{ index + 1 }}</span>
                  <span class="admin-list-name" :title="item.name">{{ item.name }}</span>
                  <span class="admin-list-count">{{ Number(item.count) || 0 }}</span>
                </div>
                <div class="admin-progress">
                  <div class="admin-progress-bar" :style="{ width: weakWidth(item.count) + '%' }"></div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="card" style="margin-top: 16px">
          <h3>投递岗位分布</h3>
          <div v-if="!jobs.length" class="muted">暂无数据</div>
          <div v-else class="admin-list">
            <div v-for="(item, index) in jobs" :key="index" class="admin-list-row">
              <div class="admin-list-head">
                <span class="admin-list-rank">{{ index + 1 }}</span>
                <span class="admin-list-name" :title="item.name">{{ item.name }}</span>
                <span class="admin-list-count">{{ Number(item.count) || 0 }}</span>
              </div>
              <div class="admin-progress">
                <div class="admin-progress-bar" :style="{ width: jobWidth(item.count) + '%' }"></div>
              </div>
            </div>
          </div>
        </div>
      </template>
    </template>
  </div>
</template>
