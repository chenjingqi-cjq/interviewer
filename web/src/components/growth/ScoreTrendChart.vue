<script setup>
import { computed } from "vue";

const props = defineProps({
  items: { type: Array, default: () => [] },
  height: { type: [Number, String], default: 150 },
});

const points = computed(() => {
  const list = Array.isArray(props.items) ? props.items : [];
  return list.map((item, index) => {
    const value = Math.max(
      0,
      Math.min(100, Math.round(Number(item && item.total_score) || 0)),
    );
    const step = list.length > 1 ? (320 - 26 * 2) / (list.length - 1) : 0;
    return {
      x: 26 + step * index,
      y: 20 + ((100 - value) / 100) * (150 - 20 * 2),
      value,
      label: index + 1,
      level: item && item.level ? String(item.level) : "",
      promoted: Boolean(item && item.promoted),
    };
  });
});

const polyline = computed(() =>
  points.value.map((point) => `${point.x},${point.y}`).join(" "),
);

const svgStyle = computed(() => {
  const value = Number(props.height);
  return Number.isFinite(value) && value > 0 ? { maxHeight: `${value}px` } : {};
});
</script>

<template>
  <div class="score-trend">
    <p v-if="!points.length" class="trend-empty">暂无趋势数据</p>
    <svg
      v-else
      class="trend-chart"
      viewBox="0 0 320 150"
      :style="svgStyle"
      role="img"
      aria-label="同岗位得分趋势"
    >
      <line
        v-for="g in [0, 50, 100]"
        :key="g"
        class="trend-grid"
        :x1="26"
        :y1="20 + ((100 - g) / 100) * 110"
        :x2="294"
        :y2="20 + ((100 - g) / 100) * 110"
      />
      <text
        v-for="g in [0, 50, 100]"
        :key="`axis-${g}`"
        class="trend-axis"
        x="4"
        :y="20 + ((100 - g) / 100) * 110 + 4"
      >
        {{ g }}
      </text>
      <polyline v-if="points.length > 1" class="trend-line" :points="polyline" />
      <g v-for="point in points" :key="point.label">
        <circle class="trend-dot" :cx="point.x" :cy="point.y" r="3" />
        <text
          class="trend-value"
          :x="point.x"
          :y="point.y - 8"
          text-anchor="middle"
        >
          {{ point.value }}
        </text>
        <text class="trend-axis" :x="point.x" y="146" text-anchor="middle">
          {{ point.label }}
        </text>
        <text
          v-if="point.level"
          class="trend-level"
          :class="{ 'is-promoted': point.promoted }"
          :x="point.x"
          :y="point.y + 13"
          text-anchor="middle"
        >
          {{ point.level }}{{ point.promoted ? "↑" : "" }}
        </text>
      </g>
    </svg>
  </div>
</template>

<style scoped>
.score-trend {
  width: 100%;
  color: var(--ink);
}

.trend-chart {
  display: block;
  width: 100%;
  height: auto;
}

.trend-grid {
  stroke: var(--line);
  stroke-dasharray: 3 3;
}

.trend-axis {
  font-size: 10px;
  fill: var(--muted);
}

.trend-level {
  font-size: 8px;
  fill: var(--ink-2);
}

.trend-level.is-promoted {
  fill: var(--signal);
  font-weight: 700;
}

.trend-value {
  font-size: 10px;
  fill: var(--ink);
}

.trend-line {
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
}

.trend-dot {
  fill: var(--signal);
}

.trend-empty {
  padding: 48px 0;
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  text-align: center;
}
</style>
