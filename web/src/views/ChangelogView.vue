<script setup>
import { computed } from "vue";
import { RouterLink } from "vue-router";
import { iterations } from "@/fixtures/iterations.js";

// 指标展示口径：better 决定涨跌的颜色，precision 决定小数位。
const METRIC_META = {
  avg_score: { label: "平均分", unit: " 分", precision: 1, better: "up" },
  completion_rate: { label: "完成率", unit: "%", precision: 1, better: "up" },
  finish_rate: { label: "完成率", unit: "%", precision: 1, better: "up" },
  report_success_rate: { label: "报告成功率", unit: "%", precision: 1, better: "up" },
  satisfaction: { label: "满意度", unit: " / 5", precision: 1, better: "up" },
  report_p95_ms: { label: "报告 P95 时长", unit: " ms", precision: 0, better: "down" },
  position_relevance: { label: "岗位相关性", unit: "%", precision: 1, better: "up" },
  duplicate_rate: { label: "题目重复率", unit: "%", precision: 1, better: "down" },
  retry_7d_rate: { label: "7 日复练率", unit: "%", precision: 1, better: "up" },
  score_gain_avg: { label: "平均分提升", unit: " 分", precision: 1, better: "up" },
};

const sorted = computed(() =>
  iterations
    .slice()
    .sort((a, b) => String(b.date || "").localeCompare(String(a.date || ""))),
);

function valueText(meta, value) {
  if (!Number.isFinite(value)) return "—";
  const text = meta.precision === 0 ? String(Math.round(value)) : value.toFixed(meta.precision);
  return `${text}${meta.unit}`;
}

function deltaText(meta, delta) {
  if (!Number.isFinite(delta)) return "";
  const sign = delta > 0 ? "+" : "";
  const text =
    meta.precision === 0
      ? String(Math.round(delta))
      : delta.toFixed(meta.precision);
  return `${sign}${text}${meta.unit}`;
}

function metricDiffs(item) {
  const before = item.metrics_before || {};
  const after = item.metrics_after || {};
  const keys = Array.from(new Set([...Object.keys(before), ...Object.keys(after)]));
  return keys.map((key) => {
    const meta = METRIC_META[key] || { label: key, unit: "", precision: 1, better: "up" };
    const beforeValue = Number(before[key]);
    const afterValue = Number(after[key]);
    const hasBefore = Number.isFinite(beforeValue);
    const hasAfter = Number.isFinite(afterValue);
    const delta = hasBefore && hasAfter ? afterValue - beforeValue : null;
    let tone = "flat";
    if (delta !== null && delta !== 0) {
      const improved = meta.better === "down" ? delta < 0 : delta > 0;
      tone = improved ? "good" : "bad";
    }
    return {
      key,
      label: meta.label,
      beforeText: valueText(meta, hasBefore ? beforeValue : NaN),
      afterText: valueText(meta, hasAfter ? afterValue : NaN),
      deltaText: deltaText(meta, delta),
      tone,
    };
  });
}
</script>

<template>
  <div class="page changelog-page">
    <div class="page-head">
      <div>
        <h1>迭代日志</h1>
        <p class="page-sub">按时间倒序记录「反馈 → 改动 → 指标变化」，数据来自前端固定数据。</p>
      </div>
      <RouterLink to="/" class="btn btn-secondary">返回首页</RouterLink>
    </div>

    <div v-if="!sorted.length" class="empty-state">
      <div class="empty-title">暂无迭代记录</div>
      <p class="empty-text">下一次产品迭代后会在这里补充说明。</p>
    </div>

    <article v-for="item in sorted" :key="item.date + item.title" class="card changelog-item">
      <div class="changelog-meta">
        <span class="changelog-date">{{ item.date }}</span>
        <span v-if="item.source" class="badge">{{ item.source }}</span>
      </div>

      <section class="changelog-section">
        <span class="changelog-tag">反馈</span>
        <p class="changelog-feedback">{{ item.title }}</p>
      </section>

      <section class="changelog-section">
        <span class="changelog-tag">改动</span>
        <ul class="changelog-changes">
          <li v-for="(change, index) in item.changes || []" :key="index">{{ change }}</li>
        </ul>
      </section>

      <section class="changelog-section">
        <span class="changelog-tag">指标变化</span>
        <div v-if="metricDiffs(item).length" class="changelog-metrics">
          <div
            v-for="diff in metricDiffs(item)"
            :key="diff.key"
            class="metric-chip"
            :class="`tone-${diff.tone}`"
          >
            <span class="metric-name">{{ diff.label }}</span>
            <span class="metric-values">{{ diff.beforeText }} → {{ diff.afterText }}</span>
            <span v-if="diff.deltaText" class="metric-delta">{{ diff.deltaText }}</span>
          </div>
        </div>
        <p v-else class="muted">本次未记录指标</p>
      </section>
    </article>
  </div>
</template>

<style scoped>
.changelog-item {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.changelog-meta {
  display: flex;
  align-items: center;
  gap: 10px;
}

.changelog-date {
  font-size: 13px;
  font-weight: 700;
  color: var(--text-soft);
  letter-spacing: 0.02em;
}

.changelog-section {
  display: flex;
  align-items: flex-start;
  gap: 14px;
}

.changelog-tag {
  flex-shrink: 0;
  min-width: 62px;
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--primary-soft);
  color: var(--primary-soft-ink);
  font-size: 12px;
  font-weight: 700;
  text-align: center;
}

.changelog-feedback {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.65;
}

.changelog-changes {
  margin: 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 14px;
  line-height: 1.6;
}

.changelog-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.metric-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-soft);
  font-size: 13px;
}

.metric-name {
  color: var(--text-muted);
}

.metric-values {
  font-weight: 600;
}

.metric-delta {
  font-weight: 700;
}

.tone-good .metric-delta {
  color: var(--success);
}

.tone-bad .metric-delta {
  color: var(--danger);
}

.tone-flat .metric-delta {
  color: var(--text-muted);
}

@media (max-width: 760px) {
  .changelog-section {
    flex-direction: column;
    gap: 8px;
  }

  .changelog-tag {
    min-width: 0;
  }
}

/* 移动端：返回入口全宽，指标块换行避免撑破卡片 */
@media (max-width: 640px) {
  .changelog-page > .page-head > .btn {
    width: 100%;
    min-height: 44px;
  }

  .changelog-item {
    gap: 12px;
  }

  .changelog-feedback {
    font-size: 14.5px;
  }

  .changelog-changes {
    padding-left: 16px;
    font-size: 13.5px;
  }

  .changelog-metrics {
    gap: 8px;
  }

  .metric-chip {
    flex-wrap: wrap;
    gap: 4px 8px;
    width: 100%;
  }

  .metric-name,
  .metric-values {
    overflow-wrap: anywhere;
  }
}
</style>
