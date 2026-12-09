<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { listWeakPoints } from "@/api/index.js";
import { useAuthStore } from "@/stores/auth.js";
import { useQuickStart } from "@/composables/useQuickStart.js";
import { recognitionSupported } from "@/composables/useInterviewMedia.js";
import { detectServerAsr } from "@/composables/useServerAsr.js";
import { useConsentModalStore } from "@/stores/consentModal.js";
import { formatDate } from "@/utils/format.js";
import { track } from "@/utils/track.js";

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const { jobs, busy, error, startQuick } = useQuickStart();

const step = ref(1);
const jobParam = typeof route.query.job === "string" ? route.query.job.trim().slice(0, 20) : "";
const initialJob = jobParam || jobs[0];
const job = ref(initialJob);
const jobChoices = computed(() => {
  const list = [...jobs];
  if (initialJob && !list.includes(initialJob)) list.unshift(initialJob);
  return list;
});
const answerMode = ref(recognitionSupported ? "voice" : "text"); // text | voice
const serverAsrReady = ref(false);
const voiceSupported = computed(() => recognitionSupported || serverAsrReady.value);
const agreed = ref(false);
const localError = ref("");
const deviceOpen = ref(false);
const started = ref(false);
const memory = ref(null);

const canContinue = computed(() => Boolean(job.value));
const isLast = computed(() => step.value === 3);

onMounted(async () => {
  track("start_view", { job: job.value, logged_in: auth.isLoggedIn });
  detectServerAsr().then((ok) => {
    serverAsrReady.value = ok;
    if (ok && !recognitionSupported) answerMode.value = "voice";
  });
  if (!auth.isLoggedIn || auth.isGuest) return;
  try {
    const res = await listWeakPoints(3);
    memory.value = res && res.memory ? res.memory : null;
  } catch (_error) {
    memory.value = null;
  }
});

function goStep(next) {
  localError.value = "";
  step.value = Math.min(3, Math.max(1, next));
  track("start_step", { step: step.value });
}

function chooseJob(value) {
  job.value = value;
}

/** 作答方式切换：同步采集偏好，并记录选择位置。 */
function chooseAnswerMode(mode) {
  if (mode === "voice" && !voiceSupported.value) return;
  answerMode.value = mode;
  useConsentModalStore().preferMedia = mode === "voice";
  track("voice_mode_selected", { source: "start", mode });
}

async function begin() {
  if (busy.value || started.value) return;
  if (!auth.isLoggedIn && !agreed.value) {
    localError.value = "请先勾选同意《用户协议》与《隐私政策》。";
    return;
  }
  localError.value = "";
  started.value = true;
  track("start_begin", { source: "start" });
  // 选了语音问答时，进场授权弹窗默认勾选音视频采集，避免选了语音却无法使用麦克风。
  useConsentModalStore().preferMedia = answerMode.value === "voice";
  const created = await startQuick(job.value, {
    source: "start",
    speechInput: answerMode.value === "voice",
  });
  if (created && created.interview_id) {
    router.replace(`/interview/${created.interview_id}?mode=quick&source=start`);
    return;
  }
  started.value = false;
}
</script>

<template>
  <section class="page start-page">
    <header class="start-head">
      <router-link class="start-back" to="/home">← 返回</router-link>
      <span class="start-word">排练设置</span>
      <span class="start-meta">约 5 分钟</span>
    </header>

    <div class="start-shell">
      <aside class="start-aside">
        <div class="cue-kicker">开始前</div>
        <h1 class="start-title">把每一次面试，<br>提前练一遍。</h1>
        <p class="start-lede">不用注册，不用上传简历。先答 5 题，看看哪里没说清。</p>
        <div class="start-steps" aria-label="设置进度">
          <div v-for="n in 3" :key="n" class="start-step" :class="{ on: step === n, done: step > n }">
            <span class="start-step-no">0{{ n }}</span>
            <span>{{ n === 1 ? "选岗位" : n === 2 ? "选方式" : "读规则" }}</span>
          </div>
        </div>
      </aside>

      <main class="start-panel">
        <div class="panel-top">
          <span>第 {{ step }} / 3 步</span>
          <span>{{ step === 1 ? "你准备面什么？" : step === 2 ? "这一场怎么进行？" : "确认后开始。" }}</span>
        </div>

        <div v-if="step === 1" class="panel-body">
          <h2>选一个目标岗位</h2>
          <p class="panel-note">先用内置示例简历出题，不需要上传任何文件。</p>
          <aside v-if="memory && memory.weak_point" class="memory-card">
            <p class="memory-kicker">上次重点 · {{ memory.job_title }} · {{ formatDate(memory.created_at) }}</p>
            <p class="memory-main">优先补「{{ memory.weak_point.name }}」（{{ memory.weak_point.score }} 分）</p>
            <p v-if="memory.quote" class="memory-quote">上次你说：「{{ memory.quote }}」</p>
            <p v-if="memory.error_pattern" class="memory-stuck">
              上次卡点：<b>{{ memory.error_pattern.name }}</b>
              （累计 {{ memory.error_pattern.count }} 次）<template v-if="memory.error_pattern.quote">，当时你说：「{{ memory.error_pattern.quote }}」</template>
            </p>
            <p class="memory-note">本场会把「{{ memory.weak_point.name }}」作为出题重点。</p>
          </aside>
          <div class="job-grid">
            <button
              v-for="item in jobChoices"
              :key="item"
              type="button"
              class="job-option"
              :class="{ on: job === item }"
              @click="chooseJob(item)"
            >
              <span class="job-option-main">{{ item }}</span>
              <span class="job-option-sub">5 道核心题</span>
            </button>
          </div>
          <router-link class="panel-link" to="/jobs">换一个岗位 →</router-link>
        </div>

        <div v-else-if="step === 2" class="panel-body">
          <h2>选一种作答方式</h2>
          <p class="panel-note">推荐语音作答：题目会语音播报，你直接说话，系统自动转写用于评分；不方便说话时可切换文字。</p>
          <div class="answer-mode-grid" role="radiogroup" aria-label="作答方式">
            <button
              type="button"
              class="job-option"
              role="radio"
              :aria-checked="answerMode === 'voice'"
              :class="{ on: answerMode === 'voice' }"
              :disabled="!voiceSupported"
              @click="chooseAnswerMode('voice')"
            >
              <span class="job-option-main">语音作答（推荐）</span>
              <span class="job-option-sub">{{ voiceSupported ? "麦克风作答，主屏不显示回答文本" : "当前浏览器不支持语音识别" }}</span>
            </button>
            <button
              type="button"
              class="job-option"
              role="radio"
              :aria-checked="answerMode === 'text'"
              :class="{ on: answerMode === 'text' }"
              @click="chooseAnswerMode('text')"
            >
              <span class="job-option-main">文字作答</span>
              <span class="job-option-sub">不方便说话时使用，键盘输入</span>
            </button>
          </div>
          <div class="env-list">
            <div><b>5</b><span>道核心题</span></div>
            <div><b>5</b><span>分钟左右</span></div>
            <div><b>0</b><span>个文件要上传</span></div>
          </div>
          <button type="button" class="device-toggle" @click="deviceOpen = !deviceOpen">
            {{ deviceOpen ? "收起设备说明" : "看看设备要求" }}
          </button>
          <div v-if="deviceOpen" class="device-note">
            语音作答需要允许浏览器使用麦克风，识别结果仅用于评分，答题主屏不显示文本；也可以随时切回文字作答。这一场不会调用摄像头。
          </div>
        </div>

        <div v-else class="panel-body">
          <h2>三句话，记住规则</h2>
          <ol class="rule-list">
            <li><b>先给结论</b><span>不要先铺背景，先回答“你怎么看”。</span></li>
            <li><b>每题至少 20 字</b><span>写短了系统无法判断，写完整更容易拿到有用反馈。</span></li>
            <li><b>可以跳过</b><span>但跳过计 0 分，报告会标出来。</span></li>
          </ol>
          <label v-if="!auth.isLoggedIn" class="consent-row">
            <input v-model="agreed" type="checkbox" />
            <span>我已阅读并同意<router-link to="/legal/terms" target="_blank">《用户协议》</router-link>与<router-link to="/legal/privacy" target="_blank">《隐私政策》</router-link></span>
          </label>
          <p v-if="localError || error" class="panel-error" role="alert">{{ localError || error }}</p>
          <p class="panel-note">结束后直接看报告。想保存，再登录。</p>
        </div>

        <footer class="panel-foot">
          <button v-if="step > 1" type="button" class="btn btn-secondary" @click="goStep(step - 1)">上一步</button>
          <span class="panel-spacer"></span>
          <button v-if="!isLast" type="button" class="btn btn-primary" :disabled="!canContinue" @click="goStep(step + 1)">下一步</button>
          <button v-else type="button" class="btn btn-primary start-submit" :disabled="busy" @click="begin">
            {{ busy ? "正在准备…" : "进入模拟面试" }}
          </button>
        </footer>
      </main>
    </div>
  </section>
</template>

<style scoped>
.start-page {
  padding-top: 38px;
}

.start-head {
  display: flex;
  align-items: center;
  gap: 22px;
  padding-bottom: 22px;
  border-bottom: 1px solid var(--cue-line);
  color: var(--cue-muted);
  font-size: 12px;
}

.start-back {
  color: var(--cue-muted);
}

.start-back:hover {
  color: var(--cue-ink);
}

.start-word {
  color: var(--cue-ink);
  font-weight: 650;
}

.start-meta {
  margin-left: auto;
  font-family: var(--mono);
  font-size: 10px;
}

.start-shell {
  display: grid;
  grid-template-columns: minmax(0, 0.6fr) minmax(0, 1.4fr);
  gap: 64px;
  padding-top: 44px;
  align-items: start;
}

.start-aside {
  padding-top: 10px;
}

.start-title {
  margin: 20px 0 16px;
  font-family: var(--sans);
  font-size: clamp(34px, 3.6vw, 46px);
  font-weight: 900;
  letter-spacing: -0.075em;
  line-height: 1.02;
}

.start-lede {
  max-width: 390px;
  margin: 0;
  color: #4e574f;
  font-size: 15px;
  line-height: 1.8;
}

.start-steps {
  display: flex;
  flex-direction: column;
  gap: 0;
  margin-top: 26px;
  border-top: 1px solid var(--cue-line);
}

.start-step {
  display: flex;
  align-items: baseline;
  gap: 14px;
  padding: 13px 0;
  border-bottom: 1px solid var(--cue-line);
  color: var(--cue-muted);
  font-size: 12px;
}

.start-step-no {
  color: var(--cue-muted);
  font-family: var(--mono);
  font-size: 10px;
}

.start-step.on,
.start-step.on .start-step-no {
  color: var(--cue-ink);
  font-weight: 650;
}

.start-step.done .start-step-no {
  color: var(--cue-jade);
}

/* P0：面板高度由内容决定，主按钮贴底 */
.start-panel {
  display: flex;
  min-height: 0;
  flex-direction: column;
  border: 1px solid var(--cue-line-strong);
  background: var(--cue-paper);
}

.panel-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  min-height: 44px;
  padding: 0 24px;
  border-bottom: 1px solid var(--cue-line);
  color: var(--cue-muted);
  font-size: 10px;
}

.panel-top span:first-child {
  color: var(--cue-red-deep);
  font-family: var(--mono);
}

.panel-body {
  flex: 0 0 auto;
  padding: 30px 28px 24px;
}

.panel-body h2 {
  margin: 0 0 9px;
  font-size: 28px;
  font-weight: 850;
  letter-spacing: -0.05em;
}

.panel-note {
  margin: 0;
  color: var(--cue-muted);
  font-size: 12px;
  line-height: 1.7;
}

.memory-card {
  margin-top: 18px;
  padding: 14px 16px;
  border: 1px solid var(--cue-line);
  border-left: 2px solid var(--cue-jade);
  background: color-mix(in srgb, var(--cue-jade) 5%, transparent);
}

.memory-kicker {
  margin: 0;
  color: var(--cue-jade);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.06em;
}

.memory-main {
  margin: 7px 0 0;
  color: var(--cue-ink);
  font-size: 14px;
  font-weight: 650;
}

.memory-quote {
  margin: 6px 0 0;
  color: #4e574f;
  font-size: 12px;
  line-height: 1.7;
}

.memory-stuck {
  margin: 6px 0 0;
  padding: 6px 8px;
  border-left: 2px solid rgba(179, 120, 42, 0.5);
  background: rgba(179, 120, 42, 0.06);
  color: #7a5318;
  font-size: 12px;
  line-height: 1.7;
}

.memory-stuck b {
  font-weight: 650;
}

.memory-note {
  margin: 6px 0 0;
  color: var(--cue-muted);
  font-size: 11px;
}

.job-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-top: 26px;
}

.answer-mode-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-top: 26px;
}

.job-option:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.job-option {
  display: flex;
  min-height: 82px;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  padding: 13px 15px;
  border: 1px solid var(--cue-line);
  border-radius: 2px;
  text-align: left;
}

.job-option:hover {
  border-color: var(--cue-line-strong);
}

.job-option.on {
  border-color: var(--cue-ink);
  background: var(--cue-ink);
  color: var(--cue-paper);
}

.job-option-main {
  font-size: 15px;
  font-weight: 650;
}

.job-option-sub {
  margin-top: 4px;
  color: var(--cue-muted);
  font-size: 10px;
}

.job-option.on .job-option-sub {
  color: rgba(247, 246, 240, 0.62);
}

.panel-link {
  display: inline-block;
  margin-top: 22px;
  color: var(--cue-jade);
  font-size: 11px;
}

.env-list {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  margin-top: 26px;
  border-top: 1px solid var(--cue-line);
  border-bottom: 1px solid var(--cue-line);
}

.env-list div {
  display: flex;
  min-height: 88px;
  flex-direction: column;
  justify-content: center;
  padding: 10px 15px;
  border-left: 1px solid var(--cue-line);
}

.env-list div:first-child {
  border-left: 0;
  padding-left: 0;
}

.env-list b {
  font-family: var(--mono);
  font-size: 28px;
  font-weight: 400;
  letter-spacing: -0.08em;
}

.env-list span {
  margin-top: 3px;
  color: var(--cue-muted);
  font-size: 10px;
}

.device-toggle {
  margin-top: 21px;
  color: var(--cue-jade);
  font-size: 11px;
}

.device-note {
  margin-top: 10px;
  padding-left: 10px;
  border-left: 2px solid var(--cue-jade);
  color: var(--cue-muted);
  font-size: 11px;
  line-height: 1.7;
}

.rule-list {
  display: flex;
  flex-direction: column;
  gap: 0;
  margin: 24px 0 25px;
  padding: 0;
  list-style: none;
  border-top: 1px solid var(--cue-line);
}

.rule-list li {
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr);
  gap: 14px;
  padding: 12px 0;
  border-bottom: 1px solid var(--cue-line);
  font-size: 12px;
  line-height: 1.65;
}

.rule-list b {
  color: var(--cue-ink);
  font-weight: 650;
}

.rule-list span {
  color: var(--cue-muted);
}

.consent-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  color: var(--cue-muted);
  font-size: 11px;
  line-height: 1.7;
}

.consent-row input {
  margin-top: 3px;
}

.consent-row a {
  color: var(--cue-ink);
  text-decoration: underline;
}

.panel-error {
  margin: 12px 0 0;
  color: var(--cue-red-deep);
  font-size: 11px;
}

.panel-foot {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 66px;
  padding: 12px 28px;
  border-top: 1px solid var(--cue-line);
}

.panel-spacer {
  flex: 1;
}

.start-submit {
  min-width: 140px;
}

@media (max-width: 900px) {
  .start-shell {
    grid-template-columns: 1fr;
    gap: 34px;
    padding-top: 32px;
  }

  .start-steps {
    flex-direction: row;
    margin-top: 28px;
  }

  .start-step {
    flex: 1;
    border-bottom: 0;
    border-top: 2px solid transparent;
  }

  .start-step.on {
    border-top-color: var(--cue-red);
  }

  .start-panel {
    min-height: 0;
  }
}

@media (max-width: 560px) {
  .start-page {
    padding-top: 22px;
  }

  .start-title {
    font-size: 42px;
  }

  .panel-body {
    padding: 22px 18px 20px;
  }

  .job-grid {
    grid-template-columns: 1fr;
  }

  .rule-list li {
    grid-template-columns: 1fr;
    gap: 3px;
  }

  .panel-foot {
    position: sticky;
    bottom: 0;
    z-index: 5;
    padding: 12px 18px calc(12px + env(safe-area-inset-bottom, 0px));
    background: var(--cue-paper);
    border-top: 1px solid var(--cue-line);
  }

  .panel-foot .btn {
    min-height: 44px;
  }
}
</style>
