<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  createNextRound,
  createShare,
  downloadReportPdf,
  fetchRecordingBlob,
  finishInterview,
  getInterview,
  getInterviewRounds,
  getReport,
  getReportStatus,
  getWeeklyReport,
  listServerRecordings,
  listWrongQuestions,
  markTrainingDone,
  regenerateReport,
  revokeShare,
  submitQuestionFeedback,
  submitReportFeedback,
  uploadRecording,
} from "@/api/index.js";
import { getRecording, listRecordings, MAX_RECORDING_SIZE } from "@/utils/recordings.js";
import { DIMENSION_NAMES, HIRE_VERDICTS } from "@/utils/labels.js";
import { clamp, formatDate } from "@/utils/format.js";
import ProductLogo from "@/components/ProductLogo.vue";
import { SAMPLE_REPORT } from "@/fixtures/sampleReport.js";
import { SAMPLE_REPORT_EN } from "@/fixtures/sampleReportEn.js";
import { localeState, t } from "@/i18n/index.js";
import { track } from "@/utils/track.js";
import { toSvg } from "@/vendor/qrcode.js";
import { useUiStore } from "@/stores/ui.js";
import { useAuthStore } from "@/stores/auth.js";
import { useNotice } from "@/composables/ui.js";
import ReportScoreRing from "@/components/report/ScoreRing.vue";
import AigcBadge from "@/components/AigcBadge.vue";
import AlertBox from "@/components/ui/AlertBox.vue";

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const ui = useUiStore();
const { notice, show, clear, showError } = useNotice();

const id = computed(() => route.params.id || "");
const isSample = computed(() => route.meta.sample === true || id.value === "sample");
const isQuick = computed(() => route.query.mode === "quick");
const quickExpanded = ref(true);
const advancedOpen = ref(false);
let feedbackTracked = false;

/* 页面阶段：loading / generating / failed / notready / ready / error / missing */
const phase = ref("loading");
const status = ref(null);
const notReadyMessage = ref("");
const errorMessage = ref("");
const report = ref(null);
const interview = ref(null);
const interviewError = ref("");
const recordingIndexes = ref(new Set());

/* ---------------- 多轮面试 ---------------- */
const roundInfo = ref(null);
const roundBusy = ref(false);
const roundCurrent = computed(() => {
  if (!roundInfo.value || !Array.isArray(roundInfo.value.items)) return null;
  return roundInfo.value.items.find((item) => item.id === Number(id.value)) || null;
});
const hasNextRound = computed(
  () =>
    Boolean(roundInfo.value && roundInfo.value.total > 1 && roundCurrent.value) &&
    roundCurrent.value.round_index < roundInfo.value.total,
);
const nextRoundLabel = computed(() => {
  if (!hasNextRound.value) return "";
  return roundInfo.value.items[roundCurrent.value.round_index]?.round_label || "";
});
function roundLabelText(label) {
  if (!isEnglishReport.value) return label || "";
  const map = {
    "HR 面": "HR round",
    业务面: "Hiring manager round",
    终面: "Final round",
  };
  return map[label] || label || "";
}
async function loadRounds() {
  if (isSample.value || !id.value) return;
  try {
    roundInfo.value = await getInterviewRounds(id.value);
  } catch (_error) {
    roundInfo.value = null;
  }
}
async function startNextRound() {
  if (roundBusy.value || !hasNextRound.value) return;
  roundBusy.value = true;
  try {
    const created = await createNextRound(id.value);
    const nextId = created.interview_id || (created.interview && created.interview.id);
    if (nextId) router.push(`/prepare/${nextId}`);
  } catch (error) {
    showError(error);
  } finally {
    roundBusy.value = false;
  }
}

/* 同一时刻只放行一个会改写本场数据的操作 */
const reportBusy = ref(false);
function beginAction() {
  if (reportBusy.value) {
    show("上一步还没完成，稍等一下。", "warning");
    return false;
  }
  reportBusy.value = true;
  return true;
}
function endAction() {
  reportBusy.value = false;
}

/* generating 进度轮询 + 回放 object URL 清理 */
let pollTimer = null;
function clearPoll() {
  if (pollTimer !== null) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
}
const objectUrls = [];
function revokeAllUrls() {
  objectUrls.forEach((url) => {
    try {
      URL.revokeObjectURL(url);
    } catch (_error) {
      // 已失效的 URL 忽略
    }
  });
  objectUrls.length = 0;
}
let dwellStart = 0;
onUnmounted(() => {
  clearPoll();
  revokeAllUrls();
  if (isQuick.value && dwellStart) {
    track("report_dwell", { seconds: Math.max(0, Math.round((Date.now() - dwellStart) / 1000)) });
  }
});

function progressOf(st) {
  return clamp(Math.round(Number(st && st.progress) || 0), 0, 100);
}
function progressText(st) {
  const progress = progressOf(st);
  const estimated =
    st && st.estimated_seconds !== null && st.estimated_seconds !== undefined
      ? `预计还需约 ${Math.max(1, Math.round(Number(st.estimated_seconds) || 0))} 秒`
      : "正在生成，请稍候…";
  const stage = st && st.stage ? `${st.stage} · ` : "";
  return `${stage}${progress}% · ${estimated}`;
}

/* 录像补传：面试时断网漏传的题，进报告页按本地副本补一次 */
async function backfillRecordings(localRecords, serverItems) {
  if (!navigator.onLine) return;
  const serverIndexes = new Set(serverItems.map((record) => Number(record && record.question_index)));
  const missing = localRecords.filter((record) => {
    const index = Number(record && record.questionIndex);
    return (
      Number.isInteger(index) &&
      !serverIndexes.has(index) &&
      record.blob &&
      record.blob.size > 0 &&
      record.blob.size <= MAX_RECORDING_SIZE
    );
  });
  // 逐题串行，弱网下不并发抢带宽；失败静默，下次进报告页再补
  for (const record of missing) {
    await uploadRecording(
      id.value,
      Number(record.questionIndex),
      record.blob,
      record.mime || "video/webm",
      { duration: record.duration, transcript: record.transcript },
    ).catch(() => {});
  }
}

function startGenerating(st) {
  phase.value = "generating";
  status.value = st;
  clearPoll();
  pollTimer = setTimeout(async () => {
    let next = null;
    try {
      next = await getReportStatus(id.value);
    } catch (_error) {
      next = null;
    }
    if (next && next.status === "ready") {
      clearPoll();
      load();
      return;
    }
    if (next && next.status === "failed") {
      clearPoll();
      phase.value = "failed";
      status.value = next;
      return;
    }
    // generating 或接口异常：保持进度展示并继续每 3 秒轮询
    startGenerating(next || st);
  }, 3000);
}

const planGroups = ref([]);
const feedbackItems = ref([]);

async function load() {
  clearPoll();
  revokeAllUrls();
  replayOpen.value = new Set();
  for (const key of Object.keys(replayData)) delete replayData[key];
  shareOpen.value = false;
  shareData.value = null;
  shareQrSvg.value = "";
  shareFullUrl.value = "";
  questionFeedbackDone.value = new Set();
  questionFeedbackBusy.value = new Set();

  // 示例报告为只读样例：直接使用内置数据，不触发任何 /api/interviews/* 请求。
  if (isSample.value) {
    const sample = JSON.parse(
      JSON.stringify(localeState.locale === "en" ? SAMPLE_REPORT_EN : SAMPLE_REPORT),
    );
    report.value = sample;
    planGroups.value = JSON.parse(JSON.stringify(sample.training_plan || []));
    feedbackItems.value = [];
    interview.value = {
      job_title: sample.job_title,
      created_at: sample.created_at,
      finished_at: sample.finished_at,
      mode: sample.mode,
      questions: sample.questions,
    };
    interviewError.value = "";
    recordingIndexes.value = new Set();
    phase.value = "ready";
    return;
  }

  if (!id.value) {
    phase.value = "missing";
    return;
  }
  phase.value = "loading";
  interviewError.value = "";
  recordingIndexes.value = new Set();

  // 先查询报告生成状态：generating 展示进度并轮询，failed 提供重新生成
  try {
    const st = await getReportStatus(id.value);
    if (st && st.status === "generating") {
      startGenerating(st);
      return;
    }
    if (st && st.status === "failed") {
      phase.value = "failed";
      status.value = st;
      return;
    }
  } catch (_error) {
    // 状态接口不可用时按原逻辑直接拉取报告
  }

  let rep;
  try {
    rep = await getReport(id.value);
  } catch (error) {
    if (error.status === 404) {
      phase.value = "notready";
      notReadyMessage.value = error.message || "";
      return;
    }
    phase.value = "error";
    errorMessage.value = error.message || "报告加载失败";
    return;
  }

  // 报告接口在生成中也可能返回 {status:"generating"}，此时切换到进度视图
  if (rep && rep.status === "generating") {
    startGenerating(rep);
    return;
  }
  if (rep && rep.status === "failed") {
    phase.value = "failed";
    status.value = rep;
    return;
  }

  report.value = rep;
  planGroups.value = JSON.parse(JSON.stringify(rep.training_plan || []));
  feedbackItems.value = Array.isArray(rep.feedback) ? rep.feedback : [];

  try {
    interview.value = await getInterview(id.value);
  } catch (error) {
    interviewError.value = error.message || "问答明细加载失败";
    interview.value = null;
  }

  // 合并本地 + 服务端录像索引；服务端列表确实取到时才补传
  try {
    const [local, server] = await Promise.all([
      listRecordings(id.value).catch(() => []),
      listServerRecordings(id.value).catch(() => null),
    ]);
    const localRecords = Array.isArray(local) ? local : [];
    const serverItems = (server && server.items) || [];
    const indexes = [
      ...localRecords.map((record) => Number(record && record.questionIndex)),
      ...serverItems.map((record) => Number(record && record.question_index)),
    ].filter((index) => Number.isInteger(index));
    recordingIndexes.value = new Set(indexes);
    if (server) {
      backfillRecordings(localRecords, serverItems);
    }
  } catch (_error) {
    recordingIndexes.value = new Set();
  }

  phase.value = "ready";
}

watch(id, () => {
  load();
  loadRounds();
});
// 示例报告是本地固定数据，切换语言时直接换一份样例。
watch(
  () => localeState.locale,
  () => {
    if (isSample.value) load();
  },
);
onMounted(() => {
  if (isSample.value) track("sample_report_view", { page: "report_sample" });
  if (isQuick.value) dwellStart = Date.now();
  load();
  loadRounds();
  loadNextEntries();
  window.addEventListener("scroll", onReportScroll, { passive: true });
  syncActiveSection();
});

onUnmounted(() => {
  window.removeEventListener("scroll", onReportScroll);
  if (activeFrame) window.cancelAnimationFrame(activeFrame);
});

/* ---------------- 下一步：分数段分流与快捷入口 ---------------- */
const scoreBand = computed(() => {
  const score = totalScore.value;
  if (score >= 80) return "high";
  if (score >= 60) return "mid";
  return "low";
});
const wrongOpen = ref(null);
const weeklyCount = ref(null);

async function loadNextEntries() {
  if (isSample.value || !auth.isLoggedIn) return;
  try {
    const data = await listWrongQuestions({ status: "open", page_size: 1 });
    wrongOpen.value = Number(data && data.total) || 0;
  } catch (_error) {
    wrongOpen.value = null;
  }
  try {
    const data = await getWeeklyReport();
    weeklyCount.value = Number(data && data.current && data.current.interviews) || 0;
  } catch (_error) {
    weeklyCount.value = null;
  }
}

function onNextAction(action) {
  track("next_action_click", { source: `${scoreBand.value}_${action}`, job: jobTitle.value });
}
function onLowPrimary() {
  scrollToTraining();
  onNextAction("training");
}
function onWrongClick() {
  onNextAction("wrong");
  track("entry_click", { source: "report_wrong" });
}
function onWeeklyClick() {
  onNextAction("weekly");
  track("entry_click", { source: "report_weekly" });
}

/* ---------------- 派生数据 ---------------- */
const EN_VERDICTS = { strong_hire: "Strong hire", hire: "Hire", hold: "Hold", no_hire: "No hire" };
const isEnglishReport = computed(() =>
  ["en", "bilingual"].includes(
    String(
      (report.value && report.value.language) ||
        (interview.value && interview.value.language) ||
        "zh",
    ),
  ),
);
/** 报告维度名：优先用后端下发的语言化标签，老数据回退本地词表。 */
function dimensionName(key) {
  const labels = (report.value && report.value.dimension_labels) || {};
  return labels[key] || DIMENSION_NAMES[key] || key;
}
const verdict = computed(() => {
  const key = (report.value && report.value.hire_verdict) || "";
  const item = HIRE_VERDICTS[key] || { label: key || "未知", tone: "hold" };
  if (isEnglishReport.value) {
    return { ...item, label: EN_VERDICTS[key] || item.label };
  }
  return item;
});
const totalScore = computed(() => Math.round(Number(report.value && report.value.total_score) || 0));
const total = computed(() => Number(report.value && report.value.question_total) || 0);
const answered = computed(() => Number(report.value && report.value.answered_count) || 0);
const jobTitle = computed(() => (interview.value && interview.value.job_title) || "面试报告");
const retryHref = computed(() => ({ path: "/prepare", query: { quick: "1", job: jobTitle.value } }));
const fullSetupHref = computed(() => ({ path: "/start", query: { job: jobTitle.value } }));

/** 报告复练：新开一场极速面试，与单题重答 interview_retry 语义区分。 */
function onRetryFromReport() {
  const nid = Number(id.value);
  track("retry_from_report", { job: jobTitle.value }, Number.isFinite(nid) && nid ? { interviewId: nid } : {});
}
const questions = computed(() => (interview.value && Array.isArray(interview.value.questions)) ? interview.value.questions : []);
const durationText = computed(() => {
  const startedAt = interview.value && interview.value.created_at ? new Date(interview.value.created_at) : null;
  const finishedAt = interview.value && interview.value.finished_at ? new Date(interview.value.finished_at) : null;
  if (!startedAt || !finishedAt || Number.isNaN(startedAt.getTime()) || Number.isNaN(finishedAt.getTime())) return "—";
  const seconds = Math.max(0, Math.round((finishedAt.getTime() - startedAt.getTime()) / 1000));
  return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
});
const references = computed(() => (report.value && report.value.references) || {});
const coverage = computed(() =>
  report.value && Array.isArray(report.value.coverage) ? report.value.coverage : [],
);
const coverageOk = computed(() => !report.value || report.value.coverage_ok !== false);
const regen = computed(() => (report.value && report.value.regenerate) || {});

function engineLabel(engine) {
  if (engine === "llm") {
    return isEnglishReport.value ? "LLM generated" : "LLM 生成";
  }
  if (engine === "mock") {
    return isEnglishReport.value ? "Mock engine" : "模拟引擎";
  }
  return isEnglishReport.value ? "Rules engine" : "规则引擎";
}

const engineDetail = computed(() => {
  const label = engineLabel(report.value && report.value.engine);
  const model = (report.value && report.value.engine_model) || "";
  if (!model || model === label) return label;
  return isEnglishReport.value ? model : `${label}（${model}）`;
});

const DIMENSION_EN = {
  professional: "EXPERTISE",
  logic: "LOGIC",
  expression: "EXPRESSION",
  job_match: "JOB MATCH",
  adaptability: "ADAPTABILITY",
  professionalism: "PROFESSIONALISM",
};
function scoreEntries() {
  const scores = report.value && report.value.dimension_scores && typeof report.value.dimension_scores === "object"
    ? report.value.dimension_scores
    : {};
  return Object.keys(DIMENSION_NAMES)
    .filter((key) => scores[key] !== null && scores[key] !== undefined && Number.isFinite(Number(scores[key])))
    .map((key) => [key, scores[key]]);
}
const dimensionCards = computed(() => {
  const entries = scoreEntries();
  const source = entries.length ? entries : Object.keys(DIMENSION_NAMES).map((key) => [key, 0]);
  return source.map(([key, raw]) => {
    const value = Math.round(Number(raw) || 0);
    return {
      key,
      label: dimensionName(key),
      en: DIMENSION_EN[key] || String(key).replace(/_/g, " ").toUpperCase(),
      value,
      width: clamp(value, 0, 100),
    };
  });
});
const radarDimensions = computed(() =>
  scoreEntries().map(([key, raw]) => ({
    key,
    label: dimensionName(key),
    value: Math.round(Number(raw) || 0),
  })),
);

const topEvidence = computed(() => {
  const result = [];
  for (const question of questions.value) {
    const items = improvementItemsOf(question.feedback);
    for (const item of items) {
      const quote = String(item.evidence || question.answer_text || "").trim();
      if (!quote) continue;
      result.push({
        idx: question.idx,
        question: question.text,
        advice: item.text,
        quote: quote.length > 180 ? `${quote.slice(0, 180)}…` : quote,
        timeMs: item.time_ms,
        fallback: !item.evidence,
      });
      if (result.length >= 3) return result;
    }
  }
  return result;
});
const isLowScore = (value) => Number(value) < 65;

const modeText = computed(() => {
  if (isQuick.value) return "快速体验";
  const modeLabel = (interview.value && interview.value.mode_label) || (report.value && report.value.mode_label);
  if (modeLabel) return modeLabel;
  const mode = interview.value && interview.value.mode;
  return mode === "stress" ? "压力面试" : "标准面试";
});
const jobLevel = computed(() => {
  const rep = report.value || {};
  const extra = rep.extra && typeof rep.extra === "object" ? rep.extra : {};
  return rep.job_level || rep.level || extra.job_level || "";
});
const scoreDelta = computed(() => {
  const rep = report.value || {};
  const extra = rep.extra && typeof rep.extra === "object" ? rep.extra : {};
  const raw = rep.score_delta !== undefined ? rep.score_delta : extra.score_delta;
  const value = Number(raw);
  return raw === null || raw === undefined || !Number.isFinite(value) ? null : value;
});
const headlineSummary = computed(() => {
  const rep = report.value || {};
  const firstStrength = listOf(rep.strengths)[0];
  const firstWeakness = listOf(rep.weaknesses)[0];
  if (firstStrength && firstWeakness) return `${firstStrength}；下一场重点：${firstWeakness}。`;
  return firstStrength || firstWeakness || suggestionList(rep.suggestions)[0] || "";
});
/* P0：三条诊断放在分数右侧，不另起一行 */
const diagnostics = computed(() => {
  const rep = report.value || {};
  const strengths = listOf(rep.strengths);
  const weaknesses = listOf(rep.weaknesses);
  const suggestions = suggestionList(rep.suggestions);
  return [
    { k: "最有把握", v: strengths[0] || "暂无记录" },
    { k: "最该改", v: weaknesses[0] || suggestions[0] || "暂无记录" },
    { k: "下一场先练", v: suggestions[0] || "先给结论，再补三个数" },
  ];
});
const overallFeedback = computed(() => {
  const rep = report.value || {};
  if (rep.summary) return rep.summary;
  const parts = [];
  const strengths = listOf(rep.strengths);
  const weaknesses = listOf(rep.weaknesses);
  const suggestions = suggestionList(rep.suggestions);
  if (isEnglishReport.value) {
    if (strengths.length) parts.push(`What went well: ${strengths.join("; ")}.`);
    if (weaknesses.length) parts.push(`What to improve: ${weaknesses.join("; ")}.`);
    if (suggestions.length) parts.push(`Next priority: ${suggestions[0]}.`);
    return parts.join(" ");
  }
  if (strengths.length) parts.push(`做得好的地方：${strengths.join("；")}。`);
  if (weaknesses.length) parts.push(`需要补的地方：${weaknesses.join("；")}。`);
  if (suggestions.length) parts.push(`下一场优先改：${suggestions[0]}。`);
  return parts.join("");
});
const focusItems = computed(() => {
  const fromPlan = trainingGroups.value.map((group) => group.knowledge_point).filter(Boolean);
  if (fromPlan.length) return [...new Set(fromPlan)].slice(0, 3);
  const fromKnowledge = knowledgeRows.value.map((item) => item.name).filter(Boolean);
  if (fromKnowledge.length) return fromKnowledge.slice(0, 3);
  return suggestionList(report.value && report.value.suggestions).slice(0, 3);
});
function scrollToTraining() {
  const target = document.getElementById(trainingGroups.value.length ? "training-plan-card" : "qa-detail-list");
  if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
}
/** 报告分段导航：总览 / 逐题 / 训练 / 成长，移动端减少从头翻到底。 */
function scrollToReportSection(id) {
  const target = document.getElementById(id);
  if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
}

/* 分段导航的当前项跟随滚动更新，避免 sticky 条像悬空悬浮物 */
const reportSections = [
  { id: "report-overview", label: "总览" },
  { id: "report-questions", label: "逐题" },
  { id: "training-plan-card", label: "训练" },
  { id: "report-next", label: "成长" },
];
const activeSection = ref("report-overview");
let activeFrame = 0;

function syncActiveSection() {
  activeFrame = 0;
  const threshold = 72;
  let current = reportSections[0].id;
  reportSections.forEach((item) => {
    const el = document.getElementById(item.id);
    if (el && el.getBoundingClientRect().top <= threshold) current = item.id;
  });
  if (activeSection.value !== current) activeSection.value = current;
}

function onReportScroll() {
  if (activeFrame) return;
  activeFrame = window.requestAnimationFrame(syncActiveSection);
}
function rewriteText(question) {
  const reference = references.value[String(question.idx)];
  if (reference && reference.star && reference.star.action) return reference.star.action;
  const items = improvementItemsOf(question.feedback);
  if (items.length) return items[0].text;
  if (question.feedback && question.feedback.summary) return question.feedback.summary;
  return "先给结论，再举一个具体例子，最后补结果。";
}

const jobMatch = computed(() => (report.value && report.value.job_match && typeof report.value.job_match === "object") ? report.value.job_match : {});
const jobMatchCoverage = computed(() => (Array.isArray(jobMatch.value.coverage) ? jobMatch.value.coverage : []));
const jobMatchGaps = computed(() => (Array.isArray(jobMatch.value.gaps) ? jobMatch.value.gaps : []));

const ENV_EVENT_LABELS = {
  back_switch: "切后台",
  face_missing: "离开画面",
  multi_person: "检测到多人",
};
const envEventRows = computed(() => {
  const counts = (report.value && report.value.env_events) || {};
  return Object.keys(ENV_EVENT_LABELS)
    .map((key) => ({ key, label: ENV_EVENT_LABELS[key], count: Number(counts[key]) || 0 }))
    .filter((row) => row.count > 0);
});

const difficultyChangeItems = computed(() => {
  const list = Array.isArray(report.value && report.value.difficulty_changes) ? report.value.difficulty_changes : [];
  return list.filter(Boolean).map((item) => {
    const afterIdx = Number(item.after_idx) || 0;
    const from = String(item.from || "");
    const to = String(item.to || "");
    const score = Number(item.reason);
    const scoreText = Number.isFinite(score) ? `（得分 ${score}）` : "";
    return `第 ${Math.max(0, afterIdx - 1)}→${afterIdx} 题难度 ${from}→${to}${scoreText}`;
  });
});

const knowledgeRows = computed(() => {
  const list = Array.isArray(report.value && report.value.knowledge_points) ? report.value.knowledge_points : [];
  return list
    .filter(Boolean)
    .slice(0, 8)
    .map((item) => ({
      name: item.name,
      score: Math.round(Number(item.score) || 0),
      level: item.level,
      count: item.count,
    }));
});

const delivery = computed(() => {
  const value = report.value && report.value.delivery;
  return value && typeof value === "object" ? value : null;
});

const dualAssessment = computed(() => {
  const value = report.value && report.value.dual_assessment;
  return value && value.enabled ? value : null;
});

const deliveryPace = computed(() => {
  const rate = Number(delivery.value && delivery.value.avg_chars_per_minute);
  if (!Number.isFinite(rate) || rate <= 0) return "样本不足";
  if (rate < 180) return "偏慢";
  if (rate > 320) return "偏快";
  return "合适";
});

const deliveryPause = computed(() => {
  const seconds = Number(delivery.value && delivery.value.total_pause_seconds);
  return Number.isFinite(seconds) ? Math.round(seconds) : 0;
});

const errorPatterns = computed(() => {
  const list = Array.isArray(report.value && report.value.error_patterns) ? report.value.error_patterns : [];
  return list
    .filter((item) => item && item.name)
    .slice(0, 6)
    .map((item) => ({
      name: item.name,
      count: Math.round(Number(item.count) || 0),
      quote: String(item.quote || ""),
    }));
});

const trainingGroups = computed(() =>
  Array.isArray(planGroups.value) ? planGroups.value.filter((group) => group && Array.isArray(group.days) && group.days.length) : [],
);
function trainingGroupMeta(group) {
  const days = group.days;
  const doneCount = days.filter((day) => Number(day.status) === 2).length;
  const allDone = doneCount >= days.length;
  const undone = days.filter((day) => Number(day.status) !== 2);
  const next = undone.find((day) => day.is_due) || null;
  const locked = undone.length && !next ? undone[0] : null;
  return { doneCount, allDone, next, locked, total: days.length };
}

function listOf(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}
function suggestionList(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}
const quickSuggestions = computed(() => suggestionList(report.value && report.value.suggestions).slice(0, 3));
const agentTrace = computed(() => {
  const items = report.value && report.value.agent_trace;
  return Array.isArray(items) ? items : [];
});
function onFeedbackOpen() {
  if (feedbackTracked) return;
  feedbackTracked = true;
  track("feedback_open");
}
function improvementItemsOf(feedback) {
  return Array.isArray(feedback && feedback.improvement_items)
    ? feedback.improvement_items.filter((item) => item && item.text)
    : [];
}
function retakeHistoryOf(question) {
  return Array.isArray(question && question.retake_history)
    ? question.retake_history.filter((item) => item && item.attempt)
    : [];
}
function firstImprovement(feedback) {
  const items = improvementItemsOf(feedback);
  return items.length ? items[0].text : "";
}
function hasFollowUp(followUp) {
  return Boolean(followUp && (followUp.text || followUp.answer));
}

const firstRecording = computed(() => [...recordingIndexes.value].sort((a, b) => a - b)[0]);
const hasReplayHint = computed(() => recordingIndexes.value.size > 0 && !interviewError.value);

/* ---------------- 逐题回放 ---------------- */
const replayOpen = ref(new Set());
const replayData = reactive({});
const videoRefs = reactive({});
function setVideoRef(idx, el) {
  if (el) videoRefs[idx] = el;
  else delete videoRefs[idx];
}
function formatClock(ms) {
  const total = Math.max(0, Math.round(Number(ms) / 1000));
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}
async function jumpToEvidence(idx, timeMs) {
  idx = Number(idx);
  const detail = detailRefs[idx];
  if (detail) detail.open = true;
  if (!replayOpen.value.has(idx)) await toggleReplay(idx);
  await nextTick();
  const video = videoRefs[idx];
  if (video) {
    const seek = () => {
      try {
        video.currentTime = Math.max(0, Number(timeMs) || 0) / 1000;
        video.play().catch(() => {});
      } catch (_error) {
        // 元数据未就绪时忽略，浏览器会在 loadedmetadata 后再试。
      }
    };
    if (video.readyState >= 1) seek();
    else video.addEventListener("loadedmetadata", seek, { once: true });
  }
  if (detail) detail.scrollIntoView({ behavior: "smooth", block: "center" });
}
const detailRefs = {};
function setDetailRef(idx) {
  return (el) => {
    if (el) detailRefs[idx] = el;
  };
}
async function toggleReplay(idx) {
  idx = Number(idx);
  if (replayOpen.value.has(idx)) {
    const data = replayData[idx];
    if (data && data.url) {
      try {
        URL.revokeObjectURL(data.url);
      } catch (_error) {
        // 忽略
      }
      data.url = "";
    }
    delete replayData[idx];
    const next = new Set(replayOpen.value);
    next.delete(idx);
    replayOpen.value = next;
    return;
  }
  const next = new Set(replayOpen.value);
  next.add(idx);
  replayOpen.value = next;
  if (!replayData[idx]) replayData[idx] = { url: "", transcript: "", error: "", loading: true };
  replayData[idx].loading = true;
  replayData[idx].error = "";
  try {
    const record = await getRecording(id.value, idx);
    let blob = record && record.blob;
    if (!blob) {
      // 本地 IndexedDB 没有（换设备 / 清缓存），回退服务端存储
      try {
        blob = await fetchRecordingBlob(id.value, idx);
      } catch (_serverError) {
        blob = null;
      }
    }
    if (!blob) {
      replayData[idx].error = `录像读取失败，可能已超过 ${ui.videoRetentionLabel} 保留期或已随面试删除。`;
    } else {
      const url = URL.createObjectURL(blob);
      objectUrls.push(url);
      replayData[idx].url = url;
      replayData[idx].transcript = String((record && record.transcript) || "").trim();
    }
  } catch (_error) {
    replayData[idx].error = "录像加载失败，请稍后重试。";
  } finally {
    if (replayData[idx]) replayData[idx].loading = false;
  }
}
function replayFirst() {
  const idx = firstRecording.value;
  if (idx === undefined) return;
  const detail = detailRefs[idx];
  if (detail) {
    detail.open = true;
    detail.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  toggleReplay(idx);
}

/* ---------------- 分享 ---------------- */
const shareOpen = ref(false);
const shareData = ref(null);
const shareQrSvg = ref("");
const shareFullUrl = ref("");
const shareBusy = ref(false);
async function toggleShare() {
  track("share_click");
  if (shareOpen.value) {
    shareOpen.value = false;
    return;
  }
  if (!beginAction()) return;
  shareBusy.value = true;
  clear();
  try {
    const share = await createShare(id.value);
    shareFullUrl.value = `${window.location.origin}${window.location.pathname}${share.url}`;
    shareData.value = share;
    try {
      shareQrSvg.value = toSvg(shareFullUrl.value, 168);
    } catch (_error) {
      shareQrSvg.value = "";
    }
    shareOpen.value = true;
  } catch (error) {
    showError(error);
  } finally {
    shareBusy.value = false;
    endAction();
  }
}
async function copyShareLink() {
  const text = shareFullUrl.value;
  let ok = false;
  try {
    await navigator.clipboard.writeText(text);
    ok = true;
  } catch (_error) {
    ok = false;
  }
  show(ok ? "链接已复制" : "复制失败，请手动选择链接复制", ok ? "success" : "error");
}
async function onRevokeShare() {
  if (!window.confirm("确认撤销分享？撤销后该链接将立即失效。")) return;
  if (!beginAction()) return;
  shareBusy.value = true;
  clear();
  try {
    await revokeShare(id.value);
    shareOpen.value = false;
    shareData.value = null;
    shareQrSvg.value = "";
    shareFullUrl.value = "";
    show("分享已撤销", "success");
  } catch (error) {
    showError(error);
  } finally {
    shareBusy.value = false;
    endAction();
  }
}
const shareExpiryText = computed(() => {
  if (!shareData.value) return "";
  const reused = shareData.value.reused ? "（复用未过期的既有链接）" : "";
  return `有效期至 ${formatDate(shareData.value.expires_at)}，过期后链接自动失效。${reused}`;
});

/* ---------------- 报告反馈 ---------------- */
const feedbackRating = ref("accurate");
const feedbackCategories = ref([]);
const feedbackMessage = ref("");
const satisfaction = ref(null);
const feedbackBusy = ref(false);
function setSatisfaction(value) {
  satisfaction.value = satisfaction.value === value ? null : value;
}
function clearSatisfaction() {
  satisfaction.value = null;
}
function starOn(value) {
  return satisfaction.value !== null && value <= satisfaction.value;
}
const FEEDBACK_RATING_LABELS = { accurate: "准确", partly: "基本准确", inaccurate: "不准确" };
const FEEDBACK_CATEGORY_LABELS = {
  score_high: "评分偏高",
  score_low: "评分偏低",
  suggestion_vague: "建议不具体",
  question_irrelevant: "题目不相关",
  other: "其他",
};
const feedbackRows = computed(() =>
  (Array.isArray(feedbackItems.value) ? feedbackItems.value : []).map((item) => {
    const rating = FEEDBACK_RATING_LABELS[item.rating] || item.rating || "";
    const categories = (item.categories || [])
      .map((key) => FEEDBACK_CATEGORY_LABELS[key] || key)
      .filter(Boolean);
    const stars = Number(item.satisfaction);
    const starsText = Number.isInteger(stars) && stars >= 1 && stars <= 5 ? "★".repeat(stars) : "";
    return { rating, categoriesText: categories.join("、"), starsText, message: item.message || "" };
  }),
);
async function submitFeedback() {
  if (!beginAction()) return;
  feedbackBusy.value = true;
  clear();
  try {
    const payload = {
      rating: feedbackRating.value,
      categories: [...feedbackCategories.value],
      message: feedbackMessage.value.trim(),
    };
    if (satisfaction.value !== null) {
      payload.satisfaction = satisfaction.value;
    }
    await submitReportFeedback(id.value, payload);
    feedbackItems.value = [{ ...payload, created_at: new Date().toISOString() }, ...feedbackItems.value];
    feedbackRating.value = "accurate";
    feedbackCategories.value = [];
    feedbackMessage.value = "";
    satisfaction.value = null;
    show("反馈已提交，感谢你的建议", "success");
  } catch (error) {
    showError(error);
  } finally {
    feedbackBusy.value = false;
    endAction();
  }
}

/* ---------------- 题目级反馈 ---------------- */
const QUESTION_FEEDBACK_TYPES = [
  { type: "irrelevant", label: "题目不相关" },
  { type: "too_high", label: "难度偏高" },
  { type: "too_low", label: "难度偏低" },
];
const questionFeedbackDone = ref(new Set());
const questionFeedbackBusy = ref(new Set());
function questionFeedbackKey(idx, type) {
  return `${idx}:${type}`;
}
async function markQuestionFeedback(idx, type) {
  if (isSample.value) return;
  const key = questionFeedbackKey(idx, type);
  if (questionFeedbackDone.value.has(key) || questionFeedbackBusy.value.has(key)) return;
  const busy = new Set(questionFeedbackBusy.value);
  busy.add(key);
  questionFeedbackBusy.value = busy;
  clear();
  try {
    await submitQuestionFeedback(id.value, idx, type);
    const done = new Set(questionFeedbackDone.value);
    done.add(key);
    questionFeedbackDone.value = done;
    show("已反馈，感谢", "success");
  } catch (error) {
    showError(error);
  } finally {
    const next = new Set(questionFeedbackBusy.value);
    next.delete(key);
    questionFeedbackBusy.value = next;
  }
}

/* ---------------- 训练计划打卡 ---------------- */
const planBusyIds = ref(new Set());
async function markPlanDone(planId) {
  planId = Number(planId);
  const added = new Set(planBusyIds.value);
  added.add(planId);
  planBusyIds.value = added;
  clear();
  try {
    const task = await markTrainingDone(planId);
    planGroups.value.forEach((group) => {
      (group.days || []).forEach((day) => {
        if (Number(day.id) === planId) {
          day.status = 2;
          day.done_at = task && task.done_at ? task.done_at : day.done_at;
        }
      });
    });
    planGroups.value = [...planGroups.value];
    show("训练任务已打卡完成", "success");
  } catch (error) {
    showError(error);
  } finally {
    const removed = new Set(planBusyIds.value);
    removed.delete(planId);
    planBusyIds.value = removed;
  }
}

/* ---------------- 顶部动作 ---------------- */
const finishBusy = ref(false);
async function finishAndGenerate() {
  if (!beginAction()) return;
  finishBusy.value = true;
  clear();
  try {
    await finishInterview(id.value);
    endAction();
    await load();
  } catch (error) {
    showError(error);
  } finally {
    finishBusy.value = false;
    endAction();
  }
}
const regenBusy = ref(false);
async function onRegenerate() {
  if (!window.confirm("重新生成会替换当前报告，旧版本仍保留。确认继续？")) return;
  if (!beginAction()) return;
  regenBusy.value = true;
  clear();
  try {
    await regenerateReport(id.value);
    // 改写已完成，重绘期间不必再占着闸门
    endAction();
    await load();
  } catch (error) {
    showError(error);
  } finally {
    regenBusy.value = false;
    endAction();
  }
}
function printReport() {
  window.print();
}
async function exportPdf() {
  try {
    const blob = await downloadReportPdf(id.value);
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `interview_${id.value}_report.pdf`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    showError(error);
  }
}
const failedMessage = computed(() => (status.value && (status.value.message || status.value.error)) || "报告生成失败，可尝试重新生成。");
</script>

<template>
  <section class="page report-page">
    <header class="report-topbar">
      <router-link class="report-brand" to="/home">
        <ProductLogo :size="30" />
        <span class="brand-name">AI 求职面试官 · 面试报告</span>
      </router-link>
      <router-link class="report-back" to="/history">返回</router-link>
    </header>

    <!-- 缺少 id -->
    <template v-if="phase === 'missing'">
      <AlertBox tone="error" message="缺少面试编号，无法加载报告。" />
      <div class="actions"><router-link class="btn btn-primary" to="/history">返回历史记录</router-link></div>
    </template>

    <!-- 加载中 -->
    <p v-else-if="phase === 'loading'" class="muted">加载中…</p>

    <!-- 报告生成失败 -->
    <template v-else-if="phase === 'failed'">
      <AlertBox :tone="notice.tone" :message="notice.message" />
      <div class="empty-state">
        <div class="empty-title">报告生成失败</div>
        <p class="empty-text">{{ failedMessage }}</p>
        <div class="actions">
          <button type="button" class="btn btn-primary" :disabled="reportBusy" @click="onRegenerate">{{ regenBusy ? "重新生成中…" : "重新生成" }}</button>
          <router-link class="btn btn-secondary" to="/history">返回历史记录</router-link>
        </div>
      </div>
    </template>

    <!-- 报告生成中 -->
    <template v-else-if="phase === 'generating'">
      <div class="empty-state">
        <div class="empty-title">报告生成中</div>
        <p class="empty-text">正在分析你的回答，报告好了页面会自动刷新。</p>
        <div class="admin-progress report-progress">
          <div class="admin-progress-bar" :style="{ width: progressOf(status) + '%' }"></div>
        </div>
        <p class="muted">{{ progressText(status) }}</p>
        <div class="actions"><router-link class="btn btn-secondary" to="/history">返回历史记录</router-link></div>
      </div>
    </template>

    <!-- 报告尚未生成 -->
    <template v-else-if="phase === 'notready'">
      <AlertBox :tone="notice.tone" :message="notice.message" />
      <div class="empty-state">
        <div class="empty-title">报告尚未生成</div>
        <p class="empty-text">{{ notReadyMessage || "当前面试还没有总结报告，结束面试后即可生成。" }}</p>
        <div class="actions">
          <button type="button" class="btn btn-primary" :disabled="reportBusy" @click="finishAndGenerate">{{ finishBusy ? "生成报告中…" : "结束并生成报告" }}</button>
          <router-link class="btn btn-secondary" to="/history">返回历史记录</router-link>
        </div>
      </div>
    </template>

    <!-- 加载错误 -->
    <template v-else-if="phase === 'error'">
      <AlertBox tone="error" :message="errorMessage" />
      <div class="actions">
        <button type="button" class="btn btn-primary" @click="load">重试</button>
        <router-link class="btn btn-secondary" to="/history">返回历史记录</router-link>
      </div>
    </template>

    <!-- 报告就绪 -->
    <template v-else-if="phase === 'ready' && report">
      <AlertBox :tone="notice.tone" :message="notice.message" />

      <div v-if="isSample" class="sample-strip">
        <span class="pill pill-signal">示例报告 · 已脱敏</span>
        <p class="sample-desc">这是一份示例报告，结构跟真实报告一样。可以直接看，也可以用自己的简历练一场。</p>
      </div>

      <div v-if="auth.isGuest && !isSample" class="guest-save-bar">
        <span>这场排练还没保存。登录或注册后可继续练、看历史，游客记录会迁移到新账号。</span>
        <router-link class="guest-save-link" :to="{ path: '/login', query: { next: route.fullPath } }">登录 / 注册保存</router-link>
      </div>

      <div v-if="roundInfo && roundInfo.total > 1" class="card round-card">
        <div class="round-card-head">
          <div>
            <h2 class="card-title">{{ isEnglishReport ? "Multi-round interview" : "多轮面试" }}</h2>
            <p class="muted">
              {{ isEnglishReport
                ? `Round ${roundCurrent?.round_index || 1} of ${roundInfo.total} · ${roundLabelText(roundCurrent?.round_label)}`
                : `第 ${roundCurrent?.round_index || 1} / ${roundInfo.total} 轮 · ${roundCurrent?.round_label || ""}` }}
            </p>
          </div>
          <span class="badge badge-neutral">{{ roundInfo.completed }} / {{ roundInfo.total }}</span>
        </div>
        <ol class="round-list">
          <li v-for="item in roundInfo.items" :key="item.id" :class="{ current: item.is_current }">
            <span class="round-name">{{ roundLabelText(item.round_label) }}</span>
            <span class="round-state">
              {{ item.total_score !== null ? `${item.total_score} 分` : (isEnglishReport ? "Not finished" : "未完成") }}
            </span>
          </li>
        </ol>
        <div class="round-actions">
          <button v-if="hasNextRound" type="button" class="btn btn-primary" :disabled="roundBusy" @click="startNextRound">
            {{ roundBusy
              ? (isEnglishReport ? "Creating..." : "正在创建…")
              : (isEnglishReport ? `Start ${roundLabelText(nextRoundLabel)}` : `进入${roundLabelText(nextRoundLabel)}`) }}
          </button>
          <p v-else class="muted">
            {{ isEnglishReport ? "All rounds are done. Compare the scores above." : "三轮已完成，可以对照各轮得分看变化。" }}
          </p>
        </div>
      </div>

      <div v-if="shareOpen" class="card share-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">分享报告</h2>
            <p class="muted">生成链接和二维码。对方不用登录就能看，报告里不含简历原文和回答全文。</p>
          </div>
          <button type="button" class="btn btn-ghost btn-small" @click="shareOpen = false">收起</button>
        </div>
        <div class="share-body">
          <div class="share-qrcode" v-html="shareQrSvg || '<p class=&quot;muted&quot;>二维码生成失败，请直接复制链接。</p>'"></div>
          <div class="share-info">
            <p class="label">只读链接</p>
            <div class="share-link-row">
              <input class="share-link-input" type="text" readonly :value="shareFullUrl">
              <button type="button" class="btn btn-secondary btn-small" @click="copyShareLink">复制链接</button>
            </div>
            <p class="field-hint">{{ shareExpiryText }}</p>
            <p class="field-hint">分享内容不含简历原文和回答全文，只展示分数、维度、建议和知识点。</p>
            <button type="button" class="btn btn-danger btn-small" :disabled="reportBusy" @click="onRevokeShare">撤销分享</button>
          </div>
        </div>
      </div>

      <nav class="report-jump" aria-label="报告分段">
        <button
          v-for="item in reportSections"
          :key="item.id"
          type="button"
          :class="{ on: activeSection === item.id }"
          :aria-current="activeSection === item.id ? 'true' : undefined"
          @click="scrollToReportSection(item.id)"
        >{{ item.label }}</button>
      </nav>

      <section id="report-overview" class="report-hero">
        <div class="hero-main">
          <p class="eyebrow">
            <span class="eyebrow-line" aria-hidden="true"></span>
            面试报告 · {{ formatDate(report.created_at) }}
          </p>
          <h1 class="report-title">{{ jobTitle }}<span class="report-title-suffix"> · 模拟面试</span></h1>
          <p class="report-sub">{{ total }} 题 · {{ durationText }} · {{ modeText }}</p>

          <div class="score-block">
            <ReportScoreRing :score="totalScore" label="总分" />
            <div class="score-copy">
              <div class="score-verdict">
                <span class="pill pill-signal">结论：{{ verdict.label }}</span>
                <span v-if="scoreDelta !== null" class="score-delta" :class="{ 'is-down': scoreDelta < 0 }">
                  较上次 {{ scoreDelta > 0 ? "+" : "" }}{{ scoreDelta }}
                </span>
              </div>
              <div class="meta-row">
                <span class="badge badge-neutral">完成 {{ answered }} / {{ total }} 题</span>
                <span class="badge badge-neutral">用时 {{ durationText }}</span>
                <span v-if="interview && interview.mode === 'stress'" class="badge verdict-reject">压力面试</span>
                <span class="badge badge-neutral">{{ engineLabel(report.engine) }}</span>
                <span class="badge badge-neutral">第 {{ report.version || 1 }} 版</span>
              </div>
              <ul class="diagnosis">
                <li v-for="row in diagnostics" :key="row.k">
                  <span class="diagnosis-k">{{ row.k }}</span>
                  <span class="diagnosis-v">{{ row.v }}</span>
                </li>
              </ul>
            </div>
          </div>

          <p class="hero-note">{{ regen.reason || "报告生成后 7 天内可以重生成 1 次，旧版本会保留。" }}</p>
        </div>
      </section>

      <section class="evidence-top">
        <div class="sec-head">
          <h2>先看这三句</h2>
          <p class="sec-note">你的原话，加一句点评。点开回到那一题。</p>
        </div>
        <div v-if="topEvidence.length" class="evidence-top-grid">
          <article v-for="item in topEvidence" :key="`${item.idx}-${item.advice}`" class="evidence-top-card">
            <div class="evidence-top-index">第 {{ item.idx }} 题</div>
            <p class="evidence-top-advice">{{ item.advice }}</p>
            <blockquote class="evidence-top-quote" data-no-i18n>{{ item.quote }}</blockquote>
            <button type="button" class="evidence-top-link" @click="jumpToEvidence(item.idx, item.timeMs)">
              {{ item.timeMs !== null && item.timeMs !== undefined ? `看视频 ${formatClock(item.timeMs)}` : "回到那一题" }} →
            </button>
          </article>
        </div>
        <p v-else class="hero-evidence-empty">这场没有可用的原话证据，先看下面的能力维度。</p>
      </section>

      <section class="dim-block">
        <div class="sec-head">
          <h2>能力维度</h2>
          <p class="sec-note">专业能力、逻辑思维、表达沟通、岗位匹配、应变追问、职业素养；追问单独计入应变维度。</p>
        </div>
        <div class="dim-grid">
          <div v-for="(row, rowIndex) in dimensionCards" :key="row.key" class="dim-card" :aria-label="`${row.label} ${row.value} 分`">
            <span class="dim-en">{{ String(rowIndex + 1).padStart(2, "0") }}</span>
            <span class="dim-label">{{ row.label }}</span>
            <span class="dim-value" :class="{ 'is-low': isLowScore(row.value) }">{{ row.value }}</span>
            <div class="dim-track"><span class="dim-fill" :style="{ width: row.width + '%' }"></span></div>
          </div>
        </div>
      </section>

      <section v-if="coverage.length" class="card coverage-card">
        <h2>本场考察矩阵</h2>
        <p class="sec-note">按面试计划核对维度覆盖；追问单独计入应变能力。</p>
        <div class="coverage-grid">
          <div
            v-for="row in coverage"
            :key="row.key"
            class="coverage-item"
            :class="{ 'is-miss': !row.covered }"
          >
            <span class="coverage-label">{{ row.label }}</span>
            <span class="coverage-value">{{ row.actual }} / {{ row.target }}</span>
            <span class="coverage-source">{{ row.source }}</span>
          </div>
        </div>
        <p v-if="!coverageOk" class="field-hint">存在未覆盖维度，下一场会优先补足。</p>
      </section>

      <section class="card overall-card">
        <h2>AI 总评 <AigcBadge /></h2>
        <p v-if="overallFeedback" class="overall-text">{{ overallFeedback }}</p>
        <p v-else class="muted">暂无总评文案</p>
      </section>

      <section v-if="agentTrace.length && (!isQuick || advancedOpen)" class="card agent-trace-card">
        <h2>本场生成过程</h2>
        <p class="sec-note">这份报告是怎么生成的：下面按顺序列出每一步和用的引擎。</p>
        <ol class="agent-trace-list">
          <li v-for="item in agentTrace" :key="item.id" class="agent-trace-item">
            <div class="agent-trace-head">
              <span class="agent-role">{{ item.role }}</span>
              <span class="agent-engine" :class="{ 'is-fallback': item.engine !== 'llm' }">
                {{ item.engine === "llm" ? `LLM · ${item.model || "在线模型"}` : item.engine === "mock" ? "模拟引擎 · mock" : "规则引擎" }}
              </span>
              <span v-if="item.question_idx" class="agent-q">Q{{ item.question_idx }}</span>
            </div>
            <p class="agent-trace-text">{{ item.summary }}</p>
            <p v-if="item.tool_name" class="agent-tool">
              工具 {{ item.tool_name }}<template v-if="item.hits !== null && item.hits !== undefined"> · 命中 {{ item.hits }}</template><template v-if="item.fallback_reason"> · {{ item.fallback_reason }}</template>
            </p>
          </li>
        </ol>
      </section>

      <section v-if="!isQuick || quickExpanded" id="report-questions" class="card qa-section">
        <div class="sec-head qa-head">
          <div>
            <h2>逐题复盘</h2>
            <p class="sec-note">点开题目：先看你的回答，再看证据、参考答案和能直接照着说的改法。</p>
          </div>
          <div v-if="hasReplayHint" class="qa-head-actions">
            <p class="muted">共 {{ recordingIndexes.size }} 题留有作答录像。</p>
            <button type="button" class="btn btn-secondary btn-small" @click="replayFirst">回看第 {{ firstRecording }} 题录像</button>
          </div>
        </div>
        <div id="qa-detail-list">
          <div v-if="interviewError" class="alert alert-info" role="alert">{{ interviewError }}</div>
          <template v-else-if="questions.length">
            <details
              v-for="(question, qIndex) in questions"
              :key="question.idx"
              class="qa-detail"
              :open="qIndex === 0"
              :ref="setDetailRef(question.idx)"
            >
              <summary>
                <span class="q-no">Q{{ question.idx }}</span>
                <span class="qa-summary-text" data-no-i18n>{{ question.text }}</span>
                <span class="qa-summary-score" :class="{ 'is-low': isLowScore(question.answer_score) }">
                  <template v-if="question.skipped"><span class="badge badge-neutral">已跳过 · 0 分</span></template>
                  <template v-else-if="question.answer_score !== null && question.answer_score !== undefined">{{ question.answer_score }}<small>分</small></template>
                  <template v-else>未作答</template>
                </span>
              </summary>
              <div class="qa-detail-body">
                <div class="qa-meta-row">
                  <span class="tag tag-neutral">{{ question.category_label || question.category || "" }}</span>
                  <span v-if="question.code_score !== null && question.code_score !== undefined" class="tag tag-neutral">代码 {{ question.code_score }}</span>
                  <span v-if="question.dimension_label" class="tag tag-neutral">{{ question.dimension_label }}</span>
                  <span v-if="question.difficulty" class="tag tag-neutral">{{ question.difficulty }}</span>
                </div>

                <div class="q-block">
                  <p class="mono-label">题目</p>
                  <p class="q-text" data-no-i18n>{{ question.text }}</p>
                </div>

                <div class="answer-block">
                  <p class="mono-label">你当时的回答</p>
                  <p class="answer-text" data-no-i18n>{{ question.answer_text && String(question.answer_text).trim() ? question.answer_text : "未作答" }}</p>
                </div>

                <div v-if="retakeHistoryOf(question).length" class="retake-block">
                  <div class="retake-head">
                    <p class="mono-label is-signal">初答 vs 重答</p>
                    <span class="retake-count">已重录 {{ question.retake_count }} 次</span>
                  </div>
                  <div class="retake-grid">
                    <div v-for="attempt in retakeHistoryOf(question)" :key="attempt.attempt" class="retake-card">
                      <span class="retake-kicker">第 {{ attempt.attempt }} 次</span>
                      <strong class="retake-score">{{ attempt.answer_score === null || attempt.answer_score === undefined ? "—" : attempt.answer_score }}</strong>
                      <p class="retake-tip">{{ firstImprovement(attempt.feedback) || "无改进建议" }}</p>
                    </div>
                    <div class="retake-card is-current">
                      <span class="retake-kicker">当前</span>
                      <strong class="retake-score">{{ question.answer_score === null || question.answer_score === undefined ? "—" : question.answer_score }}</strong>
                      <p class="retake-tip">{{ firstImprovement(question.feedback) || "暂无反馈" }}</p>
                    </div>
                  </div>
                  <p class="field-hint">重答后反馈会更新。对比分数和建议，重点看有没有补上数字、结构和岗位关键词。</p>
                </div>

                <template v-if="question.answer_score !== null && question.answer_score !== undefined">
                  <div class="q-block">
                    <p class="mono-label is-signal">做得好的地方</p>
                    <p v-if="!listOf(question.feedback && question.feedback.strengths).length" class="muted">暂无反馈</p>
                    <ul v-else class="feedback-list"><li v-for="(item, i) in listOf(question.feedback && question.feedback.strengths)" :key="i">{{ item }}</li></ul>
                  </div>
                  <div class="q-block evidence-block">
                    <p class="mono-label is-signal">问题 / 证据</p>
                    <p class="evidence-note">这些建议对应你回答里的具体句子，证据就是你的原话。</p>
                    <template v-if="!improvementItemsOf(question.feedback).length">
                      <p v-if="!listOf(question.feedback && question.feedback.improvements).length" class="muted">暂无反馈</p>
                      <ul v-else class="feedback-list improvements"><li v-for="(item, i) in listOf(question.feedback && question.feedback.improvements)" :key="i">{{ item }}</li></ul>
                    </template>
                    <div v-else class="evidence-list">
                      <div v-for="(item, i) in improvementItemsOf(question.feedback)" :key="i" class="evidence-item">
                        <p class="evidence-text">{{ item.text }}</p>
                        <blockquote v-if="item.evidence" class="evidence-quote" data-no-i18n>{{ t("引用你的原话：", "Your words: ") }}{{ item.evidence }}</blockquote>
                        <button
                          v-if="item.time_ms !== null && item.time_ms !== undefined"
                          type="button"
                          class="evidence-jump"
                          @click="jumpToEvidence(question.idx, item.time_ms)"
                        >跳到视频 {{ formatClock(item.time_ms) }} →</button>
                        <p v-else class="evidence-missing">建议进一步确认</p>
                      </div>
                    </div>
                  </div>
                </template>
                <template v-if="hasFollowUp(question.follow_up)">
                  <div class="follow-up-row">
                    <div class="chat-meta">
                      <span class="badge verdict-hold">追问</span>
                      <span>{{ question.follow_up.score === null || question.follow_up.score === undefined ? "未作答" : `追问得分 ${question.follow_up.score}` }}</span>
                    </div>
                    <div class="bubble bubble-question">{{ question.follow_up.text }}</div>
                    <div>
                      <p class="qa-label">追问回答</p>
                      <p class="qa-text">{{ question.follow_up.answer ? question.follow_up.answer : "未作答" }}</p>
                    </div>
                  </div>
                </template>
                <template v-if="hasFollowUp(question.follow_up2)">
                  <div class="follow-up-row">
                    <div class="chat-meta">
                      <span class="badge verdict-hold">追问 2</span>
                      <span>{{ question.follow_up2.score === null || question.follow_up2.score === undefined ? "未作答" : `追问 2得分 ${question.follow_up2.score}` }}</span>
                    </div>
                    <div class="bubble bubble-question">{{ question.follow_up2.text }}</div>
                    <div>
                      <p class="qa-label">追问 2回答</p>
                      <p class="qa-text">{{ question.follow_up2.answer ? question.follow_up2.answer : "未作答" }}</p>
                    </div>
                  </div>
                </template>
                <template v-if="recordingIndexes.has(Number(question.idx))">
                  <div class="qa-recording">
                    <button type="button" class="btn btn-secondary btn-small" @click="toggleReplay(question.idx)">{{ replayOpen.has(Number(question.idx)) ? "收起回放" : "回放本题录像" }}</button>
                    <div v-if="replayOpen.has(Number(question.idx))" class="qa-recording-body">
                      <p v-if="replayData[question.idx] && replayData[question.idx].loading" class="muted">加载中…</p>
                      <template v-else-if="replayData[question.idx]">
                        <p v-if="replayData[question.idx].error" class="muted">{{ replayData[question.idx].error }}</p>
                        <template v-else-if="replayData[question.idx].url">
                          <video class="recording-video" controls playsinline preload="metadata" :src="replayData[question.idx].url" :ref="(el) => setVideoRef(question.idx, el)"></video>
                          <div class="recording-transcript-wrap">
                            <p class="label">本题转写</p>
                            <p v-if="replayData[question.idx].transcript" class="recording-transcript">{{ replayData[question.idx].transcript }}</p>
                            <p v-else class="muted">本题无转写文本</p>
                          </div>
                        </template>
                      </template>
                    </div>
                  </div>
                </template>
                <p v-else class="field-hint recording-empty">本题无录像</p>
                <template v-if="references[String(question.idx)]">
                  <div class="reference-block">
                    <p class="mono-label is-signal">参考答案与 STAR</p>
                    <p class="reference-title">参考答案要点 <AigcBadge /></p>
                    <ul class="plain-list"><li v-for="(p, i) in listOf(references[String(question.idx)].points)" :key="i">{{ p }}</li></ul>
                    <details class="star-detail">
                      <summary>展开 STAR 示例</summary>
                      <p class="qa-text"><b>S 情境：</b>{{ references[String(question.idx)].star.situation || "" }}</p>
                      <p class="qa-text"><b>T 任务：</b>{{ references[String(question.idx)].star.task || "" }}</p>
                      <p class="qa-text"><b>A 行动：</b>{{ references[String(question.idx)].star.action || "" }}</p>
                      <p class="qa-text"><b>R 结果：</b>{{ references[String(question.idx)].star.result || "" }}</p>
                    </details>
                    <p class="field-hint">{{ references[String(question.idx)].disclaimer || "" }}</p>
                    <p class="field-hint">这是通用框架，不是标准答案。按你的经历改。</p>
                  </div>
                </template>
                <div class="fix-block">
                  <p class="fix-title">可以这样改</p>
                  <p class="fix-text">{{ rewriteText(question) }}</p>
                </div>
                <div v-if="!isSample" class="qa-feedback-row">
                  <span class="qa-feedback-label">这道题怎么样？</span>
                  <div class="qa-feedback-actions">
                    <button
                      v-for="opt in QUESTION_FEEDBACK_TYPES"
                      :key="opt.type"
                      type="button"
                      class="btn btn-ghost btn-small"
                      :disabled="questionFeedbackDone.has(questionFeedbackKey(question.idx, opt.type)) || questionFeedbackBusy.has(questionFeedbackKey(question.idx, opt.type))"
                      @click="markQuestionFeedback(question.idx, opt.type)"
                    >{{ questionFeedbackDone.has(questionFeedbackKey(question.idx, opt.type)) ? "已反馈，感谢" : opt.label }}</button>
                  </div>
                </div>
              </div>
            </details>
          </template>
          <p v-else class="muted">暂无问答明细</p>
        </div>
      </section>

      <div v-if="isQuick" class="card quick-highlight">
        <div class="card-head">
          <div>
            <h2 class="card-title">优先看这 3 条改进建议 <AigcBadge /></h2>
            <p class="muted">先看最值得改的地方，逐题依据已在下方展开。</p>
          </div>
        </div>
        <p v-if="!quickSuggestions.length" class="muted">暂无改进建议</p>
        <ol v-else class="numbered-list">
          <li v-for="(item, i) in quickSuggestions" :key="i">{{ item }}</li>
        </ol>
        <div class="actions">
          <router-link class="btn btn-primary" to="/upload">去完整面试</router-link>
          <button v-if="isQuick" type="button" class="btn btn-secondary" @click="advancedOpen = !advancedOpen">
            {{ advancedOpen ? "收起更多分析" : "查看更多分析" }}
          </button>
        </div>
        <p class="field-hint">完整面试会包含岗位匹配、7 天训练计划与逐题参考答案。</p>
      </div>

      <div v-if="!isQuick || quickExpanded" class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">岗位匹配与能力差距</h2>
            <p class="muted">对照 JD 技能和简历标签，缺什么、怎么补。</p>
          </div>
        </div>
        <template v-if="jobMatch.score === undefined || jobMatch.score === null">
          <p class="muted">暂无岗位匹配数据</p>
        </template>
        <template v-else>
          <div class="job-match-head">
            <span class="job-match-score">{{ jobMatch.score }}<small>分</small></span>
            <span class="field-hint">{{ jobMatch.basis || "" }}</span>
          </div>
          <p class="label">技能覆盖</p>
          <div class="tag-list">
            <template v-if="!jobMatchCoverage.length"><span class="muted">JD 中未识别到明确技能项</span></template>
            <span v-for="(item, i) in jobMatchCoverage" :key="i" class="tag" :class="item.status === 'matched' ? 'tag-success' : 'tag-warning'">{{ item.skill }}{{ item.status === 'missing' ? ' · 待补齐' : '' }}</span>
          </div>
          <p class="label bp-label-gap">能力差距与补齐建议</p>
          <template v-if="!jobMatchGaps.length"><p class="muted">暂未发现明显能力差距</p></template>
          <ul v-else class="plain-list weakness">
            <li v-for="(item, i) in jobMatchGaps" :key="i">{{ item.skill ? `「${item.skill}」：` : '' }}{{ item.suggestion }}</li>
          </ul>
        </template>
      </div>

      <div v-if="(!isQuick || quickExpanded) && envEventRows.length && (!isQuick || advancedOpen)" class="card" id="env-events-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">环境提示</h2>
            <p class="muted">面试过程中的环境异常记录，仅作提示，不影响评分。</p>
          </div>
        </div>
        <ul class="env-events-list">
          <li v-for="row in envEventRows" :key="row.key"><span class="tag tag-warning">{{ row.label }}</span><span>{{ row.count }} 次</span></li>
        </ul>
        <p class="field-hint">环境事件由浏览器行为与本地摄像头检测推断，仅供参考。</p>
      </div>

      <div v-if="(!isQuick || quickExpanded) && difficultyChangeItems.length && (!isQuick || advancedOpen)" class="card" id="difficulty-changes-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">难度调整</h2>
            <p class="muted">自适应模式下按上一题得分自动升降档并从题库补题。</p>
          </div>
        </div>
        <ul class="difficulty-change-list">
          <li v-for="(text, i) in difficultyChangeItems" :key="i">{{ text }}</li>
        </ul>
      </div>

      <div v-if="!isQuick || quickExpanded" class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">薄弱知识点排行</h2>
            <p class="muted">按本次作答的知识点掌握度升序排列，优先补齐低分项。</p>
          </div>
        </div>
        <p v-if="!knowledgeRows.length" class="muted">暂无知识点数据，完成更多题目后自动生成。</p>
        <div v-else class="knowledge-list">
          <div v-for="(item, idx) in knowledgeRows" :key="idx" class="knowledge-row">
            <div class="knowledge-top">
              <span>{{ item.name }}</span>
              <span class="badge" :class="item.score < 60 ? 'verdict-reject' : item.score < 80 ? 'verdict-hold' : 'verdict-pass'">{{ item.level }} {{ item.score }} 分</span>
            </div>
            <div class="bar-track"><div class="bar-fill" :style="{ width: clamp(item.score, 0, 100) + '%' }"></div></div>
            <p class="field-hint">作答 {{ item.count }} 次</p>
          </div>
        </div>
      </div>

      <div v-if="(!isQuick || quickExpanded) && dualAssessment" class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">技术双考核 <AigcBadge title="思路与代码文本均由规则引擎按结构、边界与复杂度评估，不联网运行代码。" /></h2>
            <p class="muted">按思路 60% + 代码 40% 综合评定；代码只做结构与边界评估。</p>
          </div>
        </div>
        <div class="delivery-grid">
          <div class="delivery-item">
            <span class="mono-label">思路均分</span>
            <strong>{{ dualAssessment.oral_avg ?? "-" }}</strong>
            <p class="field-hint">口述 / 文字思路</p>
          </div>
          <div class="delivery-item">
            <span class="mono-label">代码均分</span>
            <strong>{{ dualAssessment.code_avg ?? "-" }}</strong>
            <p class="field-hint">结构、异常与可读性</p>
          </div>
          <div class="delivery-item">
            <span class="mono-label">边界覆盖</span>
            <strong>{{ dualAssessment.boundary_hits }} / {{ dualAssessment.items.length }} 题</strong>
            <p class="field-hint">空值、越界与异常分支</p>
          </div>
        </div>
        <ul class="delivery-tips">
          <li v-for="item in dualAssessment.items" :key="item.idx">
            第 {{ item.idx }} 题：思路 {{ item.oral_score ?? "-" }} · 代码 {{ item.code_score ?? "-" }}{{ item.has_code ? "" : "（未提交代码）" }}
          </li>
        </ul>
      </div>

      <div v-if="(!isQuick || quickExpanded) && delivery" class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">表达力 <AigcBadge title="根据语音作答的时长、停顿与口头语统计，仅作练习参考。" /></h2>
            <p class="muted">基于 {{ delivery.sample_count || 0 }} 次语音作答；文字作答不计入表达力统计。</p>
          </div>
        </div>
        <div class="delivery-grid">
          <div class="delivery-item">
            <span class="mono-label">语速</span>
            <strong>{{ delivery.avg_chars_per_minute || "-" }} 字/分</strong>
            <p class="field-hint">{{ deliveryPace }}</p>
          </div>
          <div class="delivery-item">
            <span class="mono-label">停顿</span>
            <strong>{{ deliveryPause }} 秒</strong>
            <p class="field-hint">累计静音时长</p>
          </div>
          <div class="delivery-item">
            <span class="mono-label">口头语</span>
            <strong>{{ delivery.avg_filler_per_minute || 0 }} 次/分</strong>
            <p class="field-hint">嗯、那个、就是说</p>
          </div>
        </div>
        <ul v-if="delivery.tips && delivery.tips.length" class="delivery-tips">
          <li v-for="(tip, idx) in delivery.tips" :key="idx">{{ tip }}</li>
        </ul>
      </div>

      <div v-if="(!isQuick || quickExpanded) && errorPatterns.length" class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">本场错误模式 <AigcBadge title="追问缺口由 AI 或规则引擎按作答短板归类。" /></h2>
            <p class="muted">按追问缺口归类，命中次数越多，越需要优先修正。</p>
          </div>
        </div>
        <div class="error-list">
          <div v-for="(item, idx) in errorPatterns" :key="idx" class="error-row">
            <div class="error-top">
              <span>{{ item.name }}</span>
              <span class="badge badge-neutral">{{ item.count }} 次</span>
            </div>
            <p v-if="item.quote" class="field-hint" data-no-i18n>当时原话：「{{ item.quote }}」</p>
          </div>
        </div>
      </div>

      <div v-if="(!isQuick || quickExpanded) && trainingGroups.length" class="card" id="training-plan-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">训练计划 <AigcBadge /></h2>
            <p class="muted">按薄弱知识点自动生成 7 天任务，完成一项打一次卡，首页同步展示。</p>
          </div>
          <router-link v-if="!isSample" class="btn btn-secondary btn-small" to="/start">带着这个重点再练一场 →</router-link>
        </div>
        <div id="training-plan-body">
          <div v-for="(group, gi) in trainingGroups" :key="gi" class="training-group">
            <div class="training-group-head">
              <strong>{{ group.knowledge_point || "知识点" }}</strong>
              <span class="badge" :class="trainingGroupMeta(group).allDone ? 'verdict-pass' : 'badge-neutral'">{{ trainingGroupMeta(group).allDone ? "全部完成" : `${trainingGroupMeta(group).doneCount} / ${trainingGroupMeta(group).total} 已完成` }}</span>
            </div>
            <template v-if="trainingGroupMeta(group).next">
              <div class="training-today">
                <div class="training-task">
                  <span class="badge badge-ongoing">今日任务 · 第 {{ trainingGroupMeta(group).next.day_index }} 天</span>
                  <p>{{ trainingGroupMeta(group).next.task_text }}</p>
                </div>
                <button v-if="!isSample" type="button" class="btn btn-primary btn-small" :disabled="planBusyIds.has(Number(trainingGroupMeta(group).next.id))" @click="markPlanDone(trainingGroupMeta(group).next.id)">{{ planBusyIds.has(Number(trainingGroupMeta(group).next.id)) ? "打卡中…" : "完成打卡" }}</button>
              </div>
            </template>
            <p v-else-if="trainingGroupMeta(group).locked" class="field-hint">今日无到期任务，第 {{ trainingGroupMeta(group).locked.day_index }} 天在到期后解锁。</p>
            <p v-else class="field-hint">该知识点 7 天任务已全部打卡完成。</p>
            <details class="training-days">
              <summary>展开全部 {{ trainingGroupMeta(group).total }} 天</summary>
              <ul class="training-day-list">
                <li v-for="(day, di) in group.days" :key="di" :class="Number(day.status) === 2 ? 'done' : ''">
                  <span class="tag tag-neutral">第 {{ day.day_index }} 天</span>
                  <span class="training-task-text">{{ day.task_text }}</span>
                  <span v-if="Number(day.status) === 2" class="badge verdict-pass">已完成</span>
                </li>
              </ul>
            </details>
          </div>
        </div>
      </div>

      <div v-if="!isQuick || quickExpanded" class="report-grid">
        <div class="report-card">
          <h3>优势</h3>
          <p v-if="!listOf(report.strengths).length" class="muted">暂无优势记录</p>
          <ul v-else class="plain-list"><li v-for="(item, i) in listOf(report.strengths)" :key="i">{{ item }}</li></ul>
        </div>
        <div class="report-card">
          <h3>短板</h3>
          <p v-if="!listOf(report.weaknesses).length" class="muted">暂无短板记录</p>
          <ul v-else class="plain-list weakness"><li v-for="(item, i) in listOf(report.weaknesses)" :key="i">{{ item }}</li></ul>
        </div>
        <div class="report-card">
          <h3>改进建议</h3>
          <p v-if="!suggestionList(report.suggestions).length" class="muted">暂无改进建议</p>
          <ol v-else class="numbered-list"><li v-for="(item, i) in suggestionList(report.suggestions)" :key="i">{{ item }}</li></ol>
        </div>
      </div>

      <div v-if="!isSample && (!isQuick || quickExpanded) && (!isQuick || advancedOpen)" class="card" id="report-feedback">
        <div class="card-head">
          <div>
            <h2 class="card-title">报告反馈</h2>
            <p class="muted">反馈用于改进评分与建议质量；提交内容会保存在部署本产品的服务器数据库中。</p>
          </div>
        </div>
        <form class="feedback-form" novalidate @submit.prevent="submitFeedback" @focusin="onFeedbackOpen">
          <p class="label">报告准确度</p>
          <div class="radio-row">
            <label class="check-row"><input type="radio" value="accurate" v-model="feedbackRating"> <span>准确</span></label>
            <label class="check-row"><input type="radio" value="partly" v-model="feedbackRating"> <span>基本准确</span></label>
            <label class="check-row"><input type="radio" value="inaccurate" v-model="feedbackRating"> <span>不准确</span></label>
          </div>
          <p class="label">问题类型（可多选）</p>
          <div class="switch-grid">
            <label class="check-row"><input type="checkbox" value="score_high" v-model="feedbackCategories"> <span>评分偏高</span></label>
            <label class="check-row"><input type="checkbox" value="score_low" v-model="feedbackCategories"> <span>评分偏低</span></label>
            <label class="check-row"><input type="checkbox" value="suggestion_vague" v-model="feedbackCategories"> <span>建议不具体</span></label>
            <label class="check-row"><input type="checkbox" value="question_irrelevant" v-model="feedbackCategories"> <span>题目不相关</span></label>
            <label class="check-row"><input type="checkbox" value="other" v-model="feedbackCategories"> <span>其他</span></label>
          </div>
          <p class="label">整体满意度（选填）</p>
          <div class="star-row">
            <button v-for="value in [1,2,3,4,5]" :key="value" type="button" class="star-btn" :class="{ 'star-on': starOn(value) }" :aria-label="`${value} 星`" @click="setSatisfaction(value)">★</button>
            <button type="button" class="btn btn-ghost btn-small" @click="clearSatisfaction">清除</button>
          </div>
          <label class="label" for="feedback-message">补充说明（选填）</label>
          <textarea id="feedback-message" v-model="feedbackMessage" rows="3" maxlength="500" placeholder="选填：可补充具体题目或建议"></textarea>
          <div class="actions">
            <button type="submit" class="btn btn-secondary btn-small" :disabled="feedbackBusy || reportBusy">{{ feedbackBusy ? "提交中…" : "提交反馈" }}</button>
          </div>
        </form>
        <div id="feedback-list">
          <p v-if="!feedbackRows.length" class="muted">还没有反馈记录。</p>
          <template v-else>
            <p class="label">已提交反馈</p>
            <ul class="plain-list">
              <li v-for="(row, i) in feedbackRows" :key="i">{{ row.rating }}<span v-if="row.starsText" class="star-on">{{ row.starsText }}</span><template v-if="row.categoriesText"> · {{ row.categoriesText }}</template><template v-if="row.message">：{{ row.message }}</template></li>
            </ul>
          </template>
        </div>
      </div>

      <div v-if="isSample" class="card sample-cta">
        <div class="card-head">
          <div>
            <h2 class="card-title">准备好用自己的简历练一场了吗？</h2>
            <p class="muted">示例报告展示的是真实结构，你自己的报告会基于简历与作答生成。</p>
          </div>
        </div>
        <div class="actions">
          <a class="btn btn-primary btn-large" href="#/prepare?quick=1">先练 5 题体验</a>
          <a class="btn btn-secondary" href="#/upload">上传简历做完整面试</a>
        </div>
      </div>

      <section class="card gen-note-card">
        <h2>内容生成说明 <AigcBadge /></h2>
        <p class="gen-note">
          本报告由{{ engineDetail }}于 {{ formatDate(report.created_at) }} 生成，版本第 {{ report.version || 1 }} 版。AI 总评、改进建议、追问、参考答案与训练计划均由算法或 AI 生成，仅用于练习参考，不构成录用结论；请结合真实经历修改后再使用。
        </p>
        <p v-if="report.engine !== 'llm'" class="muted">
          {{ report.engine === "mock"
            ? "评分来源：模拟引擎返回固定样例，用于联调与演示，不代表真实评分精度。"
            : "评分来源：规则引擎按关键词、结构与证据规则估算，用于练习参考，不等同于模型精度。" }}
        </p>
      </section>

      <section id="report-next" class="next-step">
        <h2>下一步</h2>
        <p v-if="focusItems.length" class="focus-hint">把这三个训练重点排进接下来的一周：</p>
        <div v-if="focusItems.length" class="focus-row">
          <button v-for="(item, i) in focusItems" :key="i" type="button" class="focus-pill" @click="scrollToTraining">{{ item }}</button>
        </div>
        <p v-else class="muted">完成更多题目后，会自动生成训练重点。</p>
        <div class="cta-row">
          <button v-if="scoreBand === 'low'" type="button" class="btn btn-signal btn-large" @click="onLowPrimary">先补最弱的 3 个点</button>
          <router-link v-else-if="scoreBand === 'mid'" class="btn btn-signal btn-large" :to="retryHref" @click="onRetryFromReport">同岗位再练一次</router-link>
          <router-link v-else class="btn btn-signal btn-large" :to="{ path: '/growth', query: { job: jobTitle } }" @click="onNextAction('growth')">看同岗位成长</router-link>

          <router-link v-if="scoreBand === 'low'" class="btn btn-secondary" :to="retryHref" @click="onRetryFromReport">同岗位基础复练</router-link>
          <router-link v-else-if="scoreBand === 'mid'" class="btn btn-secondary" :to="{ path: '/growth', query: { job: jobTitle } }" @click="onNextAction('growth')">同岗位成长</router-link>
          <router-link v-else class="btn btn-secondary" :to="retryHref" @click="onRetryFromReport">同岗位再练一次</router-link>

          <router-link class="btn btn-secondary" :to="fullSetupHref" @click="onNextAction('full_setup')">
            {{ scoreBand === "high" ? "挑战更高难度" : "完整设置" }}
          </router-link>
        </div>
        <div class="cta-row">
          <router-link class="btn btn-ghost" to="/weekly" @click="onWeeklyClick">本周训练{{ weeklyCount != null ? `（${weeklyCount} 场）` : "" }}</router-link>
          <router-link class="btn btn-ghost" to="/wrong-book" @click="onWrongClick">错题本{{ wrongOpen != null ? `（${wrongOpen} 题）` : "" }}</router-link>
          <button v-if="!isSample && !isQuick" type="button" class="btn btn-ghost" @click="exportPdf">导出 PDF</button>
          <button v-if="!isSample && !isQuick" type="button" class="btn btn-ghost" :disabled="reportBusy" @click="toggleShare">{{ shareBusy ? "生成中…" : "分享" }}</button>
          <button type="button" class="btn btn-ghost" @click="printReport">打印</button>
          <button v-if="!isSample && !isQuick" type="button" class="btn btn-ghost btn-small" :disabled="reportBusy || !regen.allowed" :title="regen.reason || ''" @click="onRegenerate">{{ regenBusy ? "生成中…" : "重新生成报告" }}</button>
          <router-link class="btn btn-ghost" to="/history">返回历史记录</router-link>
        </div>
        <p class="cta-note">报告用于练习复盘，不构成录用结论；改写建议请结合你的真实经历。</p>
      </section>
    </template>
  </section>
</template>

<style scoped>
.report-page {
  display: flex;
  flex-direction: column;
  gap: 24px;
  overflow-wrap: anywhere;
}

/* 分段导航：桌面与移动端都能快速跳到总览 / 逐题 / 训练 / 成长 */
.report-jump {
  position: sticky;
  top: 72px;
  z-index: 30;
  display: flex;
  gap: 8px;
  padding: 8px;
  overflow-x: auto;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--bg);
  background: color-mix(in srgb, var(--bg) 90%, transparent);
  backdrop-filter: blur(10px);
}

.report-jump button {
  min-height: 38px;
  padding: 0 14px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--ink-2);
  font-size: 13px;
  white-space: nowrap;
  cursor: pointer;
}

.report-jump button:hover {
  background: var(--signal-soft);
  color: var(--ink);
}

#report-overview,
#report-questions,
#training-plan-card,
#report-next {
  scroll-margin-top: 140px;
}

@media (max-width: 640px) {
  .report-jump {
    top: 64px;
    padding-bottom: calc(8px + env(safe-area-inset-bottom, 0px));
  }

  .qa-detail summary {
    min-height: 44px;
  }

  /* 移动端岗位名已足够说明，隐藏后缀避免「·」单独折到行尾。 */
  .report-title-suffix {
    display: none;
  }
}

/* ---- 顶部品牌与返回 ---- */
.report-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--line);
}

.report-brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  color: var(--ink);
  text-decoration: none;
}

.report-brand:hover {
  text-decoration: none;
}

.brand-mark {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 8px;
  background: var(--ink);
  color: var(--cream);
  font-family: var(--serif);
  font-size: 17px;
  font-weight: 700;
  line-height: 1;
}

.brand-name {
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: -0.02em;
}

.report-back {
  color: var(--muted);
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.12em;
  text-decoration: none;
}

.report-back::before {
  content: "←";
  margin-right: 6px;
}

.report-back:hover {
  color: var(--ink);
  text-decoration: none;
}

/* ---- 示例条 ---- */
.sample-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 13px 18px;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--surface-soft);
}

.sample-desc {
  margin: 0;
  color: var(--text-muted);
  font-size: 13px;
}

/* ---- 报告头 ---- */
.report-hero {
  display: grid;
  grid-template-columns: 1.1fr 0.9fr;
  gap: 28px;
  padding: 30px 32px;
  border: 1px solid var(--line);
  border-radius: var(--r-lg);
  background: var(--surface);
  box-shadow: var(--shadow-card);
}

.hero-main {
  min-width: 0;
}

.eyebrow {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--muted);
  font-family: var(--mono);
  font-size: 10.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
}

.eyebrow-line {
  width: 22px;
  height: 1px;
  background: var(--signal);
}

.report-title {
  margin-top: 10px;
  font-family: var(--serif);
  font-size: clamp(27px, 3.2vw, 38px);
  font-weight: 700;
  line-height: 1.2;
  letter-spacing: -0.035em;
  color: var(--ink);
}

.report-sub {
  margin-top: 8px;
  color: var(--muted);
  font-size: 13px;
}

.score-block {
  display: flex;
  align-items: center;
  gap: 24px;
  margin-top: 22px;
}

.score-copy {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}

.score-delta {
  color: var(--ok);
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.06em;
}

.score-delta.is-down {
  color: var(--signal);
}

.headline {
  color: var(--ink-2);
  font-size: 14.5px;
  line-height: 1.75;
  overflow-wrap: anywhere;
}

.pill-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.pill {
  display: inline-flex;
  align-items: center;
  height: 26px;
  padding: 0 12px;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  background: transparent;
  color: var(--ink-2);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.06em;
  line-height: 1;
  white-space: nowrap;
}

.pill-signal {
  border-color: color-mix(in srgb, var(--signal) 40%, transparent);
  background: var(--signal-soft);
  color: var(--signal-deep);
}

.meta-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 20px;
}

.hero-note {
  margin-top: 12px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.hero-radar {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-width: 0;
  padding-left: 24px;
  border-left: 1px solid var(--line);
}

.radar-caption {
  margin-top: 2px;
  color: var(--muted);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

/* ---- 通用小节头 ---- */
.mono-label {
  color: var(--muted);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.16em;
  line-height: 1.6;
  text-transform: uppercase;
}

.mono-label.is-signal {
  color: var(--signal);
}

.sec-head {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin-bottom: 14px;
}

.sec-head h2 {
  font-family: var(--serif);
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.03em;
}

.sec-note {
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
}

/* ---- 维度卡 ---- */
.dim-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 10px;
}

.dim-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 13px 13px 15px;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--surface);
  transition: border-color 0.18s ease;
}

.dim-card:hover {
  border-color: var(--line-strong);
}

.dim-en {
  overflow: hidden;
  color: var(--muted);
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.08em;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dim-value {
  font-family: var(--serif);
  font-size: 30px;
  font-weight: 700;
  line-height: 1;
  letter-spacing: -0.03em;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.dim-value.is-low {
  color: var(--signal);
}

.dim-track {
  height: 4px;
  border-radius: 999px;
  background: var(--paper-2);
  overflow: hidden;
}

.dim-fill {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--ink);
}

/* ---- AI 总评 ---- */
.overall-card {
  padding: 26px 30px;
}

.overall-card h2 {
  margin-top: 4px;
  font-family: var(--serif);
  font-size: 21px;
  font-weight: 600;
  letter-spacing: -0.03em;
}

.overall-text {
  margin-top: 10px;
  color: var(--ink-2);
  font-size: 14.5px;
  line-height: 1.9;
  overflow-wrap: anywhere;
}

/* ---- 考察矩阵 ---- */
.coverage-card {
  padding: 26px 30px;
}

.coverage-card h2 {
  margin-top: 4px;
  font-family: var(--serif);
  font-size: 21px;
  font-weight: 600;
  letter-spacing: -0.03em;
}

.coverage-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  margin-top: 16px;
}

.coverage-item {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--cue-line);
  border-left: 2px solid var(--cue-jade);
}

.coverage-item.is-miss {
  border-left-color: var(--cue-red-deep, #b4453f);
}

.coverage-label {
  color: var(--cue-ink);
  font-size: 12.5px;
  font-weight: 650;
}

.coverage-value {
  color: var(--cue-muted);
  font-family: var(--mono);
  font-size: 11px;
}

.coverage-source {
  color: var(--cue-muted);
  font-size: 10px;
}

/* ---- 内容生成说明 ---- */
.gen-note-card {
  padding: 26px 30px;
}

.gen-note-card h2 {
  margin-top: 4px;
  font-family: var(--serif);
  font-size: 21px;
  font-weight: 600;
  letter-spacing: -0.03em;
}

.gen-note {
  margin: 10px 0 0;
  color: var(--cue-muted);
  font-size: 12.5px;
  line-height: 1.9;
}

/* ---- Agent 决策轨迹 ---- */
.agent-trace-card {
  padding: 26px 30px;
}

.agent-trace-card h2 {
  margin-top: 4px;
  font-family: var(--serif);
  font-size: 21px;
  font-weight: 600;
  letter-spacing: -0.03em;
}

.agent-trace-list {
  margin: 16px 0 0;
  padding: 0;
  list-style: none;
  border-top: 1px solid var(--line);
}

.agent-trace-item {
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
}

.agent-trace-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.agent-role {
  color: var(--ink);
  font-size: 13px;
  font-weight: 600;
}

.agent-engine {
  color: var(--jade, #1e6b57);
  font-family: var(--mono);
  font-size: 10px;
}

.agent-engine.is-fallback {
  color: var(--muted);
}

.agent-q {
  margin-left: auto;
  color: var(--muted);
  font-family: var(--mono);
  font-size: 10px;
}

.agent-trace-text {
  margin: 5px 0 0;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.7;
}

.agent-tool {
  margin: 4px 0 0;
  color: var(--muted);
  font-family: var(--mono);
  font-size: 10.5px;
}

/* ---- 逐题复盘 ---- */
.qa-section {
  padding: 26px 28px;
}

.qa-head {
  flex-direction: row;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.qa-head-actions {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 8px;
  text-align: right;
}

.qa-detail {
  padding: 0;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--surface);
  overflow: hidden;
  /* 逐题长列表：屏幕外题卡跳过布局与绘制，滚动更稳；打印时恢复完整渲染。 */
  content-visibility: auto;
  contain-intrinsic-size: auto 96px;
}

@media print {
  .qa-detail {
    content-visibility: visible;
  }
}

.qa-detail + .qa-detail {
  margin-top: 10px;
}

.qa-detail summary {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 16px;
  list-style: none;
  cursor: pointer;
  background: transparent;
  transition: background 0.16s ease;
}

.qa-detail summary:hover {
  background: var(--paper-2);
}

.qa-detail summary::-webkit-details-marker {
  display: none;
}

.qa-detail summary::after {
  content: "";
  flex: 0 0 auto;
  width: 8px;
  height: 8px;
  border-right: 1.5px solid var(--muted);
  border-bottom: 1.5px solid var(--muted);
  transform: rotate(45deg);
  transition: transform 0.18s ease;
}

.qa-detail[open] summary::after {
  transform: rotate(-135deg);
}

.qa-detail[open] summary {
  border-bottom: 1px solid var(--line);
}

.q-no {
  flex: 0 0 auto;
  color: var(--muted);
  font-family: var(--mono);
  font-size: 12px;
  letter-spacing: 0.06em;
}

.qa-summary-text {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  color: var(--ink);
  font-family: var(--serif);
  font-size: 14.5px;
  font-weight: 600;
  letter-spacing: -0.01em;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.qa-summary-score {
  flex: 0 0 auto;
  color: var(--ink);
  font-family: var(--mono);
  font-size: 13px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.qa-summary-score.is-low {
  color: var(--signal);
}

.qa-summary-score small {
  margin-left: 2px;
  color: var(--muted);
  font-size: 9.5px;
  font-weight: 400;
}

.qa-detail-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin-top: 0;
  padding: 18px;
  border-top: 0;
}

.q-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.q-text {
  color: var(--ink);
  font-size: 13.5px;
  line-height: 1.75;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.answer-block {
  padding: 4px 0 4px 14px;
  border-left: 2px solid var(--line-strong);
}

.answer-text {
  margin-top: 6px;
  color: var(--ink-2);
  font-size: 14px;
  line-height: 1.85;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.evidence-note {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}

.retake-block {
  margin: 10px 0 4px;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--paper-2);
}

.retake-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.retake-count {
  color: var(--muted);
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.retake-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  margin-top: 10px;
}

.retake-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--paper);
}

.retake-card.is-current {
  border-color: var(--signal);
  box-shadow: inset 0 0 0 1px var(--signal);
}

.retake-kicker {
  color: var(--muted);
  font-family: var(--mono);
  font-size: 10.5px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.retake-score {
  color: var(--ink);
  font-family: var(--serif);
  font-size: 24px;
  font-weight: 600;
  line-height: 1.1;
}

.retake-tip {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.evidence-list {
  display: flex;
  flex-direction: column;
  margin-top: 2px;
}

.evidence-item {
  padding: 10px 0;
  border-bottom: 1px dashed var(--line);
}

.evidence-item:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}

.evidence-text {
  color: var(--ink-2);
  font-size: 13.5px;
  line-height: 1.75;
  overflow-wrap: anywhere;
}

.evidence-quote {
  margin: 7px 0 0;
  padding: 8px 12px;
  border-left: 2px solid var(--signal);
  border-radius: 0 var(--r-sm) var(--r-sm) 0;
  background: var(--paper-2);
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.evidence-missing {
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 12.5px;
  font-style: italic;
}

.evidence-jump {
  margin-top: 7px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--signal);
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.03em;
  cursor: pointer;
}

.evidence-jump:hover {
  text-decoration: underline;
  text-underline-offset: 3px;
}

.follow-up-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px 0 2px;
  border-top: 1px dashed var(--line);
}

.reference-block {
  margin-top: 0;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--paper-2);
}

.reference-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 8px 0 8px;
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: -0.01em;
}

.star-detail summary {
  color: var(--signal);
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.fix-block {
  padding: 14px 16px;
  border: 1px solid color-mix(in srgb, var(--mint) 60%, var(--line));
  border-left: 3px solid var(--ok);
  border-radius: var(--r);
  background: color-mix(in srgb, var(--mint) 26%, var(--surface));
}

.fix-title {
  color: var(--ok);
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: -0.01em;
}

.fix-text {
  margin-top: 6px;
  color: var(--ink-2);
  font-size: 14px;
  line-height: 1.8;
  overflow-wrap: anywhere;
}

.qa-feedback-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding-top: 12px;
  border-top: 1px dashed var(--line);
}

.qa-feedback-label {
  color: var(--muted);
  font-size: 13px;
}

.qa-feedback-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

/* ---- 下一步 ---- */
.next-step {
  display: flex;
  flex-direction: column;
  padding-top: 26px;
  border-top: 1px solid var(--line);
}

.next-step h2 {
  margin-top: 4px;
  font-family: var(--serif);
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.03em;
}

.focus-hint {
  margin-top: 6px;
  color: var(--muted);
  font-size: 13px;
}

.focus-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.focus-pill {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  min-height: 32px;
  padding: 6px 14px;
  border: 1px solid var(--line-strong);
  border-radius: 999px;
  background: transparent;
  color: var(--ink-2);
  font-family: var(--sans);
  font-size: 12.5px;
  line-height: 1.4;
  text-align: left;
  cursor: pointer;
  overflow-wrap: anywhere;
  transition: border-color 0.16s ease, color 0.16s ease;
}

.focus-pill:hover {
  border-color: var(--signal);
  color: var(--signal);
}

.cta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-top: 20px;
}

.cta-note {
  margin-top: 12px;
  color: var(--muted);
  font-size: 11.5px;
}

.sample-cta .actions {
  margin-top: 4px;
}

@media (max-width: 1080px) {
  .report-hero {
    grid-template-columns: minmax(0, 1fr);
    gap: 22px;
  }

  .hero-radar {
    padding: 20px 0 0;
    border-top: 1px dashed var(--line);
    border-left: 0;
  }

  .dim-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .report-page {
    gap: 18px;
  }

  .report-topbar {
    padding-bottom: 12px;
  }

  .brand-name {
    font-size: 14px;
  }

  .report-hero {
    padding: 20px;
    border-radius: var(--r);
  }

  .report-title {
    font-size: 26px;
  }

  .score-block {
    align-items: flex-start;
    gap: 16px;
    margin-top: 18px;
  }

  .dim-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .dim-value {
    font-size: 27px;
  }

  .qa-section {
    padding: 18px 16px;
  }

  .qa-head {
    flex-direction: column;
  }

  .qa-head-actions {
    align-items: flex-start;
    text-align: left;
  }

  .qa-detail summary {
    gap: 9px;
    padding: 12px;
  }

  .qa-summary-text {
    font-size: 13.5px;
  }

  .qa-detail-body {
    padding: 14px;
  }

  .overall-card {
    padding: 20px 18px;
  }

  .cta-row .btn-large {
    width: 100%;
  }
}

@media (max-width: 640px) {
  .sample-cta .btn-large {
    width: 100%;
  }
}

@media (prefers-reduced-motion: reduce) {
  .qa-detail summary,
  .qa-detail summary::after,
  .dim-card,
  .focus-pill {
    transition: none;
  }
}
</style>

<!-- ================================================================
     报告页改版层：编辑式诊断报告（Ink & Paper Editorial Pass）
     ----------------------------------------------------------------
     目的：把原本「BI 仪表盘」式的卡片堆叠，改成杂志 / 诊断书的阅读
     节奏——总分做成宋体大字，圆环与雷达收细为 1-3px 去渐变线条，
     逐题复盘改双栏细线分隔，STAR 改横向四段，训练计划改日历带，
     章节之间用「1px 细线 + mono 大字距小节标 + 宋体大标题」分区。
     原则：只加不改——本块置于文件末尾，用同等或更高特异性选择器
     覆盖上方既有规则；不删原有 class，不动 script、模板结构与
     任何交互逻辑；珊瑚色只用于总分、当前节点与关键建议标记。
     ================================================================ -->
<style scoped>
/* ---- 0. 局部派生 token：保证浅色纸面优先，暗色也不出现深色大块 ---- */
.report-page {
  --rp-copy: var(--ink-2);
  --rp-hair: var(--line);
  --rp-radius: 2px;
  --rp-gap: 34px;
  max-width: 100%;
  gap: var(--rp-gap);
}

/* 深色模式：报告页跟随深蓝主题，不再强制纸白。
   只在 .report-page 作用域内映射语义色，保证纯深色。 */
:root[data-theme="dark"] .report-page {
  color-scheme: dark;
  --rp-copy: #C7CEDD;
  --rp-hair: rgba(238, 242, 250, 0.14);
  --bg: #0A1020;
  --surface: #111A2E;
  --surface-soft: #0C1424;
  --surface-strong: #16213A;
  --border: rgba(238, 242, 250, 0.14);
  --border-strong: rgba(238, 242, 250, 0.28);
  --text: #EEF2FA;
  --text-soft: #C7CEDD;
  --text-muted: #8A94A8;
  --ink: #EEF2FA;
  --ink-2: #C7CEDD;
  --line: rgba(238, 242, 250, 0.14);
  --line-strong: rgba(238, 242, 250, 0.28);
  --muted: #8A94A8;
  --primary: #EEF2FA;
  --primary-strong: #FFFFFF;
  --primary-soft: rgba(238, 242, 250, 0.08);
  --primary-ink: #EEF2FA;
  --primary-soft-ink: #C7CEDD;
  --on-primary: #0A1020;
  --primary-line: rgba(238, 242, 250, 0.22);
  --accent: #E0965F;
  --accent-soft: rgba(224, 150, 95, 0.18);
  --signal: #E0965F;
  --signal-deep: #EFB48C;
  --on-accent: #0A1020;
  --success: #7FD1A4;
  --success-soft: rgba(127, 209, 164, 0.12);
  --success-line: rgba(127, 209, 164, 0.32);
  --warning: #E8C67A;
  --warning-soft: rgba(232, 198, 122, 0.12);
  --warning-line: rgba(232, 198, 122, 0.34);
  --danger: #F08A70;
  --danger-ink: #FBD3C7;
  --danger-soft: rgba(240, 138, 112, 0.14);
  --danger-soft-strong: rgba(240, 138, 112, 0.22);
  --danger-line: rgba(240, 138, 112, 0.34);
  --jade: #5BD3AE;
  --amber: #F2B75E;
  --cobalt: #7C9CFF;
  --plum: #C09AF0;
  --glow: 0 0 0 1px rgba(224, 150, 95, 0.18);
  --panel-grad: none;
  --shadow-card: none;
  --shadow-md: none;
  padding: 26px clamp(16px, 3vw, 40px) 44px;
  border-radius: var(--rp-radius);
  background: transparent;
  color: var(--text);
}

:root[data-theme="dark"] .report-page .btn-primary,
:root[data-theme="dark"] .report-page .btn-primary:hover:not(:disabled),
:root[data-theme="dark"] .report-page .brand-mark {
  border-color: var(--accent);
  background: var(--accent);
  color: var(--on-accent);
}

/* 页面入场动画交给排版节奏，避免逐块弹跳的仪表盘感 */
.report-page > * {
  animation: none;
}

/* ---- 1. 顶部品牌条：收成为杂志刊眉 ---- */
.report-page .report-topbar {
  padding-bottom: 12px;
  border-bottom: 1px solid var(--rp-hair);
}

.report-page .brand-mark {
  border-radius: var(--rp-radius);
  box-shadow: none;
}

.report-page .report-back {
  font-size: 10.5px;
  letter-spacing: 0.18em;
}

/* ---- 2. 卡片外壳：本页一律去边框 / 去阴影 / 去大圆角 ---- */
.report-page .card,
.report-page .card:hover {
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  background-image: none;
  box-shadow: none;
}

.report-page .card-head {
  margin-bottom: 14px;
}

/* 标题前的珊瑚短竖线改为 1px 墨线，避免每节都在喊话 */
.report-page .card-title::before {
  width: 16px;
  height: 1px;
  border-radius: 0;
  background: var(--line-strong);
}

.report-page .card-title {
  font-size: 19px;
  font-weight: 600;
}

/* 分享面板仍需边界，但只留 1px 细线，不做浮起卡片 */
.report-page .card.share-card {
  padding: 18px 20px;
  border: 1px solid var(--rp-hair);
  border-radius: var(--rp-radius);
  background: var(--surface);
  box-shadow: none;
}

.report-page .share-qrcode {
  border-radius: var(--rp-radius);
}

/* 其余区块一律以「顶部 1px 细线」分区，形成杂志分栏感 */
.report-page .card:not(.share-card) {
  padding-top: 28px;
  border-top: 1px solid var(--rp-hair);
}

/* ---- 3. 章节节奏：细线 + mono 小节标 + 宋体大标题 ---- */
.report-page .mono-label {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 9.5px;
  letter-spacing: 0.22em;
}

.report-page .mono-label::before {
  content: "";
  flex: 0 0 auto;
  width: 18px;
  height: 1px;
  background: var(--line-strong);
}

.report-page .mono-label::after {
  content: "";
  flex: 1 1 auto;
  height: 1px;
  background: var(--rp-hair);
}

/* 题内小标签只留文字，不铺引导线 */
.report-page .q-block .mono-label,
.report-page .retake-head .mono-label,
.report-page .reference-block .mono-label {
  display: block;
  font-size: 9px;
  letter-spacing: 0.18em;
}

.report-page .q-block .mono-label::before,
.report-page .q-block .mono-label::after,
.report-page .retake-head .mono-label::before,
.report-page .retake-head .mono-label::after,
.report-page .reference-block .mono-label::before,
.report-page .reference-block .mono-label::after {
  content: none;
}

/* eyebrow 自带一条珊瑚线，撤掉全局 ::before 造成的重复线 */
.report-page .eyebrow::before {
  display: none;
}

.report-page .sec-head {
  gap: 6px;
  margin-bottom: 18px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--rp-hair);
}

.report-page .sec-head h2 {
  font-size: 26px;
  font-weight: 700;
  letter-spacing: -0.035em;
}

.report-page .dim-block,
.report-page .next-step {
  padding-top: 28px;
  border-top: 1px solid var(--rp-hair);
}

/* ---- 4. 第一屏：编辑式大字总分 ---- */
.report-page .report-hero {
  display: grid;
  grid-template-columns: minmax(0, 1.32fr) minmax(0, 0.68fr);
  gap: 34px;
  padding: 6px 0 26px;
  border: 0;
  border-radius: 0;
  background: transparent;
  background-image: none;
  box-shadow: none;
}

.report-page .report-title {
  margin-top: 12px;
  font-size: clamp(28px, 3.4vw, 42px);
}

.report-page .report-sub {
  margin-top: 8px;
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.14em;
}

.report-page .score-block {
  gap: 30px;
  margin-top: 26px;
  padding-bottom: 22px;
  border-bottom: 1px solid var(--rp-hair);
}

.report-page .score-copy {
  gap: 12px;
}

/* 判断语：宋体，不再像副标题指标 */
.report-page .headline {
  font-family: var(--serif);
  font-size: 17px;
  line-height: 1.75;
  letter-spacing: -0.02em;
  color: var(--rp-copy);
}

/* ---- 4b. 细圆环（子组件 ScoreRing，沿用其 SVG 算法只改描边） ----
   选择器多带一层容器，特异性高于子组件自身的 scoped 规则。 */
.report-page .score-block :deep(.report-score-ring),
.report-page .score-block :deep(.report-score-ring svg) {
  width: clamp(168px, 19vw, 232px);
  height: clamp(168px, 19vw, 232px);
}

.report-page .score-block :deep(.ring-track),
.report-page .score-block :deep(.ring-fill) {
  stroke-width: 2.5;
}

.report-page .score-block :deep(.ring-track) {
  stroke: var(--line);
}

.report-page .score-block :deep(.ring-fill) {
  stroke: var(--ink);
  transition: stroke-dashoffset 0.7s var(--ease);
}

.report-page .score-block :deep(.ring-center) {
  gap: 0;
}

/* 总分：宋体大字，墨色为主 */
.report-page .score-block :deep(.ring-number) {
  font-family: var(--serif);
  font-size: clamp(76px, 8vw, 118px);
  font-weight: 700;
  line-height: 0.92;
  letter-spacing: -0.055em;
  color: var(--ink);
  animation: none;
}

/* 珊瑚只给一条 2px 下划线，不整屏上色 */
.report-page .score-block :deep(.ring-center)::after {
  content: "";
  width: 42px;
  height: 2px;
  margin-top: 8px;
  background: var(--signal);
}

.report-page .score-block :deep(.ring-label) {
  margin-top: 6px;
  font-size: 8.5px;
  letter-spacing: 0.24em;
}

/* ---- 4c. 六维雷达：去渐变去发光，1px 网格 + 极淡玉绿数据面 ---- */
.report-page .hero-radar {
  gap: 10px;
  padding-left: 30px;
  border-left: 1px solid var(--rp-hair);
}

.report-page :deep(.dimension-radar) {
  max-width: 288px;
}

.report-page :deep(.radar-grid),
.report-page :deep(.radar-axis) {
  stroke: var(--line);
  stroke-width: 1;
}

.report-page :deep(.radar-area) {
  fill: color-mix(in srgb, var(--jade) 10%, transparent);
  filter: none;
}

.report-page :deep(.radar-line) {
  stroke: var(--jade);
  stroke-width: 1;
}

.report-page :deep(.radar-dot) {
  fill: var(--surface);
  stroke: var(--jade);
  stroke-width: 1;
}

.report-page :deep(.radar-value) {
  fill: var(--jade);
  font-size: 10px;
}

.report-page :deep(.radar-label) {
  fill: var(--muted);
  font-size: 10.5px;
}

.report-page .radar-caption {
  margin-top: 8px;
  letter-spacing: 0.18em;
}

/* ---- 5. 徽标 / 标签 / 按钮：一律收到 2px 直角，取消胶囊与大圆角 ---- */
.report-page .pill,
.report-page .badge,
.report-page .tag,
.report-page .focus-pill,
.report-page .btn {
  border-radius: var(--rp-radius);
}

.report-page .pill {
  height: 24px;
  font-size: 9.5px;
  letter-spacing: 0.1em;
}

.report-page .pill-signal {
  border-color: var(--line-strong);
  background: transparent;
  color: var(--signal-deep);
}

/* 元信息不再是灰盒，改成 mono 小字 + 中点分隔 */
.report-page .meta-row {
  gap: 0;
  margin-top: 18px;
}

.report-page .meta-row .badge {
  height: auto;
  padding: 0;
  border: 0;
  background: none;
  color: var(--muted);
  font-size: 10.5px;
  letter-spacing: 0.12em;
}

.report-page .meta-row .badge + .badge::before {
  content: "·";
  margin: 0 10px;
  color: var(--line-strong);
}

.report-page .meta-row .verdict-reject,
.report-page .meta-row .verdict-hold,
.report-page .meta-row .verdict-pass {
  border: 0;
  background: none;
  color: var(--muted);
}

.report-page .tag,
.report-page .tag-neutral {
  padding: 2px 8px;
  border: 1px solid var(--rp-hair);
  background: transparent;
  color: var(--muted);
  font-family: var(--mono);
  font-size: 9.5px;
  font-weight: 500;
  letter-spacing: 0.08em;
}

.report-page .badge-ongoing {
  border-color: color-mix(in srgb, var(--signal) 55%, transparent);
  background: transparent;
  color: var(--signal-deep);
}

.report-page .btn {
  height: 36px;
  padding: 0 16px;
  border-color: var(--line-strong);
  background: transparent;
  color: var(--text);
  font-size: 13px;
  transition: border-color 0.16s ease, color 0.16s ease, background 0.16s ease;
}

.report-page .btn:hover:not(:disabled) {
  border-color: var(--ink);
  background: transparent;
  color: var(--ink);
  transform: none;
  box-shadow: none;
}

.report-page .btn-small {
  height: 30px;
  padding: 0 12px;
  font-size: 12px;
}

.report-page .btn-large {
  height: 44px;
  padding: 0 22px;
  font-size: 14px;
}

/* 关键动作（再练一次 / 今日打卡）才用珊瑚实心 */
.report-page .btn-signal,
.report-page .btn-signal:hover:not(:disabled) {
  border-color: var(--signal);
  background: var(--signal);
  color: var(--cream);
}

.report-page .btn-ghost {
  border-color: transparent;
  color: var(--muted);
}

.report-page .btn-ghost:hover:not(:disabled) {
  border-color: var(--line-strong);
  color: var(--ink);
}

.report-page .btn-danger {
  border-color: var(--danger-line);
  background: transparent;
  color: var(--danger);
}

.report-page .btn-danger:hover:not(:disabled) {
  border-color: var(--danger);
  background: transparent;
  color: var(--danger);
}

/* 主操作保留墨色实底，细线按钮只做次要动作 */
.report-page .btn-primary,
.report-page .btn-primary:hover:not(:disabled) {
  border-color: var(--ink);
  background: var(--ink);
  color: var(--cream);
}

.report-page .btn-primary:disabled {
  border-color: var(--line-strong);
  background: transparent;
  color: var(--muted);
}

/* ---- 6. 能力维度：文字栏 + 细线，取消六只彩色小盒 ---- */
.report-page .dim-grid {
  gap: 0 22px;
}

.report-page .dim-card {
  gap: 6px;
  padding: 12px 0;
  border: 0;
  border-top: 1px solid var(--rp-hair);
  border-radius: 0;
  background: transparent;
  transition: none;
}

.report-page .dim-card:hover {
  border-color: var(--rp-hair);
}

.report-page .dim-card:hover .dim-value {
  color: var(--ink);
}

.report-page .dim-en {
  font-size: 9px;
  letter-spacing: 0.14em;
}

.report-page .dim-value {
  font-family: var(--mono);
  font-size: 24px;
  font-weight: 500;
  letter-spacing: -0.02em;
  color: var(--ink);
}

.report-page .dim-value.is-low {
  color: var(--signal);
}

.report-page .dim-track {
  height: 2px;
  border-radius: 0;
  background: var(--rp-hair);
}

.report-page .dim-fill {
  border-radius: 0;
  background: var(--ink);
}

/* ---- 7. AI 总评：正文栏，不做卡片 ---- */
.report-page .overall-card h2 {
  margin-top: 8px;
  font-size: 26px;
  font-weight: 700;
}

.report-page .overall-text {
  margin-top: 12px;
  max-width: 74ch;
  font-size: 15.5px;
  line-height: 1.85;
  color: var(--rp-copy);
}

/* ---- 8. 逐题复盘：两栏编辑式，1px 横线分题、1px 竖线分栏 ---- */
.report-page .qa-section .sec-head {
  margin-bottom: 6px;
  padding-bottom: 14px;
}

.report-page #qa-detail-list {
  margin-top: 4px;
}

.report-page .qa-detail {
  padding: 0;
  border: 0;
  border-top: 1px solid var(--rp-hair);
  border-radius: 0;
  background: transparent;
  overflow: visible;
  /* 逐题列表较长时，屏幕外题目延后渲染，减少首屏布局与绘制开销。 */
  content-visibility: auto;
  contain-intrinsic-size: auto 72px;
}

.report-page .qa-detail + .qa-detail {
  margin-top: 0;
}

.report-page .qa-detail:last-of-type {
  border-bottom: 1px solid var(--rp-hair);
}

.report-page .qa-detail summary {
  gap: 14px;
  padding: 15px 2px;
  background: transparent;
}

.report-page .qa-detail summary:hover {
  background: transparent;
}

.report-page .qa-detail summary:hover .qa-summary-text {
  color: var(--signal-deep);
}

.report-page .qa-detail[open] summary {
  border-bottom: 0;
  padding-bottom: 4px;
}

.report-page .q-no {
  font-size: 11px;
  letter-spacing: 0.14em;
  color: var(--muted);
}

.report-page .qa-summary-text {
  font-size: 16px;
  font-weight: 600;
  transition: color 0.16s ease;
}

.report-page .qa-summary-score {
  font-family: var(--mono);
  font-size: 12px;
  font-weight: 500;
  color: var(--muted);
}

.report-page .qa-summary-score.is-low {
  color: var(--signal);
}

/* 两栏：左＝题目与原回答，右＝改进建议。
   竖细线用右栏的 1px 左边框实现，这样跨栏的「参考答案与 STAR」
   不会被一条悬空竖线穿过；栏间距与竖线由局部变量驱动，
   窄屏只需把变量归零即可整体回退单栏。 */
.report-page .qa-detail-body {
  --rp-col-pad: 22px;
  --rp-divider: 1px solid var(--rp-hair);
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  /* dense：显式列 + 自动行的项按「本列第一个空行」排布，
     稀疏流会把右栏整体推到左栏之下，两栏就无法并列。 */
  grid-auto-flow: row dense;
  gap: 20px 44px;
  align-content: start;
  padding: 6px 0 24px;
  border-top: 0;
}

.report-page .qa-detail-body > * {
  min-width: 0;
  margin-top: 0;
}

/* 左栏：题目与原回答 */
.report-page .qa-detail-body > .qa-meta-row,
.report-page .qa-detail-body > .answer-block,
.report-page .qa-detail-body > .retake-block,
.report-page .qa-detail-body > .qa-recording,
.report-page .qa-detail-body > .recording-empty {
  grid-column: 1;
  padding-right: var(--rp-col-pad);
}

/* 右栏：做得好 / 证据 / 建议，统一靠左 1px 竖细线与左栏分隔 */
.report-page .qa-detail-body > .q-block {
  grid-column: 2;
  padding-left: var(--rp-col-pad);
  border-left: var(--rp-divider);
}

.report-page .qa-detail-body > .qa-meta-row + .q-block {
  grid-column: 1;
  padding-left: 0;
  border-left: 0;
  padding-right: var(--rp-col-pad);
}

.report-page .qa-detail-body > .qa-feedback-row {
  grid-column: 2;
  padding-left: var(--rp-col-pad);
  border-left: var(--rp-divider);
}

/* 参考答案与 STAR 跨两栏，给 STAR 足够的横向空间 */
.report-page .qa-detail-body > .reference-block {
  grid-column: 1 / -1;
  padding-left: 0;
  padding-right: 0;
  border-left: 0;
}

.report-page .qa-detail-body > .fix-block {
  grid-column: 2;
  padding-left: var(--rp-col-pad);
}

/* 追问属于「你的作答」，留在左栏 */
.report-page .qa-detail-body > .follow-up-row {
  grid-column: 1;
  padding-right: var(--rp-col-pad);
}

.report-page .q-text {
  font-size: 15.5px;
  line-height: 1.85;
  color: var(--rp-copy);
}

.report-page .answer-block {
  padding: 2px 0 2px 14px;
  border-left: 1px solid var(--rp-hair);
}

.report-page .answer-text {
  margin-top: 4px;
  max-width: 62ch;
  font-size: 15.5px;
  line-height: 1.85;
  color: var(--rp-copy);
}

.report-page .qa-text {
  font-size: 14.5px;
  line-height: 1.8;
  color: var(--rp-copy);
}

.report-page .qa-label {
  color: var(--muted);
  font-family: var(--mono);
  font-size: 9.5px;
  font-weight: 500;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}

.report-page .feedback-list,
.report-page .evidence-text,
.report-page .evidence-note {
  font-size: 14.5px;
  line-height: 1.8;
  color: var(--rp-copy);
}

/* 列表符号：小方点，不用蓝紫圆点 */
.report-page .feedback-list li::before {
  top: 11px;
  width: 4px;
  height: 4px;
  border-radius: 0;
  background: var(--ink);
  opacity: 1;
}

.report-page .feedback-list.improvements li::before {
  background: var(--jade);
}

.report-page .plain-list li::before {
  top: 11px;
  width: 4px;
  height: 4px;
  border-radius: 0;
  background: var(--jade);
  opacity: 1;
}

.report-page .plain-list.weakness li::before {
  background: var(--signal);
}

.report-page .plain-list,
.report-page .plain-list li {
  font-size: 14.5px;
  line-height: 1.8;
}

/* 编号建议：mono 序号 + 宋体短句 + 细线分隔，不用彩色圆圈 */
.report-page .numbered-list {
  gap: 0;
}

.report-page .numbered-list li {
  padding: 10px 0 10px 34px;
  border-bottom: 1px solid var(--rp-hair);
  color: var(--rp-copy);
  font-size: 14.5px;
  line-height: 1.8;
}

.report-page .numbered-list li:last-child {
  border-bottom: 0;
}

.report-page .numbered-list li::before {
  top: 10px;
  width: auto;
  height: auto;
  border-radius: 0;
  background: none;
  color: var(--signal);
  font-family: var(--mono);
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.06em;
}

/* 证据链：细线 + 引用竖线，取消底色块 */
.report-page .evidence-item {
  padding: 12px 0;
  border-bottom: 1px solid var(--rp-hair);
}

.report-page .evidence-quote {
  padding: 2px 0 2px 12px;
  border: 0;
  border-left: 2px solid var(--line-strong);
  border-radius: 0;
  background: transparent;
  color: var(--muted);
  font-size: 13.5px;
  line-height: 1.8;
}

/* 追问 / 录像 / 重答：同样退化为细线分区 */
.report-page .follow-up-row {
  gap: 10px;
  padding: 14px 0;
  border: 0;
  border-top: 1px solid var(--rp-hair);
  background: transparent;
}

.report-page .follow-up-row .bubble,
.report-page .bubble {
  max-width: 100%;
  padding: 10px 0 10px 14px;
  border: 0;
  border-left: 1px solid var(--rp-hair);
  border-radius: 0;
  background: transparent;
  color: var(--rp-copy);
  font-size: 14.5px;
}

.report-page .qa-recording {
  padding-top: 6px;
}

.report-page .qa-recording-body {
  gap: 12px;
  padding-top: 12px;
}

.report-page .recording-video {
  border-radius: var(--rp-radius);
  box-shadow: none;
}

.report-page .recording-transcript-wrap {
  padding: 12px 0 0;
  border: 0;
  border-top: 1px solid var(--rp-hair);
  background: transparent;
}

.report-page .retake-block {
  margin: 0;
  padding: 14px 0 0;
  border: 0;
  border-top: 1px solid var(--rp-hair);
  background: transparent;
}

.report-page .retake-grid {
  gap: 0;
  margin-top: 12px;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
}

.report-page .retake-card {
  gap: 6px;
  padding: 0 14px;
  border: 0;
  border-left: 1px solid var(--rp-hair);
  border-radius: 0;
  background: transparent;
}

.report-page .retake-card.is-current {
  border-left: 2px solid var(--signal);
  box-shadow: none;
}

.report-page .retake-score {
  font-family: var(--mono);
  font-size: 20px;
  font-weight: 500;
}

/* 参考答案与 STAR：去盒，改细线 */
.report-page .reference-block {
  padding: 14px 0 0;
  border: 0;
  border-top: 1px solid var(--rp-hair);
  border-radius: 0;
  background: transparent;
}

.report-page .reference-title {
  margin: 6px 0 8px;
  font-size: 15px;
}

/* ---- 9. STAR 四步：一行四段横向 + 列间 1px 竖细线 ---- */
.report-page .star-detail {
  margin-top: 12px;
  padding: 0;
  border: 0;
  background: transparent;
}

.report-page .star-detail summary {
  font-size: 10.5px;
  letter-spacing: 0.16em;
}

.report-page .star-detail[open] {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0;
  margin-top: 12px;
}

.report-page .star-detail > summary {
  grid-column: 1 / -1;
  margin-bottom: 12px;
}

.report-page .star-detail > .qa-text {
  min-width: 0;
  padding: 2px 14px 2px 0;
  font-size: 13px;
  line-height: 1.78;
}

.report-page .star-detail > .qa-text + .qa-text {
  padding-left: 14px;
  border-left: 1px solid var(--rp-hair);
}

/* 每段：mono 小标（S/T/A/R）在上，正文在下 */
.report-page .star-detail .qa-text b {
  display: block;
  margin-bottom: 7px;
  font-family: var(--mono);
  font-size: 9.5px;
  font-weight: 500;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--muted);
}

/* A 行动＝当前重点段，用 2px 珊瑚线标记（本页唯一的 STAR 珊瑚） */
.report-page .star-detail .qa-text:nth-of-type(3) {
  padding-left: 14px;
  border-left: 2px solid var(--signal);
}

.report-page .star-detail .qa-text:nth-of-type(3) b {
  color: var(--signal-deep);
}

/* ---- 10. 可以这样改：关键建议标记（珊瑚 2px 线 + 宋体短标） ---- */
.report-page .fix-block {
  padding: 12px 0 12px 16px;
  border: 0;
  border-left: 2px solid var(--signal);
  border-radius: 0;
  background: transparent;
}

.report-page .fix-title {
  font-size: 15px;
}

.report-page .fix-text {
  margin-top: 4px;
  font-size: 15px;
  line-height: 1.85;
  color: var(--rp-copy);
}

.report-page .qa-feedback-row {
  gap: 12px;
  padding: 12px 0 0;
  border-top: 1px solid var(--rp-hair);
}

.report-page .qa-feedback-label {
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.12em;
  color: var(--muted);
}

/* ---- 11. 岗位匹配 / 知识点：数字用 mono，进度条收成 2px 细线 ---- */
.report-page .job-match-head {
  gap: 12px;
  margin-bottom: 16px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--rp-hair);
}

.report-page .job-match-score {
  font-family: var(--mono);
  font-size: 30px;
  font-weight: 500;
  color: var(--ink);
}

.report-page .knowledge-list {
  gap: 0;
}

.report-page .knowledge-row {
  padding: 12px 0;
  border-bottom: 1px solid var(--rp-hair);
}

.report-page .knowledge-row:last-child {
  border-bottom: 0;
}

.report-page .knowledge-top {
  font-size: 14px;
}

.report-page .error-list {
  display: grid;
  gap: 0;
}

.report-page .error-row {
  padding: 12px 0;
  border-bottom: 1px solid var(--rp-hair);
}

.report-page .error-row:last-child {
  border-bottom: 0;
}

.report-page .error-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 14px;
}

.report-page .bar-track {
  height: 2px;
  margin-top: 8px;
  border-radius: 0;
  background: var(--rp-hair);
}

.report-page .bar-fill {
  border-radius: 0;
  background: var(--jade);
}

.report-page .env-events-list,
.report-page .difficulty-change-list {
  gap: 0;
}

.report-page .env-events-list li,
.report-page .difficulty-change-list li {
  padding: 9px 0;
  border-bottom: 1px solid var(--rp-hair);
}

.report-page .env-events-list li:last-child,
.report-page .difficulty-change-list li:last-child {
  border-bottom: 0;
}

/* ---- 12. 训练计划：横向日历带 + mono 图例 ---- */
.report-page #training-plan-body {
  display: flex;
  flex-direction: column;
  gap: 22px;
}

.report-page .training-group {
  gap: 12px;
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
}

.report-page .training-group + .training-group {
  margin-top: 0;
  padding-top: 18px;
  border-top: 1px solid var(--rp-hair);
}

.report-page .training-group-head {
  gap: 12px;
}

.report-page .training-group-head strong {
  font-family: var(--serif);
  font-size: 16px;
  font-weight: 600;
  letter-spacing: -0.02em;
}

/* 今日节点：珊瑚 2px 左线，替代虚线彩盒 */
.report-page .training-today {
  gap: 16px;
  padding: 10px 0 10px 16px;
  border: 0;
  border-left: 2px solid var(--signal);
  border-radius: 0;
  background: transparent;
}

.report-page .training-task p {
  font-size: 14.5px;
  line-height: 1.75;
  color: var(--rp-copy);
}

/* 今日主按钮：珊瑚实底（模板用的是 btn-primary） */
.report-page .training-today .btn-primary,
.report-page .training-today .btn-primary:hover:not(:disabled) {
  border-color: var(--signal);
  background: var(--signal);
  color: var(--cream);
}

.report-page .training-today .btn-primary:disabled {
  border-color: var(--line-strong);
  background: transparent;
  color: var(--muted);
}

.report-page .training-days {
  margin-top: 2px;
}

.report-page .training-days summary {
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

/* 日历带：等宽小格，1px 细线边框，圆角 2px */
.report-page .training-day-list {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(0, 1fr);
  gap: 0;
  margin: 14px 0 0;
}

.report-page .training-day-list > li {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  min-width: 0;
  padding: 10px 10px 12px;
  border: 1px solid var(--rp-hair);
  border-left-width: 0;
  border-radius: 0 var(--rp-radius) var(--rp-radius) 0;
  background: transparent;
  font-size: 12px;
}

.report-page .training-day-list > li:first-child {
  border-left-width: 1px;
  border-radius: var(--rp-radius) 0 0 var(--rp-radius);
}

.report-page .training-day-list > li .tag {
  padding: 0;
  border: 0;
  background: none;
  font-size: 9.5px;
  letter-spacing: 0.12em;
  color: var(--muted);
}

.report-page .training-task-text {
  flex: none;
  width: 100%;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--muted);
  display: -webkit-box;
  -webkit-line-clamp: 4;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

/* 已完成：玉绿淡底 + 玉绿字 */
.report-page .training-day-list > li.done {
  background: color-mix(in srgb, var(--jade) 9%, transparent);
  border-color: color-mix(in srgb, var(--jade) 32%, var(--rp-hair));
}

.report-page .training-day-list > li.done .tag,
.report-page .training-day-list > li.done .badge {
  color: var(--jade);
}

.report-page .training-day-list > li.done .training-task-text {
  color: var(--jade);
  text-decoration: none;
}

/* 当前待打卡：珊瑚描边（第一条未完成格） */
.report-page .training-day-list > li:not(.done):not(li:not(.done) ~ li:not(.done)) {
  border-color: var(--signal);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--signal) 40%, transparent);
}

.report-page .training-day-list > li:not(.done):not(li:not(.done) ~ li:not(.done)) .tag {
  color: var(--signal-deep);
}

/* 图例：一行 mono 小字距 */
.report-page #training-plan-body::after {
  content: "已完成 · 今日 · 待解锁";
  margin-top: 4px;
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
}

/* ---- 13. 优势 / 短板 / 建议：三栏文字，不装盒子 ---- */
.report-page .report-grid {
  gap: 0;
  padding: 4px 0 0;
  border-top: 1px solid var(--rp-hair);
}

.report-page .report-card {
  min-width: 0;
  padding: 20px 24px 4px;
  border: 0;
  border-left: 1px solid var(--rp-hair);
  border-radius: 0;
  background: transparent;
}

.report-page .report-card:first-child {
  padding-left: 0;
  border-left: 0;
}

.report-page .report-card h3 {
  margin-bottom: 12px;
  font-family: var(--serif);
  font-size: 17px;
  font-weight: 700;
  letter-spacing: -0.025em;
  color: var(--ink);
}

/* ---- 14. 示例条 / 快体验 / 反馈表：全部去彩色盒 ---- */
.report-page .sample-strip {
  gap: 14px;
  padding: 12px 0;
  border: 0;
  border-top: 1px solid var(--rp-hair);
  border-bottom: 1px solid var(--rp-hair);
  border-radius: 0;
  background: transparent;
}

.report-page .card.quick-highlight,
.report-page .card.sample-cta {
  padding-top: 26px;
  border-top: 1px solid var(--rp-hair);
}

.report-page .feedback-form,
.report-page #feedback-list {
  gap: 6px;
}

.report-page .feedback-form .label {
  margin-top: 10px;
}

.report-page .star-btn {
  font-size: 19px;
  color: var(--line-strong);
}

.report-page .star-btn:hover {
  transform: none;
}

.report-page .star-btn.star-on,
.report-page .star-on {
  color: var(--amber);
}

.report-page .radio-row,
.report-page .switch-grid {
  margin: 6px 0;
}

.report-page textarea {
  border-radius: var(--rp-radius);
  font-size: 14px;
  line-height: 1.7;
}

.report-page .sample-cta {
  padding-top: 22px;
  border-top: 1px solid var(--rp-hair);
}

/* ---- 15. 结尾「下一步」 ---- */
.report-page .next-step h2 {
  margin-top: 8px;
  font-size: 26px;
  font-weight: 700;
}

.report-page .focus-row {
  gap: 0;
  margin-top: 4px;
  border-top: 1px solid var(--rp-hair);
}

.report-page .focus-pill {
  min-height: 0;
  padding: 12px 16px 12px 0;
  border: 0;
  border-bottom: 1px solid var(--rp-hair);
  border-radius: 0;
  color: var(--rp-copy);
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
  transition: color 0.16s ease;
}

.report-page .focus-pill + .focus-pill {
  padding-left: 16px;
  border-left: 1px solid var(--rp-hair);
}

.report-page .focus-pill:hover {
  border-color: var(--rp-hair);
  color: var(--signal-deep);
}

.report-page .cta-row {
  gap: 8px;
  margin-top: 24px;
}

.report-page .cta-note,
.report-page .hero-note,
.report-page .field-hint,
.report-page .evidence-missing {
  font-size: 12px;
  line-height: 1.75;
  color: var(--muted);
}

/* ---- 16. 响应式：1440 / 1024 / 390 ---- */
@media (max-width: 1440px) {
  .report-page {
    --rp-gap: 32px;
  }
}

@media (max-width: 1024px) {
  .report-page {
    --rp-gap: 28px;
  }

  .report-page .report-hero {
    grid-template-columns: minmax(0, 1fr);
    gap: 26px;
  }

  .report-page .hero-radar {
    padding: 22px 0 0;
    border-top: 1px solid var(--rp-hair);
    border-left: 0;
  }

  .report-page :deep(.dimension-radar) {
    max-width: 320px;
  }

  .report-page .dim-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    column-gap: 20px;
  }

  .report-page .star-detail[open] {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    row-gap: 18px;
  }

  /* 折成两列后，重点段仍用 2px 珊瑚线标记 */
  .report-page .star-detail > .qa-text:nth-of-type(odd) {
    padding-left: 0;
    border-left: 0;
  }

  .report-page .star-detail > .qa-text:nth-of-type(3) {
    padding-left: 14px;
    border-left: 2px solid var(--signal);
  }

  .report-page .qa-detail-body {
    column-gap: 34px;
  }
}

@media (max-width: 760px) {
  .report-page {
    --rp-gap: 24px;
  }

  .report-page .report-title {
    font-size: 25px;
  }

  .report-page .sec-head h2,
  .report-page .overall-card h2,
  .report-page .next-step h2 {
    font-size: 22px;
  }

  /* 总分块折行，圆环居中不溢出 */
  .report-page .score-block {
    flex-direction: column;
    align-items: center;
    gap: 18px;
    text-align: center;
  }

  .report-page .score-copy {
    align-items: center;
    width: 100%;
  }

  .report-page .pill-row,
  .report-page .meta-row {
    justify-content: center;
  }

  .report-page .score-block :deep(.report-score-ring),
  .report-page .score-block :deep(.report-score-ring svg) {
    width: 176px;
    height: 176px;
  }

  .report-page .score-block :deep(.ring-number) {
    font-size: clamp(64px, 19vw, 84px);
  }

  .report-page .headline {
    font-size: 16px;
  }

  .report-page :deep(.dimension-radar) {
    max-width: 100%;
    margin: 0 auto;
  }

  .report-page .dim-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    column-gap: 16px;
  }

  .report-page .dim-value {
    font-size: 21px;
  }

  /* 逐题复盘退回单栏：变量归零即可撤掉分栏竖线与栏间内边距 */
  .report-page .qa-detail-body {
    --rp-col-pad: 0px;
    --rp-divider: 0 solid transparent;
    display: flex;
    flex-direction: column;
    gap: 18px;
    padding-bottom: 20px;
  }

  .report-page .qa-summary-text {
    font-size: 15px;
    white-space: normal;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }

  .report-page .q-text,
  .report-page .answer-text,
  .report-page .fix-text {
    font-size: 15px;
  }

  /* STAR 折成单列，竖线改横线 */
  .report-page .star-detail[open] {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .report-page .star-detail > .qa-text,
  .report-page .star-detail > .qa-text + .qa-text {
    padding: 0 0 0 14px;
    border-left: 0;
    border-top: 1px solid var(--rp-hair);
    padding-top: 12px;
  }

  .report-page .star-detail .qa-text:nth-of-type(3) {
    padding-left: 14px;
    border-left: 2px solid var(--signal);
  }

  /* 日历带折成每行三格，避免横向溢出 */
  .report-page .training-day-list {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px;
  }

  .report-page .training-day-list > li {
    border-left-width: 1px;
    border-radius: var(--rp-radius);
    padding: 9px;
  }

  .report-page .training-task-text {
    -webkit-line-clamp: 3;
    font-size: 11px;
  }

  .report-page .training-today {
    flex-direction: column;
    align-items: stretch;
    gap: 12px;
  }

  .report-page .report-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }

  .report-page .report-card {
    padding: 18px 0;
    border-left: 0;
    border-top: 1px solid var(--rp-hair);
  }

  .report-page .report-card:first-child {
    border-top: 0;
  }

  .report-page .share-body {
    gap: 16px;
  }

  .report-page .focus-row {
    flex-direction: column;
  }

  .report-page .focus-pill + .focus-pill {
    padding-left: 0;
    border-left: 0;
  }

  .report-page .cta-row .btn {
    flex: 1 1 auto;
  }

  .report-page .cta-row .btn-large {
    width: 100%;
  }
}

@media (max-width: 390px) {
  .report-page .meta-row {
    flex-wrap: wrap;
    row-gap: 6px;
  }

  .report-page .training-day-list {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .report-page .score-block :deep(.report-score-ring),
  .report-page .score-block :deep(.report-score-ring svg) {
    width: 158px;
    height: 158px;
  }

  .report-page .score-block :deep(.ring-number) {
    font-size: 66px;
  }
}

/* ---- 17. 无障碍动效 ---- */
@media (prefers-reduced-motion: reduce) {
  .report-page,
  .report-page * {
    animation: none !important;
    transition: none !important;
  }

  .report-page .score-block :deep(.ring-fill) {
    transition: none;
  }
}

/* ---- 18. 打印 / 导出：只留细线，去阴影与底色 ---- */
@media print {
  .report-page {
    gap: 18px;
  }

  .report-page .card,
  .report-page .card.share-card,
  .report-page .card.quick-highlight,
  .report-page .card.sample-cta,
  .report-page .report-hero,
  .report-page .training-day-list > li,
  .report-page .training-day-list > li.done {
    border-color: #d8d2c4 !important;
    background: none !important;
    box-shadow: none !important;
  }

  .report-page .qa-detail,
  .report-page .training-group,
  .report-page .knowledge-row,
  .report-page .report-card {
    break-inside: avoid;
    page-break-inside: avoid;
  }

  .report-page .cta-row,
  .report-page .qa-feedback-row,
  .report-page .evidence-jump,
  .report-page .qa-recording,
  .report-page .share-card,
  .report-page #report-feedback .actions,
  .report-page :deep(.ring-center)::after {
    display: none !important;
  }

  .report-page :deep(.ring-fill) {
    stroke: #111316 !important;
  }

  .report-page :deep(.radar-area) {
    fill: rgba(17, 19, 22, 0.06) !important;
  }
}
</style>

<style scoped>
/* Candidate-facing rehearsal notes. */
.report-page {
  max-width: 1240px;
  margin: 0 auto;
  padding: 8px 0 46px;
}

.report-page .report-topbar {
  min-height: 34px;
  border-bottom: 1px solid var(--cue-line);
}

.report-page .report-brand {
  display: none;
}

.report-page .report-back {
  color: var(--cue-muted);
  font-size: 11px;
}

/* P0：分数环 140px，三条诊断放分数右侧；证据卡独立成三栏 */
.report-page .report-hero {
  display: block;
  padding: 16px 0 12px;
  border-bottom: 1px solid var(--cue-line);
}

.report-page .report-hero .eyebrow {
  color: var(--cue-red-deep);
  font-family: var(--sans);
  font-size: 10px;
  font-weight: 650;
}

.report-page .report-title {
  margin: 10px 0 4px;
  color: var(--cue-ink);
  font-family: var(--sans);
  font-size: clamp(30px, 3.2vw, 44px);
  font-weight: 900;
  letter-spacing: -0.07em;
  line-height: 1.15;
}

.report-page .report-sub {
  color: var(--cue-muted);
  font-size: 11px;
}

.report-page .score-block {
  display: flex;
  align-items: center;
  gap: 24px;
  margin-top: 16px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--cue-line);
}

.report-page :deep(.score-ring) {
  width: 140px;
  height: 140px;
}

/* P0：分数环退到 140px，数字 72px，不再占首屏最大视觉 */
.report-page .score-block :deep(.report-score-ring),
.report-page .score-block :deep(.report-score-ring svg) {
  width: 140px;
  height: 140px;
}

.report-page .score-block :deep(.ring-number) {
  font-size: 72px;
}

.report-page .score-verdict {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.report-page .diagnosis {
  display: grid;
  gap: 7px;
  margin: 12px 0 0;
  padding: 0;
  list-style: none;
}

.report-page .diagnosis li {
  display: grid;
  grid-template-columns: 78px minmax(0, 1fr);
  gap: 10px;
  align-items: baseline;
  padding-top: 7px;
  border-top: 1px solid var(--cue-line);
}

.report-page .diagnosis li:first-child {
  padding-top: 0;
  border-top: 0;
}

.report-page .diagnosis-k {
  color: var(--cue-muted);
  font-size: 9px;
}

.report-page .diagnosis-v {
  color: var(--cue-ink);
  font-size: 12px;
  line-height: 1.7;
}

.report-page :deep(.ring-center) {
  color: var(--cue-ink);
}

.report-page :deep(.ring-label) {
  color: var(--cue-muted);
}

.report-page .score-copy {
  min-width: 0;
}

.report-page .score-delta {
  color: var(--cue-jade);
  font-size: 10px;
}

.report-page .headline {
  max-width: 560px;
  margin: 8px 0 12px;
  color: var(--cue-ink-2);
  font-family: var(--serif);
  font-size: 16px;
  line-height: 1.8;
}

.report-page .pill-row {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.report-page .pill {
  border: 1px solid var(--cue-line-strong);
  border-radius: 2px;
  color: var(--cue-muted);
  font-size: 9px;
}

.report-page .pill-signal {
  border-color: #d3a69d;
  color: var(--cue-red-deep);
}

.report-page .meta-row {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 8px;
}

.report-page .badge {
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--cue-muted);
  font-family: var(--mono);
  font-size: 9px;
}

.report-page .hero-note {
  margin-top: 8px;
  color: var(--cue-muted);
  font-size: 9px;
}

.report-page .hero-radar {
  display: none;
}

.report-page .hero-evidence {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-left: 22px;
  border-left: 1px solid var(--cue-line);
}

.report-page .guest-save-bar {
  display: flex;
  align-items: center;
  gap: 18px;
  margin: 0 0 18px;
  padding: 10px 12px;
  border-left: 2px solid var(--cue-amber);
  background: rgba(217, 164, 65, 0.08);
  color: var(--cue-muted);
  font-size: 10px;
}

.report-page .guest-save-link {
  margin-left: auto;
  color: var(--cue-red-deep);
  font-weight: 650;
  white-space: nowrap;
}

.hero-evidence-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--cue-line);
}

.hero-evidence-head span:last-child {
  color: var(--cue-ink);
  font-size: 13px;
  font-weight: 650;
}

.hero-evidence .evidence-top-card {
  min-height: 0;
  padding: 10px 0;
  border: 0;
  border-bottom: 1px solid var(--cue-line);
  background: transparent;
}

.hero-evidence .evidence-top-card:last-of-type {
  border-bottom: 0;
}

.hero-evidence .evidence-top-advice {
  margin: 5px 0 6px;
  font-size: 11px;
}

.hero-evidence .evidence-top-quote {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  font-size: 10px;
  line-height: 1.65;
}

.hero-evidence .evidence-top-link {
  padding-top: 5px;
  font-size: 9px;
}

.hero-evidence-empty {
  margin: 0;
  color: var(--cue-muted);
  font-size: 10px;
  line-height: 1.7;
}

.report-page .evidence-top {
  padding: 12px 0 24px;
  border-bottom: 1px solid var(--cue-line);
}

.report-page .sec-head {
  display: flex;
  flex-direction: row;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: flex-start;
  gap: 12px;
  margin-bottom: 14px;
  padding-bottom: 0;
  border-bottom: 0;
}

.report-page .mono-label {
  color: var(--cue-red-deep);
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.08em;
}

.report-page .sec-head h2 {
  margin: 0;
  color: var(--cue-ink);
  font-family: var(--sans);
  font-size: 25px;
  font-weight: 850;
  letter-spacing: -0.05em;
}

.report-page .sec-note {
  margin: 0;
  color: var(--cue-muted);
  font-size: 10px;
}

.evidence-top-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 13px;
  margin-top: 10px;
}

.evidence-top-card {
  display: flex;
  min-height: 190px;
  flex-direction: column;
  padding: 15px 16px 13px;
  border: 1px solid var(--cue-line);
  border-top: 3px solid var(--cue-jade);
  background: var(--cue-paper);
}

.evidence-top-index {
  color: var(--cue-muted);
  font-family: var(--mono);
  font-size: 9px;
}

.evidence-top-advice {
  margin: 8px 0 10px;
  color: var(--cue-ink);
  font-size: 12px;
  font-weight: 650;
  line-height: 1.65;
}

.evidence-top-quote {
  margin: 0;
  padding-left: 9px;
  border-left: 2px solid var(--cue-red);
  color: var(--cue-muted);
  font-family: var(--serif);
  font-size: 11px;
  line-height: 1.75;
}

.evidence-top-link {
  align-self: flex-start;
  margin-top: auto;
  padding-top: 10px;
  color: var(--cue-jade);
  font-size: 10px;
}

.report-page .dim-block {
  padding: 28px 0 30px;
  margin: 0;
  border-bottom: 1px solid var(--cue-line);
}

.report-page .dim-grid {
  display: flex;
  flex-direction: column;
  gap: 0;
  margin-top: 16px;
}

.report-page .dim-card {
  display: grid;
  grid-template-columns: 110px minmax(0, 1fr) 52px;
  align-items: center;
  gap: 16px;
  min-height: 44px;
  padding: 0;
  border: 0;
  border-bottom: 1px solid var(--cue-line);
  background: transparent;
}

.report-page .dim-card:last-child {
  border-bottom: 0;
}

.report-page .dim-en {
  display: none;
}

.report-page .dim-label {
  grid-column: 1;
  grid-row: 1;
  overflow: hidden;
  color: var(--cue-muted);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.report-page .dim-value {
  grid-column: 3;
  grid-row: 1;
  color: var(--cue-ink);
  font-family: var(--mono);
  font-size: 17px;
  text-align: right;
}

.report-page .dim-track {
  grid-column: 2;
  grid-row: 1;
  height: 7px;
  background: #dfe4db;
}

.report-page .dim-fill {
  height: 100%;
  background: var(--cue-jade);
}

.report-page .dim-value.is-low {
  color: var(--cue-red-deep);
}

.report-page .dim-card:has(.dim-value.is-low) .dim-fill {
  background: var(--cue-red);
}

.report-page .overall-card,
.report-page .qa-section,
.report-page .quick-highlight,
.report-page #report-feedback {
  margin-top: 22px;
  padding: 20px 22px;
  border: 1px solid var(--cue-line);
  border-radius: 2px;
  background: var(--cue-paper);
  box-shadow: none;
}

.report-page .qa-section {
  padding: 20px 0;
  border-right: 0;
  border-left: 0;
  background: transparent;
}

.report-page .qa-detail {
  border-top: 1px solid var(--cue-line);
}

.report-page .qa-detail summary {
  color: var(--cue-ink);
}

.report-page .qa-detail[open] summary {
  color: var(--cue-red-deep);
}

.report-page .qa-answer {
  background: var(--cue-chalk);
}

.report-page .qa-recording,
.report-page .qa-feedback-row {
  border-radius: 2px;
}

@media (max-width: 900px) {
  .report-page .report-hero {
    grid-template-columns: 1fr;
    gap: 20px;
    padding-top: 24px;
  }

  .report-page .hero-evidence {
    padding-left: 0;
    border-left: 0;
    border-top: 1px solid var(--cue-line);
    padding-top: 18px;
  }

  .evidence-top-grid {
    grid-template-columns: 1fr;
  }

  .evidence-top-card {
    min-height: 0;
  }
}

@media (max-width: 560px) {
  .report-page {
    padding-top: 0;
  }

  .report-page .score-block {
    align-items: flex-start;
    gap: 16px;
  }

  .report-page :deep(.score-ring) {
    width: 132px;
    height: 132px;
    flex: none;
  }

  .report-page .score-block :deep(.report-score-ring),
  .report-page .score-block :deep(.report-score-ring svg) {
    width: 124px;
    height: 124px;
  }

  .report-page .score-block :deep(.ring-number) {
    font-size: 52px;
  }

  .report-page .score-block .headline {
    font-size: 14px;
  }

  .report-page .dim-card {
    grid-template-columns: 88px minmax(0, 1fr) 42px;
    gap: 10px;
  }

  .report-page .dim-card::before {
    display: none;
  }

  .report-page .dim-label {
    font-size: 10px;
  }

  .report-page .overall-card,
  .report-page .quick-highlight,
  .report-page #report-feedback {
    padding: 16px;
  }
}

.delivery-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin: 12px 0 4px;
}

.delivery-item {
  padding: 12px 14px;
  border: 1px solid var(--cue-line, #e3ddd2);
  border-radius: 12px;
  background: #fff;
}

.delivery-item strong {
  display: block;
  margin: 4px 0 2px;
  font-size: 20px;
}

.delivery-tips {
  margin: 12px 0 0;
  padding-left: 18px;
  color: var(--cue-muted, #6b655c);
  font-size: 13px;
  line-height: 1.8;
}

@media (max-width: 720px) {
  .delivery-grid {
    grid-template-columns: 1fr;
  }
}
</style>

<style scoped>
/* ==== STUDIO GRID：报告页最终视觉层 ==== */
.report-page {
  --rp-copy: var(--text-soft);
  --rp-hair: var(--border);
}

.report-page .report-title {
  font-family: var(--sans);
  font-weight: 800;
  letter-spacing: -0.045em;
  color: var(--text);
}

.report-page .headline {
  font-family: var(--sans);
  font-weight: 500;
  letter-spacing: -0.02em;
}

.report-page .score-block :deep(.ring-number) {
  font-family: var(--sans);
  font-weight: 800;
  letter-spacing: -0.06em;
}

.report-page .score-block :deep(.ring-fill) {
  stroke: var(--accent);
}

.report-page .report-card h3 {
  font-family: var(--sans);
  font-weight: 700;
  color: var(--text);
}

.report-page .btn,
.report-page .btn-large,
.report-page .btn-small {
  border-radius: var(--r-sm);
}

.report-page .btn-primary,
.report-page .btn-primary:hover:not(:disabled) {
  border-color: var(--accent);
  background: var(--accent);
  color: var(--on-accent);
}

.report-page .cta-row .btn-signal {
  border-color: var(--accent);
  background: var(--accent);
  color: var(--on-accent);
}

.report-page .pill,
.report-page .badge,
.report-page .tag,
.report-page .focus-pill {
  border-radius: var(--r-sm);
}

/* 分段导航：贴住页面顶部的通栏标签条，不再做成悬浮胶囊 */
.report-page,
:root[data-theme="dark"] .report-page {
  /* 报告里的“玉绿”语义统一改为墨蓝辅色，去掉与焦糖冲突的绿 */
  --jade: var(--accent-2);
  --cue-jade: var(--accent-2);
  --ok: var(--accent-2);
}

.report-page .report-jump {
  top: 0;
  gap: 30px;
  margin: 0;
  padding: 0;
  border: 0;
  border-bottom: 1px solid var(--border);
  border-radius: 0;
  background: var(--bg);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}

.report-page .report-jump button {
  min-height: 52px;
  padding: 0;
  margin-bottom: -1px;
  border-radius: 0;
  border-bottom: 2px solid transparent;
  color: var(--text-muted);
  font-size: 13px;
  font-weight: 500;
}

.report-page .report-jump button:hover {
  background: transparent;
  color: var(--text);
}

.report-page .report-jump button.on {
  color: var(--text);
  font-weight: 650;
  border-bottom-color: var(--accent);
}

.report-page #report-overview,
.report-page #report-questions,
.report-page #training-plan-card,
.report-page #report-next {
  scroll-margin-top: 72px;
}

/* 证据卡高度交给内容，不再写死 190px 造成大片空白 */
.report-page .evidence-top-card {
  min-height: 0;
}

.report-page .sample-strip .pill {
  font-size: 11px;
  letter-spacing: 0.02em;
}

/* 文字链接：清掉浏览器默认按钮底/边（深色下会变成灰底白边），回到纸面 */
.report-page .evidence-top-card .evidence-top-link {
  align-self: flex-start;
  margin-top: 14px;
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--accent-2);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.6;
  text-align: left;
  cursor: pointer;
}

.report-page .evidence-top-card .evidence-top-link:hover {
  color: var(--signal-deep);
  text-decoration: underline;
  text-underline-offset: 3px;
}

.report-page .dim-fill,
.report-page .bar-fill,
.report-page .feedback-list.improvements li::before,
.report-page .plain-list li::before {
  background: var(--accent);
}

.report-page .training-day-list > li.done {
  border-color: color-mix(in srgb, var(--accent) 32%, var(--rp-hair));
  background: var(--accent-soft);
}

.report-page .training-day-list > li.done .tag,
.report-page .training-day-list > li.done .badge,
.report-page .training-day-list > li.done .training-task-text {
  color: var(--signal-deep);
}

/* 训练清单里的小标签用墨色二档，避免 9–11px 灰字压在浅沙底上不够清晰 */
.report-page .training-day-list .tag,
.report-page .training-day-list .badge {
  color: var(--ink-2);
}

/* 图表分工：六维用焦糖→赭金，能力条用墨蓝，改进项用赭金，避免整页单色 */
.report-page .dim-fill {
  background: linear-gradient(90deg, var(--accent) 0%, var(--accent-3) 100%);
}

.report-page .bar-fill {
  background: var(--accent-2);
}

.report-page .feedback-list.improvements li::before {
  background: var(--accent-3);
}

/* 多轮面试汇总 */
.report-page .round-card {
  margin: 14px 0;
  padding: 16px;
}

.report-page .round-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.report-page .round-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 12px 0;
  padding: 0;
  list-style: none;
}

.report-page .round-list li {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 96px;
  padding: 8px 10px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
}

.report-page .round-list li.current {
  border-color: var(--accent);
}

.report-page .round-name {
  font-size: 12px;
  color: var(--ink);
}

.report-page .round-state {
  font-size: 11px;
  color: var(--muted);
}

.report-page .round-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

/* ==== V4 桌面：首屏分数与三行诊断的可读性 ====
   只放大圆环与诊断字号，不动 DOM、不动任何入口。 */
@media (min-width: 761px) {
  .report-page .score-block :deep(.report-score-ring),
  .report-page .score-block :deep(.report-score-ring svg) {
    width: clamp(190px, 21vw, 240px);
    height: clamp(190px, 21vw, 240px);
  }

  .report-page .diagnosis {
    gap: 9px;
  }

  .report-page .diagnosis li {
    grid-template-columns: 96px minmax(0, 1fr);
    gap: 14px;
    padding-top: 9px;
  }

  .report-page .diagnosis-k {
    font-size: 10.5px;
  }

  .report-page .diagnosis-v {
    font-size: 13.5px;
    line-height: 1.75;
  }

  .report-page .headline {
    font-size: 18px;
  }
}
</style>
