<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  getCoverage,
  listAnnouncements,
  listInterviews,
  listResumes,
  listTraining,
  listWeakPoints,
  listWrongQuestions,
  markTrainingDone,
} from "@/api/index.js";
import { formatDate } from "@/utils/format.js";
import { track } from "@/utils/track.js";
import { INTERVIEW_PRESET_KEY } from "@/stores/ui.js";
import { useAuthStore } from "@/stores/auth.js";
import { useNotice } from "@/composables/ui.js";
import { useQuickStart } from "@/composables/useQuickStart.js";
import { recognitionSupported } from "@/composables/useInterviewMedia.js";
import { detectServerAsr } from "@/composables/useServerAsr.js";
import { useConsentModalStore } from "@/stores/consentModal.js";
import { t } from "@/i18n/index.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import BottomSheet from "@/components/ui/BottomSheet.vue";

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();
const { notice, show, clear, showError } = useNotice();

/** 与原生版同 key、同存储（sessionStorage），上传页（原生/Vue）一次性消费。 */
function saveInterviewPreset(preset) {
  try {
    sessionStorage.setItem(INTERVIEW_PRESET_KEY, JSON.stringify(preset || {}));
  } catch (_error) {
    // 隐私模式下不可用时忽略，不影响正常流程。
  }
}

const loading = ref(true);
const ongoingItem = ref(null);
const finished = ref({ items: [], total: 0 });
const resumesTotal = ref(0);
const lastDayTotal = ref(0);
const weakItems = ref([]);
const training = ref({ pending: 0, total: 0, completion_rate: 0, today: [] });
const showAllTraining = ref(false);
const collapsedTrainingLimit = ref(
  typeof window !== "undefined" && window.matchMedia("(max-width: 760px)").matches ? 4 : 8,
);
const trainingTasks = computed(() =>
  Array.isArray(training.value.today) ? training.value.today : [],
);
const visibleTrainingTasks = computed(() =>
  showAllTraining.value
    ? trainingTasks.value
    : trainingTasks.value.slice(0, collapsedTrainingLimit.value),
);
const hiddenTrainingCount = computed(() =>
  Math.max(0, trainingTasks.value.length - collapsedTrainingLimit.value),
);
const dueWrong = ref({ count: 0 });

/* ---------------- 站内公告（后台发布，首页可见） ---------------- */
const ANNOUNCE_DISMISS_KEY = "home_announce_dismissed";
const ANNOUNCE_LEVELS = { info: "通知", warning: "提醒", success: "喜报" };
const announcements = ref([]);
const dismissedAnnouncements = ref(readDismissedAnnouncements());

function readDismissedAnnouncements() {
  try {
    const raw = sessionStorage.getItem(ANNOUNCE_DISMISS_KEY);
    const list = raw ? JSON.parse(raw) : [];
    return Array.isArray(list) ? list : [];
  } catch (_error) {
    return [];
  }
}
const visibleAnnouncements = computed(() =>
  announcements.value.filter((item) => !dismissedAnnouncements.value.includes(item.id)),
);
function dismissAnnouncement(id) {
  dismissedAnnouncements.value = [...dismissedAnnouncements.value, id];
  try {
    sessionStorage.setItem(ANNOUNCE_DISMISS_KEY, JSON.stringify(dismissedAnnouncements.value));
  } catch (_error) {
    // 隐私模式下忽略，仅当次会话隐藏。
  }
}
async function loadAnnouncements() {
  try {
    const data = await listAnnouncements();
    announcements.value = Array.isArray(data && data.items) ? data.items : [];
  } catch (_error) {
    announcements.value = [];
  }
}

/* ---------------- 首屏直接开练（5 题极速体验） ---------------- */
const { jobs: quickJobs, busy: quickBusy, error: quickError, needRegister: quickNeedRegister, startQuick } = useQuickStart();
const quickJob = ref(quickJobs[0]);
const agreed = ref(false);
const consentHint = ref("");
const startHint = computed(() => consentHint.value || quickError.value);
const serverAsrReady = ref(false);
const voiceSupported = computed(() => recognitionSupported || serverAsrReady.value);
const answerMode = ref("voice"); // voice | text

/** 作答方式切换：同步采集偏好，并记录选择位置。 */
function chooseAnswerMode(mode) {
  if (mode === "voice" && !voiceSupported.value) return;
  answerMode.value = mode;
  useConsentModalStore().preferMedia = mode === "voice";
  track("voice_mode_selected", { source: "home", mode });
}
const pickerOpen = ref(false);
const showMore = ref(false);

function openStartPicker() {
  consentHint.value = "";
  track("entry_click", { source: "hero_primary", job: quickJob.value });
  pickerOpen.value = true;
}

/** 岗位切换只更新本地选择，确认开始（startFromHero）时再上报，避免反复点击挤占事件配额。 */
function selectQuickJob(job) {
  quickJob.value = job;
}

const latestFinished = computed(() => (finished.value.items || [])[0] || null);
const proof = computed(() => {
  const latest = latestFinished.value;
  if (latest) {
    const score = Math.round(Number(latest.total_score) || 0);
    const delta = Number(latest.score_delta);
    return {
      sample: false,
      label: "最近一场",
      title: latest.job_title || "模拟面试",
      score,
      delta: Number.isFinite(delta) ? delta : null,
      note: "点开看逐题证据",
      href: `/report/${latest.id}`,
    };
  }
  return {
    sample: true,
    label: "示例报告",
    title: "产品经理 · 二面",
    score: 78,
    delta: 6,
    note: "第 3 题 · 00:42 · 候选人原话",
    href: "/report/sample",
  };
});

/* 指针跟随高光已移除：避免所有卡片统一的“鼠标光斑”模板效果。 */

async function startFromHero() {
  if (quickBusy.value) return;
  consentHint.value = "";
  if (!auth.isLoggedIn && !agreed.value) {
    consentHint.value = "请先勾选同意《用户协议》与《隐私政策》";
    return;
  }
  // 语音优先：支持的浏览器默认麦克风作答，不支持时自动降级文字。
  const useVoice = answerMode.value === "voice" && voiceSupported.value;
  useConsentModalStore().preferMedia = useVoice;
  track("entry_click", { source: "hero_job", job: quickJob.value });
  const created = await startQuick(quickJob.value, {
    source: "hero",
    speechInput: useVoice,
  });
  if (created && created.interview_id) {
    pickerOpen.value = false;
    router.push(`/interview/${created.interview_id}?mode=quick&source=home`);
  }
}

const finishedItems = computed(() =>
  (finished.value.items || []).filter(
    (item) => item.total_score !== null && item.total_score !== undefined,
  ),
);
const averageScore = computed(() => {
  const items = finishedItems.value;
  if (!items.length) return "—";
  return Math.round(
    items.reduce((sum, item) => sum + (Number(item.total_score) || 0), 0) / items.length,
  );
});
const latest = computed(() => finishedItems.value[0] || null);
const recentList = computed(() => finishedItems.value.slice(0, 3));
// 同岗位成长概览：取最近岗位名下已完成的分数，按时间正序展示，0/1 场时不渲染。
const sameJobScores = computed(() => {
  const job = latest.value && latest.value.job_title;
  if (!job) return [];
  return finishedItems.value
    .filter((item) => (item.job_title || "") === job)
    .slice(0, 3)
    .reverse()
    .map((item) => Math.round(Number(item.total_score) || 0));
});
/* 训练与薄弱点都由最近一场报告生成，没有记录时退回历史列表。 */
const practiceLink = computed(() => (latest.value ? `#/report/${latest.value.id}` : "#/history"));

/* 首页公共指标：后端不可用时静默回退到最近一次实测口径。 */
const coverage = ref({ domains: 29, positions: 6721, questions: 9800 });

async function loadCoverage() {
  const data = await getCoverage().catch(() => null);
  if (!data || typeof data !== "object") return;
  const totals = data.totals || {};
  const pick = (value, fallback) => {
    const n = Number(value);
    return Number.isFinite(n) && n > 0 ? n : fallback;
  };
  const domains = Array.isArray(data.domains) ? data.domains.length : 0;
  coverage.value = {
    domains: pick(totals.domains, domains > 0 ? domains : 29),
    positions: pick(totals.positions, 6721),
    questions: pick(totals.questions, 9800),
  };
}

async function loadTraining() {
  const data = await listTraining().catch(() => null);
  if (data) training.value = data;
}

/* 指标条数字滚动：进入页面时从 0 数到真实值，真实数据返回后平滑接续。 */
const shown = reactive({ domains: 0, positions: 0, questions: 0 });
let countFrame = 0;

function animateCounts() {
  const target = {
    domains: Number(coverage.value.domains) || 0,
    positions: Number(coverage.value.positions) || 0,
    questions: Number(coverage.value.questions) || 0,
  };
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    Object.assign(shown, target);
    return;
  }
  const from = { ...shown };
  const started = performance.now();
  const duration = 1100;
  if (countFrame) window.cancelAnimationFrame(countFrame);
  const tick = (now) => {
    const progress = Math.min(1, (now - started) / duration);
    const eased = 1 - Math.pow(1 - progress, 3);
    shown.domains = Math.round(from.domains + (target.domains - from.domains) * eased);
    shown.positions = Math.round(from.positions + (target.positions - from.positions) * eased);
    shown.questions = Math.round(from.questions + (target.questions - from.questions) * eased);
    countFrame = progress < 1 ? window.requestAnimationFrame(tick) : 0;
  };
  countFrame = window.requestAnimationFrame(tick);
}

async function onMountedLoad() {
  loading.value = true;
  // 未登录时允许浏览首页：不请求受保护接口，避免 401 触发跳登录。
  if (!auth.isLoggedIn) {
    loading.value = false;
    return;
  }
  const [fin, ong, res, weak, lastDay, train, due] = await Promise.all([
    listInterviews(1, 10, { status: "finished" }).catch(() => ({ items: [], total: 0 })),
    listInterviews(1, 3, { status: "ongoing" }).catch(() => ({ items: [], total: 0 })),
    listResumes(1, 1).catch(() => ({ total: 0 })),
    listWeakPoints(5).catch(() => ({ items: [] })),
    listInterviews(1, 1, { days: 1 }).catch(() => ({ total: 0 })),
    listTraining().catch(() => ({ pending: 0, total: 0, completion_rate: 0, today: [] })),
    listWrongQuestions({ status: "due", page_size: 1 }).catch(() => ({ stats: {} })),
  ]);
  finished.value = fin;
  ongoingItem.value = (ong.items || [])[0] || null;
  resumesTotal.value = res.total || 0;
  lastDayTotal.value = lastDay.total || 0;
  weakItems.value = (weak.items || []).slice(0, 5);
  training.value = train;
  dueWrong.value = { count: Number((due.stats && due.stats.due) || 0) };
  loading.value = false;
}

/* 锚点：从 /home#faq 进入时滚动到对应区块。 */
function scrollToHash(hash) {
  const id = String(hash || "").replace(/^#/, "");
  if (!id) return;
  const target = document.getElementById(id);
  if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
}

/* 延后于路由 scrollBehavior 执行，避免被其 { top: 0 } 覆盖。 */
function scheduleScroll() {
  window.setTimeout(() => {
    const id = String(route.hash || "").replace(/^#/, "");
    // FAQ 区块默认延迟挂载：直接访问 #faq 时先挂载再滚动，否则找不到锚点。
    if (id === "faq") {
      deferred.faq = true;
    }
    nextTick(() => scrollToHash(route.hash));
  }, 120);
}

/* 非首屏区块延迟挂载：先渲染首屏，滚动接近时再创建 DOM。
   用零高度哨兵观察，避免把整页一次性挂载完。 */
const deferred = reactive({ report: false, jobs: false, faq: false, cta: false });
let deferObserver = null;

function setupDeferred() {
  const sentinels = document.querySelectorAll("[data-defer]");
  if (typeof IntersectionObserver !== "function" || !sentinels.length) {
    Object.assign(deferred, { report: true, jobs: true, faq: true, cta: true });
    return;
  }
  deferObserver = new IntersectionObserver(
    (entries) => {
      let changed = false;
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const key = entry.target.dataset.defer;
        if (key && deferred[key] === false) {
          deferred[key] = true;
          changed = true;
        }
        deferObserver.unobserve(entry.target);
      }
      if (changed) {
        nextTick(() => revealVisible());
      }
    },
    { rootMargin: "240px 0px" },
  );
  sentinels.forEach((el) => deferObserver.observe(el));
}

/* 滚动进入视口时轻量上浮，只做一次；减少动态偏好下直接显示。 */
let revealHandler = null;
let revealFrame = 0;
let trainingMediaQuery = null;
let onTrainingMediaChange = null;

function revealVisible() {
  const limit = window.innerHeight + 60;
  document.querySelectorAll(".reveal:not(.is-in)").forEach((el) => {
    if (el.getBoundingClientRect().top < limit) {
      el.classList.add("is-in");
    }
  });
}

function setupReveal() {
  const targets = document.querySelectorAll(".reveal");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduceMotion || !targets.length) {
    targets.forEach((el) => el.classList.add("is-in"));
    return;
  }
  revealHandler = () => {
    if (revealFrame) return;
    revealFrame = window.requestAnimationFrame(() => {
      revealFrame = 0;
      revealVisible();
    });
  };
  window.addEventListener("scroll", revealHandler, { passive: true });
  window.addEventListener("resize", revealHandler, { passive: true });
  revealVisible();
}

onMounted(() => {
  track("home_view", { logged_in: auth.isLoggedIn });
  trainingMediaQuery = window.matchMedia("(max-width: 760px)");
  onTrainingMediaChange = (event) => {
    collapsedTrainingLimit.value = event.matches ? 4 : 8;
  };
  trainingMediaQuery.addEventListener("change", onTrainingMediaChange);
  collapsedTrainingLimit.value = trainingMediaQuery.matches ? 4 : 8;
  detectServerAsr().then((ok) => {
    serverAsrReady.value = ok;
  });
  onMountedLoad();
  loadAnnouncements();
  animateCounts();
  loadCoverage().finally(animateCounts);
  scheduleScroll();
  setupReveal();
  setupDeferred();
});

onBeforeUnmount(() => {
  if (trainingMediaQuery && onTrainingMediaChange) {
    trainingMediaQuery.removeEventListener("change", onTrainingMediaChange);
    trainingMediaQuery = null;
    onTrainingMediaChange = null;
  }
  if (deferObserver) {
    deferObserver.disconnect();
    deferObserver = null;
  }
  if (revealHandler) {
    window.removeEventListener("scroll", revealHandler);
    window.removeEventListener("resize", revealHandler);
    revealHandler = null;
  }
  if (revealFrame) {
    window.cancelAnimationFrame(revealFrame);
    revealFrame = 0;
  }
  if (countFrame) {
    window.cancelAnimationFrame(countFrame);
    countFrame = 0;
  }
});

watch(() => route.hash, scheduleScroll);

const waves = [8, 16, 22, 12, 18, 9, 24, 14, 20, 11, 17, 23, 13, 19, 9, 21, 15, 24, 12, 18];

const reportDims = [
  { label: "结构", value: 88 },
  { label: "表达", value: 84 },
  { label: "逻辑", value: 86 },
  { label: "岗位匹配", value: 90 },
  { label: "抗压", value: 78 },
];

const jobs = ["产品经理", "后端开发", "数据分析", "前端开发", "算法工程师", "运营", "测试工程师", "人力资源"];

const faqs = [
  {
    q: "AI 求职面试官是免费的吗？",
    a: "基础模拟面试与示例报告免费；完整体验按次消耗，具体以页面提示为准，不会在你不知情时扣费。",
  },
  {
    q: "需要注册才能用吗？",
    a: "不需要。可以先看示例报告、走一遍 5 题体验；想保存练习记录与报告时再注册。",
  },
  {
    q: "录音会不会上传？",
    a: "默认不会。录音只在浏览器本地处理，不上传服务器；只有你主动开启服务端录像时才会保存，并可在保留期内删除。",
  },
];

function entryAction(action, id) {
  track("entry_click", { source: action });
  if (action === "by-job") {
    saveInterviewPreset({});
    router.push("/upload");
    return;
  }
  if (action === "by-jd") {
    saveInterviewPreset({ focus: "jd" });
    router.push("/upload");
    return;
  }
  if (action === "practice") {
    saveInterviewPreset({ mode: "practice" });
    router.push("/upload");
    return;
  }
  if (action === "resume-check") {
    router.push("/upload");
    return;
  }
  if (action === "continue") {
    const nid = Number(id);
    if (nid) router.push(`/interview/${nid}`);
    return;
  }
  if (action === "view-report") {
    const nid = Number(id);
    if (nid) router.push(`/report/${nid}`);
    return;
  }
  show("该入口暂不可用");
}

async function markDone(planId) {
  clear();
  try {
    await markTrainingDone(Number(planId));
    show("训练任务已打卡完成", "success");
    await loadTraining();
  } catch (error) {
    showError(error);
  }
}
</script>

<template>
  <div class="landing" :class="{ 'show-more': showMore }">
    <!-- 站内公告 -->
    <div v-if="visibleAnnouncements.length" class="wrap announce-stack" aria-label="站内公告">
      <div
        v-for="item in visibleAnnouncements"
        :key="item.id"
        class="announce-item"
        :class="`announce-${item.level || 'info'}`"
      >
        <span class="announce-tag">{{ ANNOUNCE_LEVELS[item.level] || "通知" }}</span>
        <div class="announce-body">
          <strong class="announce-title">{{ item.title }}</strong>
          <span class="announce-text">{{ item.content }}</span>
        </div>
        <button
          type="button"
          class="announce-close"
          aria-label="关闭公告"
          @click="dismissAnnouncement(item.id)"
        >×</button>
      </div>
    </div>

    <!-- 1. Hero -->
    <section class="hero" aria-labelledby="hero-title">
      <div class="wrap hero-grid">
        <div class="hero-copy">
          <span class="eyebrow">
            <svg class="eyebrow-spark" viewBox="0 0 12 12" width="10" height="10" fill="currentColor" aria-hidden="true" focusable="false">
              <path d="M6 0l1.4 4.6L12 6 7.4 7.4 6 12 4.6 7.4 0 6l4.6-1.4z" />
            </svg>
            {{ t("AI 求职面试官 · 语音模拟面试", "AI interview practice with voice") }}
          </span>
          <h1 id="hero-title" class="hero-title">
            {{ t("面试前，", "Practice the interview") }}<br />
            <span class="hero-hl">{{ t("先练一遍", "before the real one") }}</span>{{ t("。", ".") }}
          </h1>
          <p class="hero-sub">
            {{ t("选个岗位，答 5 道题。答完看报告：哪句没说清，下一句怎么改。", "Pick a role. Answer 5 questions. Then see which answers were unclear and how to fix them.") }}
          </p>
          <div class="start">
            <div class="start-head">
              <span class="start-label">今天练什么</span>
              <a class="start-more" href="#/jobs">更多岗位</a>
            </div>
            <div class="start-jobs" role="group" aria-label="选择目标岗位">
              <button
                v-for="job in quickJobs"
                :key="job"
                type="button"
                class="start-job"
                :class="{ active: quickJob === job }"
                :aria-pressed="quickJob === job ? 'true' : 'false'"
                @click="selectQuickJob(job)"
              >{{ job }}</button>
            </div>
            <div class="start-actions">
              <button
                type="button"
                class="btn btn-signal btn-large"
                :disabled="quickBusy"
                @click="openStartPicker"
              >
                {{ quickBusy ? "正在准备…" : "进入模拟面试" }}
                <span class="btn-arrow" aria-hidden="true">→</span>
              </button>
              <router-link
                class="start-sample"
                :to="{ path: '/start', query: { job: quickJob } }"
                @click="track('entry_click', { source: 'hero_more' })"
              >更多设置</router-link>
              <a
                class="start-sample"
                href="#/report/sample"
                @click="track('entry_click', { source: 'hero_sample' })"
              >先看示例报告</a>
            </div>
            <p class="start-meta">
              {{ voiceSupported ? "语音作答 · 约 5 分钟 · 不用上传简历" : "文字作答 · 约 5 分钟 · 不用上传简历" }}
            </p>
          </div>
          <ul class="trust">
            <li v-for="item in ['不用注册', '5 道题', '文字 / 语音作答']" :key="item">
              <svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
                <path d="M4 10.5 8 14.5 16 5.5" />
              </svg>
              {{ item }}
            </li>
          </ul>

          <div class="how">
            <div class="how-head">怎么练</div>
            <div class="how-row">
              <div class="how-step"><b>01</b><span>选岗位</span><small>从题库挑</small></div>
              <div class="how-step"><b>02</b><span>答 5 题</span><small>AI 会追问</small></div>
              <div class="how-step"><b>03</b><span>看报告</span><small>标出没说清的句子</small></div>
            </div>
          </div>
        </div>

        <div class="hero-stage">
          <span class="live-badge mono">{{ proof.label }}</span>
          <a class="proof-card" :href="`#${proof.href}`">
            <div class="proof-head">
              <span class="proof-live"><i aria-hidden="true"></i>{{ proof.title }}</span>
              <span class="proof-meta mono">{{ proof.sample ? "只读示例" : "最新一场" }}</span>
            </div>
            <div class="proof-title">本场得分</div>
            <div class="proof-score-row">
              <strong class="proof-score">{{ proof.score }}</strong>
              <span class="proof-unit">/ 100</span>
              <span v-if="proof.delta !== null" class="proof-delta" :class="{ down: proof.delta < 0 }">
                {{ proof.delta >= 0 ? "+" : "" }}{{ proof.delta }} 较上一场
              </span>
            </div>
            <div class="proof-quote">
              <span class="proof-quote-mark">“</span>
              <p>{{ proof.sample ? "嗯……我一般先看漏斗，确认是哪一层掉的；然后……再拆新老用户和渠道，最后对一下埋点口径有没有变。" : "点开看逐题原话。" }}</p>
            </div>
            <div v-if="proof.sample" class="proof-advice">
              <span class="proof-advice-tag">下一场先改这里</span>
              <p>先给判断，再拆三个数。别从“先看数据”开始。</p>
            </div>
            <div class="proof-foot">
              <span>{{ proof.note }}</span>
              <span class="proof-go">看它对应哪条建议 →</span>
            </div>
          </a>
          <div class="sim-note">建议旁边就是原话。</div>
        </div>
      </div>
    </section>

    <!-- 2. 指标条 -->
    <div class="metrics home-marketing">
      <div class="wrap metrics-inner">
        <span><b class="mono">{{ shown.domains }}</b> 个行业领域</span>
        <span><b class="mono">{{ shown.positions }}</b> 个岗位</span>
        <span><b class="mono">{{ shown.questions }}</b> 道题</span>
        <span><b class="mono">6</b> 维评分</span>
        <span>文字 / 语音两种模式</span>
      </div>
    </div>

    <div class="wrap home-more-row">
      <button type="button" class="btn btn-ghost btn-small home-more-toggle" @click="showMore = !showMore">
        {{ showMore ? "收起产品介绍" : "了解产品与报告样例" }}
      </button>
    </div>

    <!-- 3. 我的练习（仅登录后） -->
    <section v-if="auth.isLoggedIn" class="section practice" aria-labelledby="practice-title">
      <div class="wrap">
        <div class="sec-head">
          <div>
            <span class="eyebrow">训练档案</span>
            <h2 id="practice-title" class="sec-title">我的练习</h2>
          </div>
          <div class="sec-actions">
            <router-link class="btn btn-ghost btn-small" :to="latest ? { path: '/growth', query: { job: latest.job_title } } : '/growth'">成长曲线</router-link>
            <button
              v-if="ongoingItem"
              type="button"
              class="btn btn-secondary btn-small"
              @click="entryAction('continue', ongoingItem.id)"
            >继续上次面试</button>
            <button type="button" class="btn btn-ghost btn-small" @click="openStartPicker">新建一场</button>
          </div>
        </div>

        <AlertBox :tone="notice.tone" :message="notice.message" />

        <div class="practice-grid">
          <article class="p-card p-card-recent">
            <a class="p-cover" href="#/history" aria-label="查看全部练习记录"></a>
            <div class="p-head">
              <h3 class="p-title">最近战绩</h3>
            </div>
            <div v-if="loading" class="p-muted">加载中…</div>
            <template v-else>
              <div class="p-scoreline">
                <strong class="p-score">{{ averageScore }}</strong>
                <span class="p-scorecap">近 10 次平均分</span>
              </div>
              <p class="p-mini">已完成 {{ finished.total || 0 }} 场 · 简历 {{ resumesTotal }} 份 · 24h 新建 {{ lastDayTotal }}</p>

              <template v-if="latest">
                <a class="p-latest" :href="`#/report/${latest.id}`">
                  <span class="p-latest-score mono">{{ Math.round(Number(latest.total_score) || 0) }}</span>
                  <span class="p-latest-body">
                    <strong>{{ latest.job_title || "未命名岗位" }}</strong>
                    <span class="p-muted">{{ latest.mode_label || "模拟面试" }} · {{ formatDate(latest.created_at) }}</span>
                  </span>
                  <span class="p-arrow" aria-hidden="true">→</span>
                </a>
                <div class="p-recent">
                  <a v-for="item in recentList" :key="item.id" class="p-row" :href="`#/report/${item.id}`">
                    <span class="p-row-name">{{ item.job_title || "未命名岗位" }}</span>
                    <span class="p-row-date">{{ formatDate(item.created_at) }}</span>
                    <span class="p-row-score mono">{{ Math.round(Number(item.total_score) || 0) }}</span>
                  </a>
                </div>
              </template>
              <p v-else class="p-empty">还没有练习记录。先练一场，分数和复盘会出现在这里。</p>
            </template>
          </article>

          <article class="p-card p-card-training">
            <a class="p-cover" :href="practiceLink" aria-label="查看报告与训练计划"></a>
            <div class="p-head">
              <h3 class="p-title">今日训练</h3>
            </div>
            <div v-if="loading" class="p-muted">加载中…</div>
            <template v-else>
              <p class="p-mini">
                今日 {{ trainingTasks.length }} 项 · 累计待完成 {{ Number(training.pending) || 0 }} / {{ Number(training.total) || 0 }} · 完成度 {{ Number(training.completion_rate) || 0 }}%
              </p>
              <p v-if="!trainingTasks.length" class="p-empty">
                {{ Number(training.total) ? "今日任务已全部打卡，剩余任务会随后续几天解锁。" : "完成一场面试后，会按薄弱点生成 7 天训练计划。" }}
              </p>
              <ul v-else id="home-training-tasks" class="p-tasks">
                <li v-for="task in visibleTrainingTasks" :key="task.id" class="p-task">
                  <div class="p-task-body">
                    <span class="p-task-tag mono">{{ task.knowledge_point }} · 第 {{ task.day_index }} 天</span>
                    <p>{{ task.task_text }}</p>
                  </div>
                  <button type="button" class="btn btn-primary btn-small" @click="markDone(task.id)">打卡</button>
                </li>
              </ul>
              <button
                v-if="hiddenTrainingCount > 0"
                type="button"
                class="p-task-toggle"
                aria-controls="home-training-tasks"
                :aria-expanded="showAllTraining"
                @click="showAllTraining = !showAllTraining"
              >
                {{ showAllTraining ? "收起" : `展开剩余 ${hiddenTrainingCount} 项` }}
              </button>
              <p v-if="dueWrong.count" class="p-mini">
                另有 {{ dueWrong.count }} 道错题到期，先复习再练新题。
                <a class="mono" href="#/wrong-book">去复习 →</a>
              </p>
            </template>
          </article>

          <article class="p-card p-card-weak">
            <a class="p-cover" :href="practiceLink" aria-label="查看薄弱知识点对应的报告"></a>
            <div class="p-head">
              <h3 class="p-title">薄弱知识点</h3>
            </div>
            <div v-if="loading" class="p-muted">加载中…</div>
            <template v-else>
              <p v-if="!weakItems.length" class="p-empty">完成 2–3 场面试后，会自动汇总薄弱知识点与变化。</p>
              <ul v-else class="p-weak">
                <li v-for="item in weakItems" :key="item.name" class="p-weak-item">
                  <div class="p-weak-top">
                    <span>{{ item.name }}</span>
                    <span class="mono">{{ item.level }} {{ Math.round(Number(item.score) || 0) }}</span>
                  </div>
                  <div class="p-bar">
                    <span :style="{ width: Math.max(0, Math.min(100, Number(item.score) || 0)) + '%' }"></span>
                  </div>
                </li>
              </ul>
            </template>
          </article>
        </div>

        <router-link
          v-if="latest && sameJobScores.length"
          class="growth-strip"
          :to="{ path: '/growth', query: { job: latest.job_title } }"
        >
          <span class="growth-strip-label">同岗位成长</span>
          <span class="growth-strip-job">{{ latest.job_title }}</span>
          <span class="growth-strip-scores mono">
            <template v-for="(score, index) in sameJobScores" :key="index">
              <span v-if="index" class="growth-strip-arrow" aria-hidden="true">→</span>
              <span>{{ score }}</span>
            </template>
          </span>
          <span class="growth-strip-link">查看成长 →</span>
        </router-link>
      </div>
    </section>

    <!-- 5. 报告预览（延迟挂载） -->
    <span class="defer-sentinel" data-defer="report" aria-hidden="true"></span>
    <section v-if="deferred.report" class="section report-preview reveal home-marketing">
      <div class="wrap report-grid">
        <div class="report-stage">
          <span class="sample-tag mono">示例报告 · 只读</span>
          <a class="report-card" href="#/report/sample" aria-label="查看示例报告">
            <div class="report-card-head">
              <div>
                <span class="label">面试报告</span>
                <h3 class="report-card-title">产品经理 · 二面模拟</h3>
                <p class="report-card-meta">8 题 · 18 分钟 · 语音模式</p>
              </div>
              <div class="ring">
                <svg viewBox="0 0 92 92" width="92" height="92" aria-hidden="true" focusable="false">
                  <circle cx="46" cy="46" r="38" fill="none" stroke="var(--line)" stroke-width="6" />
                  <circle class="ring-draw" cx="46" cy="46" r="38" fill="none" stroke="var(--signal)" stroke-width="6" stroke-linecap="round" stroke-dasharray="238.8" transform="rotate(-90 46 46)" />
                </svg>
                <span class="ring-num">86</span>
              </div>
            </div>

            <div class="dims">
              <div v-for="dim in reportDims" :key="dim.label" class="dim">
                <span class="dim-label">{{ dim.label }}</span>
                <span class="dim-track"><i :style="{ '--w': dim.value + '%' }"></i></span>
                <span class="dim-val mono">{{ dim.value }}</span>
              </div>
            </div>

            <div class="verdict">
              <span class="label">AI 总评</span>
              <p>结论清楚、结构完整。把数字补上，这一场就能进下一轮。</p>
            </div>
            <span class="report-go mono" aria-hidden="true">查看完整报告 →</span>
          </a>
        </div>

        <div class="report-copy">
          <span class="eyebrow">报告样例</span>
          <h3 class="report-h3">每题标出你的原话、扣分点和改法。</h3>
          <ul class="check-list">
            <li>哪句是有效证据，哪句是空话</li>
            <li>给出一版能直接照着说的改法</li>
            <li>除了六维分，还告诉你下一场先补哪个短板</li>
            <li>报告 3 分钟内生成，可导出 PDF</li>
          </ul>
          <a class="btn btn-primary" href="#/report/sample">看示例报告</a>
          <p class="report-note">左侧为静态演示样例，分数与评语仅用于说明报告结构。</p>
        </div>
      </div>
    </section>
    <!-- 7. 岗位（延迟挂载） -->
    <span class="defer-sentinel" data-defer="jobs" aria-hidden="true"></span>
    <section v-if="deferred.jobs" class="section jobs reveal home-marketing">
      <div class="wrap">
        <div class="sec-head">
          <div>
            <h2 class="sec-title sec-title-sm">从你的目标岗位开始。</h2>
          </div>
          <a class="jobs-all mono" href="#/jobs">全部岗位 →</a>
        </div>
        <div class="job-grid">
          <a
            v-for="(job, index) in jobs"
            :key="job"
            class="job-item"
            href="#/jobs"
            :style="{ '--i': index }"
          >
            <span class="job-name">{{ job }}</span>
            <span class="job-link mono">查看题库<i class="job-arrow" aria-hidden="true">→</i></span>
          </a>
        </div>
      </div>
    </section>

    <!-- 8. FAQ（延迟挂载） -->
    <span class="defer-sentinel" data-defer="faq" aria-hidden="true"></span>
    <section v-if="deferred.faq" id="faq" class="section faq reveal home-marketing">
      <div class="wrap">
        <div class="sec-head">
          <div>
            <h2 class="sec-title sec-title-sm">开始前，先看这三条。</h2>
          </div>
        </div>
        <div class="faq-list">
          <div
            v-for="(item, index) in faqs"
            :key="item.q"
            class="faq-item"
            :style="{ '--i': index }"
          >
            <h3 class="faq-q">{{ item.q }}</h3>
            <p class="faq-a">{{ item.a }}</p>
          </div>
        </div>
      </div>
    </section>

    <!-- 12. 深色 CTA（延迟挂载） -->
    <span class="defer-sentinel" data-defer="cta" aria-hidden="true"></span>
    <section v-if="deferred.cta" class="section cta-section reveal home-marketing">
      <div class="wrap">
        <div class="cta">
          <div class="cta-body">
            <h2 class="cta-title">先答 5 题，看看哪里没说清。</h2>
            <p class="cta-sub">选岗位就能开始，答完出报告。不注册也能练。</p>
          </div>
          <div class="cta-actions">
            <a class="btn btn-signal btn-large" href="#/start">先练 5 题<span class="btn-arrow" aria-hidden="true">→</span></a>
            <a class="btn btn-large cta-ghost" href="#/upload">上传简历</a>
          </div>
        </div>
      </div>
    </section>

    <BottomSheet :open="pickerOpen" title="选岗位，直接开始" @close="pickerOpen = false">
      <p class="sheet-lead">
        {{ voiceSupported ? "默认语音作答：题目会语音播报，你直接说话即可。" : "当前浏览器不支持语音识别，将使用文字作答。" }}
      </p>
      <div class="sheet-jobs">
        <button
          v-for="job in quickJobs"
          :key="job"
          type="button"
          class="sheet-job"
          :class="{ on: quickJob === job }"
          @click="selectQuickJob(job)"
        >
          <span>{{ job }}</span>
          <small>5 道核心题</small>
        </button>
      </div>
      <div class="sheet-jobs">
        <button
          type="button"
          class="sheet-job"
          :class="{ on: answerMode === 'voice' }"
          :disabled="!voiceSupported"
          @click="chooseAnswerMode('voice')"
        >
          <span>语音作答</span>
          <small>{{ voiceSupported ? "推荐" : "当前不支持" }}</small>
        </button>
        <button
          type="button"
          class="sheet-job"
          :class="{ on: answerMode === 'text' }"
          @click="chooseAnswerMode('text')"
        >
          <span>文字作答</span>
          <small>键盘输入</small>
        </button>
      </div>
      <label v-if="!auth.isLoggedIn" class="sheet-consent">
        <input v-model="agreed" type="checkbox" />
        <span>我已阅读并同意《用户协议》与《隐私政策》</span>
      </label>
      <p v-if="startHint" class="sheet-error" role="alert">{{ startHint }}</p>
      <router-link
        v-if="quickNeedRegister"
        class="btn btn-secondary sheet-start"
        :to="{ path: '/login', query: { next: route.fullPath } }"
      >注册并继续练习</router-link>
      <template #footer>
        <button type="button" class="btn btn-primary btn-large sheet-start" :disabled="quickBusy" @click="startFromHero">
          {{ quickBusy ? "正在准备…" : "进入模拟面试" }}
        </button>
      </template>
    </BottomSheet>
  </div>
</template>

<style scoped>
.landing {
  display: block;
  padding-bottom: 24px;
}

#faq {
  scroll-margin-top: 88px;
}

.sec-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px 40px;
  margin-bottom: 34px;
}

.sec-head .eyebrow {
  margin-bottom: 12px;
}

.sec-title {
  margin: 0;
  font-family: var(--serif);
  font-size: clamp(30px, 3.2vw, 42px);
  font-weight: 700;
  line-height: 1.18;
  letter-spacing: -0.035em;
  color: var(--text);
}

.sec-sub {
  max-width: 27em;
  margin: 0 0 4px;
  color: var(--text-muted);
  font-size: 14px;
  line-height: 1.75;
}

.sec-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

/* 进入视口的轻量上浮 */
.reveal {
  opacity: 0;
  transform: translateY(18px);
  transition: opacity 0.6s var(--ease), transform 0.6s var(--ease);
}

.reveal.is-in {
  opacity: 1;
  transform: none;
}

/* ---------- Hero ---------- */
.hero {
  padding: 24px 0 48px;
}

.hero-copy > * {
  animation: riseIn 0.6s var(--ease) both;
}

.hero-copy > :nth-child(2) {
  animation-delay: 0.06s;
}

.hero-copy > :nth-child(3) {
  animation-delay: 0.12s;
}

.hero-copy > :nth-child(4) {
  animation-delay: 0.18s;
}

.hero-copy > :nth-child(5) {
  animation-delay: 0.24s;
}

.hero-stage {
  animation: riseIn 0.7s var(--ease) 0.16s both;
}

.eyebrow-spark {
  margin-right: 7px;
  color: var(--signal);
  animation: sparkPulse 2.8s ease-in-out infinite;
}

@keyframes riseIn {
  from {
    opacity: 0;
    transform: translateY(14px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

@keyframes sparkPulse {
  0%,
  100% {
    opacity: 0.45;
    transform: scale(0.8);
  }
  50% {
    opacity: 0.95;
    transform: scale(1.05);
  }
}

.hero-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.02fr) minmax(0, 0.98fr);
  gap: 64px;
  align-items: center;
}

.hero-copy {
  min-width: 0;
}

.hero-title {
  margin: 0 0 22px;
  font-family: var(--serif);
  font-size: clamp(38px, 4.1vw, 58px);
  font-weight: 700;
  line-height: 1.14;
  letter-spacing: -0.035em;
  color: var(--text);
}

.hero-hl {
  position: relative;
  display: inline-block;
  isolation: isolate;
  color: var(--signal);
}

.hero-hl::after {
  content: "";
  position: absolute;
  left: -1.5%;
  right: -2%;
  bottom: 2px;
  z-index: -1;
  height: 12px;
  border-radius: 3px;
  background: var(--cue-red);
  opacity: 0.85;
  transform: skewX(-9deg) rotate(-0.6deg);
  transform-origin: left center;
  animation: hlDraw 0.5s var(--ease) 0.42s both;
}

@keyframes hlDraw {
  from {
    transform: skewX(-9deg) rotate(-0.6deg) scaleX(0);
  }
  to {
    transform: skewX(-9deg) rotate(-0.6deg) scaleX(1);
  }
}

.hero-sub {
  max-width: 29em;
  margin: 0 0 28px;
  color: var(--text-soft);
  font-size: 15.5px;
  line-height: 1.8;
}

/* ---------- 首屏开练面板 ---------- */
.start {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-width: 520px;
}

.start-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
}

.start-label {
  color: var(--text-muted);
  font-size: 12.5px;
}

.start-more {
  flex-shrink: 0;
  color: var(--text-muted);
  font-size: 11.5px;
  text-decoration: none;
  transition: color 0.15s var(--ease);
}

.start-more:hover {
  color: var(--text);
  text-decoration: none;
}

.start-jobs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.start-job {
  padding: 7px 16px;
  border: 1px solid var(--line-strong);
  border-radius: var(--pill);
  background: transparent;
  color: var(--text-soft);
  font-size: 13.5px;
  line-height: 1.4;
  cursor: pointer;
  transition: border-color 0.15s var(--ease), background 0.15s var(--ease),
    color 0.15s var(--ease);
}

.start-job:hover:not(:disabled) {
  border-color: var(--text);
  color: var(--text);
}

.start-job.active {
  border-color: var(--primary);
  background: var(--primary);
  color: var(--on-primary);
}

.start-job:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.start-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 18px;
  margin-top: 2px;
}

.start-sample {
  color: var(--text-soft);
  font-size: 13px;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.start-sample:hover {
  color: var(--text);
}

.start-consent {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1.6;
  cursor: pointer;
}

.start-consent input {
  flex-shrink: 0;
  margin-top: 3px;
  accent-color: var(--signal);
}

.start-consent a {
  color: var(--text-soft);
  text-decoration: underline;
  text-underline-offset: 2px;
}

.start-consent a:hover {
  color: var(--text);
}

.start-meta {
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1.6;
}

.start-error {
  color: var(--danger);
  font-size: 12.5px;
  line-height: 1.6;
}

.trust {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 22px;
  margin: 24px 0 0;
  padding: 0;
  list-style: none;
  color: var(--text-muted);
  font-size: 12.5px;
}

.trust li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.trust svg {
  color: var(--ok);
}

/* ---------- 面试模拟卡 ---------- */
.hero-stage {
  position: relative;
  min-width: 0;
}

.live-badge {
  position: absolute;
  top: -13px;
  right: 18px;
  z-index: 2;
  padding: 5px 10px;
  border-radius: var(--pill);
  background: var(--cue-red);
  color: var(--on-accent);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.12em;
}

.sim-card {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 22px;
  border-radius: var(--r-lg);
  background: var(--navy);
  color: var(--cream);
  box-shadow: var(--shadow-hero);
}

.sim-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 12px;
}

.sim-live {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: color-mix(in srgb, var(--cream) 82%, transparent);
  letter-spacing: 0.02em;
}

.sim-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--mint);
  animation: livePulse 1.2s ease-in-out infinite;
}

.sim-timer {
  color: color-mix(in srgb, var(--cream) 62%, transparent);
  font-size: 12px;
}

.sim-question {
  padding: 16px 18px;
  border: 1px solid color-mix(in srgb, var(--cream) 12%, transparent);
  border-radius: 14px;
  background: color-mix(in srgb, var(--cream) 6%, transparent);
}

.sim-qtag {
  display: block;
  margin-bottom: 8px;
  color: var(--mint);
  font-size: 9.5px;
  letter-spacing: 0.14em;
}

.sim-q {
  margin: 0;
  font-family: var(--serif);
  font-size: 20px;
  line-height: 1.55;
  letter-spacing: -0.01em;
  color: var(--cream);
}

.wave {
  display: flex;
  align-items: center;
  gap: 3px;
  height: 30px;
  padding: 0 2px;
}

.wave-bar {
  flex: 0 0 4px;
  width: 4px;
  border-radius: 2px;
  background: var(--mint);
  opacity: 0.85;
  transform-origin: center;
  animation: waveBreath 1.2s ease-in-out infinite alternate;
}

.sim-answer {
  padding-left: 12px;
  border-left: 2px solid var(--signal);
}

.sim-answer p {
  margin: 0;
  color: color-mix(in srgb, var(--cream) 84%, transparent);
  font-size: 13px;
  line-height: 1.75;
}

.caret {
  display: inline-block;
  width: 1.5px;
  height: 1em;
  margin-left: 2px;
  vertical-align: -2px;
  background: var(--cream);
  animation: caretBlink 1s steps(2, start) infinite;
}

.sim-pills {
  display: flex;
  gap: 8px;
}

.sim-pill {
  display: inline-flex;
  align-items: center;
  height: 26px;
  padding: 0 10px;
  border: 1px solid color-mix(in srgb, var(--cream) 20%, transparent);
  border-radius: var(--pill);
  color: color-mix(in srgb, var(--cream) 76%, transparent);
  font-size: 10px;
  letter-spacing: 0.04em;
}

.sim-note {
  position: absolute;
  right: -8px;
  bottom: -24px;
  width: 178px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--cream);
  color: var(--ink);
  font-size: 11.5px;
  line-height: 1.55;
  box-shadow: var(--shadow-card);
  transform: rotate(-2.2deg);
}

/* ---------- 指标条 ---------- */
.metrics {
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
  background: var(--surface);
}

@media (min-width: 761px) {
  .metrics {
    margin-inline: -24px;
    padding-inline: 24px;
  }
}

.metrics-inner {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 24px;
  padding-top: 16px;
  padding-bottom: 16px;
  color: var(--text-muted);
  font-size: 12.5px;
}

.metrics-inner b {
  color: var(--text);
  font-size: 13px;
  font-weight: 600;
}

/* ---------- 新手 3 步清单 ---------- */
.tour-slot {
  padding-top: 36px;
}

/* ---------- 我的练习 ---------- */
.practice-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(280px, 0.85fr);
  grid-template-areas:
    "training recent"
    "training weak";
  align-items: start;
  gap: 16px;
}

.p-card-training {
  grid-area: training;
  min-width: 0;
}

.p-card-recent {
  grid-area: recent;
  min-width: 0;
}

.p-card-weak {
  grid-area: weak;
  min-width: 0;
}

/* 同岗位成长概览：一条窄带，不新增一张大卡片。 */
.growth-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
  margin-top: 14px;
  padding: 12px 16px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-soft);
  color: var(--ink-2);
  font-size: 13px;
  text-decoration: none;
}

.growth-strip:hover {
  border-color: var(--line-strong);
  color: var(--ink);
}

.growth-strip-label {
  color: var(--signal);
  font-size: 11px;
  letter-spacing: 0.08em;
}

.growth-strip-job {
  color: var(--ink);
  font-weight: 600;
}

.growth-strip-scores {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--ink);
}

.growth-strip-arrow {
  color: var(--muted);
}

.growth-strip-link {
  margin-left: auto;
  color: var(--ink-2);
  font-size: 12px;
}

@media (max-width: 640px) {
  .growth-strip {
    min-height: 44px;
  }

  .growth-strip-link {
    margin-left: 0;
  }
}

.p-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  padding: 22px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
}

.p-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.p-title {
  margin: 0;
  font-family: var(--serif);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text);
}

.p-muted {
  color: var(--text-muted);
  font-size: 12.5px;
}

.p-scoreline {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.p-score {
  font-family: var(--serif);
  font-size: 40px;
  font-weight: 700;
  line-height: 1;
  letter-spacing: -0.03em;
  color: var(--text);
}

.p-scorecap {
  color: var(--text-muted);
  font-size: 12px;
}

.p-mini {
  margin: 0;
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1.6;
}

.p-latest {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface-soft);
  color: var(--text);
  text-decoration: none;
}

.p-latest:hover {
  border-color: var(--line-strong);
  text-decoration: none;
}

.p-latest-score {
  font-size: 18px;
  font-weight: 600;
  color: var(--signal);
}

.p-latest-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
  min-width: 0;
  font-size: 13px;
}

.p-latest-body strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.p-arrow {
  color: var(--text-muted);
  font-size: 14px;
}

.p-recent {
  display: flex;
  flex-direction: column;
}

.p-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto 26px;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
  color: var(--text-soft);
  font-size: 12.5px;
  text-decoration: none;
}

.p-row:hover {
  color: var(--text);
  text-decoration: none;
}

.p-row-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.p-row-date {
  color: var(--text-muted);
  font-size: 11.5px;
}

.p-row-score {
  color: var(--text);
  text-align: right;
}

.p-empty {
  margin: 0;
  padding: 10px 0 2px;
  color: var(--text-muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.p-tasks,
.p-weak {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.p-task {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}

.p-task:first-child {
  padding-top: 0;
  border-top: 0;
}

.p-task-body {
  flex: 1;
  min-width: 0;
}

.p-task-tag {
  display: block;
  margin-bottom: 3px;
  color: var(--text-muted);
  font-size: 9.5px;
  letter-spacing: 0.08em;
}

.p-task-body p {
  margin: 0;
  font-size: 12.8px;
  line-height: 1.65;
  color: var(--text-soft);
}

.p-task .btn {
  flex-shrink: 0;
}

.p-task-toggle {
  position: relative;
  z-index: 2;
  align-self: flex-start;
  min-height: 44px;
  padding: 8px 0;
  border: 0;
  background: transparent;
  color: var(--signal);
  font: inherit;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.p-task-toggle:hover {
  text-decoration: underline;
  text-underline-offset: 3px;
}

.p-weak-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 6px;
  font-size: 12.5px;
  color: var(--text-soft);
}

.p-weak-top .mono {
  color: var(--text-muted);
  font-size: 11px;
}

.p-bar {
  height: 4px;
  border-radius: 999px;
  background: var(--line);
  overflow: hidden;
}

.p-bar span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--text);
}

/* ---------- 报告预览 ---------- */

/* ---------- 报告预览 ---------- */
.report-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.02fr) minmax(0, 0.98fr);
  gap: 64px;
  align-items: center;
}

.report-stage {
  position: relative;
  min-width: 0;
  padding: 10px 0;
}

.sample-tag {
  position: absolute;
  top: 0;
  left: 14px;
  z-index: 2;
  padding: 4px 9px;
  border: 1px solid var(--line-strong);
  border-radius: var(--pill);
  background: var(--signal-soft);
  color: var(--signal-deep);
  font-size: 9.5px;
  letter-spacing: 0.1em;
}

.report-card {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 24px;
  border: 1px solid var(--line);
  border-radius: 16px;
  background: var(--cream);
  color: var(--ink);
  box-shadow: var(--shadow-card);
  transform: rotate(-0.6deg);
}

.report-card .label {
  color: var(--muted);
}

.report-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.report-card-title {
  margin: 6px 0 4px;
  font-family: var(--serif);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink);
}

.report-card-meta {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
}

.ring {
  position: relative;
  flex-shrink: 0;
  width: 92px;
  height: 92px;
}

.ring-num {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--serif);
  font-size: 26px;
  font-weight: 700;
  color: var(--ink);
}

.dims {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.dim {
  display: grid;
  grid-template-columns: 62px minmax(0, 1fr) 26px;
  align-items: center;
  gap: 10px;
}

.dim-label {
  color: var(--muted);
  font-size: 11.5px;
}

.dim-track {
  height: 4px;
  border-radius: 999px;
  background: var(--line);
  overflow: hidden;
}

.dim-track i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--ink-2);
}

.dim-val {
  color: var(--ink-2);
  font-size: 11px;
  text-align: right;
}

.verdict {
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.verdict .label {
  color: var(--signal-deep);
}

.verdict p {
  margin: 6px 0 0;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.7;
}

.report-h3 {
  margin: 0 0 22px;
  font-family: var(--serif);
  font-size: clamp(26px, 2.6vw, 34px);
  font-weight: 700;
  line-height: 1.26;
  letter-spacing: -0.03em;
  color: var(--text);
}

.check-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin: 0 0 26px;
  padding: 0;
  list-style: none;
}

.check-list li {
  position: relative;
  padding-left: 26px;
  color: var(--text-soft);
  font-size: 14px;
  line-height: 1.65;
}

.check-list li::before {
  content: "";
  position: absolute;
  left: 0;
  top: 0.42em;
  width: 12px;
  height: 7px;
  border-left: 1.5px solid var(--accent-2);
  border-bottom: 1.5px solid var(--accent-2);
  transform: rotate(-45deg);
}

.report-note {
  margin: 14px 0 0;
  color: var(--text-muted);
  font-size: 11.5px;
}

/* ---------- 岗位 ---------- */
.jobs-all {
  color: var(--text-muted);
  font-size: 11px;
  letter-spacing: 0.08em;
  text-decoration: none;
}

.jobs-all:hover {
  color: var(--text);
  text-decoration: none;
}

.job-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 1px;
  border: 1px solid var(--line);
  background: var(--line);
}

.job-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
  padding: 16px 18px;
  background: var(--surface);
  color: var(--text);
  font-size: 14px;
  text-decoration: none;
  transition: background 0.15s var(--ease);
}

.job-item:hover {
  background: var(--surface-soft);
  color: var(--text);
  text-decoration: none;
}

.job-name {
  font-weight: 500;
  white-space: nowrap;
}

.job-link {
  color: var(--text-muted);
  font-size: 10px;
  letter-spacing: 0.04em;
  white-space: nowrap;
}

.job-arrow {
  display: inline-block;
  margin-left: 5px;
  font-style: normal;
  transition: transform 0.18s var(--ease);
}

.job-item:hover .job-arrow {
  transform: translateX(3px);
}

/* ---------- FAQ ---------- */
.faq-list {
  max-width: 860px;
  border-top: 1px solid var(--line);
}

.faq-item {
  border-bottom: 1px solid var(--line);
}

.faq-q {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  padding: 18px 4px;
  color: var(--text);
  font-size: 15px;
  font-weight: 500;
  line-height: 1.6;
  list-style: none;
  cursor: pointer;
}

.faq-q::-webkit-details-marker {
  display: none;
}

.faq-q::marker {
  content: "";
}

.faq-plus {
  flex-shrink: 0;
  color: var(--text-muted);
  font-family: var(--mono);
  font-size: 18px;
  font-style: normal;
  line-height: 1;
  transition: transform 0.2s var(--ease), color 0.2s var(--ease);
}

.faq-item[open] .faq-plus {
  color: var(--signal);
  transform: rotate(45deg);
}

.faq-a {
  max-width: 46em;
  margin: 0;
  padding: 0 40px 20px 4px;
  color: var(--text-muted);
  font-size: 13.5px;
  line-height: 1.8;
}

/* ---------- 深色 CTA ---------- */
.cta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 22px 36px;
  padding: 36px 44px;
  border-radius: 22px;
  background: var(--navy);
  color: var(--cream);
}

.cta-body {
  min-width: 0;
}

.cta-title {
  margin: 0 0 8px;
  font-family: var(--serif);
  font-size: clamp(24px, 2.2vw, 32px);
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: -0.03em;
  color: var(--cream);
}

.cta-sub {
  margin: 0;
  color: color-mix(in srgb, var(--cream) 72%, transparent);
  font-size: 14px;
}

.cta-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.cta-ghost {
  border-color: color-mix(in srgb, var(--cream) 38%, transparent);
  background: transparent;
  color: var(--cream);
}

.cta-ghost:hover:not(:disabled) {
  border-color: var(--cream);
  background: color-mix(in srgb, var(--cream) 8%, transparent);
  color: var(--cream);
}

@keyframes livePulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.35;
  }
}

.btn-arrow {
  display: inline-block;
  margin-left: 2px;
  transition: transform 0.18s var(--ease);
}

.btn:hover .btn-arrow {
  transform: translateX(3px);
}

@keyframes waveBreath {
  from {
    transform: scaleY(0.45);
  }
  to {
    transform: scaleY(1);
  }
}

@keyframes caretBlink {
  0%,
  49% {
    opacity: 1;
  }
  50%,
  100% {
    opacity: 0;
  }
}

/* ---------- 动态增强 ---------- */
/* 报告分数环：区块进入视口时从 0 画到 86 */
.ring-draw {
  stroke-dashoffset: 238.8;
}

.reveal.is-in .ring-draw {
  animation: ringDraw 1.1s 0.15s var(--ease) forwards;
}

@keyframes ringDraw {
  to {
    stroke-dashoffset: 33.4;
  }
}

/* 六维条：依次生长 */
.dim-track i {
  width: 0;
  transition: width 0.8s var(--ease);
}

.reveal.is-in .dim-track i {
  width: var(--w, 0%);
}

.reveal.is-in .dim:nth-child(2) .dim-track i {
  transition-delay: 0.07s;
}

.reveal.is-in .dim:nth-child(3) .dim-track i {
  transition-delay: 0.14s;
}

.reveal.is-in .dim:nth-child(4) .dim-track i {
  transition-delay: 0.21s;
}

.reveal.is-in .dim:nth-child(5) .dim-track i {
  transition-delay: 0.28s;
}

/* 岗位与 FAQ：逐个错开上浮 */
.reveal.is-in .job-item,
.reveal.is-in .faq-item {
  animation: riseIn 0.5s var(--ease) both;
  animation-delay: calc(var(--i, 0) * 45ms);
}

.reveal.is-in .faq-item {
  animation-delay: calc(var(--i, 0) * 70ms);
}

@media (min-width: 1081px) {
  .sim-card {
    animation: floatCard 7s ease-in-out infinite;
  }

  .sim-note {
    animation: floatNote 7s ease-in-out infinite;
  }
}

@keyframes floatCard {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-6px);
  }
}

@keyframes floatNote {
  0%,
  100% {
    transform: rotate(-2.2deg) translateY(0);
  }
  50% {
    transform: rotate(-2.2deg) translateY(-6px);
  }
}

/* 报告卡悬停时扶正并轻抬 */
.report-card {
  transition: transform 0.35s var(--ease), box-shadow 0.35s var(--ease);
}

.report-card:hover {
  transform: rotate(0deg) translateY(-4px);
  box-shadow: 0 22px 46px -22px rgba(20, 22, 26, 0.42);
}

/* ---------- 卡片可点击 ---------- */
a.sim-card,
a.report-card,
a.sim-card:hover,
a.report-card:hover {
  text-decoration: none;
}

a.sim-card {
  color: var(--cream);
  transition: box-shadow 0.25s var(--ease);
}

a.sim-card:hover {
  box-shadow: var(--shadow-hero), 0 0 0 1px rgba(247, 243, 234, 0.2);
}

a.sim-card:active {
  box-shadow: var(--shadow-hero), 0 0 0 2px rgba(247, 243, 234, 0.32);
}

.sim-go,
.report-go {
  align-self: flex-start;
  font-size: 10.5px;
  letter-spacing: 0.08em;
  transition: color 0.18s var(--ease), transform 0.18s var(--ease);
}

.sim-go {
  color: rgba(247, 243, 234, 0.5);
}

.report-go {
  color: var(--muted);
}

a.sim-card:hover .sim-go {
  color: var(--cream);
  transform: translateX(3px);
}

a.report-card:hover .report-go {
  color: var(--ink);
  transform: translateX(3px);
}

/* 我的练习卡片：整卡覆盖一层链接，内部链接与按钮保持可点 */
.p-card {
  position: relative;
  transition: border-color 0.18s var(--ease), transform 0.18s var(--ease),
    box-shadow 0.18s var(--ease);
}

.p-card:hover {
  border-color: var(--line-strong);
  transform: translateY(-2px);
  box-shadow: var(--shadow-sm);
}

.p-cover {
  position: absolute;
  inset: 0;
  z-index: 1;
  border-radius: inherit;
}

.p-card a:not(.p-cover),
.p-card button {
  position: relative;
  z-index: 2;
}

.p-cover:focus-visible {
  outline: 2px solid var(--signal);
  outline-offset: 2px;
}

/* ---------- 卡片动效：鼠标跟随高光 + 按压反馈 ---------- */
.sim-card,
.report-card,
.p-card,
.job-item {
  position: relative;
  isolation: isolate;
}

.sim-card::after,
.report-card::after,
.p-card::after,
.job-item::after {
  content: none;
  display: none;
}

.sim-card::after {
  background: radial-gradient(
    240px circle at var(--mx, 50%) var(--my, 50%),
    rgba(247, 243, 234, 0.16),
    transparent 62%
  );
}

.report-card::after {
  background: radial-gradient(
    240px circle at var(--mx, 50%) var(--my, 50%),
    rgba(244, 81, 44, 0.16),
    transparent 62%
  );
}

.sim-card:hover::after,
.report-card:hover::after,
.p-card:hover::after,
.job-item:hover::after {
  opacity: 1;
}

.report-card:hover {
  transform: rotate(0deg) translateY(-4px) scale(1.004);
}

.report-card:active {
  transform: rotate(0deg) translateY(-1px) scale(0.994);
  transition-duration: 0.08s;
}

.p-card:active {
  transform: translateY(0) scale(0.99);
  box-shadow: none;
  transition-duration: 0.08s;
}

/* 岗位格：左侧信号条展开，名称右移 */
.job-item::before {
  content: "";
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 2px;
  background: var(--signal);
  transform: scaleY(0);
  transform-origin: top center;
  transition: transform 0.22s var(--ease);
}

.job-item:hover::before,
.job-item:focus-visible::before {
  transform: scaleY(1);
}

.job-name {
  display: inline-block;
  transition: transform 0.2s var(--ease);
}

.job-item:hover .job-name {
  transform: translateX(4px);
}

.job-item:active {
  background: var(--surface-strong);
}

/* ---------- 响应式 ---------- */
@media (max-width: 1080px) {
  .hero-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 48px;
  }

  .hero-sub {
    max-width: none;
  }

  .practice-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    grid-template-areas:
      "training training"
      "recent weak";
  }

  .report-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 44px;
  }
}

@media (max-width: 760px) {
  .metrics {
    margin-inline: -16px;
    padding-inline: 16px;
  }

  .hero {
    padding-top: 8px;
    padding-bottom: 48px;
  }

  .hero-title {
    font-size: clamp(34px, 9vw, 44px);
    margin-bottom: 18px;
  }

  .hero-sub {
    font-size: 14.5px;
    margin-bottom: 22px;
  }

  .start-actions {
    gap: 10px 14px;
  }

  .start-actions .btn {
    padding-left: 18px;
    padding-right: 18px;
    font-size: 13.5px;
  }

  .start-job {
    padding: 6px 14px;
    font-size: 13px;
  }

  .sim-card {
    padding: 18px;
    border-radius: 20px;
  }

  .sim-q {
    font-size: 18px;
  }

  .sim-note {
    right: 6px;
    bottom: -20px;
    width: 164px;
    font-size: 11px;
  }

  .metrics-inner {
    justify-content: flex-start;
    gap: 8px 18px;
    padding-top: 14px;
    padding-bottom: 14px;
  }

  .sec-head {
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
    margin-bottom: 26px;
  }

  .sec-title {
    font-size: 30px;
  }

  .sec-sub {
    max-width: none;
  }

  .practice-grid {
    grid-template-columns: minmax(0, 1fr);
    grid-template-areas:
      "training"
      "recent"
      "weak";
  }

  .hero-stage {
    display: none;
  }

  .report-card {
    padding: 18px;
    transform: none;
  }

  .report-card-title {
    font-size: 18px;
  }

  .report-h3 {
    font-size: 28px;
  }

  .job-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .job-item {
    padding: 12px;
    gap: 6px;
    font-size: 13px;
  }

  .job-link {
    font-size: 9px;
  }

  .faq-q {
    padding: 16px 2px;
    font-size: 14.5px;
  }

  .faq-a {
    padding-right: 12px;
  }

  .cta {
    flex-direction: column;
    align-items: flex-start;
    padding: 28px 24px;
    border-radius: 18px;
  }
}

@media (max-width: 460px) {
  .trust {
    gap: 8px 14px;
    font-size: 12px;
  }

  .sim-q {
    font-size: 17px;
  }

  .ring {
    width: 78px;
    height: 78px;
  }

  .ring svg {
    width: 78px;
    height: 78px;
  }

  .ring-num {
    font-size: 22px;
  }

  .dim {
    grid-template-columns: 54px minmax(0, 1fr) 22px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .sim-dot,
  .wave-bar,
  .caret,
  .eyebrow-spark,
  .hero-copy > *,
  .hero-stage,
  .hero-hl::after,
  .sim-card,
  .sim-note,
  .reveal.is-in .job-item,
  .reveal.is-in .faq-item,
  .ring-draw {
    animation: none;
  }

  .ring-draw {
    stroke-dashoffset: 33.4;
  }

  .reveal.is-in .dim-track i {
    transition: none;
    width: var(--w, 0%);
  }

  .reveal {
    opacity: 1;
    transform: none;
    transition: none;
  }

  .report-card {
    transform: none;
    transition: none;
  }

  .report-card:hover,
  .report-card:active,
  .p-card:active,
  .job-item:hover .job-name {
    transform: none;
  }

  .job-item::before,
  .job-item:hover::before,
  .job-name,
  .sim-card::after,
  .report-card::after,
  .p-card::after,
  .job-item::after {
    transition: none;
  }
}
</style>

<style scoped>
.announce-stack {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 16px;
}

.announce-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 10px 14px;
  border: 1px solid var(--border);
  border-left-width: 4px;
  border-radius: 10px;
  background: var(--surface);
}

.announce-info {
  border-left-color: var(--primary);
}

.announce-warning {
  border-left-color: #d97706;
}

.announce-success {
  border-left-color: #16a34a;
}

.announce-tag {
  flex: none;
  margin-top: 1px;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--surface-soft);
  color: var(--text-soft);
  font-size: 12px;
  font-weight: 700;
}

.announce-body {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.announce-title {
  font-size: 14px;
}

.announce-text {
  color: var(--text-soft);
  font-size: 13px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.announce-close {
  flex: none;
  border: 0;
  background: transparent;
  color: var(--text-soft);
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
}

.announce-close:hover {
  color: var(--text);
}
</style>

<style scoped>
/* ================================================================
   首页改版层：编辑式纸面（Ink & Signal）
   首屏压缩约 680px；LIVE 卡改为纸质面试记录单；数据带收成一条细线；
   练习卡降圆角、去重阴影，用 1px 细线 + 左侧色条；无深色大块、无蓝紫。
   ================================================================ */

/* ---------- 首屏节奏：压缩高度 ---------- */
.hero {
  position: relative;
  isolation: isolate;
  padding: 18px 0 34px;
}

.hero::before {
  content: "";
  position: absolute;
  top: -40px;
  right: 0;
  width: min(560px, 62%);
  height: 360px;
  z-index: -1;
  background:
    radial-gradient(closest-side at 76% 62%, rgba(20, 121, 90, 0.1), transparent 70%),
    radial-gradient(closest-side at 30% 80%, rgba(244, 81, 44, 0.08), transparent 70%);
  pointer-events: none;
}

.hero-grid {
  gap: 46px;
}

.hero-title {
  margin-bottom: 16px;
  font-size: clamp(36px, 3.6vw, 52px);
}

.hero-sub {
  margin-bottom: 20px;
  font-size: 15px;
  line-height: 1.75;
}

.start {
  gap: 10px;
}

.trust {
  margin-top: 16px;
  gap: 8px 20px;
}

/* ---------- LIVE 卡：纸质面试记录单 ---------- */
.hero-stage {
  padding: 16px 14px 12px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background:
    repeating-linear-gradient(180deg, transparent 0 30px, var(--line) 30px 31px),
    var(--cream);
  box-shadow: 0 14px 30px -26px rgba(60, 46, 28, 0.5);
}

/* 记录单左侧装订孔，强化「纸质单据」的现场感 */
.hero-stage::before {
  content: "";
  position: absolute;
  top: 28px;
  bottom: 28px;
  left: 4px;
  width: 1px;
  background: var(--signal);
  opacity: 0.55;
}

.live-badge {
  top: -11px;
  right: 14px;
  padding: 4px 9px;
  border: 1px solid var(--line-strong);
  border-radius: 2px;
  background: var(--cue-red);
  color: var(--ink);
  font-size: 9px;
  letter-spacing: 0.14em;
}

.sim-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 6px 8px 2px 10px;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--ink);
  box-shadow: none;
}

.sim-top {
  padding-bottom: 8px;
  border-bottom: 1px solid var(--line);
  font-size: 11.5px;
}

.sim-live {
  color: var(--ink-2);
  font-family: var(--mono);
  letter-spacing: 0.08em;
}

.sim-dot {
  background: var(--signal);
}

.sim-timer {
  color: var(--muted);
}

.sim-question {
  padding: 2px 0 0;
  border: 0;
  border-radius: 0;
  background: transparent;
}

.sim-qtag {
  color: var(--signal-deep);
  font-size: 9.5px;
}

.sim-q {
  font-size: 19px;
  line-height: 1.6;
  color: var(--ink);
}

.wave {
  height: 22px;
  padding: 0;
}

.wave-bar {
  background: var(--jade);
  opacity: 0.55;
}

.sim-answer {
  padding: 8px 0 0;
  border-left: 2px solid var(--signal);
  border-top: 0;
}

.sim-answer p {
  color: var(--ink-2);
  font-size: 13px;
}

.caret {
  background: var(--ink);
}

.sim-pill {
  height: 24px;
  border-color: var(--line-strong);
  border-radius: 2px;
  background: transparent;
  color: var(--ink-2);
}

.sim-go {
  color: var(--jade);
}

.sim-note {
  right: -6px;
  bottom: -22px;
  border: 1px solid var(--line-strong);
  border-radius: 3px;
  background: var(--paper);
  color: var(--ink);
  box-shadow: none;
}

/* ---------- 数据带：一条细线，不做四个盒子 ---------- */
.metrics {
  border-top: 0;
  border-bottom: 0;
  background: transparent;
}

.metrics-inner {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px 26px;
  padding: 14px 2px;
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
  color: var(--muted);
  font-size: 12.5px;
}

.metrics-inner span {
  position: relative;
}

.metrics-inner b {
  color: var(--ink);
  font-weight: 700;
}

/* ---------- 练习卡：1px 细线 + 左侧色条，低圆角、无重阴影 ---------- */
.p-card {
  position: relative;
  overflow: hidden;
  padding: 20px 20px 20px 24px;
  border-radius: 4px;
  background: var(--surface);
  box-shadow: none;
}

.p-card::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: 3px;
  background: var(--p-accent, var(--jade));
}

.practice-grid .p-card:nth-child(3n + 1) {
  --p-accent: var(--jade);
}

.practice-grid .p-card:nth-child(3n + 2) {
  --p-accent: var(--signal);
}

.practice-grid .p-card:nth-child(3n + 3) {
  --p-accent: var(--amber);
}

.p-card:hover {
  border-color: var(--line-strong);
  box-shadow: none;
  transform: none;
}

/* ---------- 报告卡：暖纸面，无冷色角晕 ---------- */
.report-card {
  background: var(--cream);
  border-radius: 6px;
}
</style>

<style scoped>
/* ---------- 首屏压缩与移动端单列 ---------- */
@media (min-width: 1081px) {
  .hero {
    min-height: 0;
  }

  .hero-grid {
    align-items: start;
  }
}

@media (max-width: 760px) {
  .hero {
    padding-bottom: 40px;
  }

  /* 移动端：纸质记录单收起，避免与首屏抢高度 */
  .hero-stage {
    display: none;
  }
}
</style>

<style scoped>
/* Candidate-facing home surface. */
.landing {
  background: var(--cue-chalk);
  color: var(--cue-ink);
}

.landing .hero {
  padding: 34px 0 32px;
}

.landing .hero::before {
  display: none;
}

/* P0：去掉左侧独立绿色色块，改为整屏 chalk 底 */
.landing .hero::after {
  display: none;
}

/* P0：左右栏 58 / 42，证据卡与标题顶部对齐 */
.landing .hero-grid {
  grid-template-columns: minmax(0, 1.38fr) minmax(0, 1fr);
  gap: 66px;
  align-items: start;
}

.landing .hero-copy {
  padding-top: 0;
}

.landing .eyebrow {
  display: flex;
  align-items: center;
  gap: 9px;
  color: var(--cue-red-deep);
  font-size: 11px;
  font-weight: 650;
  letter-spacing: 0.06em;
}

.landing .eyebrow::after {
  content: "";
  width: 18px;
  height: 1px;
  background: var(--cue-red);
}

.landing .eyebrow-spark {
  display: none;
}

.landing .hero-title {
  max-width: 690px;
  margin: 22px 0 20px;
  font-family: var(--sans);
  font-size: clamp(44px, 4.7vw, 72px);
  font-weight: 900;
  letter-spacing: -0.075em;
  line-height: 1.04;
}

.landing .hero-hl {
  color: var(--signal);
}

/* P1：标题高亮由 lime 色块改为 cue-red 下划线 */
.landing .hero-hl::after {
  left: 0;
  right: 0;
  bottom: 5px;
  height: 2px;
  border-radius: 0;
  background: var(--cue-red);
  opacity: 1;
  transform: none;
  animation: none;
}

.landing .hero-sub {
  max-width: 545px;
  margin: 0;
  color: var(--text-soft);
  font-size: 16px;
  line-height: 1.8;
}

.landing .start {
  max-width: 565px;
  margin-top: 30px;
}

.landing .start-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
}

.landing .start-label {
  color: var(--cue-muted);
  font-size: 11px;
}

.landing .start-more {
  color: var(--cue-jade);
  font-size: 11px;
}

.landing .start-jobs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.landing .start-job {
  height: 34px;
  padding: 0 12px;
  border: 1px solid var(--cue-line-strong);
  border-radius: 2px;
  color: var(--cue-ink-2);
  font-size: 12px;
}

.landing .start-job:hover {
  border-color: var(--cue-ink);
}

.landing .start-job.active {
  border-color: var(--cue-ink);
  background: var(--cue-ink);
  color: var(--cue-paper);
}

.landing .start-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 20px;
  margin-top: 22px;
}

.landing .btn-signal {
  display: inline-flex;
  height: 54px;
  align-items: center;
  gap: 11px;
  padding: 0 22px;
  border-radius: 2px;
  background: var(--cue-ink);
  color: var(--cue-paper);
  font-size: 14px;
  font-weight: 650;
}

.landing .btn-signal::before {
  content: "";
  width: 7px;
  height: 7px;
  background: var(--cue-red);
}

.landing .btn-signal:hover {
  background: var(--signal-deep);
}

.landing .start-sample {
  padding-bottom: 4px;
  border-bottom: 1px solid var(--cue-red);
  color: var(--cue-ink-2);
  font-size: 13px;
}

.landing .start-meta {
  margin: 14px 0 0;
  color: var(--cue-muted);
  font-size: 11px;
}

.landing .trust {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  margin: 25px 0 0;
  padding: 0;
  color: var(--cue-muted);
  font-size: 11px;
  list-style: none;
}

.landing .trust li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.landing .trust svg {
  color: var(--cue-jade);
}

.landing .how {
  max-width: 565px;
  margin-top: 26px;
  padding-top: 13px;
  border-top: 1px solid var(--border);
}

.landing .how-head {
  color: var(--cue-muted);
  font-size: 10px;
}

.landing .how-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-top: 10px;
}

.landing .how-step {
  padding: 0 18px;
  border-left: 1px solid var(--border);
}

.landing .how-step:first-child {
  padding-left: 0;
  border-left: 0;
}

.landing .how-step b {
  display: block;
  color: var(--cue-red-deep);
  font-family: var(--mono);
  font-size: 10px;
  font-weight: 500;
}

.landing .how-step span {
  display: block;
  margin-top: 4px;
  font-size: 13px;
  font-weight: 650;
}

.landing .how-step small {
  display: block;
  margin-top: 3px;
  color: var(--cue-muted);
  font-size: 10px;
}

.landing .hero-stage {
  position: relative;
  display: block;
  min-height: 0;
  padding: 0;
  border: 0;
  background: transparent;
  box-shadow: none;
}

.landing .hero-stage::before {
  display: none;
}

.landing .live-badge {
  position: absolute;
  z-index: 2;
  top: 5px;
  right: 14px;
  padding: 5px 9px;
  border: 1px solid var(--cue-line-strong);
  border-radius: 2px;
  background: var(--cue-chalk);
  color: var(--cue-red-deep);
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.1em;
}

.landing .proof-card {
  position: relative;
  display: flex;
  min-height: 455px;
  flex-direction: column;
  padding: 23px 25px 19px;
  border: 1px solid var(--cue-line-strong);
  border-top: 4px solid var(--cue-red);
  border-radius: 1px;
  background: var(--cue-paper);
  color: var(--cue-ink);
}

.landing .proof-card::before {
  content: "";
  position: absolute;
  z-index: -1;
  top: 13px;
  right: -11px;
  bottom: -11px;
  left: 12px;
  border: 1px solid var(--border);
  background: var(--surface-soft);
}

.landing .proof-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--cue-line);
  color: var(--cue-muted);
  font-size: 10px;
}

.landing .proof-live {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--cue-red-deep);
  font-size: 12.5px;
  font-weight: 650;
}

.landing .proof-live i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--cue-red);
  box-shadow: 0 0 0 4px rgba(226, 75, 54, 0.11);
}

.landing .proof-meta {
  font-size: 9px;
}

.landing .proof-title {
  margin-top: 17px;
  font-size: 14px;
  font-weight: 650;
}

.landing .proof-score-row {
  display: flex;
  align-items: baseline;
  gap: 9px;
  margin-top: 2px;
}

.landing .proof-score {
  font-family: var(--mono);
  font-size: 94px;
  font-weight: 400;
  letter-spacing: -0.12em;
  line-height: 1;
}

.landing .proof-unit {
  color: var(--cue-muted);
  font-size: 11px;
}

.landing .proof-delta {
  margin-left: auto;
  color: var(--cue-jade);
  font-size: 10px;
}

.landing .proof-delta.down {
  color: var(--cue-red-deep);
}

.landing .proof-quote {
  display: flex;
  gap: 9px;
  margin-top: 20px;
  padding-top: 13px;
  border-top: 1px solid var(--cue-line);
}

.landing .proof-quote-mark {
  color: var(--cue-red);
  font-family: Georgia, serif;
  font-size: 27px;
  line-height: 0.8;
}

.landing .proof-quote p {
  margin: 0;
  color: var(--text-soft);
  font-family: var(--sans);
  font-size: 13px;
  line-height: 1.75;
}

.landing .proof-advice {
  margin-top: 16px;
  padding: 2px 0 2px 11px;
  border-left: 2px solid var(--cue-jade);
}

.landing .proof-advice-tag {
  display: block;
  color: var(--cue-red-deep);
  font-size: 9.5px;
  font-weight: 650;
}

.landing .proof-advice p {
  margin: 4px 0 0;
  color: var(--cue-muted);
  font-size: 11.5px;
  line-height: 1.7;
}

.landing .proof-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-top: auto;
  padding-top: 13px;
  border-top: 1px solid var(--cue-line);
  color: var(--cue-muted);
  font-size: 10px;
}

.landing .proof-go {
  color: var(--cue-jade);
  font-weight: 650;
}

.landing .sim-note {
  position: static;
  margin: 25px 0 0 23px;
  padding-left: 11px;
  border: 0;
  border-left: 2px solid var(--cue-jade);
  background: transparent;
  color: var(--cue-muted);
  font-size: 10px;
  line-height: 1.7;
  box-shadow: none;
}

.landing .metrics {
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
  background: transparent;
}

.landing .metrics-inner {
  gap: 46px;
  padding: 16px 0;
  color: var(--cue-muted);
  font-size: 11px;
}

.landing .metrics-inner b {
  color: var(--cue-ink);
  font-family: var(--mono);
  font-size: 18px;
  font-weight: 400;
}

.landing .section {
  padding-top: 44px;
}

.landing .sec-title {
  font-family: var(--sans);
  font-weight: 850;
  letter-spacing: -0.055em;
}

.landing .eyebrow {
  color: var(--cue-red-deep);
}

@media (max-width: 1080px) {
  .landing .hero-grid {
    grid-template-columns: 1fr;
    gap: 44px;
  }

  .landing .hero::after {
    width: 100%;
    height: 58%;
  }

  .landing .hero-stage {
    max-width: 620px;
  }
}

@media (max-width: 760px) {
  .landing .hero {
    padding: 22px 0 34px;
  }

  .landing .hero-title {
    font-size: clamp(32px, 9vw, 38px);
    line-height: 1.12;
  }

  .landing .hero::after {
    display: none;
  }

  .landing .hero-stage {
    display: block;
    max-width: none;
  }

  .landing .proof-card {
    min-height: 0;
  }

  .landing .proof-score {
    font-size: 76px;
  }

  .landing .metrics-inner {
    gap: 9px 20px;
    font-size: 10px;
  }

  .landing .metrics-inner b {
    font-size: 15px;
  }

  .landing .how-step {
    padding: 0 10px;
  }

  .landing .how-step span {
    font-size: 12px;
  }
}

@media (max-width: 460px) {
  .landing .start-actions {
    align-items: flex-start;
    flex-direction: column;
    gap: 14px;
  }

  .landing .trust {
    gap: 8px 15px;
  }

  .landing .hero-stage {
    margin-top: 2px;
  }

  .landing .proof-card {
    padding: 18px 17px 15px;
  }

  .landing .proof-score {
    font-size: 68px;
  }
}

/* P0：390 移动端主 CTA 吸底，指标条两列 */
@media (max-width: 640px) {
  .landing {
    padding-bottom: calc(var(--bottom-nav-h, 64px) + 96px);
  }

  .landing .start-actions {
    align-items: stretch;
  }

  /* 入场动画结束时会在 .start 上留下单位矩阵 transform，
     使 position: fixed 相对它定位；移动端取消动画以保证真正吸底。 */
  .landing .start {
    animation: none;
    transform: none;
  }

  .landing .start-actions .btn-signal {
    position: fixed;
    right: 16px;
    bottom: calc(var(--bottom-nav-h, 64px) + 12px + env(safe-area-inset-bottom, 0px));
    left: 16px;
    z-index: 40;
    justify-content: center;
  }

  .landing .start-actions .start-sample {
    align-self: flex-start;
  }

  .landing .metrics-inner {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px 18px;
  }

  /* 顶部主 CTA 已吸底，移动端不再重复展示页尾 CTA 区块。 */
  .landing .cta-section {
    display: none;
  }
}

/* P0：首页 App 化入口与移动端降堆叠 */
.home-more-row {
  display: flex;
  justify-content: center;
  margin: 18px 0 4px;
}

.landing .home-marketing {
  display: none;
}

.landing.show-more .home-marketing {
  display: block;
}

.home-more-toggle {
  min-height: 44px;
}

.sheet-lead {
  margin: 0 0 14px;
  color: var(--text-soft, #5d574d);
  font-size: 13px;
  line-height: 1.6;
}

.sheet-jobs {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.sheet-job {
  display: flex;
  min-height: 58px;
  padding: 10px 12px;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: 2px;
  border: 1px solid var(--border, #e3ddd2);
  border-radius: 14px;
  background: var(--surface, #fbf7ee);
  color: var(--text, #1d1d1f);
  text-align: left;
  cursor: pointer;
}

.sheet-job small {
  color: var(--text-soft, #8a8378);
  font-size: 11px;
}

.sheet-job.on {
  border-color: var(--signal, #c4552f);
  box-shadow: 0 0 0 2px rgba(196, 85, 47, 0.12);
}

.sheet-consent {
  display: flex;
  min-height: 44px;
  margin-top: 14px;
  align-items: center;
  gap: 8px;
  color: var(--text-soft, #5d574d);
  font-size: 12px;
}

.sheet-error {
  margin: 10px 0 0;
  color: var(--danger, #b42318);
  font-size: 12px;
}

.sheet-start {
  width: 100%;
  justify-content: center;
}

@media (max-width: 760px) {
  .home-more-row {
    display: flex;
    justify-content: center;
    margin: 18px 0 4px;
  }

  .landing .home-marketing {
    display: none;
  }

  .landing.show-more .home-marketing {
    display: block;
  }

  .landing .proof-quote,
  .landing .proof-foot,
  .landing .sim-note {
    display: none;
  }

  .landing .proof-card {
    padding: 16px 18px;
  }

  .landing .proof-score-row {
    margin-bottom: 0;
  }
}
</style>

<style scoped>
/* ==== STUDIO GRID：首页最终视觉层 ====
   深/浅主题只换语义变量，不在这里写死颜色。 */
.landing {
  background: var(--bg);
  color: var(--text);
}

.landing .hero {
  padding: clamp(32px, 5vw, 64px) 0 clamp(28px, 4vw, 48px);
}

.landing .hero-grid {
  grid-template-columns: minmax(0, 1.45fr) minmax(0, 1fr);
  gap: clamp(32px, 5vw, 64px);
}

.landing .eyebrow {
  color: var(--signal-deep);
  font-family: var(--mono);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}

.landing .eyebrow::after {
  display: none;
}

.landing .hero-title {
  max-width: 15em;
  margin: 18px 0;
  font-family: var(--sans);
  font-size: clamp(46px, 5.6vw, 84px);
  font-weight: 800;
  letter-spacing: -0.05em;
  line-height: 1.02;
}

.landing .hero-hl {
  color: var(--accent);
}

.landing .hero-hl::after {
  display: none;
}

.landing .hero-sub {
  max-width: 36em;
  color: var(--text-soft);
  font-size: 16px;
  line-height: 1.7;
}

.landing .start {
  max-width: 600px;
  margin-top: 28px;
}

.landing .start-label,
.landing .start-meta {
  color: var(--text-muted);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.1em;
}

.landing .start-more {
  color: var(--signal-deep);
}

.landing .start-more:hover {
  color: var(--accent);
}

.landing .start-job {
  height: 36px;
  border-radius: var(--r-sm);
  border-color: var(--border-strong);
  background: transparent;
  color: var(--text-soft);
  font-size: 12.5px;
}

.landing .start-job:hover {
  border-color: var(--accent);
  color: var(--text);
}

.landing .start-job.active {
  border-color: var(--accent);
  background: var(--accent);
  color: var(--on-accent);
}

.landing .btn-signal {
  height: 52px;
  padding: 0 22px;
  border-radius: var(--r-sm);
  background: var(--accent);
  color: var(--on-accent);
  font-size: 14px;
  font-weight: 650;
}

.landing .btn-signal::before {
  display: none;
}

.landing .btn-signal:hover {
  background: var(--signal-deep);
}

.landing .start-sample {
  padding-bottom: 2px;
  border-bottom: 0;
  color: var(--text-soft);
  text-decoration: underline;
  text-decoration-color: var(--border-strong);
  text-underline-offset: 4px;
}

.landing .trust {
  gap: 16px;
  color: var(--text-muted);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.08em;
}

.landing .trust svg {
  color: var(--accent);
}

.landing .how {
  border-top: 1px solid var(--border);
}

.landing .how-step {
  border-left-color: var(--border);
}

.landing .how-step b {
  color: var(--accent);
}

.landing .how-head,
.landing .how-step small {
  color: var(--text-muted);
}

.landing .hero-stage {
  align-self: start;
}

.landing .live-badge {
  top: 14px;
  right: 14px;
  padding: 5px 9px;
  border-radius: var(--r-sm);
  border-color: var(--border);
  background: var(--surface);
  color: var(--signal-deep);
  font-size: 9px;
}

.landing .proof-card {
  min-height: 0;
  padding: 24px 26px 20px;
  border: 1px solid var(--border);
  border-top: 1px solid var(--border);
  border-radius: var(--r-lg);
  background: var(--surface);
  box-shadow: none;
}

.landing .proof-card::before {
  display: none;
}

.landing .proof-head {
  padding-bottom: 12px;
  border-bottom-color: var(--border);
  color: var(--text-muted);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.12em;
}

.landing .proof-live {
  gap: 8px;
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
}

.landing .proof-live i {
  width: 7px;
  height: 7px;
  background: var(--accent);
  box-shadow: 0 0 0 4px var(--accent-soft);
}

.landing .proof-title {
  margin-top: 18px;
  color: var(--text-muted);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

.landing .proof-score {
  font-family: var(--sans);
  font-size: 96px;
  font-weight: 800;
  letter-spacing: -0.06em;
  line-height: 0.95;
}

.landing .proof-unit,
.landing .proof-delta {
  font-family: var(--mono);
  font-size: 10px;
}

.landing .proof-delta {
  color: var(--signal-deep);
}

.landing .proof-quote {
  border-top-color: var(--border);
}

.landing .proof-quote-mark {
  color: var(--accent);
  font-family: var(--sans);
}

.landing .proof-quote p {
  color: var(--text-soft);
  font-family: var(--sans);
  font-size: 13.5px;
}

.landing .proof-advice {
  border-left-color: var(--accent);
}

.landing .proof-advice-tag {
  color: var(--signal-deep);
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.landing .proof-advice p {
  color: var(--text-muted);
}

.landing .proof-foot {
  border-top-color: var(--border);
  color: var(--text-muted);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.1em;
  margin-top: 18px;
}

.landing .proof-go {
  color: var(--signal-deep);
}

.landing .sim-note {
  border-left-color: var(--accent);
  color: var(--text-muted);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.08em;
}

.landing .metrics {
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
  background: transparent;
}

.landing .metrics-inner {
  gap: 40px;
  color: var(--text-muted);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.08em;
}

.landing .metrics-inner b {
  color: var(--text);
  font-size: 20px;
  font-weight: 600;
}

.landing .section {
  padding-top: clamp(44px, 6vw, 80px);
}

.landing .sec-title {
  font-family: var(--sans);
  font-weight: 800;
  letter-spacing: -0.04em;
}

@media (max-width: 1080px) {
  .landing .hero-grid {
    grid-template-columns: 1fr;
    gap: 36px;
  }
}

@media (max-width: 760px) {
  .landing .hero {
    padding: 20px 0 30px;
  }

  .landing .hero-title {
    font-size: clamp(36px, 10vw, 44px);
    line-height: 1.06;
    letter-spacing: -0.04em;
  }

  .landing .proof-card {
    min-height: 0;
    padding: 20px;
  }

  .landing .proof-score {
    font-size: 76px;
  }

  .landing .btn-signal {
    width: 100%;
  }

  .landing .start-actions {
    gap: 14px;
  }
}

/* ==== 去模板：三段式“怎么练”压成一行文字，指标条去掉装饰性圆点 ==== */
.landing .how-row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-top: 8px;
}

.landing .how-step + .how-step::before {
  content: "·";
  margin-right: 10px;
  color: var(--text-muted);
}

.landing .how-step {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 0;
  border: 0;
}

.landing .how-step b {
  display: inline;
  width: auto;
  height: auto;
  padding: 0;
  background: none;
  color: var(--signal-deep);
  font-size: 10px;
}

.landing .how-step span {
  display: inline;
  margin: 0;
  font-size: 12.5px;
}

.landing .how-step small {
  display: inline;
  margin: 0;
  font-size: 11px;
}

.landing .report-preview .eyebrow {
  color: var(--signal-deep);
}

/* 岗位与 FAQ 不再用“小标签 + 大标题”的模板头，标题降一级 */
.landing .sec-title-sm {
  font-size: clamp(21px, 2vw, 26px);
  font-weight: 700;
  letter-spacing: -0.03em;
}

/* FAQ：左问题右答案的静态两栏，不再用折叠面板 */
.landing .faq-list {
  margin-top: 18px;
  border-top: 1px solid var(--border);
}

.landing .faq-item {
  display: grid;
  grid-template-columns: minmax(0, 0.42fr) minmax(0, 0.58fr);
  gap: 28px;
  padding: 22px 0;
  border-bottom: 1px solid var(--border);
  background: transparent;
}

.landing .faq-q {
  display: block;
  padding: 0;
  font-size: 15px;
  font-weight: 650;
  line-height: 1.6;
  cursor: default;
}

.landing .faq-a {
  max-width: none;
  margin: 0;
  padding: 0;
  color: var(--text-muted);
  font-size: 13.5px;
  line-height: 1.8;
}

/* 报告样例改成不等宽两栏，避免“左右各一半”的模板感 */
@media (min-width: 1081px) {
  .landing .report-grid {
    grid-template-columns: minmax(0, 0.92fr) minmax(0, 1.08fr);
    gap: clamp(36px, 5vw, 68px);
    align-items: start;
  }
}

@media (max-width: 760px) {
  .landing .faq-item {
    grid-template-columns: 1fr;
    gap: 8px;
    padding: 18px 0;
  }
}

/* 移动端主 CTA 回到文档流，避免悬浮按钮压住正文 */
@media (max-width: 640px) {
  .landing .start-actions .btn-signal {
    position: static;
  }

  .landing {
    padding-bottom: calc(var(--bottom-nav-h, 64px) + 24px);
  }
}

/* 报告预览：焦糖环 + 墨蓝维度条 + 赭金总评 */
.landing .ring-draw {
  stroke: var(--accent);
}

.landing .dim-track i {
  background: var(--accent-2);
}

.landing .verdict .label {
  color: var(--accent-3);
}

.landing .job-item .job-link {
  color: var(--accent-2);
}

.landing .faq-plus {
  color: var(--accent-3);
}

.practice-grid .p-card:nth-child(3n + 1) {
  --p-accent: var(--accent);
}

.practice-grid .p-card:nth-child(3n + 2) {
  --p-accent: var(--accent-2);
}

.practice-grid .p-card:nth-child(3n + 3) {
  --p-accent: var(--accent-3);
}

/* 例牌标签移到卡片上沿，避免压住 READ ONLY */
.landing .live-badge {
  top: -12px;
  right: 20px;
}

/* 卡片内部再分两层色：引号用墨蓝，建议条用赭金 */
.landing .proof-quote-mark {
  color: var(--accent-2);
}

.landing .proof-advice {
  border-left-color: var(--accent-3);
}

/* 页尾 CTA：浅底暖调面板，不用大面积深色块，靠焦糖色带出重音 */
.landing .cta-section .cta.cta {
  --navy: var(--surface);
  --navy-2: var(--surface-soft);
  border: 1px solid var(--border);
  border-radius: var(--r-lg);
  background:
    linear-gradient(120deg, var(--accent-soft), transparent 58%),
    var(--surface);
  color: var(--text);
  box-shadow: none;
}

.landing .cta-section .cta .cta-title {
  color: var(--text);
  font-family: var(--sans);
  font-weight: 800;
  letter-spacing: -0.04em;
}

.landing .cta-section .cta.cta .cta-sub {
  color: var(--text-soft);
}

.landing .cta-section .cta.cta .cta-ghost {
  border-color: var(--border-strong);
  background: transparent;
  color: var(--text);
}

.landing .cta-section .cta.cta .cta-ghost:hover:not(:disabled) {
  border-color: var(--text);
  background: var(--surface-soft);
  color: var(--text);
}

.landing .cta-section .cta .btn-signal {
  background: var(--accent);
  color: var(--on-accent);
}

.landing .cta-section .cta .btn-signal:hover {
  background: var(--signal-deep);
}

/* 报告样例是一张“纸”：固定纸面色与墨色，深色主题下不跟着反转，
   否则卡底和文字都会解析成同一种浅色，内容看不见。 */
.landing .report-card {
  --cream: #F7F4EC;
  --ink: #0E0E0C;
  --ink-2: #3A3833;
  --muted: #5F5A50;
  --line: rgba(14, 14, 12, 0.14);
  --line-strong: rgba(14, 14, 12, 0.28);
  --signal: #A04E22;
  --signal-deep: #83391A;
  --accent-3: #8A6A1F;
  background: #F7F4EC;
  color: #0E0E0C;
}

/* 延迟挂载哨兵：零高度，不参与布局，只用于 IntersectionObserver 观察。 */
.defer-sentinel {
  display: block;
  height: 0;
  overflow: hidden;
}

/* ==== V1/V6 报告样例卡：随体系走白纸 / 深面，不再固定暖米色 ==== */
.landing .report-card {
  --cream: #FFFFFF;
  --ink: #1F2430;
  --ink-2: #4B5563;
  --muted: #8A93A3;
  --line: #E6EAF0;
  --line-strong: #D3DBE8;
  --signal: #3A5BA0;
  --signal-deep: #2C4780;
  --accent-3: #B07A2E;
  background: #FFFFFF;
  color: #1F2430;
}

:root[data-theme="dark"] .landing .report-card {
  --cream: #232B3B;
  --ink: #E8EBF2;
  --ink-2: #C3CAD8;
  --muted: #8B94A6;
  --line: rgba(232, 235, 242, 0.12);
  --line-strong: rgba(232, 235, 242, 0.22);
  --signal: #8FA6D8;
  --signal-deep: #A9BCE4;
  --accent-3: #D9B678;
  background: #232B3B;
  color: #E8EBF2;
}

/* ==== V3 桌面：首屏按 7:5 分栏，正文更宽、示例卡更收敛 ==== */
@media (min-width: 761px) {
  .landing .hero-grid {
    grid-template-columns: minmax(0, 1.17fr) minmax(0, 0.83fr);
    gap: clamp(40px, 4.4vw, 64px);
  }

  .landing .hero-title {
    max-width: 620px;
  }

  .landing .hero-sub {
    max-width: 600px;
  }
}

/* ==== M2 移动端：岗位 chips 横滑 + 次操作两列 ====
   只改排版，不动按钮数量、文案与事件。 */
@media (max-width: 768px) {
  /* 指标条不再向两侧出血，交给容器留白，避免与 16px 页面留白不一致导致溢出 */
  .landing .metrics {
    margin-inline: 0;
    padding-inline: 0;
  }

  .landing .start-jobs {
    flex-wrap: nowrap;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    scroll-snap-type: x proximity;
    padding: 2px 0;
  }

  .landing .start-jobs::-webkit-scrollbar {
    display: none;
  }

  .landing .start-job {
    flex: 0 0 auto;
    min-height: 40px;
    scroll-snap-align: start;
  }

  /* 主 CTA 单独占一行；两个文字入口并排两列 */
  .landing .start-actions {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px 12px;
    align-items: stretch;
  }

  .landing .start-actions .btn-signal {
    grid-column: 1 / -1;
  }

  .landing .start-actions .start-sample {
    display: inline-flex;
    min-height: 44px;
    align-items: center;
    justify-content: center;
    padding: 0 6px;
    border: 1px solid var(--line-strong);
    border-radius: 10px;
    text-align: center;
    text-decoration: none;
  }
}

@media (max-width: 360px) {
  .landing .start-actions {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
