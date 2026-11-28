<script setup>
import { computed } from "vue";
import { clamp } from "@/utils/format.js";

const props = defineProps({
  score: { type: [Number, String], default: 0 },
  tone: { type: String, default: "hold" },
  unit: { type: String, default: "总分 / 100" },
  ariaLabel: { type: String, default: "" },
});

const RING_RADIUS = 58;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;
const percent = computed(() => clamp(Number(props.score) || 0, 0, 100));
const offset = computed(() => RING_LENGTH * (1 - percent.value / 100));
const aria = computed(() => props.ariaLabel || `${props.unit} ${percent.value}`);
const dashArray = computed(() => RING_LENGTH.toFixed(2));
const dashOffset = computed(() => offset.value.toFixed(2));
</script>

<template>
  <div class="score-ring" :class="`ring-${tone}`">
    <svg viewBox="0 0 140 140" role="img" :aria-label="aria">
      <circle class="ring-track" cx="70" cy="70" :r="RING_RADIUS"></circle>
      <circle class="ring-fill" cx="70" cy="70" :r="RING_RADIUS" :stroke-dasharray="dashArray" :stroke-dashoffset="dashOffset"></circle>
    </svg>
    <div class="score-ring-center">
      <span class="score-big">{{ percent }}</span>
      <span class="score-unit">{{ unit }}</span>
    </div>
  </div>
</template>
