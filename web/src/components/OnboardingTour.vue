<script setup>
/**
 * 新手引导：首页顶部 2 步清单卡（替代旧的全屏弹窗）。
 *
 * 状态持久化到 localStorage 的 teae.onboarding.v2：
 * { done: ["sample"], dismissed: false }
 * - 三步全部完成后自动置 dismissed=true 并隐藏；
 * - 用户点「忽略」写入 dismissed=true，刷新后仍保留。
 */
import { computed, ref } from "vue";
import { useRouter } from "vue-router";

const STORAGE_KEY = "teae.onboarding.v2";

const STEPS = [
  {
    key: "sample",
    icon: "sample",
    title: "看一眼示例报告",
    desc: "无需登录，1 分钟看清报告长什么样。",
    to: "/report/sample",
  },
  {
    key: "upload",
    icon: "upload",
    title: "上传简历做完整面试",
    desc: "上传简历，做一场完整面试，拿到六维报告和训练计划。",
    to: "/upload",
  },
];

function readState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    return {
      done: Array.isArray(parsed && parsed.done) ? parsed.done.filter(Boolean) : [],
      dismissed: Boolean(parsed && parsed.dismissed),
    };
  } catch (_error) {
    return { done: [], dismissed: false };
  }
}

const router = useRouter();
const state = ref(readState());

function persist() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state.value));
  } catch (_error) {
    // 隐私模式下存储不可用时仅本次会话有效。
  }
}

const visible = computed(() => !state.value.dismissed);
const doneSet = computed(() => new Set(state.value.done));

function isDone(key) {
  return doneSet.value.has(key);
}

function markDone(key) {
  if (isDone(key)) return;
  const done = [...state.value.done, key];
  state.value = {
    done,
    dismissed: done.length >= STEPS.length ? true : state.value.dismissed,
  };
  persist();
}

function onStep(step) {
  markDone(step.key);
  router.push(step.to);
}

function dismiss() {
  state.value = { ...state.value, dismissed: true };
  persist();
}
</script>

<template>
  <div v-if="visible" class="onboarding-checklist card">
    <div class="checklist-head">
      <div>
        <h2 class="card-title">第一次来？先看这两步</h2>
        <p class="muted">先看示例报告，再用自己的简历练一场。</p>
      </div>
      <button type="button" class="btn btn-ghost btn-small" @click="dismiss">忽略</button>
    </div>
    <div class="checklist-grid">
      <button
        v-for="step in STEPS"
        :key="step.key"
        type="button"
        class="checklist-step"
        :class="{ done: isDone(step.key) }"
        @click="onStep(step)"
      >
        <span class="step-check" :class="{ done: isDone(step.key) }" aria-hidden="true"></span>
        <span class="step-body">
          <span class="step-title-row">
            <svg v-if="step.icon === 'sample'" class="step-icon" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
              <path d="M1.5 8S3.9 4 8 4s6.5 4 6.5 4-2.4 4-6.5 4S1.5 8 1.5 8Z" />
              <circle cx="8" cy="8" r="1.7" />
            </svg>
            <svg v-else class="step-icon" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
              <path d="M8 10.4V2.6" />
              <path d="M5.2 5.4 8 2.6l2.8 2.8" />
              <path d="M2.8 10v2.6a1 1 0 0 0 1 1h8.4a1 1 0 0 0 1-1V10" />
            </svg>
            <strong class="step-title">{{ step.title }}</strong>
          </span>
          <span class="step-desc">{{ step.desc }}</span>
        </span>
        <span class="step-state">{{ isDone(step.key) ? "已完成" : "去完成" }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
/* 两列编辑式引导：去大卡片外壳，步骤用细线分隔 */
.onboarding-checklist {
  padding: 6px 0 2px;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
}

.checklist-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 0;
}

.checklist-head .card-title {
  font-size: 22px;
}

.checklist-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 44px;
  margin-top: 16px;
}

.checklist-step {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 16px 2px;
  border: 0;
  border-top: 1px solid var(--line);
  border-radius: 0;
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.18s var(--ease);
}

.checklist-step:hover {
  border-color: var(--line-strong);
  transform: none;
  box-shadow: none;
}

.checklist-step:active {
  transform: none;
  transition-duration: 0.08s;
}

.checklist-step.done {
  opacity: 0.72;
}

.step-check {
  position: relative;
  flex-shrink: 0;
  width: 18px;
  height: 18px;
  margin-top: 2px;
  border: 2px solid var(--border);
  border-radius: 50%;
  transition: border-color 0.18s var(--ease), background 0.18s var(--ease),
    transform 0.18s var(--ease);
}

.checklist-step:hover .step-check {
  border-color: var(--primary);
}

.checklist-step:active .step-check {
  transform: scale(0.9);
}

.step-check.done {
  border-color: var(--primary);
  background: var(--primary);
}

.step-check.done::after {
  content: "";
  position: absolute;
  left: 5px;
  top: 1px;
  width: 4px;
  height: 8px;
  border: solid #fff;
  border-width: 0 2px 2px 0;
  transform: rotate(45deg);
}

.step-body {
  display: flex;
  flex-direction: column;
  gap: 3px;
  flex: 1;
  min-width: 0;
}

.step-title-row {
  display: flex;
  align-items: center;
  gap: 7px;
}

.step-icon {
  flex-shrink: 0;
  color: var(--text-muted);
  transition: color 0.15s ease, transform 0.15s ease;
}

.checklist-step:hover .step-icon {
  color: var(--text);
  transform: translateY(-1px);
}

.checklist-step.done .step-icon {
  color: var(--success);
}

.step-title {
  font-size: 14.5px;
  font-weight: 700;
}

.step-desc {
  color: var(--text-muted);
  font-size: 12.5px;
  line-height: 1.5;
}

.step-state {
  flex-shrink: 0;
  color: var(--primary);
  font-size: 12px;
  font-weight: 700;
}

.checklist-step.done .step-state {
  color: var(--success);
}

@media (max-width: 760px) {
  .checklist-grid {
    grid-template-columns: 1fr;
  }
}

@media (prefers-reduced-motion: reduce) {
  .checklist-step,
  .step-check,
  .step-icon {
    transition: none;
  }

  .checklist-step:hover,
  .checklist-step:active {
    transform: none;
  }
}
</style>
