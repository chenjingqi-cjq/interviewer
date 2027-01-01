<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch, nextTick } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  finishInterview,
  getInterview,
  retakeInterview,
  skipInterview,
  submitAnswer,
} from "@/api/index.js";
import { ensureConsents } from "@/composables/useConsents.js";
import { useInterviewMedia } from "@/composables/useInterviewMedia.js";
import { useRealtimeVoice } from "@/composables/useRealtimeVoice.js";
import { useServerAsr } from "@/composables/useServerAsr.js";
import {
  getMicStream,
  getPreferredMicId,
  getPreferredSpeakerId,
  listAudioDevices,
  setPreferredMicId,
  setPreferredSpeakerId,
} from "@/utils/audioDevices.js";
import { useUiStore } from "@/stores/ui.js";
import {
  CATEGORY_NAMES,
  DIFFICULTY_LABELS,
  DIFFICULTY_NAMES,
  QUESTION_DIMENSION_NAMES,
  VOICE_LABELS,
} from "@/utils/labels.js";
import { clamp } from "@/utils/format.js";
import { personaOf } from "@/utils/personas.js";
import { track } from "@/utils/track.js";
import { useNotice } from "@/composables/ui.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import AigcBadge from "@/components/AigcBadge.vue";
import VoiceRoom from "@/components/interview/VoiceRoom.vue";

const route = useRoute();
const router = useRouter();
const ui = useUiStore();
const id = computed(() => route.params.id || "");
const isQuick = computed(() => route.query.mode === "quick");
const { notice, show, clear, showError } = useNotice();

// 标记面试已结束跳转报告，避免离开页面时被误判为中途放弃。
let completed = false;
function goReport() {
  completed = true;
  const quickQuery = isQuick.value ? "?mode=quick" : "";
  router.replace("/report/" + id.value + quickQuery);
}

// 面试官播报状态：first=首次念题（不允许打断），replay=重听/试听（允许打断）。
const narration = ref("");
// 本场语言：决定语音识别语种与题目播报音色。
const interviewLanguage = ref("zh");
const asrLang = computed(() => (interviewLanguage.value === "zh" ? "zh-CN" : "en-US"));

const audioDevices = reactive({ inputs: [], outputs: [], outputSelectable: true });
async function refreshAudioDevices(requestPermission = false) {
  // 显式点“刷新设备”时申请一次麦克风权限：浏览器授权后才会返回真实设备 id 与名称，
  // 否则扬声器下拉里只有“系统默认”，用户无法切到耳机等设备。
  if (requestPermission === true && navigator.mediaDevices?.getUserMedia) {
    try {
      const stream = await getMicStream();
      stream.getTracks().forEach((track) => track.stop());
    } catch (_error) {
      show("未获得麦克风权限，设备列表可能只显示系统默认。", "warning");
    }
  }
  const data = await listAudioDevices();
  audioDevices.inputs = data.inputs;
  audioDevices.outputs = data.outputs;
  audioDevices.outputSelectable = data.outputSelectable;
}
async function chooseMic(deviceId) {
  setPreferredMicId(deviceId);
  // 选了具体麦克风时确认服务端识别是否可用：可用才走“所选设备录音”链路。
  if (deviceId && !serverAsr.available.value) {
    serverAsr.detect().catch(() => {});
  }
  // 实时语音通道在建连时就确定了上行模式，换麦克风需要按新模式重连。
  if (realtimeActive.value) {
    const wasListening = rtStatus.value === "listening";
    stopSpeechForTransition();
    disconnectRealtime();
    nextTick(async () => {
      if (!speechTarget.value) return;
      await connectRealtime(speechTarget.value);
      if (wasListening) beginRealtimeListen();
    });
    return;
  }
  if (recognizing.value || serverAsr.recording.value) {
    stopSpeechInput();
    nextTick(() => startSpeechInput());
  }
}
async function chooseSpeaker(deviceId) {
  setPreferredSpeakerId(deviceId);
  if (!audioDevices.outputSelectable) {
    show("当前浏览器不支持在页面内切换扬声器，请用系统声音设置选择设备。", "warning");
    return;
  }
  if (!deviceId) return;
  const applied = await media.applySpeakerToCurrentAudio();
  show(
    applied ? "已切换扬声器，正在播放的语音已转到新设备。" : "已保存，下一次播报使用该扬声器。",
    "info",
  );
}

const media = useInterviewMedia({
  onNotice: (message, tone, ttl) => show(message, tone || "warning"),
  onFaceMissing: () => {},
  elapsedSeconds: () => elapsedState.seconds,
  asrLang: () => asrLang.value,
  // 播报时被用户开口打断：立即停播并顺手开始收音，减少一次点击。
  onBargeIn: () => {
    narration.value = "";
    if (!recognizing.value) startSpeechInput();
  },
});
// 浏览器不支持 SpeechRecognition 时的服务端录音兜底；不参与实时 WS 链路。
const serverAsr = useServerAsr();

// 组合式函数返回的是 ref，模板里只有 setup 顶层的 ref 会自动解包；
// 解构出来供模板使用，避免 recognizing 永远是 truthy 的 ref 对象。
const {
  recognizing,
  voiceHint,
  voiceActual,
  liveCaption,
  liveCaptionOn,
  liveFinal,
  liveInterim,
  corrections,
  cameraOn,
  recordOn,
  recordingUrl,
  cameraHint,
} = media;

const phase = ref("loading"); // loading | notfound | expired | ready
const data = ref(null);
const errorMessage = ref("");
const actionInFlight = ref(false);
const paused = ref(false);
const offline = ref(false);
const cameraFailed = ref(false); // 摄像头开启失败后降级为文字作答
const waitText = ref(""); // 评分等待提示（含已等待秒数）
// 题面改写状态：pending 时后台还在把题库原文换成更贴简历的表述，其余值都算终结态。
const rewriteStatus = ref("ready");
const rewritePending = computed(() => rewriteStatus.value === "pending");
let rewritePollHandle = null;

/* ---------------- 计时（锚定截止时间，后台节流不说谎） ---------------- */
let timerHandle = null;
// 超时自动提交遇到“上一动作未完成”时的重试句柄。
let autoSubmitRetry = null;
let timerDeadline = null;
let timerFired = false;
let timerPausedRemaining = null;
let timerResume = null;
let timerResyncing = false;
const questionTimerText = ref("准备中…");
const questionTimerClass = ref("timer-chip");
const followUpTimerText = ref("追问计时");
const timeoutHintVisible = ref(false);

function clearTimer() {
  if (timerHandle !== null) {
    clearInterval(timerHandle);
    timerHandle = null;
  }
}
function anchorDeadline(seconds) {
  return Date.now() + Math.max(0, Number(seconds) || 0) * 1000;
}
function secondsLeft(deadline) {
  return Number.isFinite(deadline) ? Math.max(0, Math.ceil((deadline - Date.now()) / 1000)) : 0;
}
function formatClock(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

/* 已用时长（暂停不累计） */
const elapsedState = {
  interviewId: null,
  seconds: 0,
  handle: null,
  paused: false,
  base: 0,
  anchor: null,
};
const elapsedText = ref("已用 00:00");
function elapsedTotal() {
  const running = elapsedState.anchor === null ? 0 : Math.floor((Date.now() - elapsedState.anchor) / 1000);
  return Math.max(0, elapsedState.base + running);
}
function clearElapsedTimer() {
  if (elapsedState.handle !== null) {
    clearInterval(elapsedState.handle);
    elapsedState.handle = null;
  }
}

/* ---------------- 等待反馈（评分十几秒，显示已等待秒数） ---------------- */
let waitHandle = null;
let waitStartedAt = 0;
let noticeHoldUntil = 0;
function holdNotice(message, tone, holdMs) {
  noticeHoldUntil = Date.now() + (holdMs || 2500);
  show(message, tone || "warning");
}
function startWait(text) {
  stopWait();
  waitStartedAt = Date.now();
  const render = () => {
    if (Date.now() < noticeHoldUntil) return;
    const waited = Math.floor((Date.now() - waitStartedAt) / 1000);
    waitText.value = waited >= 3 ? `${text} · 已等待 ${waited} 秒` : text;
    show(waitText.value, "info");
  };
  render();
  waitHandle = setInterval(render, 1000);
}
function stopWait() {
  if (waitHandle !== null) {
    clearInterval(waitHandle);
    waitHandle = null;
  }
  waitText.value = "";
}

/* ---------------- 动作闸门（提交/跳过/结束/重录/追问 串行） ---------------- */
function beginAction() {
  if (actionInFlight.value) {
    holdNotice("上一步还没完成，稍等一下。", "warning", 2500);
    return false;
  }
  actionInFlight.value = true;
  return true;
}
function endAction() {
  actionInFlight.value = false;
}

/* ---------------- 进度指纹（回到前台对账用） ---------------- */
function interviewSignature(interview) {
  const questions = Array.isArray(interview.questions) ? interview.questions : [];
  const openFollowUps = questions.filter(
    (q) =>
      [q.follow_up, q.follow_up2].some(
        (item) => item && (item.score === null || item.score === undefined || !item.answer),
      ),
  ).length;
  const current = interview.current_question ? interview.current_question.idx : "-";
  return `${interview.status}|${current}|${interview.answered_count ?? ""}|${openFollowUps}`;
}
function announceProgress(interview, timedOut) {
  const questions = Array.isArray(interview.questions) ? interview.questions : [];
  const openFollowUp = questions.some((q) =>
    [q.follow_up, q.follow_up2].some(
      (item) => item && (item.score === null || item.score === undefined || !item.answer),
    ),
  );
  const total = Number(interview.question_total) || questions.length || 0;
  const answered = Number(interview.answered_count) || 0;
  if (timedOut && interview.current_question) {
    show(`本题已超时自动提交，已进入第 ${interview.current_question.idx} / ${total} 题。`, "info");
  } else if (openFollowUp) {
    show(`回答已提交，追问已生成。当前已完成 ${answered} / ${total} 题，请继续作答。`, "info");
  } else if (interview.current_question) {
    show(`上一题已提交，已进入第 ${interview.current_question.idx} / ${total} 题。当前已完成 ${answered} 题。`, "info");
  } else {
    show(`已完成全部 ${answered} 题，可结束面试生成报告。`, "info");
  }
}

/* ---------------- 派生数据 ---------------- */
const questions = computed(() => (Array.isArray(data.value && data.value.questions) ? data.value.questions : []));
const answeredQuestions = computed(() =>
  questions.value.filter((q) => q.answer_score !== null && q.answer_score !== undefined),
);
const total = computed(() => Number(data.value && data.value.question_total) || questions.value.length || 0);
const answeredCount = computed(() =>
  typeof (data.value && data.value.answered_count) === "number" ? data.value.answered_count : answeredQuestions.value.length,
);
const percent = computed(() => (total.value ? clamp(Math.round((answeredCount.value / total.value) * 100), 0, 100) : 0));
const currentQuestion = computed(() => (data.value && data.value.current_question) || null);
const settings = computed(() => (data.value && data.value.settings) || {});
const persona = computed(() => personaOf(settings.value.persona || "warm_hr"));
// 双面试官：主问用当前音色，交叉追问换第二个音色，听感上能区分两个人。
// 表达力实时信号：本地按作答文本与语音时长估算，每秒刷新一次。
const nowTick = ref(0);
let signalTimer = null;
const FILLER_WORDS = ["嗯", "呃", "啊", "那个", "就是说"];
const liveSignal = computed(() => {
  nowTick.value;
  const delivery = media.getDelivery ? media.getDelivery() : {};
  const text = String(answerText.value || "");
  const chars = text.replace(/\s/g, "").length;
  let fillers = 0;
  FILLER_WORDS.forEach((word) => {
    fillers += text.split(word).length - 1;
  });
  const spokenMs = Number(delivery.speechMs || 0) + Number(delivery.pauseMs || 0);
  const elapsed = delivery.active && delivery.startedAt ? Date.now() - delivery.startedAt : 0;
  const duration = spokenMs || elapsed;
  const rate = chars && duration > 3000 ? Math.round((chars / duration) * 60000) : null;
  return {
    active: Boolean(delivery.active || chars),
    rate,
    pauses: Number(delivery.pauseCount || 0),
    fillers,
  };
});
const panelEnabled = computed(() => settings.value.panel === true);
const panelSecondVoice = computed(() => {
  const primary = settings.value.voice || "female_warm";
  return primary === "male_calm" ? "female_warm" : "male_calm";
});
let openingSpoken = false;
const strictTiming = computed(() => settings.value.strict_timing !== false);
const jobTitle = computed(() => (data.value && data.value.job_title) || "模拟面试");
const isStress = computed(() => data.value && data.value.mode === "stress");

/* ---------------- 演示模式 / 能力降级 ---------------- */
// 后端面试详情返回 engine：llm 为在线模式，其余（fallback / rule）为规则引擎，可离线演示。
const engineMode = computed(() => {
  const engine = data.value && data.value.engine ? String(data.value.engine).trim() : "";
  if (!engine) return "";
  return engine === "llm" ? "online" : "demo";
});
// 语音作答：面试设置里选了「语音问答」，且浏览器支持实时识别、已授权音视频采集时才可用。
const voiceSelected = computed(() => settings.value.speech_input === true);
const speechInputSupported = computed(
  () => Boolean(media.recognitionSupported) || serverAsr.available.value,
);
const textFallback = computed(
  () => !voiceSelected.value || !speechInputSupported.value || !media.consent().media,
);
const modeLabel = computed(() => {
  if (engineMode.value === "demo") return "演示模式 · 离线可用";
  if (engineMode.value === "online") return "在线模式";
  return voiceSelected.value ? "语音作答模式" : "文字作答模式";
});
const modeChipClass = computed(() => `mode-chip mode-chip-${engineMode.value || "text"}`);
const prepSeconds = computed(() => {
  const t = (data.value && data.value.timing) || {};
  return Number(t.prep_seconds ?? (data.value && data.value.prep_seconds) ?? 30) || 30;
});
const answerSeconds = computed(() => {
  const t = (data.value && data.value.timing) || {};
  return Number(t.answer_seconds ?? (data.value && data.value.answer_seconds) ?? 180) || 180;
});
const followupSeconds = computed(() => {
  const t = (data.value && data.value.timing) || {};
  return Number(t.followup_seconds ?? (data.value && data.value.followup_seconds) ?? 90) || 90;
});
const configChips = computed(() =>
  [
    (data.value && data.value.mode_label) || "面试",
    `${total.value} 题`,
    `${Math.round(answerSeconds.value / 60)} 分钟/题`,
    settings.value.subtitles === false ? "无字幕" : "字幕",
    settings.value.dynamic_followup === false ? "固定题目" : "动态追问",
    strictTiming.value ? "严格计时" : "宽松计时",
    settings.value.video_recording ? "视频录制" : "",
    panelEnabled.value ? "双面试官" : "",
    voiceSelected.value ? "语音问答" : "",
    realtimeActive.value ? "实时语音" : "",
    DIFFICULTY_LABELS[data.value && data.value.difficulty] || "",
  ].filter(Boolean),
);
const unansweredFollowUp = (followUp) =>
  followUp && (followUp.score === null || followUp.score === undefined || !followUp.answer);
const pending = computed(() => {
  const pendingRound1 = questions.value.filter((q) => unansweredFollowUp(q.follow_up));
  const pendingRound2 = questions.value.filter((q) => unansweredFollowUp(q.follow_up2));
  if (pendingRound2.length) {
    return { round: 2, idx: Math.max(...pendingRound2.map((q) => q.idx)) };
  }
  if (pendingRound1.length) {
    return { round: 1, idx: Math.max(...pendingRound1.map((q) => q.idx)) };
  }
  return null;
});
const pendingQuestion = computed(() => {
  if (!pending.value) return null;
  return questions.value.find((item) => item.idx === pending.value.idx) || null;
});
const pendingFollowUp = computed(() => {
  if (!pending.value || !pendingQuestion.value) return null;
  return pending.value.round === 2 ? pendingQuestion.value.follow_up2 : pendingQuestion.value.follow_up;
});
const speechTarget = computed(() => {
  if (pending.value) {
    const q = questions.value.find((item) => item.idx === pending.value.idx);
    const followUp = q ? (pending.value.round === 2 ? q.follow_up2 : q.follow_up) : null;
    if (q && followUp) {
      return { key: `fu${pending.value.round}:${data.value.id}:${pending.value.idx}`, idx: pending.value.idx, followUp: true, text: followUp.text };
    }
  }
  if (currentQuestion.value) {
    return { key: `q:${data.value.id}:${currentQuestion.value.idx}`, idx: currentQuestion.value.idx, followUp: false, text: currentQuestion.value.text };
  }
  return null;
});
const finishLabel = computed(() => (currentQuestion.value ? "提前结束" : "结束并生成报告"));
const retakeLimit = computed(() => (data.value && data.value.mode === "practice" ? 3 : 1));
const latestAnsweredIdx = computed(() =>
  answeredQuestions.value.length ? Math.max(...answeredQuestions.value.map((q) => Number(q.idx) || 0)) : null,
);
const latestAnsweredQuestion = computed(() =>
  questions.value.find((question) => question.idx === latestAnsweredIdx.value) || null,
);
function retakeInfoFor(question) {
  if (pending.value || !currentQuestion.value || question.idx !== latestAnsweredIdx.value) return null;
  const used = Number(question.retake_count) || 0;
  const limit = Number(question.retake_limit) || retakeLimit.value;
  return { remaining: Math.max(0, limit - used) };
}
function nameOf(names, key, fallback) {
  return names[key] || key || fallback;
}

/* ---------------- 展示辅助（只读派生，不改业务状态） ---------------- */
const roomStatus = computed(() => {
  if (voiceRecognizing.value) return "正在听你说";
  if (realtimeActive.value && rtSpeaking.value) return "面试官正在回应";
  if (recordOn.value) return "正在录音…";
  if (realtimeActive.value) return "实时语音模式";
  if (engineMode.value === "demo") return "演示模式";
  if (engineMode.value === "online") return "在线模式";
  return voiceSelected.value ? "语音作答模式" : "文字作答模式";
});
const roomLive = computed(
  () => Boolean(voiceRecognizing.value || recordOn.value || (realtimeActive.value && rtSpeaking.value)),
);
const headTimerText = computed(() => (pending.value ? followUpTimerText.value : questionTimerText.value));
function canUseVoiceInput() {
  return Boolean(voiceSelected.value && speechInputSupported.value && media.consent().media);
}
// 作答方式标签：语音未授权或浏览器不支持时如实提示。
const answerModeLabel = computed(() => {
  if (!voiceSelected.value) return "文字作答";
  if (!speechInputSupported.value) return "浏览器不支持语音";
  if (!media.consent().media) return "语音待授权";
  return recognizing.value ? "语音作答中" : "语音作答";
});
// 实时转写与纠错提示（语音作答时展示）。
const liveTranscriptText = computed(() => String(liveFinal.value || ""));
const liveInterimText = computed(() => String(liveInterim.value || ""));
const transcriptCorrections = computed(() =>
  Array.isArray(corrections.value) ? corrections.value : [],
);
const progressRows = computed(() =>
  questions.value.map((question) => {
    const isCurrent = Boolean(currentQuestion.value && question.idx === currentQuestion.value.idx);
    const done = question.answer_score !== null && question.answer_score !== undefined;
    return { idx: question.idx, state: isCurrent ? "current" : done ? "done" : "todo" };
  }),
);
const activeHint = computed(() => {
  if (pending.value && pendingQuestion.value) return pendingQuestion.value.hint || "";
  return (currentQuestion.value && currentQuestion.value.hint) || "";
});
const hintPoints = computed(() =>
  activeHint.value
    .split(/[\n；;]+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .slice(0, 3),
);
const transcript = computed(() => {
  const rows = [];
  questions.value.forEach((question) => {
    const answer = String(question.answer_text || "").trim();
    if (!answer) return;
    rows.push({ key: `q-${question.idx}`, role: "ai", text: question.text });
    rows.push({ key: `a-${question.idx}`, role: "user", text: answer });
    [
      [`fu-${question.idx}`, question.follow_up],
      [`fu2-${question.idx}`, question.follow_up2],
    ].forEach(([key, followUp]) => {
      if (!followUp || !followUp.text) return;
      const followUpAnswer = String(followUp.answer || "").trim();
      if (!followUpAnswer) return;
      rows.push({ key: `${key}-q`, role: "ai", text: followUp.text });
      rows.push({ key: `${key}-a`, role: "user", text: followUpAnswer });
    });
  });
  return rows;
});
function growTextarea(event) {
  const el = event.target;
  if (!el) return;
  el.style.height = "auto";
  el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  // 文本框长高后，底部操作条可能越过视口下沿（尤其手机端）。
  // 把整张作答卡滚回可视区域，保证“重置/跳过/发送”仍然完整可点。
  requestAnimationFrame(() => {
    const form = el.closest("form.compose");
    if (!form) return;
    const viewportHeight = window.visualViewport ? window.visualViewport.height : window.innerHeight;
    const bottom = form.getBoundingClientRect().bottom;
    if (bottom > viewportHeight - 8) {
      window.scrollBy({ top: bottom - viewportHeight + 16, behavior: "smooth" });
    }
  });
}

/* ---------------- 草稿（sessionStorage，刷新可恢复） ---------------- */
const DRAFT_PREFIX = "teae.draft.";
function draftKey(kind, index) {
  return `${DRAFT_PREFIX}${id.value}.${kind}${index}`;
}
function readDraft(kind, index) {
  try {
    return sessionStorage.getItem(draftKey(kind, index)) || "";
  } catch (_error) {
    return "";
  }
}
function saveDraft(kind, index, text) {
  try {
    if (text) sessionStorage.setItem(draftKey(kind, index), text);
    else sessionStorage.removeItem(draftKey(kind, index));
  } catch (_error) {
    // 忽略
  }
}
function clearDraft(kind, index) {
  saveDraft(kind, index, "");
}
function clearInterviewDrafts() {
  const prefix = `${DRAFT_PREFIX}${id.value}.`;
  try {
    Object.keys(sessionStorage)
      .filter((key) => key.startsWith(prefix))
      .forEach((key) => sessionStorage.removeItem(key));
  } catch (_error) {
    // 忽略
  }
}
function pruneFollowUpDrafts(keepIndex) {
  const prefix = `${DRAFT_PREFIX}${id.value}.fu`;
  try {
    Object.keys(sessionStorage)
      .filter((key) => key.startsWith(prefix) && key !== `${prefix}${keepIndex ?? ""}`)
      .forEach((key) => sessionStorage.removeItem(key));
  } catch (_error) {
    // 忽略
  }
}

const answerText = ref("");
const codeText = ref("");
const answerDraftRestored = ref(false);
const followUpText = ref("");
const followUpDraftRestored = ref(false);
const dualEnabled = computed(() => settings.value.dual_assessment === true);
const codeRequired = computed(
  () =>
    dualEnabled.value &&
    Boolean(currentQuestion.value) &&
    ["technical", "design"].includes(String(currentQuestion.value.category || "")),
);
const codeCount = computed(() => codeText.value.replace(/\s+/g, "").length);
watch(answerText, (value) => {
  if (currentQuestion.value) saveDraft("q", currentQuestion.value.idx, value);
  answerDraftRestored.value = false;
});
watch(followUpText, (value) => {
  if (pending.value) saveDraft("fu", pending.value.idx, value);
  followUpDraftRestored.value = false;
});
const answerCount = computed(() => answerText.value.replace(/\s+/g, "").length);
const followUpCount = computed(() => followUpText.value.replace(/\s+/g, "").length);

/* ---------------- 语音优先沉浸答题间（P2） ---------------- */
// 用户可在沉浸视图里点「改用文字」回退到标准布局；换场面试时恢复默认。
const forceTextMode = ref(false);
// 语音不可用或用户主动改用文字时记录一次降级，用于后台观察降级率。
const voiceFallbackActive = ref(false);
let voiceFallbackTracked = false;
function markVoiceFallback(source) {
  voiceFallbackActive.value = true;
  if (voiceFallbackTracked) return;
  voiceFallbackTracked = true;
  track("voice_fallback", { source, mode: "text" });
}
watch(voiceHint, (hint) => {
  if (/权限被拒绝|没有检测到可用麦克风|不支持语音作答/.test(String(hint || ""))) {
    markVoiceFallback("interview_runtime");
  }
});
const immersive = computed(
  () =>
    Boolean(settings.value.speech_input) &&
    speechInputSupported.value &&
    media.consent().media &&
    !forceTextMode.value,
);
// 只有存在待答题（含追问）时才进入沉浸层；全部答完后回到标准完成态，避免整页空白。
const voiceRoomActive = computed(
  () =>
    immersive.value &&
    phase.value === "ready" &&
    Boolean(data.value) &&
    Boolean(speechTarget.value),
);
const voiceAnswer = computed({
  get: () => (pending.value ? followUpText.value : answerText.value),
  set: (value) => {
    if (pending.value) followUpText.value = value;
    else answerText.value = value;
  },
});
const voiceInputId = computed(() =>
  pending.value && pendingQuestion.value
    ? `follow-up-input-${pendingQuestion.value.idx}`
    : "answer-input",
);
const voiceQuestionText = computed(() => {
  if (pendingFollowUp.value) return pendingFollowUp.value.text || "";
  return (currentQuestion.value && currentQuestion.value.text) || "";
});
const voiceQuestionIndex = computed(() => {
  if (pendingQuestion.value) return pendingQuestion.value.idx;
  return (currentQuestion.value && currentQuestion.value.idx) || 1;
});
const voiceAnswerCount = computed(() => (pending.value ? followUpCount.value : answerCount.value));
const voiceFollowUpRound = computed(() => (pending.value ? pending.value.round : 0));

/* ---------------- 实时全双工（快速 / 标准模式灰度） ---------------- */
// 主面试仍由 REST 评分与追问驱动：WS 负责流式识别与“面试官即时回应”，
// 回答文本同步回原答题框，提交、评分、追问与报告链路保持不变。
const rt = useRealtimeVoice();
const {
  status: rtStatus,
  connected: rtConnected,
  error: rtError,
  finalText: rtFinalText,
  partial: rtPartial,
  reply: rtReply,
  ttsEnabled: rtTtsEnabled,
  speaking: rtSpeaking,
  turns: rtTurns,
  connect: rtConnect,
  disconnect: rtDisconnect,
  startListening: rtStartListening,
  stopListening: rtStopListening,
  startPcm: rtStartPcm,
  stopPcm: rtStopPcm,
  finishTurn: rtFinishTurn,
  interrupt: rtInterrupt,
} = rt;

const realtimeFailed = ref(false);
const realtimeInterim = ref("");
let realtimeBase = "";
let realtimeSubmitting = false;
let realtimeNoticeShown = false;
let realtimeTurnSeen = 0;
// 服务端 PCM 上行时，识别结果要等 turn.end 之后才回传；
// 这期间不能按状态变化提前提交，否则会拿空答案去评分。
let pcmTurnPending = false;

const realtimeMode = computed(() =>
  ["quick", "standard"].includes(String((data.value && data.value.mode) || "")),
);
// 选了具体麦克风且服务端识别可用时，实时通道改走服务端 PCM 上行，让所选设备真正生效。
// 浏览器自带 SpeechRecognition 无法指定输入设备，只能由系统默认麦克风采集。
const realtimeAsrMode = computed(() =>
  Boolean(getPreferredMicId()) && serverAsr.available.value ? "server" : "browser",
);
const realtimeActive = computed(
  () =>
    realtimeMode.value &&
    immersive.value &&
    !realtimeFailed.value &&
    phase.value === "ready" &&
    Boolean(speechTarget.value) &&
    (Boolean(media.recognitionSupported) || realtimeAsrMode.value === "server") &&
    media.consent().media,
);
const realtimeOn = computed(() => realtimeActive.value && rtConnected.value);
const voiceRecognizing = computed(() =>
  realtimeOn.value
    ? rtStatus.value === "listening"
    : recognizing.value || serverAsr.recording.value,
);
const voiceThinking = computed(
  () => actionInFlight.value || (realtimeOn.value && ["thinking", "streaming"].includes(rtStatus.value)),
);
const voiceInterim = computed(() => (realtimeOn.value ? realtimeInterim.value : liveInterim.value));
const voiceCorrections = computed(() => (realtimeOn.value ? [] : transcriptCorrections.value));

function disconnectRealtime() {
  realtimeInterim.value = "";
  pcmTurnPending = false;
  rtDisconnect();
}

async function connectRealtime(target) {
  if (!target) return;
  // 建连前确认识别能力：选了麦克风但探测还没回来时先等一次，避免又走系统默认设备。
  if (getPreferredMicId() && !serverAsr.available.value) {
    await serverAsr.detect().catch(() => {});
  }
  return rtConnect({
    interviewId: Number(id.value) || null,
    questionIndex: target.idx,
    topic: jobTitle.value,
    question: target.text,
    asrMode: realtimeAsrMode.value,
    mode: "ack",
    ttsVoice: settings.value.voice || "female_warm",
    ttsRate: Number(settings.value.rate) || 1,
    language: interviewLanguage.value,
  }).then(() => {
    if (realtimeActive.value) {
      voiceHint.value = "可以直接说话。想插话，点麦克风。";
    }
  }).catch(() => {
    realtimeFailed.value = true;
    if (!realtimeNoticeShown) {
      realtimeNoticeShown = true;
      show("实时语音通道暂不可用，已回退为浏览器语音识别。", "warning");
    }
  });
}

function beginRealtimeListen() {
  if (rtSpeaking.value) rtInterrupt();
  realtimeBase = (pending.value ? followUpText.value : answerText.value).trim();
  media.markDeliveryStart();
  // 服务端 PCM 上行：使用用户在设置里选择的麦克风，真正支持耳机等信号源。
  if (realtimeAsrMode.value === "server") {
    rtStartPcm().then(() => {
      if (rtStatus.value === "listening") {
        media.markDeliverySpeechStart();
        voiceHint.value = "正在使用所选麦克风收音，说完后点「说完了」提交。";
        return;
      }
      voiceHint.value = "所选麦克风无法启动，已改用浏览器识别（系统默认麦克风）。";
      rtStartListening({
        lang: asrLang.value,
        onSpeechStart: () => media.markDeliverySpeechStart(),
        onSpeechEnd: () => media.markDeliverySpeechEnd(),
      });
    });
    return;
  }
  rtStartListening({
    lang: asrLang.value,
    onSpeechStart: () => media.markDeliverySpeechStart(),
    onSpeechEnd: () => media.markDeliverySpeechEnd(),
  });
}

// 换题 / 换追问：断开旧会话并按新题重建（服务端会话绑定 question_index）。
watch(
  () => (realtimeActive.value && speechTarget.value ? speechTarget.value.key : null),
  (key) => {
    realtimeSubmitting = false;
    realtimeTurnSeen = rtTurns.value.length;
    realtimeBase = "";
    realtimeInterim.value = "";
    if (!key) {
      disconnectRealtime();
      return;
    }
    connectRealtime(speechTarget.value);
  },
);

/** 实时作答结束后的统一提交：浏览器识别与服务端 PCM 共用。 */
function submitRealtimeAnswer() {
  const text = (pending.value ? followUpText.value : answerText.value).trim();
  if (text.length < 20) {
    show("再多说一点（至少 20 字）再提交。", "warning");
    return;
  }
  if (paused.value || actionInFlight.value || realtimeSubmitting || timerFired) return;
  realtimeSubmitting = true;
  const task = pending.value ? onSubmitFollowUp() : onSubmitAnswer();
  // 提交失败时允许用户再次自动提交，避免一次网络异常后麦克风一直“卡住”。
  Promise.resolve(task).finally(() => {
    realtimeSubmitting = false;
  });
}

// 实时识别结果追加式同步到答题框，手动续说不会覆盖已说内容。
watch([rtFinalText, rtPartial], () => {
  if (!realtimeActive.value) return;
  const final = String(rtFinalText.value || "").trim();
  const merged = realtimeBase && final ? `${realtimeBase} ${final}` : realtimeBase || final;
  if (merged) {
    if (pending.value) followUpText.value = merged;
    else answerText.value = merged;
  }
  realtimeInterim.value = String(rtPartial.value || "").trim();
});

// 收音结束（手动「说完了」或静音自动收尾）后并行提交 REST 评分；
// WS 同时生成一句口语化确认，二者互不阻塞。
watch(rtStatus, (value, previous) => {
  if (!realtimeActive.value) return;
  if (pcmTurnPending) {
    // PCM 轮次：服务端若返回“没有识别到内容”，状态会直接回到 ready，此时取消等待。
    if (value === "ready") {
      pcmTurnPending = false;
      if (rtError.value) show(rtError.value, "warning");
    }
    return;
  }
  if (previous !== "listening" || value !== "thinking") return;
  submitRealtimeAnswer();
});

// PCM 上行的识别结果在 turn.end 之后才回传：拿到最终文本后再提交评分。
watch(rtFinalText, (value) => {
  if (!pcmTurnPending || !realtimeActive.value) return;
  const final = String(value || "").trim();
  if (!final) return;
  pcmTurnPending = false;
  const merged = realtimeBase && final ? `${realtimeBase} ${final}` : realtimeBase || final;
  if (pending.value) followUpText.value = merged;
  else answerText.value = merged;
  submitRealtimeAnswer();
});

// 服务端未配置 TTS 时，用浏览器播报兜底面试官的这句回应。
watch(
  () => rtTurns.value.length,
  (length) => {
    if (!realtimeActive.value || length === realtimeTurnSeen) return;
    realtimeTurnSeen = length;
    const text = String(rtReply.value || "").trim();
    if (text && !rtTtsEnabled.value) media.speakText(text);
  },
);

// 实时通道异常时明确降级，避免用户误以为麦克风失效。
watch(rtStatus, (value) => {
  if (value !== "error") return;
  realtimeFailed.value = true;
  if (!realtimeNoticeShown) {
    realtimeNoticeShown = true;
    show("实时语音连接异常，已回退为浏览器语音识别。", "warning");
  }
});

const lastFeedback = ref(null);
let feedbackTimer = null;

function setFeedback(result) {
  if (!result || result.score === null || result.score === undefined) return;
  lastFeedback.value = {
    score: result.score,
    strengths: Array.isArray(result.strengths) ? result.strengths : [],
    improvements: Array.isArray(result.improvements) ? result.improvements : [],
  };
  if (feedbackTimer) clearTimeout(feedbackTimer);
  feedbackTimer = setTimeout(() => {
    lastFeedback.value = null;
    feedbackTimer = null;
  }, 6000);
}

function dismissFeedback() {
  lastFeedback.value = null;
  if (feedbackTimer) {
    clearTimeout(feedbackTimer);
    feedbackTimer = null;
  }
}
const answerValid = computed(() => answerCount.value >= 20);

/* ---------------- 加载 ---------------- */
async function load() {
  clear();
  stopWait();
  stopRewritePolling();
  if (!id.value) {
    phase.value = "notfound";
    errorMessage.value = "缺少面试编号，无法加载面试。";
    return;
  }
  phase.value = "loading";
  const ok = await ensureConsents();
  if (!ok) {
    router.back();
    return;
  }
  let interview;
  try {
    interview = await getInterview(id.value);
  } catch (error) {
    phase.value = "notfound";
    errorMessage.value = error.message || "面试加载失败";
    return;
  }
  if (interview.status === "finished") {
    goReport();
    return;
  }
  if (interview.status === "expired") {
    data.value = interview;
    phase.value = "expired";
    return;
  }
  applyInterview(interview, false);
  // 创建时走的是「先题库、后回填」：pending 就轮询等后台把题面换成 LLM 版本。
  rewriteStatus.value = interview.rewrite_status || "ready";
  if (rewritePending.value) startRewritePolling();
  phase.value = "ready";
}

function applyInterview(interview, scrollToCurrent) {
  const firstLoad = !data.value || elapsedState.interviewId !== interview.id;
  data.value = interview;
  interviewLanguage.value =
    interview.language || (interview.settings && interview.settings.language) || "zh";
  // 每场面试独立的媒体与会话状态
  if (media.isSpeechOn !== undefined && firstLoad) {
    cameraFailed.value = false;
    forceTextMode.value = false;
    media.resetSession(interview.id);
    media.setSpeechPrefs({
      voice: settings.value.voice || "female_warm",
      rate: Number(settings.value.rate) || 1,
      // 语音作答模式下默认自动播报题目；文字作答保持静默，可在面试工具里手动开启。
      speechOn: voiceSelected.value,
    });
    media.setRecordOn(Boolean(settings.value.video_recording));
  }
  if (firstLoad) {
    openingSpoken = false;
    elapsedState.interviewId = interview.id;
    const createdAtMs = interview.created_at ? new Date(interview.created_at).getTime() : NaN;
    elapsedState.seconds = Number.isFinite(createdAtMs)
      ? Math.max(0, Math.floor((Date.now() - createdAtMs) / 1000))
      : 0;
    elapsedState.base = elapsedState.seconds;
    elapsedState.anchor = Date.now();
    elapsedState.paused = false;
  }
  media.setCurrentQuestionIndex(currentQuestion.value ? currentQuestion.value.idx : null);
  if (data.value && media.consent().media) {
    media.rollRecording(id.value, currentQuestion.value ? currentQuestion.value.idx : null);
  }
  // 恢复草稿：当前题 / 待答追问
  pruneFollowUpDrafts(pending.value ? pending.value.idx : -1);
  if (currentQuestion.value && !pending.value) {
    const draft = readDraft("q", currentQuestion.value.idx);
    if (draft && !answerText.value.trim()) {
      answerText.value = draft;
      answerDraftRestored.value = true;
    } else if (!draft) {
      answerText.value = "";
    }
    // 技术双考核：恢复已提交的代码文本；重录后后端会清空。
    codeText.value = String(currentQuestion.value.code_text || "");
  } else {
    codeText.value = "";
  }
  if (pending.value) {
    const draft = readDraft("fu", pending.value.idx);
    if (draft && !followUpText.value.trim()) {
      followUpText.value = draft;
      followUpDraftRestored.value = true;
    } else if (!draft) {
      followUpText.value = "";
    }
  }
  // 自动播报新题 / 新追问
  if (media.consent().aiEval && media.isSpeechOn() && speechTarget.value && media.spokenKey() !== speechTarget.value.key) {
    speakQuestion(speechTarget.value.text);
    media.setSpokenKey(speechTarget.value.key);
  }
  if (scrollToCurrent) {
    nextTick(() => {
      const target = document.getElementById("current-question") || document.getElementById("completion-card");
      if (target) {
        const top = target.getBoundingClientRect().top + window.scrollY - 96;
        window.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
      }
    });
  }
}

/* ---------------- 题面改写回填（创建时不阻塞等 LLM） ---------------- */
function stopRewritePolling() {
  if (rewritePollHandle !== null) {
    clearInterval(rewritePollHandle);
    rewritePollHandle = null;
  }
}

/** 只把新题面并进当前数据，不重建整页状态，避免打断草稿、计时与录音。 */
function applyRewriteResult(next) {
  if (!data.value || !next) return;
  const incoming = Array.isArray(next.questions) ? next.questions : [];
  const merged = Array.isArray(data.value.questions) ? data.value.questions : [];
  incoming.forEach((item, index) => {
    const local = merged[index];
    if (local && item && item.text) local.text = item.text;
  });
  const current = data.value.current_question;
  const fresh = next.current_question;
  if (current && fresh && fresh.idx === current.idx && fresh.text) {
    current.text = fresh.text;
  }
  rewriteStatus.value = next.rewrite_status || "ready";
}

function startRewritePolling() {
  stopRewritePolling();
  if (!id.value) return;
  let tries = 0;
  // 回填实测约 9 秒；最多轮询 20 次（约 24 秒），超时按失败处理，题面保留题库原文。
  rewritePollHandle = setInterval(async () => {
    tries += 1;
    if (tries > 20) {
      stopRewritePolling();
      rewriteStatus.value = "failed";
      return;
    }
    try {
      const fresh = await getInterview(id.value);
      if (!fresh || (fresh.rewrite_status || "ready") === "pending") return;
      stopRewritePolling();
      applyRewriteResult(fresh);
    } catch (_error) {
      // 单次轮询失败不打扰用户，下一轮继续；绝不能因此挡住作答。
    }
  }, 1200);
}

watch(id, () => {
  clearTimer();
  clearElapsedTimer();
  stopRewritePolling();
  disconnectRealtime();
  serverAsr.cancel();
  realtimeFailed.value = false;
  realtimeNoticeShown = false;
  narration.value = "";
  media.releaseMedia();
  openingSpoken = false;
  load();
});
onMounted(() => {
  window.addEventListener("keydown", handleGlobalKeydown);
  navigator.mediaDevices?.addEventListener?.("devicechange", refreshAudioDevices);
  serverAsr.detect().catch(() => {});
  refreshAudioDevices();
  signalTimer = window.setInterval(() => {
    nowTick.value += 1;
  }, 1000);
  load();
});
onUnmounted(() => {
  navigator.mediaDevices?.removeEventListener?.("devicechange", refreshAudioDevices);
  if (signalTimer) window.clearInterval(signalTimer);
  stopRewritePolling();
  cleanup();
});

// 极速体验：题目出现后自动聚焦回答框，减少操作步骤（语音作答时也可直接点麦克风）。
watch(
  () => (isQuick.value && !pending.value && currentQuestion.value ? currentQuestion.value.idx : null),
  (idx) => {
    if (idx === null) return;
    // 沉浸答题间由语音驱动，不主动聚焦隐藏输入框，避免移动端弹出软键盘。
    if (immersive.value) return;
    nextTick(() => {
      const el = document.getElementById("answer-input");
      if (el) el.focus();
    });
  },
  { immediate: true },
);

/* ---------------- 计时启动（随 data 变化重建） ---------------- */
watch(data, () => {
  if (phase.value !== "ready") return;
  setupTimers();
});

function setupTimers() {
  clearTimer();
  timerFired = false;
  timerDeadline = null;
  timerPausedRemaining = null;
  timerResume = null;
  timeoutHintVisible.value = false;
  if (pending.value) {
    questionTimerText.value = "追问作答中";
    questionTimerClass.value = "timer-chip";
    let deadline = anchorDeadline(followupSeconds.value);
    const renderFollowUp = () => {
      const remaining = secondsLeft(deadline);
      followUpTimerText.value = `追问作答 ${formatClock(remaining)}`;
      questionTimerClass.value = remaining <= 30 ? "timer-chip timer-urgent" : "timer-chip";
    };
    const startLoop = () => {
      clearTimer();
      timerDeadline = deadline;
      timerHandle = setInterval(() => {
        const remaining = secondsLeft(deadline);
        if (remaining <= 0) {
          clearTimer();
          renderFollowUp();
          if (!strictTiming.value) {
            followUpTimerText.value = "追问超时 · 可继续作答";
            questionTimerClass.value = "timer-chip";
            return;
          }
          submitWithTimeout(
            pending.value.round === 2
              ? { answer: "", follow_up2_answer: followUpText.value.trim(), timeout: true }
              : { answer: "", follow_up_answer: followUpText.value.trim(), timeout: true },
          );
          return;
        }
        renderFollowUp();
      }, 1000);
    };
    timerResume = () => {
      deadline = anchorDeadline(timerPausedRemaining);
      renderFollowUp();
      startLoop();
    };
    renderFollowUp();
    startLoop();
  } else if (currentQuestion.value) {
    const timing = (data.value && data.value.timing) || {};
    const phaseName = timing.phase || "answer";
    const serverRemaining = Number(timing.remaining_seconds);
    const initialRemaining =
      phaseName === "prep" || phaseName === "idle"
        ? (Number.isFinite(serverRemaining) ? serverRemaining : prepSeconds.value) + answerSeconds.value
        : Number.isFinite(serverRemaining)
          ? serverRemaining
          : prepSeconds.value + answerSeconds.value;
    let deadline = anchorDeadline(initialRemaining);
    const renderQuestion = () => {
      const remaining = secondsLeft(deadline);
      if (remaining > answerSeconds.value) {
        const prepRemaining = remaining - answerSeconds.value;
        questionTimerClass.value = prepRemaining <= 30 ? "timer-chip timer-urgent" : "timer-chip";
        questionTimerText.value = `准备 ${formatClock(prepRemaining)}`;
      } else {
        questionTimerClass.value = remaining <= 30 ? "timer-chip timer-answer timer-urgent" : "timer-chip timer-answer";
        questionTimerText.value = `作答 ${formatClock(remaining)}`;
      }
    };
    const startLoop = () => {
      clearTimer();
      timerDeadline = deadline;
      renderQuestion();
      timerHandle = setInterval(() => {
        const remaining = secondsLeft(deadline);
        renderQuestion();
        if (remaining <= 0) {
          clearTimer();
          if (!strictTiming.value) {
            questionTimerClass.value = "timer-chip timer-answer";
            questionTimerText.value = "已超时 · 可继续作答";
            timeoutHintVisible.value = true;
            return;
          }
          submitWithTimeout({
            answer: answerText.value.trim(),
            code: codeRequired.value ? codeText.value.trim() : "",
            timeout: true,
          });
        }
      }, 1000);
    };
    timerResume = () => {
      deadline = anchorDeadline(timerPausedRemaining);
      timerDeadline = deadline;
      renderQuestion();
      startLoop();
    };
    renderQuestion();
    if (phaseName === "expired") {
      if (strictTiming.value) {
        submitWithTimeout({ answer: "", timeout: true });
      } else {
        questionTimerClass.value = "timer-chip timer-answer";
        questionTimerText.value = "已超时 · 可继续作答";
        timeoutHintVisible.value = true;
      }
    } else {
      startLoop();
    }
  }
}

/* 已用时长：每秒累计；离开页面清理。 */
function startElapsed() {
  clearElapsedTimer();
  const render = () => {
    if (elapsedState.paused) return;
    elapsedState.seconds = elapsedTotal();
    elapsedText.value = `已用 ${formatClock(elapsedState.seconds)}`;
  };
  render();
  elapsedState.handle = setInterval(render, 1000);
}

/* ---------------- 暂停 / 继续 ---------------- */
function setPaused(next) {
  if (paused.value === next) return;
  paused.value = next;
  elapsedState.paused = next;
  if (next) {
    stopSpeechForTransition();
    if (realtimeActive.value) {
      rtInterrupt();
      rtStopListening();
    }
    elapsedState.base = elapsedTotal();
    elapsedState.anchor = null;
    timerPausedRemaining = Number.isFinite(timerDeadline) ? secondsLeft(timerDeadline) : 0;
    clearTimer();
    media.stopSpeaking();
  } else {
    elapsedState.anchor = Date.now();
    if (typeof timerResume === "function" && Number(timerPausedRemaining) > 0) {
      timerResume();
    }
  }
}

/* 写接口幂等冲突：题目已切换或已提交时，刷新到服务端最新进度而不是报错。 */
async function refreshAfterConflict(error) {
  if (
    !error ||
    (error.code !== "QUESTION_CHANGED" && error.code !== "QUESTION_ALREADY_ANSWERED")
  ) {
    return false;
  }
  const fresh = await getInterview(id.value).catch(() => null);
  if (fresh) applyInterview(fresh, true);
  stopWait();
  show("该题已提交或进度已更新，已为你刷新最新状态。", "info");
  return true;
}

/* ---------------- 提交 / 跳过 / 结束 / 重录 / 追问 ---------------- */
async function submitWithTimeout(payload) {
  if (timerFired) return;
  if (!beginAction()) {
    // 上一动作还没结束：稍后重试，避免超时自动提交被静默丢弃。
    if (autoSubmitRetry === null) {
      autoSubmitRetry = window.setTimeout(() => {
        autoSubmitRetry = null;
        submitWithTimeout(payload);
      }, 1000);
    }
    return;
  }
  stopSpeechForTransition();
  timerFired = true;
  clearTimer();
  startWait("作答时间已到，正在自动提交…");
  const outgoing = { ...payload };
  if (outgoing.question_index === undefined && currentQuestion.value && !("follow_up_answer" in outgoing) && !("follow_up2_answer" in outgoing)) {
    outgoing.question_index = currentQuestion.value.idx;
  }
  if (outgoing.question_index === undefined && pending.value) {
    outgoing.question_index = pending.value.idx;
  }
  if (!("follow_up_answer" in outgoing) && !("follow_up2_answer" in outgoing)) {
    const delivery = media.takeDelivery(outgoing.answer || "");
    if (delivery) outgoing.delivery = delivery;
  }
  try {
    await submitAnswer(id.value, outgoing);
    if ("follow_up_answer" in outgoing || "follow_up2_answer" in outgoing) {
      clearDraft("fu", pending.value ? pending.value.idx : "");
    } else {
      clearDraft("q", currentQuestion.value ? currentQuestion.value.idx : "");
      if (media.consent().media) {
        media.persistRecording(id.value, currentQuestion.value ? currentQuestion.value.idx : null, outgoing.answer || "");
      }
    }
    const fresh = await getInterview(id.value);
    stopWait();
    if (fresh.status === "finished") {
      goReport();
      return;
    }
    applyInterview(fresh, true);
    announceProgress(fresh, true);
  } catch (error) {
    stopWait();
    if (await refreshAfterConflict(error)) return;
    show(`自动提交失败：${error.message}`);
    timerFired = false;
  } finally {
    endAction();
  }
}

async function onSubmitAnswer() {
  const answer = answerText.value.trim();
  if (!answer) {
    show("请先填写回答内容");
    return;
  }
  if (!beginAction()) return;
  stopSpeechForTransition();
  timerFired = true;
  startWait("正在提交回答…");
  try {
    const payload = { answer, question_index: currentQuestion.value.idx };
    if (codeRequired.value) payload.code = codeText.value.trim();
    const delivery = media.takeDelivery(answer);
    if (delivery) payload.delivery = delivery;
    const result = await submitAnswer(id.value, payload);
    setFeedback(result);
    media.resetTranscript();
    clearDraft("q", currentQuestion.value.idx);
    if (media.consent().media) {
      media.persistRecording(id.value, currentQuestion.value.idx, answer);
    }
    const fresh = await getInterview(id.value);
    stopWait();
    if (fresh.status === "finished") {
      goReport();
      return;
    }
    applyInterview(fresh, true);
    announceProgress(fresh);
  } catch (error) {
    stopWait();
    if (await refreshAfterConflict(error)) return;
    showError(error);
    timerFired = false;
  } finally {
    endAction();
  }
}

async function onSkip() {
  if (paused.value) return;
  if (!window.confirm("确认跳过本题？本题将标注为「已跳过」。")) return;
  if (!beginAction()) return;
  if (isQuick.value && currentQuestion.value) {
    track("question_skip", { index: currentQuestion.value.idx });
  }
  stopSpeechForTransition();
  startWait("正在跳过本题并进入下一题…");
  try {
    const result = await skipInterview(id.value, {
      question_index: currentQuestion.value ? currentQuestion.value.idx : undefined,
    });
    media.resetTranscript();
    clearDraft("q", currentQuestion.value.idx);
    if (media.consent().media) {
      media.persistRecording(id.value, currentQuestion.value.idx, answerText.value.trim());
    }
    if (result.all_done) {
      if (window.confirm("全部题目已处理，是否立即结束面试并生成报告？")) {
        startWait("正在生成报告，约需 1 分钟…");
        await finishInterview(id.value, media.finishPayload());
        clearInterviewDrafts();
        goReport();
        return;
      }
    } else if (result.consecutive_skips >= 3) {
      if (window.confirm("已连续跳过 3 题，是否结束面试？")) {
        startWait("正在生成报告，约需 1 分钟…");
        await finishInterview(id.value, media.finishPayload());
        clearInterviewDrafts();
        goReport();
        return;
      }
    }
    const fresh = await getInterview(id.value);
    stopWait();
    if (fresh.status === "finished") {
      goReport();
      return;
    }
    applyInterview(fresh, true);
    announceProgress(fresh);
  } catch (error) {
    stopWait();
    if (await refreshAfterConflict(error)) return;
    showError(error);
  } finally {
    endAction();
  }
}

async function onFinish() {
  const totalQs = questions.value.length;
  const answered = questions.value.filter((item) => String(item.answer_text || "").trim()).length;
  const rest = Math.max(0, totalQs - answered);
  const detail = rest ? `已完成 ${answered} / ${totalQs} 题，未作答的 ${rest} 题将按未作答计分。` : `已完成全部 ${totalQs} 题。`;
  const usedSeconds = Math.max(0, Math.floor(elapsedState.seconds));
  const usedText = `\n本次已用时 ${Math.floor(usedSeconds / 60)} 分 ${usedSeconds % 60} 秒`;
  const ok = window.confirm(
    `确认结束本次面试并生成报告？\n\n${detail}${currentQuestion.value ? "\n当前题目尚未提交，将不计入得分。" : ""}${usedText}`,
  );
  if (!ok) return;
  if (!beginAction()) return;
  stopSpeechForTransition();
  startWait("正在汇总本场面试并生成报告…");
  try {
    await finishInterview(id.value, media.finishPayload());
    clearInterviewDrafts();
    goReport();
  } catch (error) {
    stopWait();
    showError(error);
  } finally {
    endAction();
  }
}

async function onRetake() {
  if (paused.value) return;
  if (!window.confirm("确认重录本题？原回答会被新提交覆盖，已生成的追问会被清空。")) return;
  if (!beginAction()) return;
  stopSpeechForTransition();
  startWait("正在回到本题作答状态…");
  try {
    const retakeTarget = [...questions.value]
      .reverse()
      .find((item) => String(item.answer_text || "").trim());
    await retakeInterview(
      id.value,
      retakeTarget ? { question_index: retakeTarget.idx } : null,
    );
    const fresh = await getInterview(id.value);
    stopWait();
    if (fresh.status === "finished") {
      goReport();
      return;
    }
    applyInterview(fresh, true);
    show("已回到本题，可重新作答。", "info");
  } catch (error) {
    stopWait();
    if (await refreshAfterConflict(error)) return;
    showError(error);
  } finally {
    endAction();
  }
}

async function onSubmitFollowUp() {
  const answer = followUpText.value.trim();
  if (!answer) {
    show("请先填写追问回答");
    return;
  }
  if (!beginAction()) return;
  stopSpeechForTransition();
  timerFired = true;
  startWait("正在提交追问回答…");
  try {
    const payload =
      pending.value.round === 2
        ? { answer: "", follow_up2_answer: answer, question_index: pending.value.idx }
        : { answer: "", follow_up_answer: answer, question_index: pending.value.idx };
    const result = await submitAnswer(id.value, payload);
    setFeedback(result);
    media.resetTranscript();
    clearDraft("fu", pending.value.idx);
    const fresh = await getInterview(id.value);
    stopWait();
    if (fresh.status === "finished") {
      goReport();
      return;
    }
    applyInterview(fresh, true);
    announceProgress(fresh);
  } catch (error) {
    stopWait();
    if (await refreshAfterConflict(error)) return;
    showError(error);
    timerFired = false;
  } finally {
    endAction();
  }
}

function onResetAnswer() {
  if (paused.value) return;
  if (realtimeActive.value) {
    rtStopListening();
    realtimeBase = "";
    realtimeInterim.value = "";
  }
  stopSpeechForTransition();
  answerText.value = "";
  media.resetTranscript();
  if (currentQuestion.value) clearDraft("q", currentQuestion.value.idx);
  answerDraftRestored.value = false;
  timeoutHintVisible.value = false;
  // 把本题计时拨回当前阶段初始值（仅作答阶段展示）
  const remaining = secondsLeft(timerDeadline);
  const resetDeadline = anchorDeadline(remaining > answerSeconds.value ? prepSeconds.value + answerSeconds.value : answerSeconds.value);
  timerDeadline = resetDeadline;
  setupTimers();
  show("");
}

/* ---------------- 媒体工具 ---------------- */
const videoEl = ref(null);
async function toggleCamera() {
  if (cameraOn.value) {
    media.turnCameraOff("摄像头已关闭。");
    return;
  }
  if (!videoEl.value) return;
  await media.startCamera(videoEl.value);
  // 权限拒绝、设备缺失等导致开启失败时，降级为文字作答，不影响面试流程。
  cameraFailed.value = !cameraOn.value;
  if (settings.value.video_recording) {
    media.setRecordOn(true);
  }
}
function toggleSubtitles(value) {
  ui.saveDisplay({ subtitles: value });
}
/** 播报结束后自动开始收音；浏览器拦截自动播报时不会触发，用户点麦克风即可。 */
function maybeAutoListen() {
  if (!immersive.value || paused.value || actionInFlight.value || voiceRecognizing.value) return;
  if (realtimeActive.value && ["thinking", "streaming"].includes(rtStatus.value)) return;
  if (!canUseVoiceInput()) return;
  nextTick(() => {
    if (
      immersive.value &&
      !paused.value &&
      !voiceRecognizing.value &&
      !(realtimeActive.value && ["thinking", "streaming"].includes(rtStatus.value)) &&
      canUseVoiceInput()
    ) {
      startSpeechInput();
    }
  });
}
function speakQuestion(text, { withIntro = true, target = speechTarget.value, replay = false } = {}) {
  // 新题播报前，先停掉上一轮面试官回应，避免两路语音叠在一起。
  if (realtimeActive.value && rtSpeaking.value) rtInterrupt();
  // 首次念题不允许打断；重听/试听才开放打断。
  narration.value = replay ? "replay" : "first";
  let content = text;
  if (withIntro) {
    const item = persona.value;
    if (!openingSpoken) {
      content = `${item.opening} ${text}`;
      openingSpoken = true;
    } else if (target && target.followUp) {
      content = `${item.followUp} ${text}`;
    } else {
      content = `${item.transition} ${text}`;
    }
  }
  media.speakText(content, {
    allowBargeIn: replay,
    voice: panelEnabled.value
      ? (target && target.followUp ? panelSecondVoice.value : settings.value.voice)
      : undefined,
    onEnd: () => {
      narration.value = "";
      maybeAutoListen();
    },
  });
}
function replaySpeech() {
  if (speechTarget.value && speechTarget.value.text) {
    speakQuestion(speechTarget.value.text, { withIntro: false, replay: true });
    media.setSpokenKey(speechTarget.value.key);
  }
}
function testVoiceSample() {
  const text =
    interviewLanguage.value === "zh"
      ? "你好，我是本场面试官。这是一段音色试听，用来确认音量、语速和扬声器是否正常。"
      : "Hello, this is your interviewer. This is a short voice check for volume, speed and speaker.";
  media.speakText(text, { allowBargeIn: false });
}

function toggleSpeech(checked) {
  media.setSpeechPrefs({ speechOn: checked });
  if (checked && speechTarget.value) {
    // 手动开启播报视为重听，允许用户随时打断。
    speakQuestion(speechTarget.value.text, { withIntro: true, replay: true });
    media.setSpokenKey(speechTarget.value.key);
  } else {
    narration.value = "";
    media.stopSpeaking();
  }
}
function startSpeechInput() {
  // 首次念题期间不接受语音作答，提示用户听完再答。
  if (narration.value === "first") {
    show("请先听完面试官的题目，再开始作答。", "info");
    return;
  }
  // 授权后设备列表才会带出真实 deviceId。
  window.setTimeout(refreshAudioDevices, 1200);
  // 重听时用户要作答：先停掉播报再收音。
  if (narration.value === "replay") {
    narration.value = "";
    media.stopSpeaking();
  }
  if (realtimeOn.value) {
    beginRealtimeListen();
    return;
  }
  const targetId = pending.value ? `follow-up-input-${pending.value.idx}` : "answer-input";
  // 明确选了麦克风且服务端识别可用时，优先用所选设备录音；
  // 浏览器自带 SpeechRecognition 只能使用系统默认输入设备。
  const useSelectedMic = Boolean(getPreferredMicId()) && serverAsr.available.value;
  if (!media.recognitionSupported || useSelectedMic) {
    serverAsr
      .start()
      .then(() => {
        voiceHint.value = useSelectedMic
          ? "正在使用所选麦克风录音，说完后点「说完了」提交。"
          : "正在录音，说完后点「说完了」提交。";
      })
      .catch((error) => {
        // 服务端录音失败且浏览器识别可用时回退，避免完全无法语音作答。
        if (useSelectedMic && media.recognitionSupported) {
          const el = document.getElementById(targetId);
          if (el) {
            media.bindRecognition(el);
            voiceHint.value = "所选麦克风无法录音，已改用浏览器识别（系统默认麦克风）。";
            return;
          }
        }
        show((error && error.message) || "录音启动失败，请改用文字作答。", "warning");
      });
    return;
  }
  const el = document.getElementById(targetId);
  if (el) media.bindRecognition(el);
}
function appendSpeechText(text) {
  const value = String(text || "").trim();
  if (!value) return;
  if (pending.value) {
    followUpText.value = [followUpText.value.trim(), value].filter(Boolean).join(" ");
  } else {
    answerText.value = [answerText.value.trim(), value].filter(Boolean).join(" ");
  }
}
function stopSpeechForTransition() {
  narration.value = "";
  if (realtimeActive.value) {
    // PCM 与浏览器识别共用同一状态位，停止方式不同：PCM 关掉音频链路即可。
    if (realtimeAsrMode.value === "server") {
      pcmTurnPending = false;
      rtStopPcm(false);
    } else if (rtStatus.value === "listening") {
      rtStopListening();
    }
  }
  const wasRecognizing = recognizing.value || serverAsr.recording.value;
  media.stopRecognition();
  serverAsr.cancel();
  if (wasRecognizing) voiceHint.value = "语音作答已停止。";
}
async function stopSpeechInput() {
  if (serverAsr.recording.value) {
    voiceHint.value = "正在识别你的回答…";
    try {
      const text = await serverAsr.stop();
      appendSpeechText(text);
      voiceHint.value = "识别完成，可直接发送或继续补充。";
    } catch (error) {
      show((error && error.message) || "语音识别失败，请改用文字作答。", "warning");
      voiceHint.value = "";
    }
    return;
  }
  stopSpeechForTransition();
}

/* ---------------- 沉浸答题间动作 ---------------- */
function onVoiceStart() {
  dismissFeedback();
  if (realtimeActive.value) {
    // 面试官正在生成或播报回应时点麦克风即视为打断：先停播，等状态回到就绪。
    if (["thinking", "streaming"].includes(rtStatus.value)) {
      rtInterrupt();
      show("已打断面试官，请再说一次。", "info");
      return;
    }
    if (rtSpeaking.value) rtInterrupt();
  }
  if (!voiceRecognizing.value) startSpeechInput();
}
async function onVoiceFinish() {
  dismissFeedback();
  if (realtimeActive.value && rtStatus.value === "listening") {
    // PCM 上行的文字要等服务端转写，这里不能先用空文本做长度校验；
    // 结束本轮后由 rtFinalText 监听器拿到最终文本再校验与提交。
    if (realtimeAsrMode.value === "server") {
      media.markDeliverySpeechEnd();
      pcmTurnPending = true;
      rtStopPcm(true);
      return;
    }
    const text = (pending.value ? followUpText.value : answerText.value).trim();
    if (text.length < 20) {
      rtStopListening();
      show("再多说一点（至少 20 字）再提交。", "warning");
      return;
    }
    media.markDeliverySpeechEnd();
    // 先让 WS 生成口语化确认，状态切到 thinking 后由监听器并行提交评分。
    rtFinishTurn();
    return;
  }
  if (serverAsr.recording.value) {
    voiceHint.value = "正在识别你的回答…";
    try {
      const text = await serverAsr.stop();
      appendSpeechText(text);
      voiceHint.value = "";
    } catch (error) {
      show((error && error.message) || "语音识别失败，请改用文字作答。", "warning");
      voiceHint.value = "";
      return;
    }
  }
  if (pending.value) onSubmitFollowUp();
  else onSubmitAnswer();
}
function onVoiceUseText() {
  stopSpeechForTransition();
  forceTextMode.value = true;
  markVoiceFallback("interview_manual");
  show("已切换为文字作答。", "info");
}
function onVoiceExit() {
  if (!window.confirm("确认离开面试间？当前进度会自动保存。")) return;
  stopSpeechForTransition();
  router.push("/history");
}
function onVoiceUpdateAnswer(value) {
  voiceAnswer.value = value;
}
function onVoiceApplyCorrection(item) {
  media.applyCorrection(item);
}
function onVoicePause() {
  setPaused(!paused.value);
}

/* ---------------- 键盘快捷键（与按钮共用同一发送/录音函数） ---------------- */
function handleEnterSubmit(event, submit) {
  // Shift+Enter 换行；输入法组合中（isComposing / keyCode 229）不拦截
  if (event.shiftKey || event.isComposing || event.keyCode === 229) return;
  if (actionInFlight.value || paused.value) return;
  event.preventDefault();
  submit();
}
function isTypingTarget(target) {
  if (!target || typeof target.closest !== "function") return false;
  if (target.isContentEditable) return true;
  // 按钮/链接等可交互元素上的空格属于浏览器默认激活行为，不能被全局快捷键吞掉。
  return Boolean(
    target.closest(
      "input, textarea, [contenteditable], button, a, select, summary, [role='button']",
    ),
  );
}
function handleGlobalKeydown(event) {
  if (event.repeat) return;
  if (event.key !== " " && event.code !== "Space") return;
  if (event.shiftKey || event.ctrlKey || event.altKey || event.metaKey) return;
  if (!canUseVoiceInput()) return; // 含语音问答设置、识别能力与音视频授权判断
  if (actionInFlight.value || paused.value) return; // 提交中或暂停弹窗打开时不录音
  if (isTypingTarget(event.target)) return;
  event.preventDefault();
  if (recognizing.value) stopSpeechInput();
  else startSpeechInput();
}
// 文字作答时题目正文已在题目卡中，贴底字幕只会重复题面并压住操作区；
// 字幕只服务语音作答，且位置在样式中移出底部操作区。
const subtitleText = computed(() =>
  voiceSelected.value && ui.display.subtitles && speechTarget.value ? speechTarget.value.text : "",
);

/* ---------------- 前后台 / 断网 ---------------- */
function handleVisibilityChange() {
  if (!data.value) return;
  if (document.hidden) {
    media.recordEnvEvent("back_switch", elapsedState.seconds);
    return;
  }
  show("已返回面试页面，请继续作答。", "info");
  resyncOnReturn();
}
async function resyncOnReturn() {
  if (timerResyncing || paused.value || waitHandle !== null) return;
  timerResyncing = true;
  try {
    const fresh = await getInterview(id.value);
    if (fresh.status === "finished") {
      goReport();
      return;
    }
    if (interviewSignature(fresh) !== interviewSignature(data.value)) {
      applyInterview(fresh, true);
      announceProgress(fresh);
    }
  } catch (error) {
    show(`同步面试进度失败：${error.message}`, "warning");
  } finally {
    timerResyncing = false;
  }
}
function syncOffline() {
  offline.value = !navigator.onLine;
}

function cleanup() {
  narration.value = "";
  if (isQuick.value && !completed && data.value) {
    track("interview_abandon", { index: currentQuestion.value ? currentQuestion.value.idx : null });
  }
  clearTimer();
  if (autoSubmitRetry !== null) {
    window.clearTimeout(autoSubmitRetry);
    autoSubmitRetry = null;
  }
  clearElapsedTimer();
  stopWait();
  dismissFeedback();
  document.removeEventListener("visibilitychange", handleVisibilityChange);
  window.removeEventListener("keydown", handleGlobalKeydown);
  window.removeEventListener("offline", syncOffline);
  window.removeEventListener("online", syncOffline);
  disconnectRealtime();
  serverAsr.cancel();
  media.releaseMedia();
}

/* phase=ready 时启动监听器与已用时长计时 */
watch(phase, (value) => {
  if (value === "ready") {
    document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("offline", syncOffline);
    window.addEventListener("online", syncOffline);
    syncOffline();
    startElapsed();
    setupTimers();
  }
});

function difficultyClass(difficulty) {
  return `difficulty difficulty-${difficulty || ""}`;
}
</script>

<template>
  <section class="page interview-page" :class="{ 'is-immersive': voiceRoomActive }">
    <AlertBox :tone="notice.tone" :message="notice.message" />

    <VoiceRoom
      v-if="voiceRoomActive"
      :question="voiceQuestionText"
      :question-index="voiceQuestionIndex"
      :total="total"
      :mode="pending ? 'followup' : 'question'"
      :follow-up-round="voiceFollowUpRound"
      :timer-text="headTimerText"
      :recognizing="voiceRecognizing"
      :thinking="voiceThinking"
      :paused="paused"
      :answer="voiceAnswer"
      :answer-count="voiceAnswerCount"
      :feedback="lastFeedback"
      :voice-hint="voiceHint"
      :live-interim="voiceInterim"
      :corrections="voiceCorrections"
      :input-id="voiceInputId"
      :can-use-voice="canUseVoiceInput()"
      :notice="notice"
      @start="onVoiceStart"
      @finish="onVoiceFinish"
      @replay="replaySpeech"
      @pause="onVoicePause"
      @exit="onVoiceExit"
      @skip="onSkip"
      @end-interview="onFinish"
      @use-text="onVoiceUseText"
      @apply-correction="onVoiceApplyCorrection"
      @update:answer="onVoiceUpdateAnswer"
      @dismiss-feedback="dismissFeedback"
    />

    <template v-if="phase === 'loading'">
      <div class="room-state">
        <p class="room-state-kicker">正在连接</p>
        <p class="room-state-text">正在进入面试间…</p>
      </div>
    </template>

    <template v-else-if="phase === 'notfound'">
      <div class="room-state">
        <AlertBox tone="error" :message="errorMessage" />
        <div class="room-state-actions">
          <router-link class="room-btn room-btn-primary" to="/history">返回历史记录</router-link>
          <router-link class="room-btn room-btn-ghost" to="/upload">新建面试</router-link>
        </div>
      </div>
    </template>

    <template v-else-if="phase === 'expired'">
      <div class="room-state">
        <p class="room-state-kicker">会话已结束</p>
        <h1 class="room-state-title">面试已过期</h1>
        <p class="room-state-text">本场面试超过 24 小时未活动，已自动结束，无法继续作答。</p>
        <div class="room-state-actions">
          <router-link v-if="answeredCount > 0" class="room-btn room-btn-primary" :to="`/report/${id}`">查看报告</router-link>
          <router-link class="room-btn room-btn-ghost" to="/upload">重新创建</router-link>
          <router-link class="room-btn room-btn-quiet" to="/history">返回历史记录</router-link>
        </div>
      </div>
    </template>

    <template v-else-if="phase === 'ready' && data">
      <header class="room-head" :style="{ '--q-progress': percent + '%' }">
        <div class="head-left">
          <router-link class="back-link" to="/history" aria-label="返回历史记录">
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M15 19l-7-7 7-7" />
            </svg>
            <span>返回</span>
          </router-link>
          <span class="head-rule" aria-hidden="true"></span>
          <h1 class="head-title" :title="jobTitle">{{ jobTitle }}<span class="head-sep"> · </span><span class="head-live">模拟中</span></h1>
          <span v-if="isStress" class="head-tag">压力面试</span>
          <span v-if="isQuick" class="mode-chip mode-chip-text head-quick">极速体验 · {{ realtimeActive ? "实时语音" : voiceSelected ? "语音作答" : "文字作答" }}</span>
        </div>
        <div class="head-right">
          <span class="head-meta head-progress">第 {{ currentQuestion ? currentQuestion.idx : total }} / {{ total }} 题</span>
          <span class="head-meta head-timer" :class="questionTimerClass">{{ headTimerText }}</span>
          <span class="head-meta head-mode" :class="modeChipClass">{{ modeLabel }}</span>
          <button type="button" class="pill-btn" @click="setPaused(!paused)">{{ paused ? "继续" : "暂停" }}</button>
          <button type="button" class="pill-btn pill-finish" :disabled="actionInFlight" @click="onFinish">结束面试</button>
        </div>
      </header>

      <div class="room-stage">
        <main class="room-main">
          <div class="interviewer">
            <span class="sphere-wrap" aria-hidden="true">
              <span class="sphere-orbit sphere-orbit-a"></span>
              <span class="sphere-orbit sphere-orbit-b"></span>
              <span class="sphere">
                <span class="sphere-fluid"></span>
                <span class="sphere-grid"></span>
                <span class="sphere-sheen"></span>
              </span>
            </span>
            <span class="interviewer-id">
              <span class="interviewer-name">AI 求职面试官</span>
              <span class="interviewer-sub">AI 面试官 · {{ jobTitle }}</span>
            </span>
            <span class="interviewer-status" :class="{ live: roomLive }">
              <span class="status-dot" aria-hidden="true"></span>
              {{ roomStatus }}
            </span>
          </div>

          <div class="conversation">
            <div id="offline-hint" class="alert alert-warning" role="status" aria-live="polite" :class="{ hidden: !offline }">
              网络已断开：提交需要等网络恢复，本题草稿仍会自动保存，请不要关闭标签页。
            </div>
            <div v-if="!media.consent().media" class="alert alert-info" role="status">
              已关闭音视频采集，当前为纯文本作答模式；可在「个人中心 → 授权管理」重新开启。
            </div>

            <section v-if="pending && pendingQuestion && pendingFollowUp" class="question-card" id="current-question">
              <div class="q-meta">
                <span class="q-idx">第 {{ pendingQuestion.idx }} 题</span>
                <span class="q-followup">追问 {{ pending.round }} / 2</span>
                <AigcBadge title="追问由 AI 或规则引擎根据上一题作答生成。" />
                <span class="q-job">{{ jobTitle }}</span>
              </div>
              <h2 class="q-text">{{ pendingFollowUp.text }}</h2>
              <div class="q-tags">
                <span class="q-chip">{{ nameOf(QUESTION_DIMENSION_NAMES, pendingFollowUp.dimension, "综合能力") }}</span>
                <span class="q-chip">{{ pending.round === 2 ? "第二轮追问" : "第一轮追问" }}</span>
                <span v-if="pendingFollowUp.gap_label" class="q-chip q-chip-gap">
                  缺口：{{ pendingFollowUp.gap_label }}
                </span>
              </div>
              <p class="q-followup-reason">
                追问依据：上一题得分 {{ pendingQuestion.answer_score ?? "—" }}，低于追问阈值（70），聚焦「{{ nameOf(QUESTION_DIMENSION_NAMES, pendingFollowUp.dimension, "综合能力") }}」<template v-if="pendingFollowUp.reason">；{{ pendingFollowUp.reason }}</template>。
              </p>
            </section>

            <section v-else-if="currentQuestion && !pending" class="question-card" id="current-question">
              <div class="q-meta">
                <span class="q-idx">第 {{ currentQuestion.idx }} 题</span>
                <span class="q-job">{{ jobTitle }}</span>
                <span v-if="rewritePending" class="q-rewrite-chip" aria-live="polite">
                  AI 正在补充针对性表述…
                </span>
              </div>
              <h2 class="q-text">{{ currentQuestion.text }}</h2>
              <p v-if="currentQuestion.hint" class="q-hint">
                提示：{{ currentQuestion.hint }}
                <span v-if="canUseVoiceInput()" class="q-kbd">按 空格 开始/结束录音</span>
              </p>
              <div class="q-tags">
                <span class="q-chip">{{ currentQuestion.category_label || nameOf(CATEGORY_NAMES, currentQuestion.category, "面试题") }}</span>
                <span class="q-chip">{{ currentQuestion.dimension_label || nameOf(QUESTION_DIMENSION_NAMES, currentQuestion.dimension, "综合能力") }}</span>
                <span class="q-chip" :class="difficultyClass(currentQuestion.difficulty)">{{ nameOf(DIFFICULTY_NAMES, currentQuestion.difficulty, "基础") }}</span>
              </div>
            </section>

            <div v-if="currentQuestion && !pending" class="prep-strip" aria-label="回答结构">
              <span class="prep-label">回答结构</span>
              <span><b>01</b>结论先行</span>
              <span><b>02</b>再给依据</span>
              <span><b>03</b>落到结果</span>
            </div>

            <div v-if="transcript.length" class="thread">
              <article v-for="item in transcript" :key="item.key" class="msg" :class="`msg-${item.role}`">
                <span class="msg-avatar" aria-hidden="true">{{ item.role === "ai" ? "AI" : "你" }}</span>
                <div class="msg-body">
                  <span class="msg-name">{{ item.role === "ai" ? "AI 求职面试官" : "你 · 候选人" }}</span>
                  <p class="msg-text" data-no-i18n>{{ item.text }}</p>
                </div>
              </article>
            </div>

            <!-- P0：记录区空态占位，避免题目与回答框之间出现大块留白 -->
            <div v-else class="record-empty" aria-live="polite">
              <span class="record-empty-title">记录区</span>
              <p>回答后，这里会逐条记下你和 AI 的对话，可以随时回看。</p>
            </div>

            <div v-if="latestAnsweredQuestion && retakeInfoFor(latestAnsweredQuestion)" class="retake-strip">
              <span class="retake-text">上一题已提交 · 已完成 {{ answeredCount }} / {{ total }} 题</span>
              <button type="button" class="mini-btn" :disabled="actionInFlight || retakeInfoFor(latestAnsweredQuestion).remaining <= 0" @click="onRetake">
                {{ retakeInfoFor(latestAnsweredQuestion).remaining > 0 ? `重录本题（还可 ${retakeInfoFor(latestAnsweredQuestion).remaining} 次）` : "重录本题（已达上限）" }}
              </button>
            </div>

            <div v-if="!currentQuestion" class="completion-card" id="completion-card">
              <p class="completion-kicker">已完成</p>
              <h2 class="completion-title">所有题目已作答</h2>
              <p class="completion-text">点击下方按钮结束面试并生成总结报告。</p>
              <button type="button" class="room-btn room-btn-primary" :disabled="actionInFlight" @click="onFinish">结束并生成报告</button>
            </div>
          </div>

          <form v-if="currentQuestion && !pending" id="answer-form" class="compose" novalidate @submit.prevent="onSubmitAnswer">
            <div class="compose-head">
              <label class="compose-label" :for="voiceRoomActive ? 'answer-input-standard' : 'answer-input'">我的回答</label>
              <span class="compose-count">{{ answerCount }} 字</span>
              <span v-if="!answerValid" class="compose-warn">回答至少 20 字</span>
              <span v-if="answerDraftRestored" class="compose-note">已恢复上次未提交的内容</span>
              <span v-if="timeoutHintVisible" class="compose-note">作答时间已到，仍可继续作答，完成后请手动提交</span>
            </div>
            <textarea :id="voiceRoomActive ? 'answer-input-standard' : 'answer-input'" v-model="answerText" rows="2" :disabled="paused" placeholder="请结合具体经历展开回答，建议覆盖背景、方案与结果" @input="growTextarea" @keydown.enter="(event) => handleEnterSubmit(event, onSubmitAnswer)"></textarea>
            <div v-if="codeRequired" class="compose-code">
              <div class="compose-head">
                <label class="compose-label" for="code-input">代码文本（技术双考核）</label>
                <span class="compose-count">{{ codeCount }} 字</span>
                <span class="compose-warn">不会在线运行，只评估结构、边界与复杂度说明</span>
              </div>
              <textarea
                id="code-input"
                v-model="codeText"
                rows="6"
                spellcheck="false"
                :disabled="paused"
                placeholder="粘贴或编写代码，建议包含函数结构、异常/空值处理，并注明时间复杂度"
              ></textarea>
            </div>
            <div v-if="canUseVoiceInput()" class="live-transcript">
              <div class="lt-head">
                <span class="lt-title">实时转写</span>
                <span class="lt-state" :class="{ on: recognizing }">{{ recognizing ? "正在听你说…" : "已暂停" }}</span>
                <span class="lt-count">{{ liveTranscriptText.length }} 字</span>
              </div>
              <p v-if="liveCaptionOn && liveInterimText" class="lt-interim">{{ liveInterimText }}<span class="lt-caret" aria-hidden="true"></span></p>
              <p v-else-if="!recognizing" class="lt-idle">点麦克风开始说话，转写会实时出现在这里；也可以直接键盘输入。</p>
              <div v-if="transcriptCorrections.length" class="lt-fixes">
                <span class="lt-fixes-label">纠错提示</span>
                <button
                  v-for="(item, index) in transcriptCorrections"
                  :key="`${item.kind}-${index}`"
                  type="button"
                  class="lt-fix"
                  :class="{ 'is-warn': item.kind === 'warn' }"
                  :disabled="!item.to"
                  @click="item.to && media.applyCorrection(item)"
                >{{ item.message }}</button>
              </div>
            </div>
            <div v-if="voiceHint" class="compose-hint" role="status">{{ voiceHint }}</div>
            <div class="compose-foot">
              <button
                v-if="canUseVoiceInput()"
                type="button"
                class="tool-btn"
                :class="{ recording: recognizing }"
                :disabled="actionInFlight || paused"
                aria-label="语音作答"
                @click="recognizing ? stopSpeechInput() : startSpeechInput()"
              >
                <svg v-if="!recognizing" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <rect x="9" y="3" width="6" height="11" rx="3" />
                  <path d="M5.5 11a6.5 6.5 0 0 0 13 0" />
                  <path d="M12 17.5V21" />
                </svg>
                <svg v-else viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
                  <rect x="7" y="7" width="10" height="10" rx="2" />
                </svg>
              </button>
              <span class="mode-btn">{{ answerModeLabel }}</span>
              <span class="compose-spacer"></span>
              <button type="button" class="mini-btn" :disabled="actionInFlight || paused" @click="onResetAnswer">重置作答</button>
              <button type="button" class="mini-btn" :disabled="actionInFlight || paused" @click="onSkip">跳过此题</button>
              <button type="submit" class="send-btn" :disabled="actionInFlight || paused">发送回答</button>
            </div>
            <p class="kbd-line">ENTER 发送 · SHIFT+ENTER 换行 · 录音仅本地处理</p>
          </form>

          <div v-else-if="pending && pendingQuestion && pendingFollowUp" class="compose">
            <div class="compose-head">
              <label class="compose-label" :for="voiceRoomActive ? `follow-up-input-standard-${pendingQuestion.idx}` : `follow-up-input-${pendingQuestion.idx}`">{{ pending.round === 2 ? "追问 2" : "追问" }}回答</label>
              <span class="compose-count">{{ followUpCount }} 字</span>
              <span v-if="followUpDraftRestored" class="compose-note">已恢复上次未提交的内容</span>
            </div>
            <textarea :id="voiceRoomActive ? `follow-up-input-standard-${pendingQuestion.idx}` : `follow-up-input-${pendingQuestion.idx}`" v-model="followUpText" rows="2" :disabled="paused" :placeholder="`请补充${pending.round === 2 ? '追问 2' : '追问'}的回答（至少 20 字）`" @input="growTextarea" @keydown.enter="(event) => handleEnterSubmit(event, onSubmitFollowUp)"></textarea>
            <div v-if="canUseVoiceInput()" class="live-transcript">
              <div class="lt-head">
                <span class="lt-title">实时转写</span>
                <span class="lt-state" :class="{ on: recognizing }">{{ recognizing ? "正在听你说…" : "已暂停" }}</span>
                <span class="lt-count">{{ liveTranscriptText.length }} 字</span>
              </div>
              <p v-if="liveCaptionOn && liveInterimText" class="lt-interim">{{ liveInterimText }}<span class="lt-caret" aria-hidden="true"></span></p>
              <p v-else-if="!recognizing" class="lt-idle">点麦克风开始说话，转写会实时出现在这里；也可以直接键盘输入。</p>
              <div v-if="transcriptCorrections.length" class="lt-fixes">
                <span class="lt-fixes-label">纠错提示</span>
                <button
                  v-for="(item, index) in transcriptCorrections"
                  :key="`${item.kind}-${index}`"
                  type="button"
                  class="lt-fix"
                  :class="{ 'is-warn': item.kind === 'warn' }"
                  :disabled="!item.to"
                  @click="item.to && media.applyCorrection(item)"
                >{{ item.message }}</button>
              </div>
            </div>
            <div v-if="voiceHint" class="compose-hint" role="status">{{ voiceHint }}</div>
            <div class="compose-foot">
              <button
                v-if="canUseVoiceInput()"
                type="button"
                class="tool-btn"
                :class="{ recording: recognizing }"
                :disabled="actionInFlight || paused"
                aria-label="语音作答"
                @click="recognizing ? stopSpeechInput() : startSpeechInput()"
              >
                <svg v-if="!recognizing" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <rect x="9" y="3" width="6" height="11" rx="3" />
                  <path d="M5.5 11a6.5 6.5 0 0 0 13 0" />
                  <path d="M12 17.5V21" />
                </svg>
                <svg v-else viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
                  <rect x="7" y="7" width="10" height="10" rx="2" />
                </svg>
              </button>
              <span class="mode-btn">{{ answerModeLabel }}</span>
              <span class="compose-spacer"></span>
              <button type="button" class="send-btn" :disabled="actionInFlight || paused" @click="onSubmitFollowUp">提交{{ pending.round === 2 ? "追问 2" : "追问" }}回答</button>
            </div>
            <p class="kbd-line">ENTER 发送 · SHIFT+ENTER 换行 · 录音仅本地处理</p>
          </div>

          <div v-else class="compose compose-off">
            <p class="compose-off-text">本场题目已全部作答，可结束面试生成报告。</p>
          </div>
        </main>

        <aside class="room-side">
          <section v-if="hintPoints.length" class="side-card">
            <h3 class="side-title">本题提示</h3>
            <ul class="hint-list">
              <li v-for="(point, index) in hintPoints" :key="index">
                <span class="hint-dash" aria-hidden="true">—</span>{{ point }}
              </li>
            </ul>
          </section>

          <section v-if="progressRows.length" class="side-card">
            <h3 class="side-title">面试进度</h3>
            <div class="prog-top">
              <span>已完成 {{ answeredCount }} / {{ total }} 题</span>
              <span>{{ percent }}%</span>
            </div>
            <div class="prog-track"><div class="prog-fill" :style="{ width: percent + '%' }"></div></div>
            <ul class="prog-list">
              <li v-for="row in progressRows" :key="row.idx" class="prog-row" :class="`is-${row.state}`">
                <span class="prog-num">{{ String(row.idx).padStart(2, "0") }}</span>
                <span class="prog-name">第 {{ row.idx }} 题</span>
                <span class="prog-state">{{ row.state === "done" ? "已完成" : row.state === "current" ? "当前" : "待作答" }}</span>
              </li>
            </ul>
            <p class="side-foot">{{ elapsedText }}</p>
          </section>

          <section class="side-card">
            <h3 class="side-title">实时信号</h3>
            <div v-if="liveSignal.active" class="signal-grid">
              <div class="signal-item">
                <span>语速</span>
                <strong>{{ liveSignal.rate === null ? "—" : liveSignal.rate }}</strong>
                <span>字/分</span>
              </div>
              <div class="signal-item">
                <span>停顿</span>
                <strong>{{ liveSignal.pauses }}</strong>
                <span>次</span>
              </div>
              <div class="signal-item">
                <span>口头禅</span>
                <strong>{{ liveSignal.fillers }}</strong>
                <span>次</span>
              </div>
            </div>
            <p v-else class="signal-empty-text">开始作答后，这里会显示本地估算的语速、停顿与口头禅。</p>
            <p class="signal-hint">本地估算，提交后以报告统计为准。</p>
          </section>

          <details v-if="!isQuick || voiceSelected" id="media-tools" class="side-card side-details">
            <summary class="side-summary">
              <span class="side-title">面试工具</span>
              <svg class="chev" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M6 9l6 6 6-6" />
              </svg>
            </summary>
            <div class="media-panel tools-body">
              <div class="media-row">
                <template v-if="media.speechSupported && media.consent().aiEval">
                  <label class="media-toggle">
                    <input type="checkbox" :checked="media.isSpeechOn()" @change="toggleSpeech($event.target.checked)">
                    自动播报题目
                  </label>
                  <select aria-label="面试官音色" :value="media.getVoice()" @change="media.setSpeechPrefs({ voice: $event.target.value }); replaySpeech()">
                    <option v-for="(label, value) in VOICE_LABELS" :key="value" :value="value">{{ label }}</option>
                  </select>
                  <select aria-label="播报语速" :value="media.getRate()" @change="media.setSpeechPrefs({ rate: Number($event.target.value) })">
                    <option :value="0.85">慢速</option>
                    <option :value="1">标准</option>
                    <option :value="1.15">快速</option>
                  </select>
                  <button type="button" class="btn btn-ghost btn-small" :disabled="!speechTarget" @click="replaySpeech">试听 / 播报当前题</button>
                  <button type="button" class="btn btn-ghost btn-small" @click="testVoiceSample">试听音色</button>
                  <span v-if="voiceActual" class="media-hint">当前音色：{{ voiceActual }}</span>
                </template>
                <span v-else-if="media.speechSupported" class="media-hint">已关闭 AI 评估授权，题目不会自动播报。</span>
                <span v-else class="media-hint">当前浏览器不支持语音播报，已降级为纯文本。</span>
              </div>
              <div class="media-row">
                <label class="media-field">
                  <span>麦克风</span>
                  <select
                    aria-label="选择麦克风"
                    :value="getPreferredMicId()"
                    @change="chooseMic($event.target.value)"
                  >
                    <option value="">系统默认</option>
                    <option v-for="(item, index) in audioDevices.inputs" :key="item.deviceId" :value="item.deviceId">
                      {{ item.label || `麦克风 ${index + 1}` }}
                    </option>
                  </select>
                </label>
                <label class="media-field">
                  <span>扬声器</span>
                  <select
                    aria-label="选择扬声器"
                    :value="getPreferredSpeakerId()"
                    :disabled="!audioDevices.outputSelectable"
                    @change="chooseSpeaker($event.target.value)"
                  >
                    <option value="">{{ audioDevices.outputSelectable ? "系统默认" : "不支持选择" }}</option>
                    <option v-for="(item, index) in audioDevices.outputs" :key="item.deviceId" :value="item.deviceId">
                      {{ item.label || `扬声器 ${index + 1}` }}
                    </option>
                  </select>
                </label>
                <button type="button" class="btn btn-ghost btn-small" @click="refreshAudioDevices(true)">刷新设备</button>
              </div>
              <p class="media-hint">选了具体麦克风后，实时语音与服务端识别会用该设备录音；浏览器自带识别仍由系统默认麦克风采集。面试官语音（服务端合成）走所选扬声器，浏览器朗读由系统默认设备决定；未授权麦克风时设备列表可能只显示“系统默认”。</p>
              <div class="media-row">
                <label class="media-toggle">
                  <input type="checkbox" :checked="ui.display.subtitles" @change="toggleSubtitles($event.target.checked)">
                  显示字幕
                </label>
                <span class="media-hint">字幕会在页面底部同步显示当前题目与追问，设置会自动保存。</span>
              </div>
              <div class="media-row">
                <template v-if="canUseVoiceInput()">
                  <label class="media-toggle">
                    <input type="checkbox" :checked="liveCaptionOn" @change="media.setLiveCaptionOn($event.target.checked)">
                    实时转写
                  </label>
                  <button type="button" class="btn btn-ghost btn-small" @click="recognizing ? stopSpeechInput() : startSpeechInput()">
                    {{ recognizing ? "停止语音作答" : "开始语音作答" }}
                  </button>
                  <span class="media-hint">{{ recognizing ? "正在聆听，识别中的内容会显示在实时转写区。" : "语音作答结果会自动填入当前回答框，识别中的内容显示在实时转写区。" }}</span>
                </template>
                <span v-else-if="!voiceSelected" class="media-hint">本场选择文字作答；如需语音，可在面试设置中开启「语音问答」。</span>
                <span v-else-if="!speechInputSupported" class="media-hint">当前浏览器不支持语音作答（可尝试 Chrome / Edge），请直接键盘输入。</span>
                <span v-else class="media-hint">已关闭音视频采集，语音作答不可用，请直接键盘输入。</span>
              </div>
              <div class="media-row">
                <template v-if="media.cameraSupported && media.consent().media">
                  <button type="button" class="btn btn-ghost btn-small" @click="toggleCamera">{{ cameraOn ? "关闭摄像头" : "开启摄像头" }}</button>
                  <span v-if="recordOn && cameraOn" class="badge badge-ongoing">录制中</span>
                  <a v-if="recordingUrl" class="btn btn-ghost btn-small" download="interview-recording.webm" :href="recordingUrl">下载录像</a>
                  <video ref="videoEl" class="camera-preview" :class="{ hidden: !cameraOn }" autoplay playsinline muted></video>
                  <span v-if="cameraFailed" class="media-hint">这里用文字作答，也会生成六维报告</span>
                  <span v-else class="media-hint">{{ cameraOn ? cameraHint : (settings.video_recording ? '已开启视频录制：开启摄像头后会录制，结束后上传服务器保存并按留存策略到期清理，同时在浏览器留存一份副本。' : '开启后仅本地预览，用于练习仪态，不上传、不录制。') }}</span>
                </template>
                <span v-else-if="media.consent().media" class="media-hint">这里用文字作答，也会生成六维报告</span>
                <span v-else class="media-hint">已关闭音视频采集，当前为纯文本作答模式。</span>
              </div>
              <div v-if="voiceHint" class="media-hint" role="status">{{ voiceHint }}</div>
              <button
                v-if="voiceFallbackActive"
                type="button"
                class="btn btn-secondary btn-small"
                @click="onVoiceUseText"
              >改用文字作答</button>
              <div v-if="liveCaption" class="live-caption" aria-live="polite">{{ liveCaption }}</div>
            </div>
          </details>

          <section class="side-card">
            <h3 class="side-title">说明</h3>
            <p class="side-note">语音播报、字幕、语音作答和摄像头预览都是可选项。语音识别可能走浏览器厂商的在线服务；录音和画面默认只在本机处理。</p>
            <p v-if="textFallback" class="side-note">当前环境用文字作答，同样生成六维报告。</p>
            <div class="side-chips">
              <span v-for="(chip, index) in configChips" :key="index" class="side-chip">{{ chip }}</span>
            </div>
          </section>
        </aside>
      </div>

      <div v-if="subtitleText" class="subtitle-bar" aria-live="polite">{{ subtitleText }}</div>

      <div class="pause-overlay" :class="{ hidden: !paused }" role="dialog" aria-label="面试已暂停">
        <div class="pause-panel">
          <p class="pause-kicker">已暂停</p>
          <p class="pause-title">面试已暂停</p>
          <p class="pause-text">倒计时已暂停，回答框已锁定。点下面的按钮继续。</p>
          <button type="button" class="room-btn room-btn-primary" @click="setPaused(false)">继续面试</button>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
/* ==== AI 求职面试官 · Ink & Signal：深色面试间 ==== */
.page {
  --room-solid: #F7F3EA;
  --room-line: color-mix(in srgb, var(--room-solid) 12%, transparent);
  --room-line-soft: color-mix(in srgb, var(--room-solid) 7.5%, transparent);
  --room-line-strong: color-mix(in srgb, var(--room-solid) 22%, transparent);
  --room-ink: color-mix(in srgb, var(--room-solid) 72%, transparent);
  --room-muted: color-mix(in srgb, var(--room-solid) 48%, transparent);
  --room-faint: color-mix(in srgb, var(--room-solid) 32%, transparent);
  display: block;
  gap: 0;
  box-sizing: border-box;
  margin: -22px -16px -40px;
  padding: 0 16px;
  min-height: calc(100vh / var(--ui-zoom, 1));
  background: var(--navy);
  color: var(--cream);
  font-family: var(--sans);
  -webkit-font-smoothing: antialiased;
}

.page *,
.page *::before,
.page *::after {
  box-sizing: border-box;
}

.page :focus-visible {
  outline: 2px solid var(--cue-jade);
  outline-offset: 2px;
}

/* 顶部提示条改为浮层，不占布局高度 */
.page > :deep(.alert) {
  position: fixed;
  top: 76px;
  left: 50%;
  z-index: 60;
  width: max-content;
  max-width: min(560px, 92vw);
  transform: translateX(-50%);
  box-shadow: 0 18px 44px -22px rgba(0, 0, 0, 0.66);
}

.page :deep(.alert) {
  border-radius: 10px;
  border-color: var(--room-line);
  background: color-mix(in srgb, var(--room-solid) 6%, transparent);
  color: var(--room-ink);
  font-size: 12.5px;
}

.page :deep(.alert-warning) {
  border-color: rgba(232, 198, 122, 0.3);
  background: rgba(232, 198, 122, 0.1);
  color: #E8C67A;
}

.page :deep(.alert-error) {
  border-color: rgba(244, 81, 44, 0.32);
  background: rgba(244, 81, 44, 0.1);
  color: #FFB8A4;
}

.page :deep(.alert-info) {
  border-color: rgba(185, 227, 198, 0.24);
  background: rgba(185, 227, 198, 0.08);
  color: var(--mint);
}

/* ---- 顶部 64px ---- */
.room-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 64px;
  flex: none;
  border-bottom: 1px solid var(--room-line-soft);
}

.head-left,
.head-right {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.head-right {
  flex: none;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-left: -8px;
  padding: 6px 8px;
  border-radius: 8px;
  color: var(--room-muted);
  font-size: 12.5px;
  text-decoration: none;
  white-space: nowrap;
  transition: color 0.15s ease;
}

.back-link:hover {
  color: var(--cream);
}

.head-rule {
  width: 1px;
  height: 16px;
  background: var(--room-line);
}

.head-title {
  margin: 0;
  min-width: 0;
  overflow: hidden;
  color: var(--cream);
  font-family: var(--serif);
  font-size: 17px;
  font-weight: 600;
  letter-spacing: -0.01em;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.head-sep {
  color: var(--room-faint);
}

.head-live {
  color: var(--mint);
  font-family: var(--sans);
  font-size: 13px;
}

.head-tag {
  padding: 2px 8px;
  border: 1px solid rgba(244, 81, 44, 0.4);
  border-radius: 999px;
  color: #FFC9B8;
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  white-space: nowrap;
}

.head-meta {
  color: var(--room-muted);
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.08em;
  white-space: nowrap;
}

.head-timer,
.head-timer.timer-urgent {
  padding: 0;
  border: 0;
  background: transparent;
}

.head-timer {
  color: color-mix(in srgb, var(--room-solid) 62%, transparent);
}

.head-meta.head-timer.timer-answer,
.head-meta.head-timer.timer-urgent,
.head-meta.head-timer.timer-urgent.timer-answer {
  border: 0;
  background: transparent;
}

.head-meta.head-timer.timer-urgent,
.head-meta.head-timer.timer-urgent.timer-answer {
  color: var(--signal);
}

.pill-btn {
  height: 30px;
  padding: 0 13px;
  border: 1px solid var(--room-line-strong);
  border-radius: 999px;
  background: transparent;
  color: var(--room-ink);
  font-family: var(--sans);
  font-size: 12px;
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background 0.15s ease;
}

.pill-btn:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--room-solid) 40%, transparent);
  background: color-mix(in srgb, var(--room-solid) 5%, transparent);
  color: var(--cream);
}

.pill-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.pill-finish {
  border-color: rgba(244, 81, 44, 0.45);
  color: var(--cream);
}

.pill-finish:hover:not(:disabled) {
  border-color: rgba(244, 81, 44, 0.7);
  background: rgba(244, 81, 44, 0.12);
}

/* 状态胶囊 */
.mode-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 24px;
  padding: 0 10px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-family: var(--mono);
  font-size: 10.5px;
  letter-spacing: 0.06em;
  white-space: nowrap;
}

.head-mode.mode-chip {
  height: 22px;
  padding: 0 9px;
  border-color: transparent;
  background: transparent;
  color: var(--room-muted);
  font-size: 10px;
}

.head-mode.mode-chip-online {
  color: var(--mint);
}

.head-mode.mode-chip-demo {
  color: #E8C67A;
}

.head-mode.mode-chip-text {
  color: color-mix(in srgb, var(--room-solid) 60%, transparent);
}

.mode-chip::before {
  content: "";
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}

.mode-chip-online {
  color: var(--mint);
}

.mode-chip-demo {
  color: #E8C67A;
}

.mode-chip-text {
  color: color-mix(in srgb, var(--room-solid) 66%, transparent);
}

/* ---- 主体两栏 ---- */
.room-stage {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: 28px;
  min-height: 0;
  padding: 20px 0 18px;
}

.room-main {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
  min-height: 0;
}

/* ---- 面试官 ---- */
.interviewer {
  display: flex;
  flex: none;
  align-items: center;
  gap: 14px;
  min-width: 0;
}

.sphere-wrap {
  position: relative;
  flex: none;
  width: 56px;
  height: 56px;
  perspective: 180px;
}

/* 外层柔光：对应参考视频里球体外沿的呼吸光晕 */
.sphere-wrap::before {
  content: "";
  position: absolute;
  inset: -16px;
  border-radius: 50%;
  pointer-events: none;
  background: radial-gradient(
    circle,
    rgba(30, 107, 87, 0.42) 0%,
    rgba(91, 211, 174, 0.18) 42%,
    transparent 70%
  );
  filter: blur(9px);
  opacity: 0.78;
  animation: sphere-halo 4.8s ease-in-out infinite;
}

/* 外层轨道：让球体有“被运行轨迹托住”的动势 */
.sphere-orbit {
  position: absolute;
  inset: -5px;
  border: 1px solid rgba(30, 107, 87, 0.26);
  border-radius: 50%;
  pointer-events: none;
  transform-style: preserve-3d;
  opacity: 0.62;
  will-change: transform;
}

.sphere-orbit::after {
  content: "";
  position: absolute;
  top: 50%;
  left: -2.5px;
  width: 5px;
  height: 5px;
  margin-top: -2.5px;
  border-radius: 50%;
  background: #1e6b57;
  box-shadow: 0 0 8px rgba(30, 107, 87, 0.9);
}

.sphere-orbit-a {
  animation: sphere-orbit-a 7.2s linear infinite;
}

.sphere-orbit-b {
  inset: -9px;
  border-color: rgba(159, 215, 181, 0.18);
  animation: sphere-orbit-b 11s linear infinite;
}

.sphere-wrap::after {
  content: "";
  position: absolute;
  inset: -6px;
  border: 1px solid rgba(30, 107, 87, 0.45);
  border-radius: 50%;
  pointer-events: none;
  animation: sphere-pulse 3.4s ease-out infinite;
}

.sphere {
  position: absolute;
  inset: 0;
  overflow: hidden;
  border-radius: 50%;
  background: radial-gradient(circle at 32% 28%, #E9FFC2 0%, #9FD7B5 22%, #2C6A56 58%, #16332C 88%);
  box-shadow:
    inset -6px -9px 16px rgba(4, 20, 16, 0.55),
    inset 6px 6px 12px rgba(233, 255, 194, 0.12),
    0 0 0 1px rgba(30, 107, 87, 0.5),
    0 0 24px rgba(30, 107, 87, 0.14),
    0 0 10px rgba(233, 255, 194, 0.18);
  animation:
    sphere-float-wobble 5.6s ease-in-out infinite,
    sphere-wobble 7.8s ease-in-out infinite;
  will-change: transform, border-radius;
}

/* 软体流质：参考视频里球体内部缓慢涌动、边缘不规则的质感 */
.sphere-fluid {
  position: absolute;
  inset: -8%;
  border-radius: 50%;
  pointer-events: none;
  background:
    radial-gradient(circle at 28% 32%, rgba(233, 255, 194, 0.64) 0%, transparent 42%),
    radial-gradient(circle at 72% 64%, rgba(91, 211, 174, 0.52) 0%, transparent 46%),
    radial-gradient(circle at 52% 84%, rgba(30, 107, 87, 0.38) 0%, transparent 44%),
    radial-gradient(circle at 52% 46%, rgba(18, 76, 62, 0.35) 0%, transparent 58%);
  filter: blur(2.5px);
  mix-blend-mode: screen;
  opacity: 0.95;
  animation: sphere-fluid 7.6s ease-in-out infinite alternate;
}

/* 球面经纬线：缓慢移动，像球体在自转 */
.sphere-grid {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  pointer-events: none;
  background:
    repeating-linear-gradient(
      0deg,
      transparent 0 5px,
      rgba(233, 255, 194, 0.15) 5px 6px
    ),
    repeating-linear-gradient(
      90deg,
      transparent 0 7px,
      rgba(159, 215, 181, 0.12) 7px 8px
    );
  -webkit-mask-image: radial-gradient(circle at 50% 50%, #000 0 58%, transparent 76%);
  mask-image: radial-gradient(circle at 50% 50%, #000 0 58%, transparent 76%);
  mix-blend-mode: soft-light;
  opacity: 0.55;
  animation: sphere-grid-drift 8s linear infinite;
}

/* 球面扫过的一道高光，旋转感更明显 */
.sphere::after {
  content: "";
  position: absolute;
  inset: -30%;
  pointer-events: none;
  background: conic-gradient(
    from 0deg,
    transparent 0deg 38%,
    rgba(30, 107, 87, 0.17) 46%,
    transparent 54% 100%
  );
  mix-blend-mode: screen;
  animation: sphere-sweep 5.2s linear infinite;
}

/* 球体内部缓慢旋转的光带 */
.sphere::before {
  content: "";
  position: absolute;
  inset: 0;
  border-radius: 50%;
  background: conic-gradient(
    from 0deg,
    rgba(233, 255, 194, 0) 0deg,
    rgba(30, 107, 87, 0.16) 55deg,
    rgba(159, 215, 181, 0.06) 115deg,
    rgba(10, 35, 28, 0.3) 175deg,
    rgba(30, 107, 87, 0.12) 240deg,
    rgba(233, 255, 194, 0) 305deg
  );
  mix-blend-mode: soft-light;
  animation: sphere-swirl 9s linear infinite;
}

/* 流动高光与内芯呼吸 */
.sphere-sheen {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  animation: sphere-sheen 6.4s ease-in-out infinite;
}

.sphere-sheen::before {
  content: "";
  position: absolute;
  left: 50%;
  top: 50%;
  width: 8px;
  height: 8px;
  margin: -4px 0 0 -4px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(255, 255, 255, 0.95) 0%, rgba(255, 255, 255, 0.35) 38%, rgba(255, 255, 255, 0) 72%);
  animation: sphere-highlight 6.2s linear infinite;
}

.sphere-sheen::after {
  content: "";
  position: absolute;
  right: 8%;
  bottom: 10%;
  width: 46%;
  height: 46%;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(30, 107, 87, 0.28) 0%, rgba(30, 107, 87, 0) 70%);
  animation: sphere-core 3.8s ease-in-out infinite;
}

@keyframes sphere-pulse {
  0% {
    transform: scale(0.92);
    opacity: 0.6;
  }
  70% {
    transform: scale(1.35);
    opacity: 0;
  }
  100% {
    opacity: 0;
  }
}

@keyframes sphere-swirl {
  to {
    transform: rotate(360deg);
  }
}

@keyframes sphere-float-wobble {
  0%,
  100% {
    transform: translateY(0) scale(1) rotate(0deg);
  }
  25% {
    transform: translateY(-1px) scale(1.04, 0.97) rotate(-2deg);
  }
  50% {
    transform: translateY(-2px) scale(0.97, 1.04) rotate(2deg);
  }
  75% {
    transform: translateY(-1px) scale(1.02, 0.99) rotate(-1deg);
  }
}

@keyframes sphere-float {
  0%,
  100% {
    transform: translateY(0) scale(1);
  }
  50% {
    transform: translateY(-1.5px) scale(1.04);
  }
}

@keyframes sphere-sheen {
  0%,
  100% {
    transform: translate3d(-1.5px, -1.5px, 0) scale(1);
    opacity: 0.95;
  }
  50% {
    transform: translate3d(2.5px, 1.5px, 0) scale(1.08);
    opacity: 0.75;
  }
}

@keyframes sphere-core {
  0%,
  100% {
    transform: scale(0.9);
    opacity: 0.7;
  }
  50% {
    transform: scale(1.15);
    opacity: 1;
  }
}

@keyframes sphere-halo {
  0%,
  100% {
    transform: scale(0.92);
    opacity: 0.5;
  }
  50% {
    transform: scale(1.14);
    opacity: 0.86;
  }
}

@keyframes sphere-fluid {
  0% {
    transform: translate3d(-2px, 1px, 0) scale(0.96) rotate(-4deg);
    opacity: 0.72;
  }
  50% {
    transform: translate3d(2px, -2px, 0) scale(1.05) rotate(3deg);
    opacity: 0.92;
  }
  100% {
    transform: translate3d(-1px, 2px, 0) scale(1) rotate(-2deg);
    opacity: 0.78;
  }
}

@keyframes sphere-wobble {
  0%,
  100% {
    border-radius: 50% 50% 48% 52% / 52% 48% 50% 50%;
  }
  25% {
    border-radius: 56% 44% 48% 52% / 46% 56% 44% 54%;
  }
  50% {
    border-radius: 48% 52% 44% 56% / 54% 46% 56% 44%;
  }
  75% {
    border-radius: 52% 48% 56% 44% / 44% 54% 48% 54%;
  }
}

@keyframes sphere-orbit-a {
  from {
    transform: rotateX(68deg) rotateZ(0deg);
  }
  to {
    transform: rotateX(68deg) rotateZ(360deg);
  }
}

@keyframes sphere-orbit-b {
  from {
    transform: rotateY(66deg) rotateZ(0deg);
  }
  to {
    transform: rotateY(66deg) rotateZ(-360deg);
  }
}

@keyframes sphere-grid-drift {
  from {
    background-position: 0 0, 0 0;
  }
  to {
    background-position: 0 12px, 12px 0;
  }
}

@keyframes sphere-sweep {
  to {
    transform: rotate(360deg);
  }
}

@keyframes sphere-highlight {
  from {
    transform: rotate(0deg) translateX(18px) scale(0.9);
    opacity: 0.85;
  }
  50% {
    opacity: 1;
  }
  to {
    transform: rotate(360deg) translateX(18px) scale(0.9);
    opacity: 0.85;
  }
}

.interviewer-id {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.interviewer-name {
  font-family: var(--serif);
  font-size: 22px;
  line-height: 1.1;
  letter-spacing: 0.02em;
}

.interviewer-sub {
  overflow: hidden;
  color: var(--room-muted);
  font-size: 12px;
  letter-spacing: 0.02em;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.interviewer-status {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin-left: auto;
  color: var(--room-muted);
  font-family: var(--mono);
  font-size: 10.5px;
  letter-spacing: 0.1em;
  white-space: nowrap;
}

.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--room-faint);
}

.interviewer-status.live {
  color: var(--mint);
}

.interviewer-status.live .status-dot {
  background: var(--cue-jade);
  box-shadow: 0 0 0 4px rgba(30, 107, 87, 0.12);
  animation: dot-pulse 1.6s ease-in-out infinite;
}

@keyframes dot-pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.35;
  }
}

/* ---- 对话区 ---- */
.conversation {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 14px;
  min-height: 0;
  overflow-y: auto;
  padding-right: 6px;
  scrollbar-gutter: stable;
}

.conversation::-webkit-scrollbar,
.room-side::-webkit-scrollbar {
  width: 6px;
}

.conversation::-webkit-scrollbar-thumb,
.room-side::-webkit-scrollbar-thumb {
  border-radius: 3px;
  background: color-mix(in srgb, var(--room-solid) 16%, transparent);
}

.subtitle-bar::-webkit-scrollbar {
  display: none;
}

/* ---- 问题卡 ---- */
.question-card {
  flex: none;
  padding: 24px 26px;
  border: 1px solid var(--room-line);
  border-radius: 18px;
  background: linear-gradient(180deg, color-mix(in srgb, var(--room-solid) 5%, transparent), color-mix(in srgb, var(--room-solid) 2%, transparent));
}

.q-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--room-faint);
  font-family: var(--mono);
  font-size: 10.5px;
  letter-spacing: 0.12em;
}

.q-idx {
  color: var(--room-muted);
}

.q-followup {
  padding: 2px 8px;
  border: 1px solid rgba(30, 107, 87, 0.42);
  border-radius: 999px;
  color: var(--cue-jade);
  font-size: 10px;
  letter-spacing: 0.06em;
}

.q-job {
  margin-left: auto;
  color: var(--room-faint);
  letter-spacing: 0.06em;
}

/* 题面回填中的轻提示：只动 opacity，避免在作答页触发重绘。 */
.q-rewrite-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 9px;
  border: 1px solid rgba(244, 81, 44, 0.35);
  border-radius: 999px;
  color: var(--room-muted);
  font-size: 10px;
  letter-spacing: 0.06em;
}

.q-rewrite-chip::before {
  content: "";
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #f4512c;
  animation: q-rewrite-pulse 1.4s ease-in-out infinite;
}

@keyframes q-rewrite-pulse {
  0%,
  100% {
    opacity: 0.35;
  }
  50% {
    opacity: 1;
  }
}

@media (prefers-reduced-motion: reduce) {
  .q-rewrite-chip::before {
    animation: none;
  }
}

.q-text {
  margin: 16px 0 12px;
  font-family: var(--serif);
  font-size: clamp(24px, 2.3vw, 34px);
  font-weight: 600;
  line-height: 1.45;
  letter-spacing: -0.02em;
  color: var(--cream);
  overflow-wrap: anywhere;
}

.q-hint {
  margin: 0;
  color: var(--room-muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.q-kbd {
  display: inline-block;
  margin-left: 6px;
  color: color-mix(in srgb, var(--room-solid) 55%, transparent);
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.q-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 16px;
}

.q-tags .q-chip {
  padding: 3px 9px;
  border: 1px solid var(--room-line);
  border-radius: 999px;
  color: color-mix(in srgb, var(--room-solid) 58%, transparent);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.06em;
  white-space: nowrap;
}

/* ---- 对话流 ---- */
.thread {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 4px 2px 2px;
}

.msg {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}

.msg-avatar {
  display: grid;
  flex: none;
  place-items: center;
  width: 34px;
  height: 34px;
  border: 1px solid transparent;
  border-radius: 10px;
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.msg-ai .msg-avatar {
  border-color: rgba(30, 107, 87, 0.28);
  background: rgba(30, 107, 87, 0.12);
  color: var(--cue-jade);
}

.msg-user .msg-avatar {
  border-color: color-mix(in srgb, var(--room-solid) 18%, transparent);
  background: color-mix(in srgb, var(--room-solid) 8%, transparent);
  color: color-mix(in srgb, var(--room-solid) 75%, transparent);
}

.msg-body {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  padding-top: 1px;
}

.msg-name {
  color: var(--room-faint);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.12em;
}

.msg-text {
  margin: 0;
  color: color-mix(in srgb, var(--room-solid) 86%, transparent);
  font-size: 14.5px;
  line-height: 1.75;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.msg-ai .msg-text {
  color: color-mix(in srgb, var(--room-solid) 92%, transparent);
}

/* ---- 重录提示 ---- */
.retake-strip {
  display: flex;
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border: 1px dashed var(--room-line);
  border-radius: 12px;
  color: var(--room-muted);
  font-size: 12px;
}

/* ---- 输入区 ---- */
.compose {
  flex: none;
  padding: 12px 14px 10px;
  border: 1px solid var(--room-line);
  border-radius: 16px;
  background: color-mix(in srgb, var(--room-solid) 4.5%, transparent);
  transition: border-color 0.15s ease;
}

.compose:focus-within {
  border-color: rgba(30, 107, 87, 0.32);
}

.compose textarea,
.compose textarea:focus {
  display: block;
  width: 100%;
  min-height: 58px;
  max-height: 220px;
  margin: 0;
  padding: 2px 2px 4px;
  border: 0;
  border-radius: 0;
  outline: none;
  background: transparent;
  box-shadow: none;
  color: var(--cream);
  font-family: var(--sans);
  font-size: 14.5px;
  line-height: 1.7;
  resize: none;
  overflow-y: auto;
}

.compose textarea::placeholder {
  color: color-mix(in srgb, var(--room-solid) 30%, transparent);
}

.compose-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 2px;
}

.compose-label {
  color: var(--room-faint);
  font-family: var(--mono);
  font-size: 10px;
  font-weight: 400;
  letter-spacing: 0.14em;
}

.compose-count {
  color: var(--room-faint);
  font-family: var(--mono);
  font-size: 10px;
  font-variant-numeric: tabular-nums;
}

.compose-warn {
  color: var(--signal);
  font-size: 11.5px;
}

.compose-note {
  color: var(--room-muted);
  font-size: 11.5px;
}

.compose-hint {
  margin-top: 4px;
  color: #E8C67A;
  font-size: 11.5px;
}

.compose-caption {
  margin-top: 6px;
  padding: 6px 10px;
  border: 1px dashed var(--room-line);
  border-radius: 8px;
  color: var(--room-ink);
  font-size: 12.5px;
}

.compose-foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}

.compose-spacer {
  flex: 1;
}

.tool-btn {
  display: inline-grid;
  place-items: center;
  width: 34px;
  height: 34px;
  padding: 0;
  border: 1px solid var(--room-line);
  border-radius: 10px;
  background: transparent;
  color: color-mix(in srgb, var(--room-solid) 70%, transparent);
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background 0.15s ease;
}

.tool-btn:hover:not(:disabled) {
  border-color: var(--room-line-strong);
  background: color-mix(in srgb, var(--room-solid) 5%, transparent);
  color: var(--cream);
}

.tool-btn.recording {
  border-color: rgba(244, 81, 44, 0.52);
  background: rgba(244, 81, 44, 0.14);
  color: #FFC9B8;
}

.tool-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.mode-btn {
  display: inline-flex;
  align-items: center;
  height: 24px;
  padding: 0 10px;
  border: 1px solid var(--room-line);
  border-radius: 999px;
  color: var(--room-muted);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.1em;
  white-space: nowrap;
}

.mini-btn {
  height: 28px;
  padding: 0 11px;
  border: 1px solid var(--room-line);
  border-radius: 999px;
  background: transparent;
  color: var(--room-muted);
  font-size: 11.5px;
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease;
}

.mini-btn:hover:not(:disabled) {
  border-color: var(--room-line-strong);
  color: var(--cream);
}

.mini-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.send-btn {
  height: 34px;
  padding: 0 16px;
  border: 1px solid var(--cream);
  border-radius: 999px;
  background: var(--cream);
  color: var(--navy);
  font-family: var(--sans);
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}

.send-btn:hover:not(:disabled) {
  background: #fff;
}

.send-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.kbd-line {
  margin: 8px 0 0;
  color: color-mix(in srgb, var(--room-solid) 28%, transparent);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.12em;
  text-align: right;
}

.compose-off {
  padding: 16px;
}

.compose-off-text {
  margin: 0;
  color: var(--room-muted);
  font-size: 12.5px;
  text-align: center;
}

/* ---- 完成卡 ---- */
.completion-card {
  display: flex;
  flex: none;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 44px 24px;
  border: 1px solid var(--room-line);
  border-radius: 18px;
  text-align: center;
}

.completion-kicker {
  margin: 0;
  color: var(--signal);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.2em;
}

.completion-title {
  margin: 0;
  font-family: var(--serif);
  font-size: 24px;
  font-weight: 600;
}

.completion-text {
  margin: 0;
  color: var(--room-muted);
  font-size: 13px;
}

/* ---- 右栏 ---- */
.room-side {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
  overflow-y: auto;
  padding-right: 4px;
}

.side-card {
  flex: none;
  padding: 14px 16px 15px;
  border: 1px solid var(--room-line-soft);
  border-radius: 14px;
  background: color-mix(in srgb, var(--room-solid) 2.5%, transparent);
}

.side-title {
  margin: 0 0 10px;
  color: var(--room-faint);
  font-family: var(--mono);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.16em;
}

.hint-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.hint-list li {
  display: flex;
  gap: 6px;
  color: var(--room-ink);
  font-size: 12.5px;
  line-height: 1.65;
}

.hint-dash {
  flex: none;
  color: var(--room-faint);
}

.prog-top {
  display: flex;
  justify-content: space-between;
  margin-bottom: 6px;
  color: var(--room-muted);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.06em;
}

.prog-track {
  overflow: hidden;
  height: 3px;
  margin-bottom: 10px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--room-solid) 10%, transparent);
}

.prog-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--cue-jade);
  transition: width 0.4s ease;
}

.prog-list {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
}

.prog-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 0;
  border-bottom: 1px solid color-mix(in srgb, var(--room-solid) 4.5%, transparent);
  color: color-mix(in srgb, var(--room-solid) 40%, transparent);
  font-size: 12px;
}

.prog-row:last-child {
  border-bottom: 0;
}

.prog-num {
  width: 18px;
  font-family: var(--mono);
  font-size: 10px;
}

.prog-name {
  flex: 1;
}

.prog-state {
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.06em;
}

.prog-row.is-done {
  color: var(--mint);
}

.prog-row.is-current {
  color: var(--signal);
}

.prog-row.is-todo {
  color: color-mix(in srgb, var(--room-solid) 40%, transparent);
}

.side-foot {
  margin: 10px 0 0;
  color: var(--room-faint);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.08em;
}

.signal-empty {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.signal-empty-title {
  color: color-mix(in srgb, var(--room-solid) 55%, transparent);
  font-size: 12.5px;
}

.signal-empty-text {
  color: var(--room-faint);
  font-size: 11.5px;
  line-height: 1.6;
}

.signal-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.signal-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px;
  border: 1px solid color-mix(in srgb, var(--room-solid) 14%, transparent);
  border-radius: 6px;
}

.signal-item span {
  color: var(--room-faint);
  font-size: 10.5px;
}

.signal-item strong {
  color: var(--room-solid);
  font-size: 16px;
  font-weight: 600;
}

.signal-hint {
  margin: 8px 0 0;
  color: var(--room-faint);
  font-size: 10.5px;
  line-height: 1.5;
}

.side-note {
  margin: 0 0 6px;
  color: var(--room-faint);
  font-size: 11.5px;
  line-height: 1.65;
}

.side-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}

.side-chip {
  padding: 2px 7px;
  border: 1px solid var(--room-line-soft);
  border-radius: 999px;
  color: var(--room-muted);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.05em;
}

/* 面试工具（折叠） */
.side-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  list-style: none;
  cursor: pointer;
}

.side-summary::-webkit-details-marker {
  display: none;
}

.side-summary .side-title {
  margin: 0;
}

.chev {
  color: var(--room-faint);
  transition: transform 0.2s ease;
}

.side-details[open] .chev {
  transform: rotate(180deg);
}

.tools-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 12px;
}

.media-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.media-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--room-ink);
  font-size: 12px;
}

.media-toggle input[type="checkbox"] {
  accent-color: var(--cue-jade);
}

.media-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--room-ink);
  font-size: 12px;
}

.tools-body select {
  padding: 4px 6px;
  border: 1px solid var(--room-line);
  border-radius: 8px;
  background: color-mix(in srgb, var(--room-solid) 6%, transparent);
  color: var(--cream);
  font-size: 12px;
}

.tools-body .btn {
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--room-line);
  border-radius: 999px;
  background: transparent;
  color: var(--room-ink);
  font-size: 11.5px;
}

.tools-body .btn:hover:not(:disabled) {
  border-color: var(--room-line-strong);
  background: color-mix(in srgb, var(--room-solid) 5%, transparent);
  color: var(--cream);
}

.tools-body .badge {
  padding: 2px 8px;
  border: 1px solid rgba(244, 81, 44, 0.4);
  border-radius: 999px;
  background: rgba(244, 81, 44, 0.12);
  color: #FFC9B8;
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.06em;
}

.media-hint {
  color: var(--room-faint);
  font-size: 11px;
  line-height: 1.6;
}

.camera-preview {
  width: 100%;
  max-width: 220px;
  border: 1px solid var(--room-line);
  border-radius: 10px;
}

.live-caption {
  padding: 6px 10px;
  border: 1px dashed var(--room-line);
  border-radius: 8px;
  color: var(--room-ink);
  font-size: 12px;
}

/* ---- 底部说明 / 字幕 / 暂停 ---- */
.subtitle-bar {
  position: fixed;
  bottom: 22px;
  left: 50%;
  z-index: 40;
  max-width: min(900px, 92vw);
  padding: 10px 18px;
  border: 1px solid var(--room-line);
  border-radius: 10px;
  background: color-mix(in srgb, var(--surface) 94%, transparent);
  box-shadow: var(--shadow-md);
  color: var(--text);
  font-size: 12.5px;
  text-align: center;
  transform: translateX(-50%);
  pointer-events: none;
  backdrop-filter: blur(10px);
}

.pause-overlay {
  position: fixed;
  inset: 0;
  z-index: 70;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgba(8, 17, 24, 0.78);
  backdrop-filter: blur(6px);
}

.pause-panel {
  width: min(420px, 100%);
  padding: 28px;
  border: 1px solid var(--room-line);
  border-radius: 18px;
  background: var(--navy-2);
  text-align: center;
}

.pause-kicker {
  margin: 0 0 8px;
  color: var(--signal);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.2em;
}

.pause-title {
  margin: 0 0 6px;
  font-family: var(--serif);
  font-size: 22px;
}

.pause-text {
  margin: 0 0 18px;
  color: var(--room-muted);
  font-size: 12.5px;
  line-height: 1.7;
}

/* ---- 加载 / 不存在 / 过期 ---- */
.room-state {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: 12px;
  max-width: 560px;
  min-height: calc(100vh - 40px);
  margin: 0 auto;
  padding: 40px 0;
}

.room-state-kicker {
  margin: 0;
  color: var(--signal);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.2em;
}

.room-state-title {
  margin: 0;
  font-family: var(--serif);
  font-size: 30px;
  font-weight: 600;
}

.room-state-text {
  margin: 0;
  color: var(--room-muted);
  font-size: 13.5px;
  line-height: 1.7;
}

.room-state-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 8px;
}

.room-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 36px;
  padding: 0 18px;
  border: 1px solid var(--room-line-strong);
  border-radius: 999px;
  background: transparent;
  color: var(--room-ink);
  font-family: var(--sans);
  font-size: 12.5px;
  text-decoration: none;
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background 0.15s ease;
}

.room-btn-primary {
  border-color: var(--cream);
  background: var(--cream);
  color: var(--navy);
  font-weight: 600;
}

.room-btn-primary:hover:not(:disabled) {
  background: #fff;
}

.room-btn-ghost:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--room-solid) 40%, transparent);
  color: var(--cream);
}

.room-btn-quiet {
  border-color: transparent;
  color: var(--room-muted);
}

.room-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* ---- 响应式 ---- */
@media (min-width: 761px) {
  .page {
    margin: -32px -24px -56px;
    padding: 0 28px;
  }
}

@media (min-width: 1081px) {
  .page {
    display: flex;
    flex-direction: column;
    height: 100vh;
    min-height: 0;
    overflow: hidden;
  }

  .room-stage {
    flex: 1;
    height: calc(100vh - 118px);
  }
}

@media (max-width: 1080px) {
  .page {
    height: auto;
    overflow: visible;
  }

  .room-stage {
    grid-template-columns: minmax(0, 1fr);
    gap: 18px;
    padding-bottom: 24px;
  }

  .conversation,
  .room-side {
    overflow: visible;
    padding-right: 0;
  }
}

@media (max-width: 760px) {
  .head-timer,
  .head-mode,
  .head-quick {
    display: none;
  }

  .head-title {
    flex: 1 1 auto;
  }

  .head-left,
  .head-right {
    gap: 8px;
  }

  .head-progress {
    font-size: 10px;
    letter-spacing: 0.04em;
  }

  .question-card {
    padding: 20px 18px;
    border-radius: 16px;
  }

  .q-text {
    margin: 12px 0 10px;
    font-size: clamp(21px, 6vw, 28px);
  }

  .interviewer-name {
    font-size: 20px;
  }

  .kbd-line {
    display: none;
  }

  .compose {
    padding: 10px 12px 8px;
  }

  .room-state {
    min-height: calc(100vh - 110px);
  }
}

@media (prefers-reduced-motion: reduce) {
  .sphere-wrap::after,
  .sphere-wrap::before,
  .sphere-wrap::after,
  .sphere,
  .sphere::before,
  .sphere::after,
  .sphere-fluid,
  .sphere-grid,
  .sphere-sheen,
  .sphere-sheen::before,
  .sphere-sheen::after,
  .sphere-orbit,
  .interviewer-status.live .status-dot {
    animation: none;
  }

  .prog-fill,
  .chev {
    transition: none;
  }
}
</style>

<style scoped>
/* ================================================================
   面试间改版层（千问 · 编辑式纸面）
   目的：把「聊天工具」改造成「面试现场的一张面试纸 + 右侧时间轴」。
   做法：本块置于文件末尾，只追加、不重写上方既有规则；用同等或更高
        特异性的选择器覆盖历史声明。浅色主题下 .page.interview-page
        在 global.css 中已被重映射为纸面体系（--room-solid: var(--ink)
        等），本层不再与它争夺 --room-* 变量，而是自定义一套 --rm-*
        局部令牌：基础值沿用原深色体系（深色主题不受影响），
        浅色主题段落（html[data-theme="light"]，特异性高于 global）
        统一切换为墨 / 米白 / 珊瑚 / 玉绿的纸面色板。
   范围：顶栏 56px、主问题去卡片外壳改宋体大字、标签改细线 mono、
        对话流改账本式 1px 细线、右栏改竖向时间轴、作答区改信纸、
        白玉球降级为环境装饰、去发光与玻璃拟态、移动端单列。
   约束：仅视觉，不动任何类名、结构、事件与业务逻辑。
   注意：浅色主题下 --cream 在本页被 global 重映射为 var(--ink)，
        因此珊瑚按钮上的文字使用 --rm-paper 显式取奶油色。
   ================================================================ */

/* ---- 0. 局部令牌 ---- */
/* 基础值：等价于原深色写法，保证深色主题观感不被破坏 */
.interview-page {
  --rm-page: var(--navy);
  --rm-paper: var(--cream);
  --rm-panel: var(--surface);
  --rm-hair: var(--room-line);
  --rm-hair-strong: var(--room-line-strong);
  --rm-text: var(--room-ink);
  --rm-text-2: var(--room-ink);
  --rm-text-muted: var(--room-muted);
  --rm-text-faint: var(--room-faint);
  --rm-accent: var(--signal);
  --rm-accent-soft: color-mix(in srgb, var(--signal) 45%, transparent);
  --rm-node-done: var(--cue-jade);
  --rm-radius: 3px;
  --rm-radius-lg: 4px;
}

/* 浅色值：纸面色板。global.css 里的 :root[data-theme="light"] .page.interview-page
   特异性为 (0,4,0)，这里用 html 元素选择器 + :not([属性]) 抬到 (0,4,1)，
   保证米白纸感背景稳定压过历史的青绿 / 钴蓝光斑，且不依赖样式加载顺序。 */
html[data-theme="light"] .page.interview-page:not([data-room-legacy]) {
  --rm-page: var(--paper);
  --rm-paper: #F7F3EA;
  --rm-panel: var(--surface);
  --rm-hair: var(--line);
  --rm-hair-strong: var(--line-strong);
  --rm-text: var(--ink);
  --rm-text-2: var(--ink-2);
  --rm-text-muted: var(--muted);
  --rm-text-faint: #8A8377;
  --rm-accent: var(--signal);
  --rm-accent-soft: color-mix(in srgb, var(--signal) 55%, transparent);
  --rm-node-done: var(--jade);
  /* 纸感：暖米白底 + 极淡横向细线，去掉 global 的青绿 / 钴蓝光斑 */
  background:
    repeating-linear-gradient(
      180deg,
      rgba(60, 46, 28, 0.022) 0 1px,
      transparent 1px 34px
    ),
    var(--paper);
  color: var(--ink);
}

.interview-page :focus-visible {
  outline: 2px solid var(--rm-accent);
  outline-offset: 2px;
}

/* ---- 1. 顶栏压到 56px ---- */
.room-head {
  height: 56px;
  min-height: 56px;
  gap: 12px;
  border-bottom: 1px solid var(--rm-hair);
}

.head-left,
.head-right {
  gap: 8px;
}

.back-link {
  gap: 4px;
  padding: 4px 6px;
  border-radius: var(--rm-radius);
  color: var(--rm-text-muted);
  font-size: 12px;
}

.back-link:hover {
  color: var(--rm-text);
}

.head-rule {
  height: 14px;
  background: var(--rm-hair);
}

.head-title {
  font-size: 14.5px;
  font-weight: 600;
}

.head-live {
  font-size: 12px;
}

.head-tag {
  padding: 1px 6px;
  border: 1px solid var(--rm-hair-strong);
  border-radius: var(--rm-radius);
  background: transparent;
  font-size: 9.5px;
  letter-spacing: 0.14em;
}

.head-quick.mode-chip {
  border-color: var(--rm-hair);
  border-radius: var(--rm-radius);
  background: transparent;
}

.head-meta {
  font-size: 10px;
  letter-spacing: 0.12em;
}

.head-progress {
  font-family: var(--mono);
}

.pill-btn {
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--rm-hair-strong);
  border-radius: var(--rm-radius);
  background: transparent;
  color: var(--rm-text-2);
  font-size: 11px;
}

.pill-btn:hover:not(:disabled) {
  border-color: var(--rm-text-muted);
  background: transparent;
  color: var(--rm-text);
}

.head-mode.mode-chip,
.mode-chip {
  height: 20px;
  padding: 0 8px;
  border-radius: var(--rm-radius);
  font-size: 9.5px;
  letter-spacing: 0.14em;
}

/* 浮层提示条：跟着顶栏一起上移，纸面细线，不用深色块 */
.interview-page > :deep(.alert) {
  top: 66px;
  box-shadow: var(--shadow-sm);
}

.interview-page :deep(.alert) {
  border-radius: var(--rm-radius-lg);
  font-size: 12px;
}

/* info 态：原深色用薄荷绿，纸面上改墨字 + 玉绿细线，global 未覆盖此条；
   选择器抬到 (0,4,1) 以稳定压过 global 的 .alert 浅色规则。 */
html[data-theme="light"] .page.interview-page :deep(.alert-info) {
  border-color: color-mix(in srgb, var(--jade) 34%, transparent);
  background: color-mix(in srgb, var(--jade) 5%, transparent);
  color: var(--ink-2);
}

/* ---- 2. 主问题：面试纸上的大字 ---- */
.room-main {
  gap: 16px;
}

.question-card {
  padding: 0;
  border: 0;
  border-radius: 0;
  background: none;
  box-shadow: none;
}

.q-meta {
  gap: 12px;
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.2em;
}

.q-idx {
  color: var(--rm-accent);
  font-weight: 500;
}

.q-followup {
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.2em;
}

.q-job {
  color: var(--rm-text-faint);
  letter-spacing: 0.2em;
}

.q-text {
  margin: 14px 0 12px;
  color: var(--rm-text);
  font-family: var(--serif);
  font-size: clamp(34px, 2.6vw, 40px);
  font-weight: 600;
  line-height: 1.45;
  letter-spacing: -0.01em;
}

.q-hint {
  color: var(--rm-text-muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.q-kbd {
  color: var(--rm-text-faint);
  font-family: var(--mono);
  font-size: 10.5px;
  letter-spacing: 0.1em;
}

/* ---- 3. 标签：无底色 + 1px 细线 + mono 小字，最多 3 个 ---- */
.q-tags {
  gap: 6px;
  margin-top: 14px;
}

.q-tags .q-chip {
  padding: 2px 8px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
  background: transparent;
  box-shadow: none;
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 9.5px;
  font-weight: 400;
  letter-spacing: 0.14em;
}

.q-followup-reason {
  margin: 12px 0 0;
  padding-left: 10px;
  border-left: 2px solid var(--cue-jade, #1e6b57);
  color: var(--rm-text-muted);
  font-size: 11.5px;
  line-height: 1.7;
}

.q-tags .q-chip.q-chip-gap {
  border-color: rgba(179, 120, 42, 0.42);
  color: #9a6520;
}

.q-tags .q-chip.difficulty,
.q-tags .q-chip.difficulty-basic,
.q-tags .q-chip.difficulty-mid,
.q-tags .q-chip.difficulty-hard {
  padding: 2px 8px;
  border-radius: var(--rm-radius);
  background: transparent;
  color: var(--rm-text-muted);
  font-size: 9.5px;
  font-weight: 400;
}

.q-tags .q-chip.difficulty-hard {
  border-color: var(--rm-accent-soft);
  color: var(--rm-accent);
}

.q-tags .q-chip:nth-child(n + 4) {
  display: none;
}

/* ---- 4. 对话记录：账本式细线 ---- */
.thread {
  gap: 0;
  padding: 0;
  border-top: 1px solid var(--rm-hair);
}

.msg {
  display: grid;
  grid-template-columns: 52px minmax(0, 1fr);
  align-items: start;
  gap: 0 14px;
  padding: 12px 0;
  border-bottom: 1px solid var(--rm-hair);
  border-radius: 0;
  background: transparent;
  box-shadow: none;
}

.msg-avatar {
  display: inline-grid;
  width: 22px;
  height: 22px;
  place-items: center;
  border: 1px solid var(--rm-hair-strong);
  border-radius: 50%;
  background: transparent;
  box-shadow: none;
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.04em;
  line-height: 1;
}

.interview-page .msg-ai .msg-avatar {
  border-color: var(--rm-hair-strong);
  background: transparent;
  color: var(--rm-text-muted);
}

.interview-page .msg-user .msg-avatar {
  border: 1px solid var(--rm-hair);
  background: transparent;
  color: var(--rm-text-faint);
}

.msg-body {
  position: relative;
  gap: 4px;
  padding-top: 2px;
}

.msg-ai .msg-body::before {
  content: "";
  position: absolute;
  top: 5px;
  left: -14px;
  width: 2px;
  height: 13px;
  background: var(--rm-accent);
}

.msg-name {
  color: var(--rm-text-faint);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.16em;
}

.msg-text {
  color: var(--rm-text-2);
  font-size: 14px;
  line-height: 1.75;
}

.interview-page .msg-ai .msg-text {
  color: var(--rm-text-2);
}

.retake-strip {
  padding: 9px 12px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius-lg);
  background: transparent;
  color: var(--rm-text-muted);
  font-size: 11.5px;
}

/* ---- 5. 右栏：竖向时间轴 ---- */
.room-side {
  gap: 0;
  align-self: start;
  padding-right: 0;
}

.side-card {
  padding: 15px 0 14px;
  border: 0;
  border-top: 1px solid var(--rm-hair);
  border-radius: 0;
  background: transparent;
  box-shadow: none;
}

.room-side > .side-card:first-child {
  padding-top: 0;
  border-top: 0;
}

.side-title {
  margin: 0 0 10px;
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.24em;
}

.prog-top {
  margin-bottom: 7px;
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.14em;
}

.prog-track {
  height: 2px;
  margin-bottom: 12px;
  border-radius: 0;
  background: var(--rm-hair);
}

.prog-fill {
  height: 2px;
  border-radius: 0;
  background: var(--rm-node-done);
}

.prog-list {
  position: relative;
  gap: 0;
}

/* 贯穿竖线（spine）+ 每行节点圆点 */
.prog-list::before {
  content: "";
  position: absolute;
  top: 12px;
  bottom: 12px;
  left: 4px;
  width: 1px;
  background: var(--rm-hair);
}

.prog-row {
  position: relative;
  gap: 10px;
  padding: 9px 0 9px 20px;
  border-bottom: 0;
  color: var(--rm-text-faint);
  font-size: 12px;
}

.prog-row::before {
  content: "";
  position: absolute;
  top: 50%;
  left: 0;
  width: 9px;
  height: 9px;
  margin-top: -4px;
  border: 1px solid var(--rm-hair-strong);
  border-radius: 50%;
  background: var(--rm-page);
}

.prog-row.is-done {
  color: var(--rm-text-2);
}

.prog-row.is-done::before {
  border-color: var(--rm-node-done);
  background: var(--rm-node-done);
}

.prog-row.is-current {
  color: var(--rm-accent);
}

.prog-row.is-current::before {
  border: 1px solid var(--rm-accent);
  background: transparent;
  box-shadow: 0 0 0 2px var(--rm-page);
}

.prog-row.is-todo,
.prog-row.is-pending {
  color: var(--rm-text-faint);
}

.prog-row.is-todo::before,
.prog-row.is-pending::before {
  border-color: var(--rm-hair-strong);
  background: transparent;
}

.prog-num {
  width: 18px;
  color: var(--rm-text-faint);
  font-family: var(--mono);
  font-size: 9.5px;
}

.prog-row.is-current .prog-num {
  color: var(--rm-accent);
}

.prog-state {
  margin-left: auto;
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.14em;
}

.side-foot {
  margin: 12px 0 0;
  color: var(--rm-text-faint);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.14em;
}

.hint-list li {
  color: var(--rm-text-2);
  font-size: 12.5px;
  line-height: 1.65;
}

.hint-dash {
  color: var(--rm-text-faint);
}

.signal-empty-title {
  color: var(--rm-text-2);
  font-size: 12.5px;
}

.signal-empty-text,
.side-note,
.media-hint {
  color: var(--rm-text-faint);
  font-size: 11.5px;
}

.side-chips {
  gap: 5px;
  margin-top: 10px;
}

.side-chip {
  padding: 2px 7px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
  background: transparent;
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.12em;
}

/* 折叠工具区：只留细线区块，不做卡片 */
.side-summary {
  min-height: 24px;
}

.chev {
  color: var(--rm-text-faint);
}

.tools-body select {
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
  background: transparent;
  color: var(--rm-text-2);
  font-size: 11.5px;
}

.tools-body .btn {
  height: 28px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
  background: transparent;
  color: var(--rm-text-2);
  font-size: 11.5px;
}

.tools-body .btn:hover:not(:disabled) {
  border-color: var(--rm-hair-strong);
  background: transparent;
  color: var(--rm-text);
}

.tools-body .badge {
  border: 1px solid var(--rm-accent-soft);
  border-radius: var(--rm-radius);
  background: transparent;
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.12em;
}

.media-toggle input[type="checkbox"] {
  accent-color: var(--rm-accent);
}

.camera-preview {
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
}

.live-caption,
.compose-caption {
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
  color: var(--rm-text-2);
  font-size: 12px;
}

/* ---- 6. 作答区：一张信纸 ---- */
.compose {
  padding: 13px 16px 11px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius-lg);
  background: var(--rm-panel);
  box-shadow: none;
}

.compose:focus-within {
  border-color: var(--rm-hair-strong);
}

.compose textarea,
.compose textarea:focus {
  min-height: 56px;
  padding: 2px 2px 8px;
  border: 0;
  border-bottom: 1px solid var(--rm-hair);
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  color: var(--rm-text);
  font-size: 14.5px;
  line-height: 1.75;
}

.compose textarea::placeholder {
  color: var(--rm-text-faint);
}

.compose-head {
  gap: 10px;
  margin-bottom: 4px;
}

.compose-label {
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.24em;
}

.compose-count {
  color: var(--rm-text-faint);
  font-family: var(--mono);
  font-size: 10px;
}

.compose-note {
  color: var(--rm-text-faint);
  font-size: 11px;
}

.compose-foot {
  margin-top: 10px;
  gap: 8px;
}

.tool-btn {
  width: 34px;
  height: 34px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
  background: transparent;
  color: var(--rm-text-2);
}

.tool-btn:hover:not(:disabled) {
  border-color: var(--rm-hair-strong);
  background: transparent;
  color: var(--rm-text);
}

.tool-btn.recording {
  border-color: var(--rm-accent-soft);
  background: transparent;
}

.mode-btn {
  height: 22px;
  padding: 0 8px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.14em;
}

.mini-btn {
  height: 30px;
  padding: 0 11px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
  background: transparent;
  color: var(--rm-text-muted);
  font-size: 11.5px;
}

.mini-btn:hover:not(:disabled) {
  border-color: var(--rm-hair-strong);
  background: transparent;
  color: var(--rm-text);
}

.send-btn {
  height: 34px;
  padding: 0 16px;
  border: 1px solid var(--rm-accent);
  border-radius: var(--rm-radius);
  background: var(--rm-accent);
  color: var(--rm-paper);
  font-size: 12.5px;
  font-weight: 600;
}

.send-btn:hover:not(:disabled) {
  border-color: var(--signal-deep);
  background: var(--signal-deep);
  color: var(--rm-paper);
}

.kbd-line {
  margin: 9px 0 0;
  color: var(--rm-text-faint);
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.16em;
}

.compose-off {
  padding: 14px 16px;
}

.compose-off-text {
  color: var(--rm-text-muted);
  font-size: 12.5px;
}

.completion-card {
  gap: 8px;
  padding: 36px 20px;
  border: 0;
  border-top: 1px solid var(--rm-hair);
  border-radius: 0;
  background: transparent;
}

.completion-title {
  font-size: 22px;
}

/* ---- 7. 白玉球：小尺寸保留动效（呼吸 / 环绕 / 脉冲） ---- */
.interviewer {
  gap: 12px;
  padding: 12px 0 0;
  border-top: 1px solid var(--rm-hair);
}

/* 保留 38px 小尺寸，恢复呼吸光晕 / 环绕轨道 / 脉冲环 / 内部流动动效 */
.sphere-wrap {
  width: 38px;
  height: 38px;
  perspective: 180px;
  opacity: 1;
}

.sphere-wrap::before {
  inset: -9px;
  filter: blur(7px);
  opacity: 0.72;
}

.sphere-wrap::after {
  inset: -4px;
}

.sphere-orbit {
  inset: -3px;
}

.sphere-orbit-b {
  inset: -6px;
}

.interviewer-name {
  color: var(--rm-text);
  font-family: var(--serif);
  font-size: 16px;
  font-weight: 600;
  line-height: 1.2;
}

.interviewer-sub {
  color: var(--rm-text-muted);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.14em;
}

.interviewer-status {
  gap: 6px;
  font-family: var(--mono);
  font-size: 9.5px;
  letter-spacing: 0.18em;
}

.status-dot {
  width: 5px;
  height: 5px;
  background: var(--rm-text-faint);
}

.interviewer-status.live .status-dot {
  background: var(--rm-node-done);
  box-shadow: none;
  animation: none;
}

/* ---- 8. 其余浮层 / 状态页：细线、小圆角、无毛玻璃 ---- */
.subtitle-bar {
  bottom: 18px;
  padding: 9px 16px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius);
  box-shadow: var(--shadow-sm);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  font-size: 12px;
}

.pause-overlay {
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}

.pause-panel {
  padding: 24px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--rm-radius-lg);
}

.pause-title {
  font-size: 20px;
}

.room-state-kicker,
.completion-kicker,
.pause-kicker {
  font-size: 9.5px;
  letter-spacing: 0.24em;
}

.room-state-title {
  font-size: 28px;
}

.room-btn {
  height: 34px;
  padding: 0 16px;
  border: 1px solid var(--rm-hair-strong);
  border-radius: var(--rm-radius);
  background: transparent;
  color: var(--rm-text-2);
  font-size: 12px;
}

.room-btn-primary {
  border-color: var(--rm-text);
  background: var(--rm-text);
  color: var(--rm-page);
}

.room-btn-primary:hover:not(:disabled) {
  border-color: var(--rm-text);
  background: var(--rm-text);
  color: var(--rm-page);
}

/* ---- 9. 布局高度与移动端（单列、无横向滚动、触控 ≥44px） ---- */
/* 宽屏：顶栏收口后重算主体高度，并把右栏收到 300px；
   761–1080px 仍沿用上方既有的单列方案，不改断点语义。 */
@media (min-width: 1081px) {
  .room-stage {
    height: calc(100vh - 56px);
    grid-template-columns: minmax(0, 1fr) 300px;
    gap: 34px;
    padding: 20px 0 18px;
  }
}

@media (min-width: 761px) {
  .room-stage {
    padding: 20px 0 18px;
  }
}

@media (max-width: 760px) {
  .room-head {
    height: auto;
    min-height: 56px;
    flex-wrap: wrap;
    align-content: center;
    gap: 6px 10px;
    padding: 6px 0 8px;
  }

  .head-left {
    flex: 1 1 auto;
  }

  .head-right {
    gap: 8px;
  }

  /* 窄屏保留题号与计时（功能不丢），隐藏次要模式胶囊 */
  .head-timer {
    display: inline-flex;
  }

  .head-mode,
  .head-quick {
    display: none;
  }

  .back-link,
  .pill-btn,
  .mini-btn,
  .send-btn,
  .tool-btn {
    min-height: 44px;
  }

  .pill-btn {
    padding: 0 13px;
  }

  .send-btn,
  .mini-btn {
    padding: 0 15px;
  }

  .tool-btn {
    width: 44px;
  }

  .room-stage {
    grid-template-columns: minmax(0, 1fr);
    gap: 20px;
    padding: 16px 0 24px;
  }

  .question-card {
    padding: 0;
  }

  .q-text {
    margin: 12px 0 10px;
    font-size: clamp(26px, 7.4vw, 32px);
  }

  .q-meta {
    gap: 8px;
    font-size: 9.5px;
    letter-spacing: 0.14em;
  }

  .msg {
    grid-template-columns: 40px minmax(0, 1fr);
    gap: 0 12px;
  }

  .msg-ai .msg-body::before {
    left: -12px;
  }

  .interviewer {
    gap: 10px;
  }

  .interviewer-name {
    font-size: 15px;
  }

  .room-side {
    border-top: 1px solid var(--rm-hair);
  }

  .prog-row {
    min-height: 40px;
  }

  .room-state {
    min-height: calc(100vh - 120px);
  }
}

/* ---- 10. 动效降级 ---- */
@media (prefers-reduced-motion: reduce) {
  .interview-page *,
  .interview-page *::before,
  .interview-page *::after {
    animation: none !important;
    transition: none !important;
  }
}
</style>

<style scoped>
/* Candidate-facing interview room. */
.interview-page {
  max-width: 1320px;
  margin: 0 auto;
  padding: 0 0 28px;
  /* 页面左边缘不裁剪：球体外侧的光晕与轨道会伸出内容区，overflow:hidden 会把左侧切掉一截 */
  overflow: visible;
}

.interview-page .room-head {
  display: flex;
  min-height: 62px;
  align-items: center;
  gap: 18px;
  padding: 0 2px;
  border-bottom: 1px solid var(--cue-line);
  background: transparent;
}

.interview-page .head-left,
.interview-page .head-right {
  display: flex;
  align-items: center;
  gap: 14px;
}

.interview-page .head-right {
  margin-left: auto;
}

.interview-page .back-link {
  color: var(--cue-muted);
  font-size: 11px;
}

.interview-page .back-link svg {
  display: none;
}

.interview-page .head-rule {
  display: none;
}

.interview-page .head-title {
  color: var(--cue-ink);
  font-family: var(--sans);
  font-size: 13px;
  font-weight: 650;
}

.interview-page .head-live,
.interview-page .head-sep {
  color: var(--cue-red-deep);
}

.interview-page .head-meta {
  color: var(--cue-muted);
  font-family: var(--mono);
  font-size: 10px;
}

.interview-page .head-timer {
  color: var(--cue-red-deep);
  font-size: 12px;
}

.interview-page .head-mode,
.interview-page .head-quick,
.interview-page .head-tag {
  padding: 4px 7px;
  border: 1px solid var(--cue-line);
  border-radius: 2px;
  color: var(--cue-muted);
  font-size: 9px;
}

.interview-page .pill-btn {
  height: 30px;
  padding: 0 11px;
  border: 1px solid var(--cue-line-strong);
  border-radius: 2px;
  color: var(--cue-muted);
  font-size: 10px;
}

.interview-page .pill-finish {
  border-color: #d3a69d;
  color: var(--cue-red-deep);
}

.interview-page .room-stage {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 290px;
  gap: 44px;
  min-height: calc(100vh - 150px);
  padding-top: 30px;
}

.interview-page .room-main {
  display: flex;
  min-width: 0;
  flex-direction: column;
  padding: 0;
}

.interview-page .interviewer {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 40px;
  margin-bottom: 20px;
}

.interview-page .sphere-wrap {
  width: 38px;
  height: 38px;
  flex: none;
}

.interview-page .sphere {
  width: 38px;
  height: 38px;
  /* 小尺寸下不再做软体形变：56px 的 border-radius 摆动放到 38px 会让球显得被削掉一块 */
  animation: sphere-float-wobble 5.6s ease-in-out infinite;
  /* 3D 球体：主光、暗部、底部环境反光都用渐变叠加，避免 inset 阴影在小球上出现接缝 */
  background:
    radial-gradient(circle at 30% 24%, rgba(255, 255, 255, 0.5) 0%, rgba(255, 255, 255, 0) 30%),
    radial-gradient(circle at 70% 84%, rgba(2, 14, 10, 0.55) 0%, rgba(2, 14, 10, 0) 62%),
    radial-gradient(circle at 30% 80%, rgba(120, 240, 190, 0.2) 0%, rgba(120, 240, 190, 0) 46%),
    radial-gradient(circle at 34% 30%, #d9ffd9 0%, #a5e2bf 16%, #57a68b 38%, #25604f 62%, #0e332a 84%, #071c16 100%);
  box-shadow:
    0 0 0 1px rgba(30, 107, 87, 0.45),
    0 3px 8px rgba(6, 30, 24, 0.22),
    0 0 16px rgba(30, 107, 87, 0.16);
}

/* 38px 小球：去掉会在球面形成硬直线条带的经纬线与锥形扫光 */
.interview-page .sphere-grid,
.interview-page .sphere::after {
  display: none;
}

/* 固定高光：塑造球体的受光面，让球看起来是立体的而不是平面圆点 */
.interview-page .sphere::before {
  content: "";
  position: absolute;
  inset: auto;
  left: 18%;
  top: 10%;
  width: 40%;
  height: 30%;
  border-radius: 50%;
  pointer-events: none;
  background: radial-gradient(
    circle,
    rgba(255, 255, 255, 0.95) 0%,
    rgba(233, 255, 194, 0.5) 44%,
    rgba(255, 255, 255, 0) 72%
  );
  filter: blur(1px);
  mix-blend-mode: screen;
  animation: none;
}

.interview-page .sphere-fluid {
  opacity: 0.85;
}

/* 受光面会随浮动轻微移动，增加球体的立体感 */
.interview-page .sphere-sheen {
  background: radial-gradient(
    circle at 34% 30%,
    rgba(255, 255, 255, 0.18) 0%,
    rgba(255, 255, 255, 0) 48%
  );
  mix-blend-mode: screen;
}

/* 轨道上的小行星点按小球比例缩小，避免看起来像球体边缘多出一个缺口 */
.interview-page .sphere-orbit::after {
  left: -1.5px;
  width: 3px;
  height: 3px;
  margin-top: -1.5px;
  box-shadow: 0 0 5px rgba(30, 107, 87, 0.8);
}

/* 高光点按小球比例缩小，轨道半径同步收窄，避免转到边缘时被裁成缺口 */
.interview-page .sphere-sheen::before {
  width: 5px;
  height: 5px;
  margin: -2.5px 0 0 -2.5px;
  animation: sphere-highlight-sm 6.2s linear infinite;
}

@keyframes sphere-highlight-sm {
  from {
    transform: rotate(0deg) translateX(11px) scale(0.85);
    opacity: 0.8;
  }

  50% {
    opacity: 1;
  }

  to {
    transform: rotate(360deg) translateX(11px) scale(0.85);
    opacity: 0.8;
  }
}

.interview-page .interviewer-name {
  color: var(--cue-ink);
  font-family: var(--sans);
  font-size: 11px;
  font-weight: 650;
}

.interview-page .interviewer-sub {
  color: var(--cue-muted);
  font-size: 9px;
}

.interview-page .interviewer-status {
  margin-left: auto;
  color: var(--cue-muted);
  font-family: var(--mono);
  font-size: 9px;
}

.interview-page .question-card {
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
}

.interview-page .q-meta {
  display: flex;
  gap: 15px;
  color: var(--cue-red-deep);
  font-family: var(--mono);
  font-size: 10px;
}

.interview-page .q-job {
  margin-left: auto;
  color: var(--cue-muted);
  font-family: var(--sans);
}

.interview-page .q-text {
  max-width: 880px;
  margin: 15px 0 14px;
  color: var(--cue-ink);
  font-family: var(--sans);
  font-size: clamp(36px, 4.2vw, 56px);
  font-weight: 900;
  letter-spacing: -0.07em;
  line-height: 1.18;
}

.interview-page .q-hint {
  max-width: 760px;
  margin: 0 0 13px;
  color: var(--cue-muted);
  font-size: 10px;
}

.interview-page .q-kbd {
  color: var(--cue-jade);
}

.interview-page .q-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.interview-page .q-chip {
  padding: 4px 8px;
  border: 1px solid var(--cue-line-strong);
  border-radius: 2px;
  background: transparent;
  color: var(--cue-muted);
  font-size: 9px;
}

.interview-page .prep-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-top: 23px;
  padding: 11px 0;
  border-top: 1px solid var(--cue-line);
  border-bottom: 1px solid var(--cue-line);
  color: var(--cue-muted);
  font-size: 10px;
}

.interview-page .prep-strip .prep-label {
  margin-right: 6px;
  color: var(--cue-ink);
  font-weight: 650;
}

.interview-page .prep-strip span b {
  margin-right: 4px;
  color: var(--cue-red-deep);
  font-family: var(--mono);
  font-size: 9px;
  font-weight: 500;
}

.interview-page .thread {
  margin-top: 24px;
  border-top: 1px solid var(--cue-line);
}

/* P0：记录区占满剩余高度会形成峡谷，改为跟随内容；空态给一行说明 */
.interview-page .conversation {
  flex: 0 0 auto;
  overflow: visible;
}

.interview-page .record-empty {
  margin-top: 24px;
  padding: 16px 0 14px;
  border-top: 1px solid var(--cue-line);
  border-bottom: 1px solid var(--cue-line);
  color: var(--cue-muted);
}

.interview-page .record-empty-title {
  display: block;
  color: var(--cue-ink);
  font-size: 10px;
  font-weight: 650;
}

.interview-page .record-empty p {
  margin: 6px 0 0;
  font-size: 11px;
  line-height: 1.7;
}

.interview-page .msg {
  display: grid;
  grid-template-columns: 60px minmax(0, 1fr);
  gap: 14px;
  padding: 13px 0;
  border: 0;
  border-bottom: 1px solid rgba(22, 26, 24, 0.1);
  border-radius: 0;
  background: transparent;
}

.interview-page .msg-avatar {
  display: none;
}

.interview-page .msg-body {
  display: contents;
}

.interview-page .msg-name {
  color: var(--cue-muted);
  font-size: 9px;
  line-height: 1.8;
}

.interview-page .msg-text {
  margin: 0;
  color: #465047;
  font-size: 12px;
  line-height: 1.75;
}

.interview-page .msg-user .msg-name {
  color: var(--cue-jade);
}

.interview-page .msg-ai .msg-name {
  color: var(--cue-red-deep);
}

.interview-page .compose {
  position: sticky;
  bottom: 12px;
  z-index: 5;
  margin-top: 32px;
  padding: 16px 18px 12px;
  border: 1px solid var(--cue-line-strong);
  border-left: 4px solid var(--cue-red);
  border-radius: 1px;
  background: var(--cue-paper);
  box-shadow: none;
}

.interview-page .compose-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-bottom: 9px;
  border-bottom: 1px solid var(--cue-line);
  color: var(--cue-muted);
  font-size: 9px;
}

.interview-page .compose-label {
  color: var(--cue-ink);
  font-size: 10px;
  font-weight: 650;
}

.interview-page .compose-count {
  font-family: var(--mono);
}

.interview-page .compose textarea {
  width: 100%;
  min-height: 76px;
  margin: 0;
  padding: 12px 0 8px;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--cue-ink);
  font-family: var(--sans);
  font-size: 15px;
  line-height: 1.7;
  resize: none;
}

.interview-page .compose textarea:focus {
  outline: none;
}

.interview-page .compose-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--cue-line);
}

.interview-page .compose .mini-btn,
.interview-page .compose .mode-btn {
  padding: 5px 8px;
  border: 1px solid var(--cue-line);
  border-radius: 2px;
  color: var(--cue-muted);
  font-size: 9px;
}

.interview-page .compose .send-btn {
  height: 34px;
  padding: 0 17px;
  border-radius: 2px;
  background: var(--cue-ink);
  color: var(--cue-paper);
  font-size: 11px;
}

.interview-page .compose .tool-btn {
  width: 34px;
  height: 34px;
  border: 1px solid var(--cue-line);
  border-radius: 2px;
  color: var(--cue-jade);
}

.interview-page .kbd-line {
  margin: 7px 0 0;
  color: var(--cue-muted);
  font-size: 9px;
}

.interview-page .room-side {
  display: flex;
  flex-direction: column;
  gap: 0;
  padding-left: 22px;
  border-left: 1px solid var(--cue-line);
}

.interview-page .room-side > .side-card {
  padding: 0 0 17px;
  margin: 0 0 18px;
  border: 0;
  border-bottom: 1px solid var(--cue-line);
  border-radius: 0;
  background: transparent;
}

.interview-page .room-side > .side-card:nth-child(n + 3),
.interview-page .room-side > details {
  display: none;
}

.interview-page .side-title {
  margin: 0 0 9px;
  color: var(--cue-ink);
  font-size: 10px;
  font-weight: 650;
}

.interview-page .hint-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.interview-page .hint-list li {
  color: var(--cue-muted);
  font-size: 10px;
  line-height: 1.65;
}

.interview-page .hint-dash {
  margin-right: 5px;
  color: var(--cue-amber);
}

.interview-page .prog-top {
  color: var(--cue-muted);
  font-size: 9px;
}

.interview-page .prog-track {
  height: 2px;
  margin-top: 9px;
  background: var(--cue-line);
}

.interview-page .prog-fill {
  height: 100%;
  background: var(--cue-jade);
}

.interview-page .prog-list {
  margin: 11px 0 0;
  padding: 0;
  list-style: none;
}

.interview-page .prog-row {
  display: grid;
  grid-template-columns: 25px 1fr auto;
  gap: 7px;
  min-height: 28px;
  align-items: center;
  color: var(--cue-muted);
  font-size: 9px;
}

.interview-page .prog-row.is-current {
  color: var(--cue-ink);
  font-weight: 650;
}

.interview-page .prog-num {
  color: var(--cue-muted);
  font-family: var(--mono);
}

.interview-page .prog-row.is-done .prog-num {
  color: var(--cue-jade);
}

.interview-page .prog-row.is-current .prog-num {
  color: var(--cue-red-deep);
}

.interview-page .side-foot {
  margin: 10px 0 0;
  color: var(--cue-muted);
  font-family: var(--mono);
  font-size: 9px;
}

.interview-page .subtitle-bar {
  top: 72px;
  right: clamp(16px, 3vw, 40px);
  bottom: auto;
  left: auto;
  max-width: min(420px, calc(100vw - 32px));
  transform: none;
  border: 1px solid var(--cue-line);
  border-radius: 2px;
  background: var(--cue-paper);
  color: var(--cue-ink-2);
  font-size: 11px;
}

/* 小屏上已有题面与实时转写，不再显示浮动字幕，避免遮挡作答操作区。 */
@media (max-width: 900px) {
  .interview-page .subtitle-bar {
    display: none;
  }
}

@media (max-width: 900px) {
  .interview-page .room-head {
    flex-wrap: wrap;
    gap: 8px 12px;
    padding: 10px 0;
  }

  .interview-page .head-right {
    width: 100%;
    margin-left: 0;
    gap: 9px;
  }

  .interview-page .room-stage {
    grid-template-columns: 1fr;
    gap: 22px;
    min-height: 0;
    padding-top: 20px;
  }

  .interview-page .room-side {
    display: none;
  }

  .interview-page .q-text {
    font-size: clamp(34px, 9vw, 48px);
  }

  .interview-page .compose {
    bottom: 0;
    margin-top: 20px;
    padding-bottom: calc(12px + env(safe-area-inset-bottom, 0px));
  }
}

/* 语音作答：实时转写与纠错提示 */
.interview-page .live-transcript {
  margin-top: 8px;
  padding: 9px 11px;
  border: 1px solid var(--cue-line);
  border-radius: 2px;
  background: var(--cue-chalk);
}

.interview-page .lt-head {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--cue-muted);
  font-size: 10px;
  letter-spacing: 0.04em;
}

.interview-page .lt-title {
  color: var(--cue-ink);
  font-weight: 650;
}

.interview-page .lt-state {
  padding-left: 8px;
  border-left: 1px solid var(--cue-line);
}

.interview-page .lt-state.on {
  color: var(--cue-red-deep);
}

.interview-page .lt-count {
  margin-left: auto;
  font-family: var(--mono);
  font-size: 9.5px;
}

.interview-page .lt-interim {
  margin: 6px 0 0;
  color: var(--cue-ink);
  font-size: 12.5px;
  line-height: 1.65;
}

.interview-page .lt-caret {
  display: inline-block;
  width: 1px;
  height: 12px;
  margin-left: 2px;
  background: var(--cue-red-deep);
  vertical-align: -2px;
  animation: lt-blink 1s steps(1) infinite;
}

@keyframes lt-blink {
  50% {
    opacity: 0;
  }
}

.interview-page .lt-idle {
  margin: 6px 0 0;
  color: var(--cue-muted);
  font-size: 11.5px;
}

.interview-page .lt-fixes {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 7px;
}

.interview-page .lt-fixes-label {
  color: var(--cue-muted);
  font-size: 9.5px;
  letter-spacing: 0.08em;
}

.interview-page .lt-fix {
  padding: 3px 7px;
  border: 1px solid var(--cue-line);
  border-radius: 2px;
  background: transparent;
  color: var(--cue-ink-2);
  font-size: 10.5px;
  line-height: 1.45;
  text-align: left;
  cursor: pointer;
}

.interview-page .lt-fix:hover:not(:disabled) {
  border-color: var(--cue-red-deep);
  color: var(--cue-red-deep);
}

.interview-page .lt-fix.is-warn,
.interview-page .lt-fix:disabled {
  border-style: dashed;
  color: var(--cue-muted);
  cursor: default;
}

@media (max-width: 640px) {
  .interview-page .lt-count {
    display: none;
  }
}

@media (max-width: 640px) {
  /* 吸底回答框会压住记录区空态，移动端隐藏这行占位，避免半截文字 */
  .interview-page .record-empty {
    display: none;
  }
}

@media (max-width: 520px) {
  .interview-page .room-head {
    align-items: flex-start;
  }

  .interview-page .head-title {
    max-width: 210px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .interview-page .head-meta.head-mode {
    display: none;
  }

  .interview-page .q-text {
    font-size: 36px;
  }

  .interview-page .compose textarea {
    min-height: 66px;
    font-size: 16px;
  }

  .interview-page .compose-foot {
    flex-wrap: wrap;
  }

  .interview-page .compose .mode-btn {
    display: none;
  }
}

/* 语音沉浸答题间：隐藏标准布局，只保留覆盖层，避免两层界面叠加与背景滚动。 */
.interview-page.is-immersive {
  height: 100dvh;
  padding: 0;
  overflow: hidden;
}

.interview-page.is-immersive .room-head,
.interview-page.is-immersive .room-stage,
.interview-page.is-immersive :deep(.alert) {
  display: none;
}
</style>

<style scoped>
/* ==== STUDIO GRID：面试页局部视觉 ====
   只调问题卡、按钮与字号；球体、光效、音色语速、首题打断与 WS 打断保持原样。 */
.interview-page {
  --rm-radius: var(--r-sm);
  --rm-radius-lg: var(--r-lg);
}

.interview-page .q-text {
  font-weight: 800;
  letter-spacing: -0.05em;
}

.interview-page .question-card {
  padding: 22px 24px;
  border: 1px solid var(--rm-hair);
  border-radius: var(--r-lg);
  background: var(--rm-panel);
}

.interview-page .q-chip,
.interview-page .head-mode,
.interview-page .head-quick,
.interview-page .head-tag,
.interview-page .pill-btn,
.interview-page .room-btn {
  border-radius: var(--r-sm);
}

.interview-page .pill-btn {
  min-height: 34px;
}

.interview-page .room-btn-primary {
  border-color: var(--rm-accent);
  background: var(--rm-accent);
  color: var(--on-accent);
}

.compose-code {
  margin-top: 10px;
}

.compose-code textarea {
  width: 100%;
  font-family: "JetBrains Mono", "Cascadia Code", Consolas, monospace;
  font-size: 13px;
  line-height: 1.6;
  tab-size: 2;
}

/* ==== M3 移动端：顶部细进度条 + 控制条安全区 ====
   进度值由 percent 通过 --q-progress 注入，纯展示，不参与任何业务逻辑。 */
@media (max-width: 768px) {
  .interview-page .room-head {
    position: relative;
  }

  .interview-page .room-head::after {
    content: "";
    position: absolute;
    right: auto;
    bottom: -1px;
    left: 0;
    width: var(--q-progress, 0%);
    height: 3px;
    background: var(--rm-accent, var(--cue-red));
    transition: width 0.25s ease;
  }

  /* 作答控制条贴底时补安全区，避免被 iPhone 手势条压住；
     键盘弹起时整体上浮到键盘之上（--kb-inset 由 composables/keyboard.js 写入） */
  .interview-page .compose {
    bottom: var(--kb-inset, 0px);
    padding-bottom: calc(12px + env(safe-area-inset-bottom, 0px));
  }

  /* 顶栏已给出题号与进度，移动端不再重复整段进度列表 */
  .interview-page .prog-list {
    display: none;
  }

  .interview-page .q-text {
    font-size: clamp(26px, 7.5vw, 34px);
    line-height: 1.35;
  }
}
</style>
