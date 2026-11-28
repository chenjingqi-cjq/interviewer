<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { clamp } from "@/utils/format.js";

const props = defineProps({
  score: { type: [Number, String], default: 0 },
  label: { type: String, default: "OVERALL" },
});

const RING_RADIUS = 58;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;
const percent = computed(() => Math.round(clamp(Number(props.score) || 0, 0, 100)));
const dashArray = computed(() => RING_LENGTH.toFixed(2));

// 首屏从 0 画到真实分数；数据后到（如刷新报告）时直接过渡到新值。
const progress = ref(0);
onMounted(() => {
  window.requestAnimationFrame(() => {
    progress.value = percent.value;
  });
});
watch(percent, (value) => {
  progress.value = value;
});

const dashOffset = computed(() => (RING_LENGTH * (1 - progress.value / 100)).toFixed(2));
</script>

<template>
  <div class="report-score-ring" role="img" :aria-label="`${label} ${percent}`">
    <svg viewBox="0 0 140 140">
      <circle class="ring-track" cx="70" cy="70" :r="RING_RADIUS"></circle>
      <circle
        class="ring-fill"
        cx="70"
        cy="70"
        :r="RING_RADIUS"
        :stroke-dasharray="dashArray"
        :stroke-dashoffset="dashOffset"
      ></circle>
    </svg>
    <div class="ring-center">
      <strong class="ring-number">{{ percent }}</strong>
      <span class="ring-label">{{ label }}</span>
    </div>
  </div>
</template>

<style scoped>
.report-score-ring {
  position: relative;
  flex: 0 0 auto;
  width: 132px;
  height: 132px;
}

.report-score-ring svg {
  display: block;
  width: 132px;
  height: 132px;
}

.ring-track,
.ring-fill {
  fill: none;
  stroke-width: 8;
}

.ring-track {
  stroke: var(--line);
}

.ring-fill {
  stroke: var(--ink);
  stroke-linecap: round;
  transform: rotate(-90deg);
  transform-origin: 70px 70px;
  transition: stroke-dashoffset 0.9s var(--ease);
}

.ring-center {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
}

.ring-number {
  font-family: var(--serif);
  font-size: 46px;
  font-weight: 700;
  line-height: 1;
  letter-spacing: -0.04em;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  animation: scoreIn 0.5s var(--ease) both;
}

@keyframes scoreIn {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

.ring-label {
  font-family: var(--mono);
  font-size: 9px;
  font-weight: 500;
  letter-spacing: 0.16em;
  color: var(--muted);
  line-height: 1;
}

@media (prefers-reduced-motion: reduce) {
  .ring-fill {
    transition: none;
  }

  .ring-number {
    animation: none;
  }
}

@media (max-width: 760px) {
  .report-score-ring,
  .report-score-ring svg {
    width: 116px;
    height: 116px;
  }

  .ring-number {
    font-size: 40px;
  }
}
</style>
