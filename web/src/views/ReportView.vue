<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRoute } from "vue-router";
import {
  createShare,
  downloadReportPdf,
  fetchRecordingBlob,
  finishInterview,
  getInterview,
  getReport,
  getReportStatus,
  listServerRecordings,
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
import { track } from "@/utils/track.js";
import { toSvg } from "@/vendor/qrcode.js";
import { useUiStore } from "@/stores/ui.js";
import { useNotice } from "@/composables/ui.js";
import ReportScoreRing from "@/components/report/ScoreRing.vue";
import DimensionRadar from "@/components/report/DimensionRadar.vue";
import AlertBox from "@/components/ui/AlertBox.vue";

const route = useRoute();
const ui = useUiStore();
const { notice, show, clear, showError } = useNotice();

const id = computed(() => route.params.id || "");
const isSample = computed(() => route.meta.sample === true || id.value === "sample");
const isQuick = computed(() => route.query.mode === "quick");
const quickExpanded = ref(false);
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

/* 同一时刻只放行一个会改写本场数据的操作 */
const reportBusy = ref(false);
function beginAction() {
  if (reportBusy.value) {
    show("上一个操作还在处理中，请等它完成后再操作。", "warning");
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
  return `${progress}% · ${estimated}`;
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
    const sample = JSON.parse(JSON.stringify(SAMPLE_REPORT));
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

watch(id, () => load());
onMounted(() => {
  if (isQuick.value) dwellStart = Date.now();
  load();
});

/* ---------------- 派生数据 ---------------- */
const verdict = computed(
  () => HIRE_VERDICTS[report.value && report.value.hire_verdict] || { label: (report.value && report.value.hire_verdict) || "未知", tone: "hold" },
);
const totalScore = computed(() => Math.round(Number(report.value && report.value.total_score) || 0));
const total = computed(() => Number(report.value && report.value.question_total) || 0);
const answered = computed(() => Number(report.value && report.value.answered_count) || 0);
const jobTitle = computed(() => (interview.value && interview.value.job_title) || "面试报告");
const questions = computed(() => (interview.value && Array.isArray(interview.value.questions)) ? interview.value.questions : []);
const durationText = computed(() => {
  const startedAt = interview.value && interview.value.created_at ? new Date(interview.value.created_at) : null;
  const finishedAt = interview.value && interview.value.finished_at ? new Date(interview.value.finished_at) : null;
  if (!startedAt || !finishedAt || Number.isNaN(startedAt.getTime()) || Number.isNaN(finishedAt.getTime())) return "—";
  const seconds = Math.max(0, Math.round((finishedAt.getTime() - startedAt.getTime()) / 1000));
  return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
});
const references = computed(() => (report.value && report.value.references) || {});
const regen = computed(() => (report.value && report.value.regenerate) || {});

function engineLabel(engine) {
  return engine === "llm" ? "LLM 生成" : "规则引擎";
}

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
      label: DIMENSION_NAMES[key] || key,
      en: DIMENSION_EN[key] || String(key).replace(/_/g, " ").toUpperCase(),
      value,
      width: clamp(value, 0, 100),
    };
  });
});
const radarDimensions = computed(() =>
  scoreEntries().map(([key, raw]) => ({
    key,
    label: DIMENSION_NAMES[key] || key,
    value: Math.round(Number(raw) || 0),
  })),
);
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
const overallFeedback = computed(() => {
  const rep = report.value || {};
  if (rep.summary) return rep.summary;
  const parts = [];
  const strengths = listOf(rep.strengths);
  const weaknesses = listOf(rep.weaknesses);
  const suggestions = suggestionList(rep.suggestions);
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
function rewriteText(question) {
  const reference = references.value[String(question.idx)];
  if (reference && reference.star && reference.star.action) return reference.star.action;
  const items = improvementItemsOf(question.feedback);
  if (items.length) return items[0].text;
  if (question.feedback && question.feedback.summary) return question.feedback.summary;
  return "先给结论，再用一个具体例子支撑，最后补一句可验证的结果。";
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
        <p class="empty-text">AI 正在分析你的作答并生成报告，页面会自动刷新。</p>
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
        <p class="sample-desc">这是一份真实结构的示例报告，你可直接浏览，也可用自己的简历练一场。</p>
      </div>

      <div v-if="shareOpen" class="card share-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">分享报告</h2>
            <p class="muted">生成只读链接与二维码，对方无需登录即可查看脱敏报告。</p>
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
            <p class="field-hint">分享内容已脱敏：不含简历原文与作答全文，仅展示分数、维度、建议与知识点。</p>
            <button type="button" class="btn btn-danger btn-small" :disabled="reportBusy" @click="onRevokeShare">撤销分享</button>
          </div>
        </div>
      </div>

      <section class="report-hero">
        <div class="hero-main">
          <p class="eyebrow">
            <span class="eyebrow-line" aria-hidden="true"></span>
            面试报告 · {{ formatDate(report.created_at) }}
          </p>
          <h1 class="report-title">{{ jobTitle }} · 模拟面试</h1>
          <p class="report-sub">{{ total }} 题 · {{ durationText }} · {{ modeText }}</p>

          <div class="score-block">
            <ReportScoreRing :score="totalScore" label="OVERALL" />
            <div class="score-copy">
              <p v-if="scoreDelta !== null" class="score-delta" :class="{ 'is-down': scoreDelta < 0 }">
                较上次 {{ scoreDelta > 0 ? "+" : "" }}{{ scoreDelta }}
              </p>
              <p v-if="headlineSummary" class="headline">{{ headlineSummary }}</p>
              <div class="pill-row">
                <span class="pill pill-signal">建议：{{ verdict.label }}</span>
                <span v-if="jobLevel" class="pill">{{ jobLevel }}</span>
              </div>
            </div>
          </div>

          <div class="meta-row">
            <span class="badge badge-neutral">完成 {{ answered }} / {{ total }} 题</span>
            <span class="badge badge-neutral">用时 {{ durationText }}</span>
            <span v-if="interview && interview.mode === 'stress'" class="badge verdict-reject">压力面试</span>
            <span class="badge badge-neutral">{{ engineLabel(report.engine) }}</span>
            <span class="badge badge-neutral">第 {{ report.version || 1 }} 版</span>
          </div>
          <p class="hero-note">{{ regen.reason || "报告生成后 7 天内可重新生成 1 次，旧版本保留可追溯。" }}</p>
        </div>

        <div class="hero-radar">
          <DimensionRadar :dimensions="radarDimensions" />
          <p class="radar-caption">{{ radarDimensions.length || dimensionCards.length }} 维能力分布</p>
        </div>
      </section>

      <section class="dim-block">
        <div class="sec-head">
          <p class="mono-label">DIMENSIONS</p>
          <h2>能力维度</h2>
          <p class="sec-note">专业能力、逻辑思维、表达沟通、岗位匹配、应变追问、职业素养；追问单独计入应变维度。</p>
        </div>
        <div class="dim-grid">
          <div v-for="row in dimensionCards" :key="row.key" class="dim-card" :aria-label="`${row.label} ${row.value} 分`">
            <span class="dim-en">{{ row.en }}</span>
            <span class="dim-value" :class="{ 'is-low': isLowScore(row.value) }">{{ row.value }}</span>
            <div class="dim-track"><span class="dim-fill" :style="{ width: row.width + '%' }"></span></div>
          </div>
        </div>
      </section>

      <section class="card overall-card">
        <p class="mono-label is-signal">OVERALL FEEDBACK</p>
        <h2>AI 总评</h2>
        <p v-if="overallFeedback" class="overall-text">{{ overallFeedback }}</p>
        <p v-else class="muted">暂无总评文案</p>
      </section>

      <section v-if="!isQuick || quickExpanded" class="card qa-section">
        <div class="sec-head qa-head">
          <div>
            <p class="mono-label">REVIEW</p>
            <h2>逐题复盘</h2>
            <p class="sec-note">点击题目展开：先看你当时的回答，再看证据、参考答案与可以直接照抄的改法。</p>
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
                <span class="qa-summary-text">{{ question.text }}</span>
                <span class="qa-summary-score" :class="{ 'is-low': isLowScore(question.answer_score) }">
                  <template v-if="question.skipped"><span class="badge badge-neutral">已跳过 · 0 分</span></template>
                  <template v-else-if="question.answer_score !== null && question.answer_score !== undefined">{{ question.answer_score }}<small>分</small></template>
                  <template v-else>未作答</template>
                </span>
              </summary>
              <div class="qa-detail-body">
                <div class="qa-meta-row">
                  <span class="tag tag-neutral">{{ question.category_label || question.category || "" }}</span>
                  <span v-if="question.dimension_label" class="tag tag-neutral">{{ question.dimension_label }}</span>
                  <span v-if="question.difficulty" class="tag tag-neutral">{{ question.difficulty }}</span>
                </div>

                <div class="q-block">
                  <p class="mono-label">题目</p>
                  <p class="q-text">{{ question.text }}</p>
                </div>

                <div class="answer-block">
                  <p class="mono-label">你当时的回答</p>
                  <p class="answer-text">{{ question.answer_text && String(question.answer_text).trim() ? question.answer_text : "未作答" }}</p>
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
                  <p class="field-hint">重答后反馈会更新；对比分数与建议，重点看是否补上量化、结构和岗位关键词。</p>
                </div>

                <template v-if="question.answer_score !== null && question.answer_score !== undefined">
                  <div class="q-block">
                    <p class="mono-label is-signal">做得好的地方</p>
                    <p v-if="!listOf(question.feedback && question.feedback.strengths).length" class="muted">暂无反馈</p>
                    <ul v-else class="feedback-list"><li v-for="(item, i) in listOf(question.feedback && question.feedback.strengths)" :key="i">{{ item }}</li></ul>
                  </div>
                  <div class="q-block evidence-block">
                    <p class="mono-label is-signal">问题 / 证据</p>
                    <p class="evidence-note">以下建议对应你回答中的具体表述，证据引用自你的原话。</p>
                    <template v-if="!improvementItemsOf(question.feedback).length">
                      <p v-if="!listOf(question.feedback && question.feedback.improvements).length" class="muted">暂无反馈</p>
                      <ul v-else class="feedback-list improvements"><li v-for="(item, i) in listOf(question.feedback && question.feedback.improvements)" :key="i">{{ item }}</li></ul>
                    </template>
                    <div v-else class="evidence-list">
                      <div v-for="(item, i) in improvementItemsOf(question.feedback)" :key="i" class="evidence-item">
                        <p class="evidence-text">{{ item.text }}</p>
                        <blockquote v-if="item.evidence" class="evidence-quote">引用你的原话：{{ item.evidence }}</blockquote>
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
                    <p class="reference-title">参考答案要点 <span class="badge badge-neutral">AI 生成</span></p>
                    <ul class="plain-list"><li v-for="(p, i) in listOf(references[String(question.idx)].points)" :key="i">{{ p }}</li></ul>
                    <details class="star-detail">
                      <summary>展开 STAR 示例</summary>
                      <p class="qa-text"><b>S 情境：</b>{{ references[String(question.idx)].star.situation || "" }}</p>
                      <p class="qa-text"><b>T 任务：</b>{{ references[String(question.idx)].star.task || "" }}</p>
                      <p class="qa-text"><b>A 行动：</b>{{ references[String(question.idx)].star.action || "" }}</p>
                      <p class="qa-text"><b>R 结果：</b>{{ references[String(question.idx)].star.result || "" }}</p>
                    </details>
                    <p class="field-hint">{{ references[String(question.idx)].disclaimer || "" }}</p>
                    <p class="field-hint">通用行业框架，非标准答案，请结合你的真实经历改写。</p>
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
            <h2 class="card-title">优先看这 3 条改进建议</h2>
            <p class="muted">3 分钟体验先给你最值得改的地方，完整报告里有逐题依据。</p>
          </div>
        </div>
        <p v-if="!quickSuggestions.length" class="muted">暂无改进建议</p>
        <ol v-else class="numbered-list">
          <li v-for="(item, i) in quickSuggestions" :key="i">{{ item }}</li>
        </ol>
        <div class="actions">
          <router-link class="btn btn-primary" to="/upload">去完整面试</router-link>
          <button v-if="!quickExpanded" type="button" class="btn btn-secondary" @click="quickExpanded = true">展开完整报告内容</button>
        </div>
        <p class="field-hint">完整面试会包含岗位匹配、7 天训练计划与逐题参考答案。</p>
      </div>

      <div v-if="!isQuick || quickExpanded" class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">岗位匹配与能力差距</h2>
            <p class="muted">按 JD 技能项与简历标签对比，缺口会给出可执行的补齐建议。</p>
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

      <div v-if="(!isQuick || quickExpanded) && envEventRows.length" class="card" id="env-events-card">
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

      <div v-if="(!isQuick || quickExpanded) && difficultyChangeItems.length" class="card" id="difficulty-changes-card">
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

      <div v-if="(!isQuick || quickExpanded) && trainingGroups.length" class="card" id="training-plan-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">训练计划</h2>
            <p class="muted">按薄弱知识点自动生成 7 天任务，完成一项打一次卡，首页同步展示。</p>
          </div>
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

      <div v-if="!isSample && (!isQuick || quickExpanded)" class="card" id="report-feedback">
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
          <a class="btn btn-primary btn-large" href="#/prepare?quick=1">用我的简历练一场 3 分钟体验</a>
          <a class="btn btn-secondary" href="#/upload">上传简历做完整面试</a>
        </div>
      </div>

      <section class="next-step">
        <p class="mono-label is-signal">NEXT MOVES</p>
        <h2>下一步</h2>
        <p v-if="focusItems.length" class="focus-hint">把这三个训练重点排进接下来的一周：</p>
        <div v-if="focusItems.length" class="focus-row">
          <button v-for="(item, i) in focusItems" :key="i" type="button" class="focus-pill" @click="scrollToTraining">{{ item }}</button>
        </div>
        <p v-else class="muted">完成更多题目后，会自动生成训练重点。</p>
        <div class="cta-row">
          <router-link class="btn btn-signal btn-large" to="/prepare">再练一次</router-link>
          <button v-if="!isSample && !isQuick" type="button" class="btn btn-secondary" @click="exportPdf">导出 PDF</button>
          <button v-if="!isSample && !isQuick" type="button" class="btn btn-secondary" :disabled="reportBusy" @click="toggleShare">{{ shareBusy ? "生成中…" : "分享" }}</button>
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
