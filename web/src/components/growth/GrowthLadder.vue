<script setup>
import { computed } from "vue";
import { localeState, t } from "@/i18n/index.js";

const props = defineProps({
  level: { type: Object, default: null },
});

const english = computed(() => localeState.locale === "en");

const LEVELS = [
  { code: "L1", name: "起步", nameEn: "Starting", min: 0 },
  { code: "L2", name: "基础", nameEn: "Foundation", min: 60 },
  { code: "L3", name: "进阶", nameEn: "Advanced", min: 70 },
  { code: "L4", name: "熟练", nameEn: "Proficient", min: 80 },
  { code: "L5", name: "精通", nameEn: "Expert", min: 90 },
];

// 后端返回中文维度名与等级名，英文模式下在这里本地化。
const DIMENSION_EN = {
  "专业能力": "Professional skills",
  "逻辑思维": "Logical thinking",
  "表达沟通": "Communication",
  "岗位匹配": "Role fit",
  "应变追问": "Follow-ups",
  "职业素养": "Professionalism",
};
const BASIS_EN = {
  "最近3场加权平均": "Weighted average of the last 3 sessions",
  "场次不足，按已有场次加权": "Not enough sessions; weighted by available sessions",
};

function levelName(code, fallback) {
  if (!english.value) return fallback || "";
  const hit = LEVELS.find((item) => item.code === code);
  return (hit && hit.nameEn) || fallback || "";
}

const currentIndex = computed(() => {
  const code = props.level && props.level.code;
  const index = LEVELS.findIndex((item) => item.code === code);
  return index < 0 ? 0 : index;
});

const progress = computed(() => {
  const next = props.level && props.level.next;
  return next ? Math.max(0, Math.min(100, Number(next.progress) || 0)) : 100;
});

const basisText = computed(() => {
  const level = props.level;
  if (!level) return "";
  if (!english.value) return `${level.score} 分 · ${level.basis}`;
  const basis = BASIS_EN[level.basis] || level.basis;
  return `${level.score} pts · ${basis}`;
});

const nextText = computed(() => {
  const next = props.level && props.level.next;
  if (!next) return "";
  const name = levelName(next.code, next.name);
  return english.value
    ? `${next.gap} pts to ${next.code} ${name}`
    : `距 ${next.code} ${name} 还差 ${next.gap} 分`;
});

const gateText = computed(() => {
  const gates = (props.level && props.level.dimension_gates) || [];
  if (!gates.length) return "";
  if (!english.value) {
    const parts = gates.map((item) => `${item.label} ${item.score} 分`);
    return `短板提醒：${parts.join("、")}，补齐后可更快晋级。`;
  }
  const parts = gates.map((item) => {
    const label = DIMENSION_EN[item.label] || item.label;
    return `${label} ${item.score} pts`;
  });
  return `Weak-spot alert: ${parts.join(", ")}. Fixing these will help you level up faster.`;
});
</script>

<template>
  <section class="growth-ladder" :aria-label="t('成长阶梯', 'Growth ladder')">
    <header class="ladder-head">
      <div>
        <h2>{{ t("同岗位成长阶梯", "Same-role growth ladder") }}</h2>
      </div>
      <p v-if="level && level.provisional" class="ladder-provisional">
        {{ t("定级中 · 再完成几场后转为正式等级", "Provisional level · complete a few more sessions to lock it in") }}
      </p>
    </header>

    <div v-if="!level" class="ladder-empty">
      {{ t("完成一场面试后，这里会显示当前等级。", "Finish one interview to see your current level here.") }}
    </div>
    <template v-else>
      <div class="ladder-badge">
        <strong>{{ level.code }}</strong>
        <div>
          <b>{{ levelName(level.code, level.name) }}</b>
          <span>{{ basisText }}</span>
        </div>
      </div>

      <ol class="ladder-steps">
        <li
          v-for="(item, index) in LEVELS"
          :key="item.code"
          class="ladder-step"
          :class="{ done: index < currentIndex, current: index === currentIndex }"
        >
          <span class="ladder-dot">{{ item.code }}</span>
          <span class="ladder-name">{{ english ? item.nameEn : item.name }}</span>
          <span class="ladder-min">{{ item.min }}+</span>
        </li>
      </ol>

      <div v-if="level.next" class="ladder-next">
        <div class="ladder-next-head">
          <span>{{ nextText }}</span>
          <span>{{ progress }}%</span>
        </div>
        <div class="ladder-track"><span :style="{ width: progress + '%' }"></span></div>
      </div>
      <p v-else class="ladder-top">
        {{ t("已达到最高等级，继续保持稳定输出。", "You've reached the top level — keep up the consistent output.") }}
      </p>

      <p v-if="gateText" class="ladder-gate">{{ gateText }}</p>
    </template>
  </section>
</template>

<style scoped>
.growth-ladder {
  padding: 20px;
  border: 1px solid var(--line);
  border-radius: 20px;
  background: var(--surface);
}

.ladder-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.ladder-head h2 {
  margin: 4px 0 0;
  font-size: 18px;
}

.ladder-provisional {
  margin: 0;
  color: var(--ink-2);
  font-size: 12px;
}

.ladder-empty {
  margin-top: 16px;
  color: var(--ink-2);
  font-size: 13px;
}

.ladder-badge {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 16px;
}

.ladder-badge strong {
  display: inline-flex;
  width: 52px;
  height: 52px;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: var(--signal);
  color: #fff;
  font-family: var(--mono);
  font-size: 15px;
}

.ladder-badge div {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.ladder-badge b {
  font-size: 20px;
}

.ladder-badge span {
  color: var(--ink-2);
  font-size: 12px;
}

.ladder-steps {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 6px;
  margin: 18px 0 0;
  padding: 0;
  list-style: none;
}

.ladder-step {
  display: flex;
  padding: 10px 6px;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  border: 1px solid var(--line);
  border-radius: 12px;
  color: var(--ink-2);
  opacity: 0.55;
}

.ladder-step.done {
  opacity: 1;
  border-color: color-mix(in srgb, var(--signal) 30%, var(--line));
}

.ladder-step.current {
  opacity: 1;
  border-color: var(--signal);
  background: color-mix(in srgb, var(--signal) 8%, var(--surface));
}

.ladder-dot {
  font-family: var(--mono);
  font-size: 12px;
  font-weight: 700;
}

.ladder-name {
  font-size: 13px;
  font-weight: 600;
}

.ladder-min {
  font-size: 10px;
}

.ladder-next {
  margin-top: 16px;
}

.ladder-next-head {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--ink-2);
}

.ladder-track {
  margin-top: 6px;
  height: 8px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--line);
}

.ladder-track span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--signal);
}

.ladder-top,
.ladder-gate {
  margin: 14px 0 0;
  color: var(--ink-2);
  font-size: 12px;
  line-height: 1.6;
}

@media (max-width: 640px) {
  .growth-ladder {
    padding: 16px;
  }

  .ladder-steps {
    grid-template-columns: 1fr;
    gap: 8px;
  }

  .ladder-step {
    flex-direction: row;
    justify-content: space-between;
    padding: 10px 12px;
  }
}
</style>
