<script setup>
import { computed, onMounted, ref } from "vue";
import { getAdminMetrics } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";

const { showError } = useNotice();

const KPI_DEFS = [
  { key: "create_success_rate", label: "创建成功率", suffix: "%", precision: 1 },
  { key: "finish_rate", label: "完成率", suffix: "%", precision: 1 },
  { key: "report_success_rate", label: "报告成功率", suffix: "%", precision: 1 },
  { key: "report_p95_ms", label: "报告 P95 时长", suffix: " ms", precision: 0 },
  { key: "satisfaction_avg", label: "满意度", suffix: " / 5", precision: 1 },
  { key: "retry_7d_rate", label: "7 日复练率", suffix: "%", precision: 1 },
  { key: "score_gain_avg", label: "平均分提升", suffix: " 分", precision: 1, signed: true },
];

const days = ref(7);
const loading = ref(false);
const errorText = ref("");
const payload = ref(null);

async function load() {
  loading.value = true;
  errorText.value = "";
  try {
    const data = await getAdminMetrics({ days: days.value });
    payload.value = data && typeof data === "object" ? data : null;
  } catch (error) {
    errorText.value = (error && error.message) || "加载失败";
    showError(error);
  } finally {
    loading.value = false;
  }
}
onMounted(load);

const samples = computed(() => (payload.value && payload.value.samples) || {});
const sampleInsufficient = computed(() => {
  const n = Number(samples.value.interviews);
  return Number.isFinite(n) && n < 10;
});

function formatKpi(def, value) {
  const text = def.precision === 0 ? String(Math.round(value)) : value.toFixed(def.precision);
  const sign = def.signed && value > 0 ? "+" : "";
  return `${sign}${text}${def.suffix}`;
}

const kpiCards = computed(() => {
  const kpi = (payload.value && payload.value.kpi) || {};
  return KPI_DEFS.map((def) => {
    const raw = kpi[def.key];
    const hasValue = raw !== null && raw !== undefined && raw !== "" && Number.isFinite(Number(raw));
    return {
      ...def,
      display: hasValue ? formatKpi(def, Number(raw)) : "—",
    };
  });
});

const trend = computed(() => {
  const list = payload.value && payload.value.trend;
  return Array.isArray(list) ? list : [];
});

const maxCount = computed(() =>
  trend.value.reduce(
    (max, item) => Math.max(max, Number(item.interviews) || 0, Number(item.reports) || 0),
    0,
  ),
);

function countHeight(value) {
  const n = Number(value) || 0;
  if (maxCount.value <= 0 || n <= 0) return "0%";
  return `${Math.max(2, (n / maxCount.value) * 100)}%`;
}

function satisfactionHeight(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return "0%";
  return `${Math.max(2, Math.min(100, (n / 5) * 100))}%`;
}

function shortDate(value) {
  return String(value || "").slice(5);
}

function countOf(value) {
  return Number(value) || 0;
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">产品健康度</h2>
        <p class="muted">
          创建、完成、报告、满意度与复练情况
          <template v-if="samples.interviews !== undefined && samples.interviews !== null">
            · 样本：面试 {{ samples.interviews }} / 报告 {{ samples.reports ?? "—" }} / 反馈 {{ samples.feedback ?? "—" }}
          </template>
        </p>
      </div>
      <div class="admin-filter-group">
        <button
          v-for="d in [7, 30]"
          :key="d"
          type="button"
          class="btn btn-small"
          :class="days === d ? 'btn-primary' : 'btn-secondary'"
          @click="days = d; load()"
        >近 {{ d }} 天</button>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else-if="errorText" class="alert-box error">
      加载失败：{{ errorText }}
      <button type="button" class="btn btn-secondary btn-small" style="margin-left: 10px" @click="load">
        重试
      </button>
    </div>
    <div v-else-if="!payload" class="empty-state">
      <div class="empty-title">暂无健康度数据</div>
      <p class="empty-text">接口尚未返回数据，请稍后重试或确认后端指标任务已运行。</p>
    </div>
    <template v-else>
      <div class="health-grid">
        <div v-for="card in kpiCards" :key="card.key" class="health-card">
          <div class="health-label">{{ card.label }}</div>
          <div class="health-value">
            {{ card.display }}
            <span v-if="sampleInsufficient" class="health-sample">样本不足</span>
          </div>
        </div>
      </div>

      <div class="health-trend-head">
        <h3 class="health-trend-title">趋势</h3>
        <div class="health-legend">
          <span class="health-legend-item"><i class="health-dot interviews"></i>面试量</span>
          <span class="health-legend-item"><i class="health-dot reports"></i>报告量</span>
          <span class="health-legend-item"><i class="health-dot satisfaction"></i>满意度（满 5）</span>
        </div>
      </div>

      <div v-if="!trend.length" class="empty-state">
        <p class="empty-text">该时间范围内暂无趋势数据</p>
      </div>
      <div v-else class="health-trend-scroll">
        <div class="health-trend">
          <div v-for="(item, index) in trend" :key="item.date || index" class="health-col">
            <div class="health-bars">
              <div
                class="health-bar interviews"
                :style="{ height: countHeight(item.interviews) }"
                :title="`${item.date} 面试 ${countOf(item.interviews)}`"
              ></div>
              <div
                class="health-bar reports"
                :style="{ height: countHeight(item.reports) }"
                :title="`${item.date} 报告 ${countOf(item.reports)}`"
              ></div>
              <div
                class="health-bar satisfaction"
                :style="{ height: satisfactionHeight(item.satisfaction) }"
                :title="`${item.date} 满意度 ${item.satisfaction ?? '—'}`"
              ></div>
            </div>
            <div class="health-date">{{ shortDate(item.date) }}</div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.health-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 14px;
  margin-bottom: 20px;
}

.health-card {
  padding: 16px 18px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.health-label {
  color: var(--text-muted);
  font-size: 13px;
  margin-bottom: 6px;
}

.health-value {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  font-size: 24px;
  font-weight: 800;
  line-height: 1.2;
}

.health-sample {
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--warning-soft);
  color: var(--warning);
  font-size: 11.5px;
  font-weight: 600;
}

.health-trend-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 10px;
}

.health-trend-title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
}

.health-legend {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 12.5px;
  color: var(--text-muted);
}

.health-legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.health-dot {
  width: 9px;
  height: 9px;
  border-radius: 2px;
}

.health-dot.interviews {
  background: var(--text);
}

.health-dot.reports {
  background: var(--signal);
}

.health-dot.satisfaction {
  background: var(--success);
}

.health-trend-scroll {
  overflow-x: auto;
}

.health-trend {
  display: flex;
  align-items: flex-end;
  gap: 6px;
  height: 150px;
  min-width: 100%;
  padding: 8px 2px 0;
}

.health-col {
  flex: 1 1 0;
  min-width: 20px;
  display: flex;
  flex-direction: column;
  align-items: center;
  height: 100%;
}

.health-bars {
  flex: 1;
  width: 100%;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  gap: 2px;
}

.health-bar {
  width: 33%;
  max-width: 12px;
  min-height: 0;
  border-radius: 3px 3px 0 0;
  transition: height 0.3s ease;
}

.health-bar.interviews {
  background: var(--text);
}

.health-bar.reports {
  background: var(--signal);
}

.health-bar.satisfaction {
  background: var(--success);
}

.health-date {
  flex-shrink: 0;
  margin-top: 6px;
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  transform: rotate(-45deg);
  transform-origin: center;
}

@media (max-width: 760px) {
  .health-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .health-trend {
    height: 120px;
  }
}
</style>
