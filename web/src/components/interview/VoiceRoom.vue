<script setup>
/**
 * 语音优先的沉浸答题间（P2）。
 *
 * 只负责呈现与交互：题目、播报状态、麦克风、说完了、看文字、本题轻反馈。
 * 提交、计时、评分、追问与报告仍由 InterviewView 的现有逻辑处理。
 */
import { computed, ref, watch } from "vue";
import BottomSheet from "@/components/ui/BottomSheet.vue";

const props = defineProps({
  question: { type: String, default: "" },
  questionIndex: { type: [Number, String], default: 1 },
  total: { type: Number, default: 5 },
  mode: { type: String, default: "question" }, // question | followup
  followUpRound: { type: Number, default: 0 },
  timerText: { type: String, default: "" },
  recognizing: { type: Boolean, default: false },
  thinking: { type: Boolean, default: false },
  paused: { type: Boolean, default: false },
  answer: { type: String, default: "" },
  answerCount: { type: Number, default: 0 },
  feedback: { type: Object, default: null },
  voiceHint: { type: String, default: "" },
  liveInterim: { type: String, default: "" },
  corrections: { type: Array, default: () => [] },
  inputId: { type: String, default: "answer-input" },
  canUseVoice: { type: Boolean, default: true },
  notice: { type: Object, default: null },
});
const emit = defineEmits([
  "start",
  "finish",
  "replay",
  "pause",
  "exit",
  "skip",
  "end-interview",
  "use-text",
  "apply-correction",
  "update:answer",
  "dismiss-feedback",
]);

const textOpen = ref(false);
const analysisOpen = ref(false);
const analysisFeedback = ref(null);

// 顶栏细进度条：按「当前第几题 / 总题数」推进，纯展示，不参与计时与提交。
const progressPercent = computed(() => {
  const total = Number(props.total) || 0;
  const index = Number(props.questionIndex) || 0;
  if (!total) return 0;
  return Math.min(100, Math.max(0, Math.round((index / total) * 100)));
});
const textValue = computed({
  get: () => props.answer,
  set: (value) => emit("update:answer", value),
});

function openAnalysis() {
  // 轻反馈 6 秒后会自动消失，打开解析时先快照，避免抽屉内容被清空。
  analysisFeedback.value = props.feedback;
  analysisOpen.value = true;
}

const modeLabel = computed(() =>
  props.mode === "followup" ? `追问 ${props.followUpRound || 1} / 2` : "模拟面试",
);
const stateText = computed(() => {
  if (props.paused) return "已暂停";
  if (props.thinking) return "正在整理你的回答";
  if (props.recognizing) return "正在聆听";
  return "准备开始";
});
const canFinish = computed(() => !props.thinking && props.answerCount >= 20);
const feedbackTone = computed(() => {
  const score = Number(props.feedback && props.feedback.score);
  if (!Number.isFinite(score)) return "neutral";
  return score >= 75 ? "pass" : score >= 60 ? "hold" : "reject";
});

watch(
  () => props.question,
  () => {
    textOpen.value = false;
    analysisOpen.value = false;
  },
);
</script>

<template>
  <div class="voice-room" role="region" aria-label="语音模拟面试">
    <header class="vr-top" :style="{ '--vr-progress': progressPercent + '%' }">
      <div class="vr-top-left">
        <span class="vr-step">第 {{ questionIndex }} / {{ total }} 题</span>
        <span class="vr-mode">{{ modeLabel }}</span>
      </div>
      <span class="vr-timer">{{ timerText }}</span>
      <div class="vr-top-right">
        <button type="button" class="vr-icon-btn" :aria-label="paused ? '继续' : '暂停'" @click="$emit('pause')">
          <svg v-if="!paused" viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
            <rect x="7" y="5" width="3.5" height="14" rx="1" />
            <rect x="13.5" y="5" width="3.5" height="14" rx="1" />
          </svg>
          <svg v-else viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
            <path d="M8 5l11 7-11 7z" />
          </svg>
        </button>
        <button type="button" class="vr-icon-btn" aria-label="结束面试" @click="$emit('end-interview')">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" />
          </svg>
        </button>
      </div>
    </header>

    <main class="vr-stage">
      <div class="vr-orb" :class="{ live: recognizing, thinking }" aria-hidden="true">
        <span class="vr-orb-core"></span>
        <span class="vr-orb-ring"></span>
      </div>

      <p class="vr-state">
        <span class="vr-state-dot" aria-hidden="true"></span>{{ stateText }}
      </p>

      <h1 class="vr-question">{{ question }}</h1>

      <p v-if="voiceHint" class="vr-hint">{{ voiceHint }}</p>

      <div v-if="feedback" class="vr-feedback" :class="`is-${feedbackTone}`" role="status">
        <div class="vr-feedback-top">
          <strong>本题 {{ feedback.score }} 分</strong>
          <span class="vr-feedback-actions">
            <button type="button" class="vr-feedback-close" @click="openAnalysis">本题解析</button>
            <button type="button" class="vr-feedback-close" aria-label="关闭反馈" @click="$emit('dismiss-feedback')">关闭</button>
          </span>
        </div>
        <p v-if="feedback.strengths && feedback.strengths.length" class="vr-feedback-line">
          亮点：{{ feedback.strengths[0] }}
        </p>
        <p v-if="feedback.improvements && feedback.improvements.length" class="vr-feedback-line">
          改进：{{ feedback.improvements[0] }}
        </p>
      </div>
    </main>

    <footer class="vr-dock">
      <div class="vr-dock-main">
        <button
          type="button"
          class="vr-mic"
          :class="{ recording: recognizing }"
          :disabled="thinking || paused || !canUseVoice"
          :aria-label="recognizing ? '停止收音' : '开始说话'"
          @click="recognizing ? $emit('finish') : $emit('start')"
        >
          <svg v-if="!recognizing" viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <rect x="9" y="3" width="6" height="11" rx="3" />
            <path d="M5.5 11a6.5 6.5 0 0 0 13 0" />
            <path d="M12 17.5V21" />
          </svg>
          <svg v-else viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true">
            <rect x="7" y="7" width="10" height="10" rx="2" />
          </svg>
          <span class="vr-mic-label">{{ recognizing ? "正在听" : "点我说话" }}</span>
        </button>

        <div class="vr-actions">
          <button
            type="button"
            class="vr-btn vr-btn-primary"
            :disabled="!canFinish || thinking || paused"
            @click="$emit('finish')"
          >
            {{ thinking ? "正在提交…" : "说完了" }}
          </button>
          <div class="vr-actions-row">
            <button type="button" class="vr-btn vr-btn-ghost" :disabled="thinking || paused" @click="$emit('replay')">
              重听题目
            </button>
            <button type="button" class="vr-btn vr-btn-ghost" @click="textOpen = true">
              看文字
            </button>
            <button
              v-if="mode === 'question'"
              type="button"
              class="vr-btn vr-btn-quiet"
              :disabled="thinking || paused"
              @click="$emit('skip')"
            >
              跳过
            </button>
            <button
              type="button"
              class="vr-btn vr-btn-quiet"
              :disabled="thinking || paused"
              @click="$emit('use-text')"
            >
              改用文字
            </button>
          </div>
        </div>
      </div>
      <p v-if="!canUseVoice" class="vr-dock-note">当前环境无法使用语音，请点「改用文字」继续作答。</p>
      <p v-else-if="answerCount > 0 && !canFinish" class="vr-dock-note">已记录 {{ answerCount }} 字，再补充一点就可以提交。</p>
    </footer>

    <div v-if="paused" class="vr-pause" role="status">
      <p class="vr-pause-title">已暂停</p>
      <p class="vr-pause-text">计时与收音已停止，准备好后继续。</p>
      <button type="button" class="vr-btn vr-btn-primary" @click="$emit('pause')">继续面试</button>
    </div>

    <div v-if="notice && notice.message" class="vr-notice" :class="`tone-${notice.tone || 'info'}`" role="status">
      {{ notice.message }}
    </div>

    <!-- 隐藏输入框：浏览器语音识别把最终文本写到这里，再通过 input 事件同步到 v-model。 -->
    <textarea
      :id="inputId"
      :value="answer"
      class="visually-hidden"
      tabindex="-1"
      aria-hidden="true"
      @input="$emit('update:answer', $event.target.value)"
    ></textarea>

    <BottomSheet :open="textOpen" title="本题文字" @close="textOpen = false">
      <div class="vr-text-head">
        <span>识别结果</span>
        <span>{{ answerCount }} 字</span>
      </div>
      <p v-if="liveInterim" class="vr-interim">{{ liveInterim }}</p>
      <div v-if="corrections.length" class="vr-fixes">
        <span class="vr-fixes-label">纠错提示</span>
        <button
          v-for="(item, index) in corrections"
          :key="`${item.kind}-${index}`"
          type="button"
          class="vr-fix"
          :class="{ 'is-warn': item.kind === 'warn' }"
          :disabled="!item.to"
          @click="$emit('apply-correction', item)"
        >{{ item.message }}</button>
      </div>
      <textarea
        v-model="textValue"
        class="vr-textarea"
        rows="6"
        placeholder="语音识别结果会出现在这里，也可以直接修改。"
      ></textarea>
      <template #footer>
        <div class="vr-sheet-foot">
          <button type="button" class="vr-btn vr-btn-ghost" @click="$emit('use-text')">改用文字作答</button>
          <button type="button" class="vr-btn vr-btn-primary" @click="textOpen = false">继续语音作答</button>
        </div>
      </template>
    </BottomSheet>

    <BottomSheet :open="analysisOpen" title="本题解析" @close="analysisOpen = false">
      <template v-if="analysisFeedback">
        <div class="vr-analysis-score">
          <strong>{{ analysisFeedback.score }}</strong>
          <span>分</span>
        </div>
        <div class="vr-analysis-block">
          <p class="vr-analysis-label">亮点</p>
          <ul v-if="analysisFeedback.strengths && analysisFeedback.strengths.length" class="vr-analysis-list">
            <li v-for="(item, index) in analysisFeedback.strengths" :key="`s-${index}`">{{ item }}</li>
          </ul>
          <p v-else class="vr-analysis-empty">暂无亮点记录。</p>
        </div>
        <div class="vr-analysis-block">
          <p class="vr-analysis-label">改进</p>
          <ul v-if="analysisFeedback.improvements && analysisFeedback.improvements.length" class="vr-analysis-list">
            <li v-for="(item, index) in analysisFeedback.improvements" :key="`i-${index}`">{{ item }}</li>
          </ul>
          <p v-else class="vr-analysis-empty">暂无改进建议。</p>
        </div>
        <p class="vr-analysis-note">完整逐题分析会在面试结束后的报告中展示。</p>
      </template>
      <template #footer>
        <button type="button" class="vr-btn vr-btn-primary" @click="analysisOpen = false">继续答题</button>
      </template>
    </BottomSheet>
  </div>
</template>

<style scoped>
.voice-room {
  position: fixed;
  inset: 0;
  z-index: 70;
  display: flex;
  flex-direction: column;
  min-height: 100dvh;
  padding: 0 20px;
  color: #f7f3ea;
  background:
    radial-gradient(900px 520px at 18% -10%, rgba(124, 156, 255, 0.16), transparent 62%),
    radial-gradient(760px 480px at 88% 8%, rgba(244, 81, 44, 0.12), transparent 58%),
    radial-gradient(680px 460px at 80% 100%, rgba(91, 211, 174, 0.08), transparent 62%),
    #0c1821;
  overflow-y: auto;
  box-sizing: border-box;
}

.vr-top {
  position: sticky;
  top: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: calc(14px + env(safe-area-inset-top, 0px)) 0 12px;
  border-bottom: 1px solid rgba(247, 243, 234, 0.12);
  /* 顶栏不再做 backdrop-filter：吸顶元素一滚动就要重新取背景快照，实测是语音间掉帧的主因之一。
     改用更实的渐变，观感不变但省掉每帧的合成开销。 */
  background: linear-gradient(180deg, rgba(12, 24, 33, 0.99), rgba(12, 24, 33, 0.93));
}

/* 题量进度：贴着顶栏底边的一条细线，代替在移动端塞不下的整段进度列表 */
.vr-top::after {
  content: "";
  position: absolute;
  right: auto;
  bottom: -1px;
  left: 0;
  width: var(--vr-progress, 0%);
  height: 3px;
  border-radius: 0 2px 2px 0;
  background: #f4512c;
  transition: width 0.28s ease;
}

@media (prefers-reduced-motion: reduce) {
  .vr-top::after {
    transition: none;
  }
}

.vr-top-left,
.vr-top-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.vr-step,
.vr-mode {
  font-size: 11px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: rgba(247, 243, 234, 0.62);
}

.vr-mode {
  padding: 3px 8px;
  border: 1px solid rgba(247, 243, 234, 0.18);
  border-radius: 999px;
}

.vr-timer {
  font-family: var(--mono, monospace);
  font-size: 12px;
  color: #f4512c;
}

.vr-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border: 1px solid rgba(247, 243, 234, 0.18);
  border-radius: 50%;
  background: transparent;
  color: inherit;
  cursor: pointer;
}

.vr-stage {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  padding: 26px 0 18px;
  text-align: center;
}

.vr-orb {
  position: relative;
  width: 92px;
  height: 92px;
  display: grid;
  place-items: center;
}

.vr-orb-core {
  width: 54px;
  height: 54px;
  border-radius: 50%;
  background: radial-gradient(circle at 32% 28%, #fff7e8, #f4512c 62%, #7d1f12);
  box-shadow: 0 0 36px rgba(244, 81, 44, 0.35);
  transition: transform 0.25s ease, box-shadow 0.25s ease;
}

.vr-orb-ring {
  position: absolute;
  inset: 0;
  border: 1px solid rgba(247, 243, 234, 0.18);
  border-radius: 50%;
  animation: vr-ring 4s linear infinite;
}

.vr-orb.live .vr-orb-core {
  transform: scale(1.08);
  box-shadow: 0 0 52px rgba(244, 81, 44, 0.6);
}

.vr-orb.thinking .vr-orb-ring {
  animation-duration: 1.4s;
}

@keyframes vr-ring {
  from {
    transform: rotate(0deg) scale(1);
  }
  to {
    transform: rotate(360deg) scale(1.04);
  }
}

.vr-state {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  font-size: 12px;
  letter-spacing: 0.1em;
  color: rgba(247, 243, 234, 0.66);
}

.vr-state-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #f4512c;
}

.vr-question {
  max-width: 19em;
  margin: 0;
  font-family: var(--serif, "Noto Serif SC", serif);
  font-size: clamp(26px, 4.2vw, 40px);
  font-weight: 600;
  line-height: 1.45;
  letter-spacing: -0.01em;
  color: #fbf7ee;
}

.vr-hint {
  margin: 0;
  max-width: 32em;
  font-size: 12.5px;
  line-height: 1.7;
  color: rgba(247, 243, 234, 0.6);
}

.vr-feedback {
  width: min(560px, 100%);
  margin-top: 6px;
  padding: 12px 14px;
  border: 1px solid rgba(247, 243, 234, 0.16);
  border-radius: 14px;
  background: rgba(247, 243, 234, 0.07);
  text-align: left;
}

.vr-feedback.is-pass {
  border-color: rgba(91, 211, 174, 0.4);
}

.vr-feedback.is-reject {
  border-color: rgba(244, 81, 44, 0.42);
}

.vr-feedback-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 13px;
}

.vr-feedback-close {
  border: 0;
  background: transparent;
  color: rgba(247, 243, 234, 0.55);
  font-size: 11px;
  cursor: pointer;
}

.vr-feedback-actions {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.vr-feedback-actions .vr-feedback-close:first-child {
  color: #f5b48a;
}

.vr-analysis-score {
  display: flex;
  align-items: baseline;
  gap: 4px;
  margin-bottom: 12px;
  color: var(--text, #1d1d1f);
}

.vr-analysis-score strong {
  font-family: var(--mono, monospace);
  font-size: 40px;
  line-height: 1;
}

.vr-analysis-block {
  margin-top: 12px;
}

.vr-analysis-label {
  margin: 0 0 6px;
  color: var(--text-soft, #6b645a);
  font-size: 12px;
  font-weight: 600;
}

.vr-analysis-list {
  margin: 0;
  padding-left: 18px;
  color: var(--text, #1d1d1f);
  font-size: 13px;
  line-height: 1.7;
}

.vr-analysis-empty,
.vr-analysis-note {
  margin: 0;
  color: var(--text-soft, #8a8378);
  font-size: 12px;
  line-height: 1.6;
}

.vr-analysis-note {
  margin-top: 14px;
}

.vr-feedback-line {
  margin: 6px 0 0;
  font-size: 12.5px;
  line-height: 1.65;
  color: rgba(247, 243, 234, 0.8);
}

.vr-dock {
  position: sticky;
  bottom: 0;
  z-index: 2;
  padding: 12px 0 calc(14px + env(safe-area-inset-bottom, 0px));
  background: linear-gradient(0deg, rgba(12, 24, 33, 0.98), rgba(12, 24, 33, 0.82));
  backdrop-filter: blur(10px);
}

.vr-dock-main {
  display: flex;
  align-items: center;
  gap: 18px;
  max-width: 720px;
  margin: 0 auto;
}

.vr-mic {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  width: 84px;
  height: 84px;
  flex: 0 0 84px;
  border: 2px solid rgba(247, 243, 234, 0.24);
  border-radius: 50%;
  background: rgba(247, 243, 234, 0.08);
  color: #fbf7ee;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease, transform 0.15s ease;
}

.vr-mic:hover:not(:disabled) {
  background: rgba(247, 243, 234, 0.14);
}

.vr-mic.recording {
  border-color: #f4512c;
  background: rgba(244, 81, 44, 0.2);
}

/* 录音扩散圈：原来直接动 box-shadow，每帧都要重绘整个按钮区域；
   改为伪元素只做 transform/opacity，交给合成层处理。 */
.vr-mic.recording::after {
  content: "";
  position: absolute;
  inset: -2px;
  border: 2px solid rgba(244, 81, 44, 0.55);
  border-radius: 50%;
  pointer-events: none;
  animation: vr-pulse 1.6s ease-out infinite;
}

.vr-mic:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.vr-mic-label {
  font-size: 10px;
  letter-spacing: 0.08em;
}

@keyframes vr-pulse {
  from {
    transform: scale(1);
    opacity: 0.7;
  }
  to {
    transform: scale(1.24);
    opacity: 0;
  }
}

.vr-actions {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.vr-actions-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.vr-btn {
  min-height: 44px;
  padding: 0 16px;
  border: 1px solid rgba(247, 243, 234, 0.2);
  border-radius: 999px;
  background: transparent;
  color: #fbf7ee;
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}

.vr-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.vr-btn-primary {
  border-color: #f4512c;
  background: #f4512c;
  color: #10171c;
  font-weight: 600;
}

.vr-btn-ghost {
  background: rgba(247, 243, 234, 0.08);
}

.vr-btn-quiet {
  border-color: transparent;
  color: rgba(247, 243, 234, 0.6);
}

.vr-dock-note {
  max-width: 720px;
  margin: 8px auto 0;
  font-size: 11px;
  color: rgba(247, 243, 234, 0.55);
  text-align: center;
}

.vr-pause {
  position: absolute;
  inset: 0;
  z-index: 3;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  background: rgba(12, 24, 33, 0.9);
  backdrop-filter: blur(6px);
}

.vr-pause-title {
  margin: 0;
  font-family: var(--serif, serif);
  font-size: 30px;
}

.vr-pause-text {
  margin: 0;
  color: rgba(247, 243, 234, 0.65);
  font-size: 13px;
}

.vr-notice {
  position: fixed;
  top: calc(70px + env(safe-area-inset-top, 0px));
  left: 50%;
  z-index: 4;
  max-width: min(560px, calc(100vw - 32px));
  padding: 9px 14px;
  border-radius: 999px;
  background: rgba(247, 243, 234, 0.12);
  color: #fbf7ee;
  font-size: 12px;
  transform: translateX(-50%);
}

.vr-notice.tone-warning {
  background: rgba(232, 198, 122, 0.18);
}

.vr-notice.tone-error {
  background: rgba(244, 81, 44, 0.22);
}

.vr-text-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--text-muted, #7a7368);
}

.vr-interim {
  margin: 0 0 10px;
  color: var(--text-muted, #7a7368);
  font-size: 13px;
}

.vr-fixes {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}

.vr-fixes-label {
  width: 100%;
  font-size: 11px;
  color: var(--text-muted, #7a7368);
}

.vr-fix {
  padding: 6px 10px;
  border: 1px solid var(--border, #e3ddd2);
  border-radius: 999px;
  background: var(--surface, #fff);
  color: var(--text-soft, #4a463f);
  font-size: 11.5px;
  cursor: pointer;
}

.vr-fix.is-warn {
  border-color: rgba(180, 64, 44, 0.35);
  color: var(--danger, #b4402c);
}

.vr-textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 11px 12px;
  border: 1px solid var(--border, #e3ddd2);
  border-radius: 12px;
  background: var(--surface, #fff);
  color: var(--text, #1d1d1f);
  font: inherit;
  font-size: 14px;
  line-height: 1.7;
  resize: vertical;
}

.vr-sheet-foot {
  display: flex;
  gap: 8px;
}

.vr-sheet-foot .vr-btn {
  flex: 1;
  border-color: var(--border, #e3ddd2);
  color: var(--text, #1d1d1f);
}

.vr-sheet-foot .vr-btn-primary {
  border-color: #f4512c;
  background: #f4512c;
  color: #10171c;
}

@media (min-width: 900px) {
  .voice-room {
    padding: 0 40px;
  }

  .vr-stage {
    padding-top: 40px;
  }

  .vr-question {
    max-width: 20em;
  }
}

@media (max-width: 640px) {
  .voice-room {
    padding: 0 16px;
  }

  .vr-stage {
    gap: 10px;
    padding: 18px 0 12px;
  }

  .vr-question {
    font-size: clamp(24px, 7.2vw, 32px);
  }

  .vr-mode {
    display: none;
  }

  .vr-dock-main {
    gap: 12px;
  }

  .vr-mic {
    width: 76px;
    height: 76px;
    flex-basis: 76px;
  }

  .vr-actions-row {
    gap: 4px;
  }

  .vr-btn {
    padding: 0 12px;
    font-size: 12.5px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .vr-orb-ring,
  .vr-mic.recording::after {
    animation: none;
  }
}
</style>
