<script setup>
import { computed } from "vue";

const props = defineProps({
  dimensions: { type: Array, default: () => [] },
});

const SIZE = 280;
const CENTER = 140;
const RADIUS = 74;
const LABEL_RADIUS = 96;
const GRID_LEVELS = [25, 50, 75, 100];

const items = computed(() =>
  (Array.isArray(props.dimensions) ? props.dimensions : []).filter(
    (item) => item && item.label !== undefined && item.label !== null,
  ),
);
const drawable = computed(() => items.value.length >= 3);

function pointAt(index, ratio) {
  const count = items.value.length || 1;
  const angle = -Math.PI / 2 + (index * 2 * Math.PI) / count;
  const radius = RADIUS * ratio;
  return {
    x: CENTER + radius * Math.cos(angle),
    y: CENTER + radius * Math.sin(angle),
  };
}

function polygonAt(ratio) {
  return items.value
    .map((_item, index) => {
      const point = pointAt(index, ratio);
      return `${point.x.toFixed(1)},${point.y.toFixed(1)}`;
    })
    .join(" ");
}

const gridPolygons = computed(() => GRID_LEVELS.map((level) => polygonAt(level / 100)));
const axes = computed(() =>
  items.value.map((_item, index) => {
    const outer = pointAt(index, 1);
    return { x: outer.x, y: outer.y };
  }),
);
const dataPoints = computed(() =>
  items.value.map((item, index) => {
    const value = Math.max(0, Math.min(100, Number(item.value) || 0));
    const point = pointAt(index, value / 100);
    const count = items.value.length || 1;
    const angle = -Math.PI / 2 + (index * 2 * Math.PI) / count;
    const labelX = CENTER + LABEL_RADIUS * Math.cos(angle);
    const labelY = CENTER + LABEL_RADIUS * Math.sin(angle);
    const distance = Math.abs(labelX - CENTER);
    return {
      key: item.key || item.label,
      label: item.label,
      value,
      x: point.x,
      y: point.y,
      labelX,
      labelY,
      anchor: distance < 8 ? "middle" : labelX > CENTER ? "start" : "end",
    };
  }),
);
const dataPolygon = computed(() =>
  dataPoints.value.map((point) => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(" "),
);
</script>

<template>
  <div class="dimension-radar">
    <template v-if="drawable">
      <svg
        class="radar-svg"
        :viewBox="`0 0 ${SIZE} ${SIZE}`"
        role="img"
        :aria-label="`${items.length} 维能力雷达图`"
      >
        <polygon
          v-for="(points, index) in gridPolygons"
          :key="`grid-${index}`"
          class="radar-grid"
          :points="points"
        />
        <line
          v-for="(axis, index) in axes"
          :key="`axis-${index}`"
          class="radar-axis"
          :x1="CENTER"
          :y1="CENTER"
          :x2="axis.x"
          :y2="axis.y"
        />
        <polygon class="radar-area" :points="dataPolygon" />
        <polygon class="radar-line" :points="dataPolygon" />
        <circle
          v-for="(point, index) in dataPoints"
          :key="`dot-${index}`"
          class="radar-dot"
          :cx="point.x"
          :cy="point.y"
          r="2.6"
        />
        <text
          v-for="(point, index) in dataPoints"
          :key="`label-${index}`"
          class="radar-label"
          :text-anchor="point.anchor"
        >
          <tspan :x="point.labelX" :y="point.labelY">{{ point.label }}</tspan>
          <tspan class="radar-value" :x="point.labelX" :y="point.labelY + 13">{{ point.value }}</tspan>
        </text>
      </svg>
    </template>
    <div v-else class="radar-fallback">
      <p v-if="!items.length" class="radar-fallback-empty">暂无维度数据</p>
      <template v-else>
        <div v-for="item in items" :key="item.key || item.label" class="radar-fallback-row">
          <span>{{ item.label }}</span>
          <strong>{{ item.value }}</strong>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.dimension-radar {
  width: 100%;
  max-width: 340px;
  margin: 0 auto;
}

.radar-svg {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
}

.radar-grid {
  fill: none;
  stroke: var(--line);
  stroke-width: 1;
}

.radar-axis {
  stroke: var(--line);
  stroke-width: 1;
}

.radar-area {
  fill: color-mix(in srgb, var(--signal) 14%, transparent);
}

.radar-line {
  fill: none;
  stroke: var(--signal);
  stroke-width: 1.6;
  stroke-linejoin: round;
}

.radar-dot {
  fill: var(--paper);
  stroke: var(--signal);
  stroke-width: 1.6;
}

.radar-label {
  font-family: var(--sans);
  font-size: 11px;
  fill: var(--ink-2);
}

.radar-value {
  font-family: var(--mono);
  font-size: 10.5px;
  fill: var(--signal);
}

.radar-fallback {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 16px;
  padding: 20px 4px;
}

.radar-fallback-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--line);
  font-size: 12.5px;
  color: var(--ink-2);
}

.radar-fallback-row strong {
  font-family: var(--serif);
  font-size: 18px;
  color: var(--ink);
}

.radar-fallback-empty {
  grid-column: 1 / -1;
  color: var(--muted);
  font-size: 13px;
}
</style>
