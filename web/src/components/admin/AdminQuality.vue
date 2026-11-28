<script setup>
import { computed, onMounted, ref } from "vue";
import { getAdminQuality } from "@/api/index.js";
import { formatDate } from "@/utils/format.js";
import { useNotice } from "@/composables/ui.js";

const { showError } = useNotice();

// 5 项固定指标：up 表示越高越好，down 表示越低越好。
const METRIC_DEFS = [
  { key: "position_relevance", label: "岗位相关性", suffix: "%", precision: 1, better: "up" },
  { key: "duplicate_rate", label: "题目重复率", suffix: "%", precision: 1, better: "down" },
  { key: "reference_hit_rate", label: "参考答案行业命中率", suffix: "%", precision: 1, better: "up" },
  { key: "score_consistency_stddev", label: "评分一致性标准差", suffix: "", precision: 2, better: "down" },
  { key: "latency_p95_ms", label: "生成 P95 毫秒", suffix: " ms", precision: 0, better: "down" },
];

const loading = ref(false);
const errorText = ref("");
const report = ref(null);

async function load() {
  loading.value = true;
  errorText.value = "";
  try {
    const data = await getAdminQuality();
    report.value = data && typeof data === "object" ? data : null;
  } catch (error) {
    errorText.value = (error && error.message) || "加载失败";
    showError(error);
  } finally {
    loading.value = false;
  }
}
onMounted(load);

const metrics = computed(() => (report.value && report.value.metrics) || null);

function formatValue(def, value) {
  const text = def.precision === 0 ? String(Math.round(value)) : value.toFixed(def.precision);
  return `${text}${def.suffix}`;
}

function targetOf(key) {
  const targets = report.value && report.value.targets;
  if (!targets || typeof targets !== "object") return null;
  const raw = targets[key] !== undefined ? targets[key] : targets.metrics && targets.metrics[key];
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

// 绿=达标，黄=与目标相差 10% 以内，红=未达标。
function statusOf(def, value) {
  const target = targetOf(def.key);
  if (!Number.isFinite(value) || target === null) return "unknown";
  if (def.better === "up") {
    if (value >= target) return "good";
    return value >= target * 0.9 ? "warn" : "bad";
  }
  if (value <= target) return "good";
  return value <= target * 1.1 ? "warn" : "bad";
}

const STATUS_TEXT = { good: "达标", warn: "接近目标", bad: "未达标", unknown: "无目标" };

const cards = computed(() => {
  const source = metrics.value || {};
  return METRIC_DEFS.map((def) => {
    const raw = source[def.key];
    const value = raw === null || raw === undefined || raw === "" ? null : Number(raw);
    const hasValue = Number.isFinite(value);
    const target = targetOf(def.key);
    return {
      ...def,
      display: hasValue ? formatValue(def, value) : "—",
      targetText:
        target === null
          ? "未设目标"
          : `${def.better === "up" ? "目标 ≥" : "目标 ≤"} ${formatValue(def, target)}`,
      status: hasValue ? statusOf(def, value) : "unknown",
      statusText: hasValue ? STATUS_TEXT[statusOf(def, value)] : "无数据",
    };
  });
});

const casesTotal = computed(() => {
  const n = Number(report.value && report.value.cases_total);
  return Number.isFinite(n) ? n : null;
});
const casesCovered = computed(() => {
  const n = Number(report.value && report.value.cases_covered);
  return Number.isFinite(n) ? n : null;
});
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">质量基准报告 · 用固定题库与固定答案做的可复现评测</h2>
        <p class="muted">
          固定用例覆盖
          <template v-if="casesCovered !== null && casesTotal !== null">
            {{ casesCovered }} / {{ casesTotal }}
          </template>
          <template v-else>—</template>
          · 绿=达标，黄=接近目标，红=未达标
        </p>
      </div>
      <div v-if="report" class="muted quality-generated">
        生成时间 {{ formatDate(report.generated_at) }}
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else-if="errorText" class="alert-box error">
      加载失败：{{ errorText }}
      <button type="button" class="btn btn-secondary btn-small" style="margin-left: 10px" @click="load">
        重试
      </button>
    </div>
    <div v-else-if="!metrics" class="empty-state">
      <div class="empty-title">尚无评测结果</div>
      <p class="empty-text">
        尚未运行评测，请执行 python backend/scripts/eval_quality.py
      </p>
    </div>
    <div v-else class="quality-grid">
      <div
        v-for="card in cards"
        :key="card.key"
        class="quality-card"
        :class="`is-${card.status}`"
      >
        <div class="quality-label">{{ card.label }}</div>
        <div class="quality-value">{{ card.display }}</div>
        <div class="quality-foot">
          <span class="quality-target">{{ card.targetText }}</span>
          <span class="quality-flag">{{ card.statusText }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.quality-generated {
  white-space: nowrap;
}

.quality-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(178px, 1fr));
  gap: 14px;
}

.quality-card {
  padding: 18px 20px;
  border: 1px solid var(--border);
  border-left-width: 4px;
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.quality-card.is-good {
  border-left-color: var(--success);
}

.quality-card.is-warn {
  border-left-color: var(--warning);
}

.quality-card.is-bad {
  border-left-color: var(--danger);
}

.quality-card.is-unknown {
  border-left-color: var(--border-strong);
}

.quality-label {
  color: var(--text-muted);
  font-size: 13px;
  margin-bottom: 6px;
}

.quality-value {
  font-size: 26px;
  font-weight: 800;
  line-height: 1.2;
  color: var(--text);
}

.quality-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 8px;
  font-size: 12px;
}

.quality-target {
  color: var(--text-muted);
}

.quality-flag {
  white-space: nowrap;
  font-weight: 600;
}

.is-good .quality-flag {
  color: var(--success);
}

.is-warn .quality-flag {
  color: var(--warning);
}

.is-bad .quality-flag {
  color: var(--danger);
}

.is-unknown .quality-flag {
  color: var(--text-muted);
}

@media (max-width: 760px) {
  .quality-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .quality-generated {
    white-space: normal;
  }
}
</style>
