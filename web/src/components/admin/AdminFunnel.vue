<script setup>
import { ref } from "vue";
import { getAdminFunnel } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";

const { showError } = useNotice();

const FUNNEL_COLORS = [
  "var(--text)",
  "var(--signal)",
  "var(--success)",
  "var(--warning)",
  "var(--accent)",
  "var(--muted)",
];

const days = ref(7);
const steps = ref([]);
const loading = ref(false);
const errorText = ref("");

async function load() {
  loading.value = true;
  errorText.value = "";
  try {
    const data = await getAdminFunnel({ days: days.value });
    steps.value = Array.isArray(data) ? data : [];
  } catch (error) {
    errorText.value = (error && error.message) || "加载失败";
    showError(error);
  } finally {
    loading.value = false;
  }
}
load();

function stepColor(index) {
  return FUNNEL_COLORS[index % FUNNEL_COLORS.length];
}
function fillWidth(rate) {
  const r = rate == null ? 0 : Number(rate);
  return Math.max(2, Math.min(100, r));
}
function countOf(step) {
  return Number(step.event_count != null ? step.event_count : step.count) || 0;
}
function userCountOf(step) {
  return Number(step.user_count) || 0;
}
function rateOf(step) {
  return step.rate == null ? 0 : Number(step.rate);
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">转化漏斗</h2>
        <p class="muted">从首页访问到再次练习的各环节转化（人数与次数双口径，百分比相对首步人数）</p>
      </div>
      <div class="admin-filter-group">
        <button
          v-for="d in [7, 30, 90]"
          :key="d"
          type="button"
          class="btn btn-small"
          :class="days === d ? 'btn-primary' : 'btn-secondary'"
          @click="days = d; load()"
        >近 {{ d }} 天</button>
      </div>
    </div>

    <div id="funnel-body">
      <div v-if="loading" class="loading">加载中…</div>
      <div v-else-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>
      <div v-else-if="!steps.length" class="empty-state"><p class="empty-text">暂无数据</p></div>
      <div v-else>
        <div v-for="(step, index) in steps" :key="step.step || step.label || index" class="admin-funnel-row">
          <div class="admin-funnel-label">{{ step.label || step.step }}</div>
          <div class="admin-funnel-track">
            <div class="admin-funnel-fill" :style="{ width: fillWidth(step.rate) + '%', background: stepColor(index) }"></div>
          </div>
          <div class="admin-funnel-value">{{ userCountOf(step) }} 人 · {{ countOf(step) }} 次 · {{ rateOf(step) }}%</div>
        </div>
      </div>
    </div>
  </div>
</template>
