import { getInterview, skipInterview, submitAnswer, finishInterview, retakeInterview, uploadRecording } from "../api.js";
import { getConsent } from "../auth.js";
import { MAX_RECORDING_SIZE, saveRecording } from "../recordings.js";
import {
  CATEGORY_NAMES,
  DIFFICULTY_NAMES,
  DIFFICULTY_LABELS,
  QUESTION_DIMENSION_NAMES,
  VOICE_LABELS,
  clamp,
  esc,
  loadDisplayPrefs,
  navigate,
  saveDisplayPrefs,
  setBusy,
  setNotice,
} from "../utils.js";

function nameOf(names, key, fallback) {
  return names[key] || key || fallback;
}

/* ---------------- 单题计时（准备 30s / 作答 180s / 追问 90s） ---------------- */

const timerState = {
  handle: null,
  fired: false,
  deadline: null,
  resyncing: false,
};

/**
 * 后台标签页的 setInterval 会被浏览器节流到每分钟一次，逐秒自减的倒计时会说谎。
 * 改成锚定一个截止时间点，回前台后第一次渲染就能按真实时间校正。
 */
function anchorDeadline(seconds) {
  return Date.now() + Math.max(0, Number(seconds) || 0) * 1000;
}

function secondsLeft(deadline) {
  if (!Number.isFinite(deadline)) {
    return 0;
  }
  return Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
}

function clearInterviewTimer() {
  if (timerState.handle !== null) {
    clearInterval(timerState.handle);
    timerState.handle = null;
  }
}

function formatClock(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
}

/* ---------------- 已用时长（暂停不累计，刷新后按 created_at 近似恢复） ---------------- */

const elapsedState = {
  interviewId: null,
  seconds: 0,
  handle: null,
  paused: false,
  // 已用时长同样按时间差算：anchor 为当前累计段起点，暂停时置空并把它结算进 base。
  base: 0,
  anchor: null,
};

function elapsedTotal() {
  const running =
    elapsedState.anchor === null
      ? 0
      : Math.floor((Date.now() - elapsedState.anchor) / 1000);
  return Math.max(0, elapsedState.base + running);
}

function clearElapsedTimer() {
  if (elapsedState.handle !== null) {
    clearInterval(elapsedState.handle);
    elapsedState.handle = null;
  }
}

/* ---------------- 提示条与等待反馈 ---------------- */

const noticeSlot = { el: null, text: "", timer: null };

/**
 * 提示条同一时刻只有一条，且会被别的行为改写。
 * 定时撤销只撤自己写进去的那条，避免把「评分失败」这类信息在几秒后悄悄抹掉。
 */
function showNotice(el, message, tone = "error", ttlMs = 0) {
  if (!el) {
    return;
  }
  if (noticeSlot.timer !== null) {
    clearTimeout(noticeSlot.timer);
    noticeSlot.timer = null;
  }
  const text = message || "";
  noticeSlot.el = el;
  noticeSlot.text = text;
  setNotice(el, text, tone);
  if (text && ttlMs > 0) {
    noticeSlot.timer = setTimeout(() => {
      noticeSlot.timer = null;
      if (noticeSlot.el === el && noticeSlot.text === text) {
        noticeSlot.el = null;
        noticeSlot.text = "";
        setNotice(el, "");
      }
    }, ttlMs);
  }
}

const waitState = { handle: null, noticeEl: null, startedAt: 0 };

// 等待计时每秒都会重写提示条，短暂提示会被它顶掉；需要让人看清的话先压住这几秒。
let noticeHoldUntil = 0;

function holdNotice(el, message, tone, holdMs) {
  noticeHoldUntil = Date.now() + (holdMs || 2500);
  showNotice(el, message, tone || "warning");
}

/**
 * 评分接口通常要十几二十秒，只写「提交中…」很容易被当成页面卡死，
 * 所以把已等待秒数一并显示，让用户知道流程还在跑。
 */
function startWait(el, text) {
  if (!el) {
    return;
  }
  stopWait();
  waitState.noticeEl = el;
  waitState.startedAt = Date.now();
  const render = () => {
    if (Date.now() < noticeHoldUntil) {
      return;
    }
    const waited = Math.floor((Date.now() - waitState.startedAt) / 1000);
    showNotice(
      waitState.noticeEl,
      waited >= 3 ? `${text} · 已等待 ${waited} 秒` : text,
      "info",
    );
  };
  render();
  waitState.handle = setInterval(render, 1000);
}

function stopWait() {
  if (waitState.handle !== null) {
    clearInterval(waitState.handle);
    waitState.handle = null;
  }
  waitState.noticeEl = null;
}

// 会改动面试进度的请求（提交 / 跳过 / 重录 / 结束）必须串行：评分一跑就是十几二十秒，
// 期间再点别的动作会让两个请求同时改写同一场面试，界面和服务端进度对不上。
let actionInFlight = false;

// 请求在飞时一起压住的动作按钮；只恢复被本闸门禁用的那些，不动本来就被禁用的（如重录达上限）。
const ACTION_BUTTONS =
  "#submit-answer, #skip-question, #finish-btn, #complete-finish, [data-retake-question], [data-follow-up-submit]";

function beginAction(container, notice) {
  if (actionInFlight) {
    holdNotice(notice, "上一个操作还在处理中，请等它完成后再操作。", "warning", 2500);
    return false;
  }
  actionInFlight = true;
  (container || document).querySelectorAll(ACTION_BUTTONS).forEach((el) => {
    if (el.disabled) {
      return;
    }
    el.disabled = true;
    el.dataset.actionLocked = "1";
  });
  return true;
}

function endAction(container) {
  actionInFlight = false;
  (container || document)
    .querySelectorAll("[data-action-locked]")
    .forEach((el) => {
      delete el.dataset.actionLocked;
      el.disabled = false;
    });
}

/**
 * 提交 / 跳题之后的过渡反馈：重绘只换了内容，没有一句话说明很容易看不出已经进了下一题。
 */
function announceProgress(container, data, timedOut) {
  const notice = container.querySelector("#interview-notice");
  if (!notice) {
    return;
  }
  const questions = Array.isArray(data.questions) ? data.questions : [];
  const openFollowUp = questions.some((question) =>
    [question.follow_up, question.follow_up2].some(
      (item) => item && (item.score === null || item.score === undefined || !item.answer),
    ),
  );
  const total = Number(data.question_total) || questions.length || 0;
  const answered = Number(data.answered_count) || 0;
  if (timedOut && data.current_question) {
    showNotice(
      notice,
      `本题已超时自动提交，已进入第 ${data.current_question.idx} / ${total} 题。`,
      "info",
      5000,
    );
  } else if (openFollowUp) {
    showNotice(notice, "追问已生成，请在本小题下方继续作答。", "info", 5000);
  } else if (data.current_question) {
    showNotice(
      notice,
      `上一题已评分，已进入第 ${data.current_question.idx} / ${total} 题。`,
      "info",
      5000,
    );
  } else {
    showNotice(notice, `已完成全部 ${answered} 题，可结束面试生成报告。`, "info", 6000);
  }
}

/* ---------------- 环境事件（切后台 / 摄像头画面持续无人），结束时随 finish 上报 ---------------- */

const envEvents = [];
let consecutiveSkips = 0;
let activeInterviewId = null;
let activeNoticeEl = null;
let offlineHintEl = null;
let lastFaceMissingAt = 0;
// paint 注入的对账钩子：回到前台时用它把界面与服务端拉平。
let resyncOnReturn = null;

/**
 * 面试进度指纹：只取会改变界面结构的状态，不含剩余秒数。
 * 剩余时间由截止时间算出，天然跟着真实时钟走，不需要靠重绘校正。
 */
function interviewSignature(data) {
  const questions = Array.isArray(data.questions) ? data.questions : [];
  const openFollowUps = questions.filter(
    (question) =>
      [question.follow_up, question.follow_up2].some(
        (item) =>
          item && (item.score === null || item.score === undefined || !item.answer),
      ),
  ).length;
  const current = data.current_question ? data.current_question.idx : "-";
  return `${data.status}|${current}|${data.answered_count ?? ""}|${openFollowUps}`;
}

// 断网时最贵的是「点了提交、干等二十秒才报错」，所以用不占用提示条的常驻横幅提醒。
function syncOfflineHint() {
  if (offlineHintEl) {
    offlineHintEl.classList.toggle("hidden", Boolean(navigator.onLine));
  }
}

function handleVisibilityChange() {
  if (!activeInterviewId) {
    return;
  }
  if (document.hidden) {
    envEvents.push({ type: "back_switch", at_seconds: elapsedState.seconds });
    return;
  }
  if (activeNoticeEl) {
    showNotice(activeNoticeEl, "已返回面试页面，请继续作答。", "info", 3000);
  }
  if (typeof resyncOnReturn === "function") {
    resyncOnReturn();
  }
}

// 同一事件类型至少间隔 60 秒，避免重复上报。
function recordFaceMissing() {
  const now = Date.now();
  if (now - lastFaceMissingAt < 60000) {
    return;
  }
  lastFaceMissingAt = now;
  if (activeInterviewId) {
    envEvents.push({ type: "face_missing", at_seconds: elapsedState.seconds });
  }
}

function finishPayload() {
  return envEvents.length ? { env_events: envEvents } : null;
}

/* ---------------- 语音与摄像头（预览仅本地；开启视频录制时录像本机+服务器各存一份） ---------------- */

const mediaState = {
  speechOn: false,
  rate: 1,
  pitch: 1,
  voice: "female_warm",
  spokenKey: null,
  recognizing: false,
  recognition: null,
  cameraOn: false,
  stream: null,
  detectTimer: null,
  lastFrame: null,
  stillCount: 0,
  recordOn: false,
  recorder: null,
  chunks: [],
  recordingUrl: null,
  interviewId: null,
  liveCaptionOn: true,
  recordingIndex: null,
  recordingStartedAt: 0,
  currentQuestionIndex: null,
  pendingSave: null,
  lastSavedIndex: null,
  recordWarned: false,
  uploadWarned: false,
};

// 音色仅调整系统语音的音高与语速，不依赖外部音频文件。
const VOICE_PITCH = {
  female_warm: 1.0,
  female_bright: 1.12,
  male_calm: 0.85,
  male_energetic: 0.92,
};

// 字幕等显示偏好跨页面保留。
let displayPrefs = loadDisplayPrefs();

/* ---------------- 答题草稿（sessionStorage：只活在当前标签页，刷新/误关可恢复） ---------------- */

const DRAFT_PREFIX = "teae.draft.";

function draftKey(interviewId, kind, index) {
  return `${DRAFT_PREFIX}${interviewId}.${kind}${index}`;
}

function saveDraft(interviewId, kind, index, text) {
  const key = draftKey(interviewId, kind, index);
  try {
    if (text) {
      sessionStorage.setItem(key, text);
    } else {
      sessionStorage.removeItem(key);
    }
  } catch (_error) {
    // 无痕模式或配额满时放弃草稿，不影响正常作答。
  }
}

function readDraft(interviewId, kind, index) {
  try {
    return sessionStorage.getItem(draftKey(interviewId, kind, index)) || "";
  } catch (_error) {
    return "";
  }
}

function clearDraft(interviewId, kind, index) {
  saveDraft(interviewId, kind, index, "");
}

/** 结束面试时把这场面试残留的草稿一次带走。 */
function clearInterviewDrafts(interviewId) {
  const prefix = `${DRAFT_PREFIX}${interviewId}.`;
  try {
    Object.keys(sessionStorage)
      .filter((key) => key.startsWith(prefix))
      .forEach((key) => sessionStorage.removeItem(key));
  } catch (_error) {
    // 忽略
  }
}

/**
 * 只保留当前待答追问的草稿：追问被答掉（含在别的标签页答掉）后，
 * 残留的 fu 草稿会在下一次重绘或重录时被误当成输入恢复出来。
 */
function pruneFollowUpDrafts(interviewId, keepIndex) {
  const prefix = `${DRAFT_PREFIX}${interviewId}.fu`;
  try {
    Object.keys(sessionStorage)
      .filter((key) => key.startsWith(prefix) && key !== `${prefix}${keepIndex ?? ""}`)
      .forEach((key) => sessionStorage.removeItem(key));
  } catch (_error) {
    // 忽略
  }
}

/**
 * 把输入框接到草稿上：刷新后带出上次内容并说明来源，输入时实时留存。
 * @returns {boolean} 是否恢复了草稿内容。
 */
function bindDraft(interviewId, kind, index, textarea, flagEl, onChange) {
  const draft = readDraft(interviewId, kind, index);
  const restored = Boolean(draft) && !String(textarea.value || "").trim();
  if (restored) {
    textarea.value = draft;
    if (flagEl) {
      flagEl.classList.remove("hidden");
    }
  }
  if (onChange) {
    onChange();
  }
  textarea.addEventListener("input", () => {
    saveDraft(interviewId, kind, index, textarea.value);
    if (flagEl) {
      flagEl.classList.add("hidden");
    }
    if (onChange) {
      onChange();
    }
  });
  return restored;
}

const speechSupported = typeof window !== "undefined" && "speechSynthesis" in window;
const SpeechRecognitionCtor =
  typeof window !== "undefined"
    ? window.SpeechRecognition || window.webkitSpeechRecognition
    : null;
const cameraSupported =
  typeof navigator !== "undefined" &&
  Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

/** 摄像头提示需如实反映是否录制并上传，两种状态的措辞不同。 */
function cameraHintText() {
  return mediaState.recordOn
    ? "画面正常 · 正在录制，本题结束后上传服务器保存，按留存策略到期后自动清理。"
    : "画面正常 · 仅本地预览，不上传、不录制。";
}

/** 失败原因不同，用户的下一步动作完全不同，笼统提示只会让人反复点同一个按钮。 */
function describeMediaError(error) {
  switch (error && error.name) {
    case "NotAllowedError":
    case "PermissionDeniedError":
      return "摄像头权限被拒绝：点地址栏的相机图标改为「允许」，再重新开启一次。";
    case "NotFoundError":
    case "DevicesNotFoundError":
      return "没有检测到摄像头：接好设备后再试；不开摄像头也能正常作答。";
    case "NotReadableError":
    case "TrackStartError":
      return "摄像头被其他程序占用：先关掉正在使用摄像头的会议、直播软件，再重试。";
    case "OverconstrainedError":
      return "当前摄像头不支持请求的分辨率，请再点一次重试。";
    case "SecurityError":
      return "浏览器只在 HTTPS 或 localhost 下允许调用摄像头。";
    default:
      return "摄像头开启失败，可稍后重试；不开摄像头也能正常作答。";
  }
}

/** 摄像头来源消失（拔设备 / 系统收回授权）时的统一提示。 */
const CAMERA_LOST_TEXT = "摄像头信号中断：重新插上设备后再开一次；之前题目的录像不受影响。";

function setCameraHint(text) {
  const hint = document.querySelector("#camera-hint");
  if (hint) {
    hint.textContent = text;
  }
}

/** 关摄像头要同时收起预览、复位按钮、更新提示，三处散在两个调用点容易漏。 */
function turnCameraOff(hintText) {
  stopCamera();
  const video = document.querySelector("#camera-preview");
  if (video) {
    video.srcObject = null;
    video.classList.add("hidden");
  }
  const button = document.querySelector("#camera-toggle");
  if (button) {
    button.textContent = "开启摄像头";
  }
  setCameraHint(hintText);
}

function stopSpeaking() {
  if (speechSupported) {
    window.speechSynthesis.cancel();
  }
}

function speakText(text) {
  if (!speechSupported || !text) {
    return;
  }
  stopSpeaking();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "zh-CN";
  utterance.rate = mediaState.rate;
  utterance.pitch = mediaState.pitch || 1;
  window.speechSynthesis.speak(utterance);
}

function updateSubtitle(text) {
  const bar = document.querySelector("#subtitle-bar");
  if (!bar) {
    return;
  }
  const visible = Boolean(displayPrefs.subtitles && text);
  bar.classList.toggle("hidden", !visible);
  bar.textContent = visible ? text : "";
}

function captionFor(textarea) {
  if (!textarea) {
    return null;
  }
  const form = textarea.closest(".answer-form");
  return form ? form.querySelector(".live-caption") : null;
}

function clearLiveCaption() {
  document.querySelectorAll(".live-caption").forEach((element) => {
    element.textContent = "";
    element.classList.add("hidden");
  });
}

function setLiveCaption(caption, text) {
  if (!caption) {
    return;
  }
  const visible = Boolean(mediaState.liveCaptionOn && text);
  caption.classList.toggle("hidden", !visible);
  caption.textContent = visible ? `实时字幕：${text}` : "";
}

function stopRecognition() {
  mediaState.recognizing = false;
  clearLiveCaption();
  if (mediaState.recognition) {
    try {
      mediaState.recognition.onend = null;
      mediaState.recognition.stop();
    } catch (error) {
      // 已停止时忽略
    }
    mediaState.recognition = null;
  }
}

// 不指定 mimeType 时各浏览器默认容器不一样（老 Chrome 给 mkv，Safari 只给 mp4），
// 回放和后端扩展名都靠它，显式挑一个本机既能录又能播的。
const RECORDING_MIME_CANDIDATES = [
  "video/webm;codecs=vp8,opus",
  "video/webm",
  "video/mp4",
];

function pickRecordingMime() {
  if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) {
    return "";
  }
  return RECORDING_MIME_CANDIDATES.find((mime) => MediaRecorder.isTypeSupported(mime)) || "";
}

/** 同一次面试里同类降级只提醒一次，避免每题一条红字。 */
function warnMediaOnce(message) {
  const notice = document.querySelector("#interview-notice");
  showNotice(notice, message, "warning", 8000);
}

function startRecording() {
  if (!mediaState.recordOn || !mediaState.stream || mediaState.recorder) {
    return;
  }
  if (!window.MediaRecorder) {
    if (!mediaState.recordWarned) {
      mediaState.recordWarned = true;
      warnMediaOnce("本浏览器不支持录像，答案仍会正常提交，只是没有回放录像。");
    }
    return;
  }
  try {
    mediaState.chunks = [];
    mediaState.recordingIndex = mediaState.currentQuestionIndex;
    mediaState.recordingStartedAt = Date.now();
    const mimeType = pickRecordingMime();
    const recorder = new MediaRecorder(
      mediaState.stream,
      mimeType ? { mimeType } : undefined,
    );
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size) {
        mediaState.chunks.push(event.data);
      }
    };
    recorder.onstop = () => {
      mediaState.recorder = null;
      const pending = mediaState.pendingSave;
      mediaState.pendingSave = null;
      const chunks = mediaState.chunks;
      mediaState.chunks = [];
      if (chunks.length) {
        const blob = new Blob(chunks, {
          type: recorder.mimeType || "video/webm",
        });
        if (mediaState.recordingUrl) {
          URL.revokeObjectURL(mediaState.recordingUrl);
        }
        mediaState.recordingUrl = URL.createObjectURL(blob);
        const link = document.querySelector("#recording-link");
        if (link) {
          link.href = mediaState.recordingUrl;
          link.classList.remove("hidden");
        }
        if (pending) {
          storeRecording(pending, blob, recorder.mimeType || "video/webm");
        }
      }
      // 下一题继续录制（同一题仍有追问时停留在当前题）。
      if (
        mediaState.cameraOn &&
        mediaState.recordOn &&
        mediaState.currentQuestionIndex !== null
      ) {
        startRecording();
      }
    };
    recorder.start();
    mediaState.recorder = recorder;
  } catch (_error) {
    // 设备已断开时上面有断流提示，别再加一条重复的录制失败提醒。
    const live =
      mediaState.stream &&
      mediaState.stream.getVideoTracks().some((track) => track.readyState === "live");
    if (!mediaState.recordWarned && live) {
      mediaState.recordWarned = true;
      warnMediaOnce("录像启动失败，已降级为仅预览；答案不受影响，可以继续作答。");
    }
  }
}

/** 结束当前题的录制片段并落库；下一题由 onstop 自动重新开始。 */
function persistRecording(interviewId, questionIndex, transcript) {
  if (!mediaState.recorder || mediaState.recorder.state === "inactive") {
    return;
  }
  mediaState.pendingSave = {
    interviewId,
    questionIndex: Number(questionIndex),
    transcript: String(transcript || ""),
    duration: Math.max(
      1,
      Math.round((Date.now() - (mediaState.recordingStartedAt || Date.now())) / 1000),
    ),
  };
  mediaState.lastSavedIndex = Number(questionIndex);
  stopRecording();
}

async function storeRecording(pending, blob, mime) {
  if (blob.size > MAX_RECORDING_SIZE) {
    showNotice(document.querySelector("#interview-notice"), "本题录像过大，已跳过保存", "warning", 8000);
    return;
  }
  await saveRecording(pending.interviewId, pending.questionIndex, {
    blob,
    mime,
    size: blob.size,
    duration: pending.duration,
    transcript: pending.transcript,
  });
  // 服务端另存一份，换设备/清缓存后仍可回放；失败时本地 IndexedDB 已有一份。
  uploadRecording(
    pending.interviewId,
    pending.questionIndex,
    blob,
    mime,
    { duration: pending.duration, transcript: pending.transcript },
  ).catch(() => {
    if (!mediaState.uploadWarned) {
      mediaState.uploadWarned = true;
      warnMediaOnce("录像暂未同步到服务器（本机已存好），联网后打开报告页会自动补传。");
    }
  });
}

/** 切题时收尾上一题的录制：已保存过主回答的追问片段直接丢弃。 */
function rollRecording(interviewId, nextIndex) {
  if (mediaState.pendingSave || mediaState.recordingIndex === null) {
    return;
  }
  if (mediaState.recordingIndex === nextIndex) {
    return;
  }
  if (mediaState.lastSavedIndex === mediaState.recordingIndex) {
    if (mediaState.recorder && mediaState.recorder.state !== "inactive") {
      stopRecording();
    }
    return;
  }
  persistRecording(interviewId, mediaState.recordingIndex, "");
}

function stopRecording() {
  if (mediaState.recorder && mediaState.recorder.state !== "inactive") {
    try {
      mediaState.recorder.stop();
    } catch (_error) {
      // 忽略停止异常
    }
  }
}

function stopCamera() {
  stopRecording();
  mediaState.cameraOn = false;
  if (mediaState.detectTimer) {
    clearInterval(mediaState.detectTimer);
    mediaState.detectTimer = null;
  }
  mediaState.lastFrame = null;
  mediaState.stillCount = 0;
  if (mediaState.stream) {
    mediaState.stream.getTracks().forEach((track) => track.stop());
    mediaState.stream = null;
  }
}

function releaseMedia() {
  stopSpeaking();
  stopRecognition();
  stopCamera();
  mediaState.recordingIndex = null;
}

function startCameraDetect(video, hintEl) {
  const canvas = document.createElement("canvas");
  canvas.width = 160;
  canvas.height = 120;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  if (mediaState.detectTimer) {
    clearInterval(mediaState.detectTimer);
  }
  mediaState.detectTimer = setInterval(() => {
    if (!mediaState.cameraOn) {
      return;
    }
    // 设备断开时 ended 事件并不可靠（有的来源只把 readyState 改成 ended），用同一路轮询兜住。
    const tracks = mediaState.stream ? mediaState.stream.getVideoTracks() : [];
    if (!tracks.length || tracks.every((track) => track.readyState !== "live")) {
      turnCameraOff(CAMERA_LOST_TEXT);
      return;
    }
    if (video.readyState < 2) {
      return;
    }
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    let data;
    try {
      data = context.getImageData(0, 0, canvas.width, canvas.height).data;
    } catch (error) {
      return;
    }
    let brightness = 0;
    let changed = 0;
    const total = data.length / 4;
    for (let i = 0; i < data.length; i += 4) {
      const gray = (data[i] + data[i + 1] + data[i + 2]) / 3;
      brightness += gray;
      if (mediaState.lastFrame && Math.abs(gray - mediaState.lastFrame[i / 4]) > 25) {
        changed += 1;
      }
    }
    const avgBrightness = brightness / total;
    const motionRatio = mediaState.lastFrame ? changed / total : 1;
    mediaState.lastFrame = mediaState.lastFrame || new Float32Array(total);
    for (let i = 0, p = 0; i < data.length; i += 4, p += 1) {
      mediaState.lastFrame[p] = (data[i] + data[i + 1] + data[i + 2]) / 3;
    }
    if (avgBrightness < 35) {
      hintEl.textContent = "画面过暗，请改善光线或检查摄像头。";
      mediaState.stillCount = 0;
    } else if (motionRatio > 0.02) {
      hintEl.textContent = cameraHintText();
      mediaState.stillCount = 0;
    } else {
      mediaState.stillCount += 1;
      if (mediaState.stillCount >= 5) {
        hintEl.textContent = "长时间未检测到动作，是否离开了座位？";
        recordFaceMissing();
      } else {
        hintEl.textContent = cameraHintText();
      }
    }
  }, 2000);
}

async function startCamera(video, hintEl, button) {
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 640 } },
      audio: false,
    });
  } catch (error) {
    if (error && error.name === "OverconstrainedError") {
      try {
        // 个别摄像头驱动不认 width ideal，退一步让浏览器自己挑分辨率。
        stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
      } catch (retryError) {
        hintEl.textContent = describeMediaError(retryError);
        return;
      }
    } else {
      hintEl.textContent = describeMediaError(error);
      return;
    }
  }
  mediaState.stream = stream;
  mediaState.cameraOn = true;
  video.srcObject = stream;
  video.classList.remove("hidden");
  try {
    await video.play();
  } catch (_error) {
    // 自动播放被拦时预览不动，但录制读的是 stream，不受影响。
  }
  button.textContent = "关闭摄像头";
  hintEl.textContent = cameraHintText();
  watchTrackLive(stream);
  startCameraDetect(video, hintEl);
}

/** 拔设备或在地址栏收回授权时 track 直接 ended，继续录只会得到一段黑屏。 */
function watchTrackLive(stream) {
  const track = stream.getVideoTracks()[0];
  if (!track) {
    return;
  }
  track.addEventListener("ended", () => {
    if (!mediaState.cameraOn || mediaState.stream !== stream) {
      return;
    }
    turnCameraOff(CAMERA_LOST_TEXT);
  });
}

function bindRecognition(textarea, hintEl, button) {
  stopRecognition();
  const recognition = new SpeechRecognitionCtor();
  recognition.lang = "zh-CN";
  recognition.continuous = true;
  recognition.interimResults = true;
  recognition.onresult = (event) => {
    const caption = captionFor(textarea);
    let interim = "";
    for (let i = event.resultIndex; i < event.results.length; i += 1) {
      const result = event.results[i];
      const transcript = result[0] && result[0].transcript ? result[0].transcript : "";
      if (result.isFinal) {
        if (transcript.trim()) {
          textarea.value = `${textarea.value}${textarea.value.endsWith(" ") || !textarea.value ? "" : " "}${transcript.trim()} `;
          textarea.dispatchEvent(new Event("input", { bubbles: true }));
        }
      } else {
        interim += transcript;
      }
    }
    setLiveCaption(caption, interim.trim());
  };
  recognition.onerror = (event) => {
    clearLiveCaption();
    if (event.error === "not-allowed" || event.error === "service-not-allowed") {
      hintEl.textContent = "麦克风权限被拒绝，请在浏览器中允许后重试。";
      stopRecognition();
      button.textContent = "开始语音作答";
      return;
    }
    if (event.error === "audio-capture") {
      hintEl.textContent = "没有检测到可用麦克风：接好耳麦后重试，或直接用键盘输入。";
      stopRecognition();
      button.textContent = "开始语音作答";
      return;
    }
    if (event.error === "network") {
      // 语音识别要连在线服务，断网时报的是 network 而不是权限错。
      hintEl.textContent = "语音识别连不上服务：联网后再试，或先用键盘输入答案。";
      stopRecognition();
      button.textContent = "开始语音作答";
    }
    if (event.error === "no-speech") {
      hintEl.textContent = "没听清，可以靠近麦克风再说一遍，或直接键盘输入。";
    }
  };
  recognition.onend = () => {
    clearLiveCaption();
    if (mediaState.recognizing) {
      try {
        recognition.start();
      } catch (error) {
        stopRecognition();
        button.textContent = "开始语音作答";
        hintEl.textContent = "语音识别已停止，可重新开始。";
      }
    }
  };
  recognition.start();
  mediaState.recognition = recognition;
  mediaState.recognizing = true;
}

function renderMediaTools(speechTargetText, settings = {}) {
  const consent = getConsent();
  const mediaAllowed = Boolean(consent.media);
  const aiEvalAllowed = Boolean(consent.ai_eval);
  const voiceOptions = Object.entries(VOICE_LABELS)
    .map(
      ([value, label]) =>
        `<option value="${value}" ${mediaState.voice === value ? "selected" : ""}>${label}</option>`,
    )
    .join("");
  const speechRow =
    speechSupported && aiEvalAllowed
      ? `
      <label class="media-toggle"><input id="speech-toggle" type="checkbox" ${mediaState.speechOn ? "checked" : ""}> 自动播报题目</label>
      <select id="speech-voice" aria-label="面试官音色">
        ${voiceOptions}
      </select>
      <select id="speech-rate" aria-label="播报语速">
        <option value="0.85" ${mediaState.rate === 0.85 ? "selected" : ""}>慢速</option>
        <option value="1" ${mediaState.rate === 1 ? "selected" : ""}>标准</option>
        <option value="1.15" ${mediaState.rate === 1.15 ? "selected" : ""}>快速</option>
      </select>
      <button id="speech-replay" type="button" class="btn btn-ghost btn-small" ${speechTargetText ? "" : "disabled"}>播报当前题</button>
    `
      : speechSupported
        ? '<span class="media-hint">已关闭 AI 评估授权，题目不会自动播报。</span>'
        : '<span class="media-hint">当前浏览器不支持语音播报，已降级为纯文本。</span>';
  const subtitleRow = `
    <label class="media-toggle"><input id="subtitle-toggle" type="checkbox" ${displayPrefs.subtitles ? "checked" : ""}> 显示字幕</label>
    <span class="media-hint">字幕会在页面底部同步显示当前题目与追问，设置会自动保存。</span>
  `;
  const recognitionRow =
    SpeechRecognitionCtor && mediaAllowed
      ? `
      <label class="media-toggle"><input id="live-caption-toggle" type="checkbox" ${mediaState.liveCaptionOn ? "checked" : ""}> 实时字幕</label>
      <button id="voice-answer-toggle" type="button" class="btn btn-ghost btn-small">${mediaState.recognizing ? "停止语音作答" : "开始语音作答"}</button>
      <span id="voice-hint" class="media-hint">${mediaState.recognizing ? "正在聆听，识别中的内容会显示在实时字幕区。" : "语音作答结果会自动填入当前回答框，识别中的内容显示在实时字幕区。"}</span>
    `
      : mediaAllowed
        ? '<span class="media-hint">当前浏览器不支持语音作答（可尝试 Chrome / Edge），请直接键盘输入。</span>'
        : '<span class="media-hint">已关闭音视频采集，语音作答不可用，请直接键盘输入。</span>';
  const cameraRow =
    cameraSupported && mediaAllowed
      ? `
      <button id="camera-toggle" type="button" class="btn btn-ghost btn-small">${mediaState.cameraOn ? "关闭摄像头" : "开启摄像头"}</button>
      ${mediaState.recordOn ? '<span class="badge badge-ongoing">录制中</span>' : ""}
      <a id="recording-link" class="btn btn-ghost btn-small ${mediaState.recordingUrl ? "" : "hidden"}" download="interview-recording.webm" href="${mediaState.recordingUrl || "#"}">下载录像</a>
      <video id="camera-preview" class="camera-preview ${mediaState.cameraOn ? "" : "hidden"}" autoplay playsinline muted></video>
      <span id="camera-hint" class="media-hint">${mediaState.cameraOn ? cameraHintText() : settings.video_recording ? "已开启视频录制：开启摄像头后会录制，结束后上传服务器保存并按留存策略到期清理，同时在浏览器留存一份副本。" : "开启后仅本地预览，用于练习仪态，不上传、不录制。"}</span>
    `
      : mediaAllowed
        ? '<span class="media-hint">当前浏览器不支持摄像头预览，已降级为纯文本模式。</span>'
        : '<span class="media-hint">已关闭音视频采集，当前为纯文本作答模式。</span>';
  return `
    <div class="card" id="media-tools">
      <div class="card-head">
        <div>
          <h2 class="card-title">面试工具</h2>
          <p class="muted">语音播报 / 字幕 / 摄像头预览，全部仅在本机运行。</p>
        </div>
      </div>
      <div class="media-panel">
        <div class="media-row">${speechRow}</div>
        <div class="media-row">${subtitleRow}</div>
        <div class="media-row">${recognitionRow}</div>
        <div class="media-row">${cameraRow}</div>
      </div>
    </div>
  `;
}

function bindMediaTools(container, speechTarget) {
  const consent = getConsent();
  const mediaAllowed = Boolean(consent.media);
  const aiEvalAllowed = Boolean(consent.ai_eval);
  if (speechSupported && aiEvalAllowed) {
    const toggle = container.querySelector("#speech-toggle");
    const voiceSelect = container.querySelector("#speech-voice");
    const rateSelect = container.querySelector("#speech-rate");
    const replay = container.querySelector("#speech-replay");
    if (voiceSelect) {
      voiceSelect.addEventListener("change", () => {
        mediaState.voice = voiceSelect.value;
        mediaState.pitch = VOICE_PITCH[mediaState.voice] || 1;
        if (speechTarget && speechTarget.text) {
          speakText(speechTarget.text);
          mediaState.spokenKey = speechTarget.key;
        }
      });
    }
    if (toggle) {
      toggle.addEventListener("change", () => {
        mediaState.speechOn = toggle.checked;
        if (!mediaState.speechOn) {
          stopSpeaking();
        } else if (speechTarget && speechTarget.text) {
          speakText(speechTarget.text);
          mediaState.spokenKey = speechTarget.key;
        }
      });
    }
    if (rateSelect) {
      rateSelect.addEventListener("change", () => {
        mediaState.rate = Number(rateSelect.value) || 1;
      });
    }
    if (replay) {
      replay.addEventListener("click", () => {
        if (speechTarget && speechTarget.text) {
          speakText(speechTarget.text);
          mediaState.spokenKey = speechTarget.key;
        }
      });
    }
  }

  if (SpeechRecognitionCtor && mediaAllowed) {
    const voiceButton = container.querySelector("#voice-answer-toggle");
    const voiceHint = container.querySelector("#voice-hint");
    // 重绘后若仍在识别，把识别目标重绑到新的回答框。
    if (mediaState.recognizing && voiceButton && voiceHint) {
      const active = container.querySelector("#answer-input") ||
        container.querySelector("textarea[id^='follow-up-input-']");
      if (active) {
        try {
          bindRecognition(active, voiceHint, voiceButton);
        } catch (error) {
          // 重绑失败则保持停止状态
        }
      } else {
        stopRecognition();
      }
    }
    const captionToggle = container.querySelector("#live-caption-toggle");
    if (captionToggle) {
      captionToggle.addEventListener("change", () => {
        mediaState.liveCaptionOn = captionToggle.checked;
        if (!mediaState.liveCaptionOn) {
          clearLiveCaption();
        }
      });
    }
    if (voiceButton) {
      voiceButton.addEventListener("click", () => {
        if (mediaState.recognizing) {
          stopRecognition();
          voiceButton.textContent = "开始语音作答";
          voiceHint.textContent = "语音作答已停止。";
          return;
        }
        const active = speechTarget && speechTarget.followUp
          ? container.querySelector(`#follow-up-input-${speechTarget.idx}`) ||
            container.querySelector("textarea[id^='follow-up-input-']")
          : container.querySelector("#answer-input") ||
            container.querySelector("textarea[id^='follow-up-input-']");
        if (!active) {
          voiceHint.textContent = "当前没有可填写的回答框。";
          return;
        }
        try {
          bindRecognition(active, voiceHint, voiceButton);
          voiceButton.textContent = "停止语音作答";
          voiceHint.textContent = "正在聆听，识别结果会自动填入回答框。";
        } catch (error) {
          voiceHint.textContent = "语音识别启动失败，请重试。";
        }
      });
    }
  }

  if (cameraSupported && mediaAllowed) {
    const cameraButton = container.querySelector("#camera-toggle");
    const cameraHint = container.querySelector("#camera-hint");
    const video = container.querySelector("#camera-preview");
    if (cameraButton && video) {
      cameraButton.addEventListener("click", async () => {
        if (mediaState.cameraOn) {
          turnCameraOff("摄像头已关闭。");
          return;
        }
        await startCamera(video, cameraHint, cameraButton);
        startRecording();
      });
      // 重新渲染后恢复摄像头画面
      if (mediaState.cameraOn && mediaState.stream) {
        video.srcObject = mediaState.stream;
        video.play().catch(() => {});
        startCameraDetect(video, cameraHint);
        startRecording();
      }
    }
  }

  const subtitleToggle = container.querySelector("#subtitle-toggle");
  if (subtitleToggle) {
    subtitleToggle.addEventListener("change", () => {
      displayPrefs = saveDisplayPrefs({
        ...displayPrefs,
        subtitles: subtitleToggle.checked,
      });
      updateSubtitle(speechTarget && speechTarget.text);
    });
  }
}

function renderList(items, className, emptyText) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return `<p class="muted">${esc(emptyText)}</p>`;
  }
  return `<ul class="${className}">${list.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`;
}

function renderFeedback(question, retakeInfo = null) {
  const feedback = question.feedback || {};
  const retakeRow = retakeInfo
    ? `
      <div class="retake-row">
        <button type="button" class="btn btn-ghost btn-small" data-retake-question="${esc(question.idx)}" ${retakeInfo.remaining > 0 ? "" : "disabled"}>${
          retakeInfo.remaining > 0 ? `重录本题（还可 ${esc(retakeInfo.remaining)} 次）` : "重录本题（已达上限）"
        }</button>
        <span class="media-hint">重录将覆盖本题回答与评分，已生成的追问会被清空。</span>
      </div>
    `
    : "";
  return `
    <div class="feedback-card">
      <div class="feedback-head">
        <span class="section-title" style="margin: 0;">单题反馈</span>
        <span class="feedback-score">${esc(question.answer_score)}<small>/100</small></span>
      </div>
      <div class="feedback-columns">
        <div>
          <p class="qa-label">做得好的地方</p>
          ${renderList(feedback.strengths, "feedback-list", "暂无反馈")}
        </div>
        <div>
          <p class="qa-label">可以改进</p>
          ${renderList(feedback.improvements, "feedback-list improvements", "暂无反馈")}
        </div>
      </div>
      ${retakeRow}
    </div>
  `;
}

function renderFollowUpRound(followUp, question, pending, round) {
  if (!followUp) {
    return "";
  }
  const label = round === 2 ? "追问 2" : "追问";
  const answered = followUp.score !== null && followUp.score !== undefined && followUp.answer;
  const isPending = pending && pending.round === round && pending.idx === question.idx;
  let body;
  if (answered) {
    body = `
      <div class="chat-row">
        <div class="chat-meta"><span>我的${label}回答</span></div>
        <div class="bubble bubble-answer">${esc(followUp.answer)}</div>
      </div>
      <div class="chat-meta">
        <span>${label}得分</span>
        <span class="feedback-score" style="font-size: 16px;">${esc(followUp.score)}<small>/100</small></span>
      </div>
    `;
  } else if (isPending) {
    body = `
      <div class="answer-form">
        <label class="label" for="follow-up-input-${esc(question.idx)}">${label}回答</label>
        <textarea id="follow-up-input-${esc(question.idx)}" rows="4" placeholder="请补充${label}的回答（至少 20 字）"></textarea>
        <div class="answer-meta">
          <span class="char-count" data-follow-up-count="${esc(question.idx)}">0 字</span>
          <span class="timer-chip" id="follow-up-timer-${round}-${esc(question.idx)}">追问计时</span>
          <span class="muted hidden" data-follow-up-draft="${esc(question.idx)}">已恢复上次未提交的内容</span>
        </div>
        <div class="live-caption hidden" aria-live="polite"></div>
        <div class="actions">
          <button type="button" class="btn btn-primary btn-small" data-follow-up-submit="${esc(question.idx)}" data-follow-up-round="${round}">提交${label}回答</button>
        </div>
      </div>
    `;
  } else {
    body = '<p class="muted">该追问尚未作答。</p>';
  }
  return `
    <div class="follow-up-row">
      <div class="chat-meta">
        <span class="badge verdict-hold">${label}</span>
        <span>${esc(nameOf(QUESTION_DIMENSION_NAMES, followUp.dimension, "综合能力"))}</span>
      </div>
      <div class="bubble bubble-question">${esc(followUp.text)}</div>
      ${body}
    </div>
  `;
}

function renderFollowUp(question, pending) {
  return (
    renderFollowUpRound(question.follow_up, question, pending, 1) +
    renderFollowUpRound(question.follow_up2, question, pending, 2)
  );
}

function renderAnswerEntry(question, pending, retakeInfo = null) {
  const category = nameOf(CATEGORY_NAMES, question.category, "面试题");
  const dimension = question.dimension_label || nameOf(QUESTION_DIMENSION_NAMES, question.dimension, "综合能力");
  const difficulty = nameOf(DIFFICULTY_NAMES, question.difficulty, "基础");
  return `
    <div class="qa-entry">
      <div class="chat-row">
        <div class="chat-meta">
          <span class="badge badge-neutral">第 ${esc(question.idx)} 题</span>
          ${question.skipped ? '<span class="badge badge-neutral badge-skipped">已跳过</span>' : ""}
          <span>${esc(category)}</span>
          <span>${esc(dimension)}</span>
          <span class="difficulty difficulty-${esc(question.difficulty || "")}">${esc(difficulty)}</span>
        </div>
        <div class="bubble bubble-question">${esc(question.text)}</div>
      </div>
      <div class="chat-row">
        <div class="chat-meta">
          <span>我的回答</span>
          <span>本题得分 ${esc(question.answer_score)}</span>
        </div>
        <div class="bubble bubble-answer">${esc(question.answer_text)}</div>
      </div>
      ${renderFeedback(question, retakeInfo)}
      ${renderFollowUp(question, pending)}
    </div>
  `;
}

export async function render(container, params = {}) {
  const id = params.id;
  // 离开面试页时停止倒计时并释放麦克风 / 摄像头 / 语音资源。
  window.addEventListener(
    "hashchange",
    () => {
      clearInterviewTimer();
      clearElapsedTimer();
      stopWait();
      elapsedState.paused = false;
      activeInterviewId = null;
      activeNoticeEl = null;
      offlineHintEl = null;
      resyncOnReturn = null;
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      window.removeEventListener("offline", syncOfflineHint);
      window.removeEventListener("online", syncOfflineHint);
      releaseMedia();
    },
    { once: true },
  );
  if (!id) {
    container.innerHTML = `
      <section class="page">
        <div id="interview-notice" class="alert hidden" role="alert"></div>
        <div class="actions"><a class="btn btn-primary" href="#/history">返回历史记录</a></div>
      </section>
    `;
    setNotice(container.querySelector("#interview-notice"), "缺少面试编号，无法加载面试。");
    return;
  }

  let data;
  try {
    data = await getInterview(id);
  } catch (error) {
    container.innerHTML = `
      <section class="page">
        <div id="interview-notice" class="alert hidden" role="alert"></div>
        <div class="actions">
          <a class="btn btn-primary" href="#/history">返回历史记录</a>
          <a class="btn btn-secondary" href="#/upload">新建面试</a>
        </div>
      </section>
    `;
    setNotice(container.querySelector("#interview-notice"), error.message || "面试加载失败");
    return;
  }

  if (data.status === "finished") {
    navigate(`#/report/${id}`);
    return;
  }

  // 已过期：不渲染作答区，引导查看报告（若已生成）或重新创建。
  if (data.status === "expired") {
    const answeredCount =
      typeof data.answered_count === "number"
        ? data.answered_count
        : (Array.isArray(data.questions) ? data.questions : []).filter(
            (question) => question.answer_score !== null && question.answer_score !== undefined,
          ).length;
    container.innerHTML = `
      <section class="page">
        <div class="empty-state">
          <div class="empty-title">面试已过期</div>
          <p class="empty-text">本场面试超过 24 小时未活动，已自动结束，无法继续作答。</p>
          <div class="actions">
            ${answeredCount > 0 ? `<a class="btn btn-primary" href="#/report/${esc(id)}">查看报告</a>` : ""}
            <a class="btn btn-secondary" href="#/upload">重新创建</a>
            <a class="btn btn-ghost" href="#/history">返回历史记录</a>
          </div>
        </div>
      </section>
    `;
    return;
  }

  document.addEventListener("visibilitychange", handleVisibilityChange);
  window.addEventListener("offline", syncOfflineHint);
  window.addEventListener("online", syncOfflineHint);
  activeInterviewId = id;
  paint(container, id, data, false);
}

function paint(container, id, data, scrollToCurrent) {
  // 每次重绘前先停掉上一轮倒计时，避免重复计时或重复自动提交。
  clearInterviewTimer();
  stopWait();
  timerState.fired = false;
  timerState.resume = null;
  timerState.remaining = undefined;
  timerState.deadline = null;
  timerState.pausedRemaining = undefined;
  const questions = Array.isArray(data.questions) ? data.questions : [];
  const answeredQuestions = questions.filter(
    (question) => question.answer_score !== null && question.answer_score !== undefined
  );
  const total = Number(data.question_total) || questions.length || 0;
  const answeredCount =
    typeof data.answered_count === "number" ? data.answered_count : answeredQuestions.length;
  const percent = total ? clamp(Math.round((answeredCount / total) * 100), 0, 100) : 0;
  const currentQuestion = data.current_question || null;
  mediaState.currentQuestionIndex = currentQuestion ? currentQuestion.idx : null;
  if (mediaState.interviewId === data.id) {
    rollRecording(id, mediaState.currentQuestionIndex);
  }
  const unansweredFollowUp = (followUp) =>
    followUp &&
    (followUp.score === null || followUp.score === undefined || !followUp.answer);
  const pendingRound1 = questions.filter((question) => unansweredFollowUp(question.follow_up));
  const pendingRound2 = questions.filter((question) => unansweredFollowUp(question.follow_up2));
  // 第二轮追问优先级更高；正常流程同一时刻只会有一个待答追问。
  const pending = pendingRound2.length
    ? { round: 2, idx: Math.max(...pendingRound2.map((question) => question.idx)) }
    : pendingRound1.length
      ? { round: 1, idx: Math.max(...pendingRound1.map((question) => question.idx)) }
      : null;
  const jobTitle = data.job_title || "模拟面试";
  const isStress = data.mode === "stress";
  const settings = data.settings || {};
  const consent = getConsent();
  const mediaAllowed = Boolean(consent.media);
  const aiEvalAllowed = Boolean(consent.ai_eval);
  if (!aiEvalAllowed) {
    mediaState.speechOn = false;
    stopSpeaking();
  }
  if (!mediaAllowed) {
    stopRecognition();
    stopCamera();
  }
  if (mediaState.interviewId !== data.id) {
    mediaState.interviewId = data.id;
    mediaState.voice = settings.voice || "female_warm";
    mediaState.pitch = VOICE_PITCH[mediaState.voice] || 1;
    mediaState.rate = Number(settings.rate) || 1;
    mediaState.recordOn = Boolean(settings.video_recording);
    // 每场面试独立的事件与跳过状态。
    envEvents.length = 0;
    consecutiveSkips = 0;
    lastFaceMissingAt = 0;
    elapsedState.paused = false;
    mediaState.lastSavedIndex = null;
    mediaState.recordingIndex = null;
  }
  // 已用时长：首次进入（或刷新）按 created_at 近似恢复；暂停期间不累计。
  if (elapsedState.interviewId !== data.id) {
    elapsedState.interviewId = data.id;
    const createdAtMs = data.created_at ? new Date(data.created_at).getTime() : NaN;
    elapsedState.seconds = Number.isFinite(createdAtMs)
      ? Math.max(0, Math.floor((Date.now() - createdAtMs) / 1000))
      : 0;
    elapsedState.base = elapsedState.seconds;
    elapsedState.anchor = Date.now();
  }
  const strictTiming = settings.strict_timing !== false;
  const configChips = [
    data.mode_label || "面试",
    `${total} 题`,
    `${Math.round((Number(settings.answer_seconds) || 180) / 60)} 分钟/题`,
    settings.subtitles === false ? "无字幕" : "字幕",
    settings.dynamic_followup === false ? "固定题目" : "动态追问",
    strictTiming ? "严格计时" : "宽松计时",
    settings.video_recording ? "视频录制" : "",
    DIFFICULTY_LABELS[data.difficulty] || "",
  ]
    .filter(Boolean);

  // 语音播报目标：优先待答追问，其次当前题。
  let speechTarget = null;
  if (pending) {
    const pendingQuestion = questions.find((question) => question.idx === pending.idx);
    const followUp = pendingQuestion
      ? pending.round === 2
        ? pendingQuestion.follow_up2
        : pendingQuestion.follow_up
      : null;
    if (pendingQuestion && followUp) {
      speechTarget = {
        key: `fu${pending.round}:${data.id}:${pending.idx}`,
        idx: pending.idx,
        followUp: true,
        text: followUp.text,
      };
    }
  }
  if (!speechTarget && currentQuestion) {
    speechTarget = {
      key: `q:${data.id}:${currentQuestion.idx}`,
      idx: currentQuestion.idx,
      followUp: false,
      text: currentQuestion.text,
    };
  }
  const finishLabel = currentQuestion ? "提前结束" : "结束并生成报告";

  // 重录：仅最近一次提交的题目可重录（后端校验当前题已提交）；有未答追问时不提供入口。
  const retakeLimit = data.mode === "practice" ? 3 : 1;
  const latestAnsweredIdx = answeredQuestions.length
    ? Math.max(...answeredQuestions.map((question) => Number(question.idx) || 0))
    : null;
  const retakeInfoFor = (question) => {
    if (pending || !currentQuestion || question.idx !== latestAnsweredIdx) {
      return null;
    }
    const used = Number(question.retake_count) || 0;
    const limit = Number(question.retake_limit) || retakeLimit;
    return { remaining: Math.max(0, limit - used) };
  };

  const reviewSection = answeredQuestions.length
    ? `
      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">答题回顾</h2>
            <p class="muted">已完成 ${answeredCount} 题，可回看每题反馈与追问。</p>
          </div>
        </div>
        <div class="qa-list">
          ${answeredQuestions.map((question) => renderAnswerEntry(question, pending, retakeInfoFor(question))).join("")}
        </div>
      </div>
    `
    : "";

  const currentSection = currentQuestion
    ? `
      <div class="card current-card" id="current-question">
        <div class="tag-row">
          <span class="badge badge-ongoing">当前题</span>
          <span class="tag tag-neutral">${esc(nameOf(CATEGORY_NAMES, currentQuestion.category, "面试题"))}</span>
          <span class="tag tag-neutral">${esc(currentQuestion.dimension_label || nameOf(QUESTION_DIMENSION_NAMES, currentQuestion.dimension, "综合能力"))}</span>
          <span class="difficulty difficulty-${esc(currentQuestion.difficulty || "")}">${esc(nameOf(DIFFICULTY_NAMES, currentQuestion.difficulty, "基础"))}</span>
          <span class="timer-chip" id="question-timer">准备中…</span>
        </div>
        <p class="question-text">${esc(currentQuestion.text)}</p>
        ${currentQuestion.hint ? `<details class="hint"><summary>作答提示</summary><p>${esc(currentQuestion.hint)}</p></details>` : ""}
        <form id="answer-form" class="answer-form" novalidate>
          <label class="label" for="answer-input">我的回答</label>
          <textarea id="answer-input" rows="8" placeholder="请结合具体经历展开回答，建议覆盖背景、方案与结果"></textarea>
          <div class="answer-meta">
            <span class="char-count" id="answer-count">0 字</span>
            <span class="char-warning" id="answer-warning">回答至少 20 字</span>
            <span class="muted hidden" id="answer-draft">已恢复上次未提交的内容</span>
            <span class="muted hidden" id="timeout-hint">作答时间已到，仍可继续作答，完成后请手动提交</span>
          </div>
          <div class="live-caption hidden" aria-live="polite"></div>
          <div class="actions answer-actions">
            <button id="submit-answer" type="submit" class="btn btn-primary">提交回答</button>
            ${
              pending
                ? ""
                : `
              <button id="reset-answer" type="button" class="btn btn-secondary">重置作答</button>
              <button id="skip-question" type="button" class="btn btn-ghost">跳过此题</button>
            `
            }
          </div>
        </form>
      </div>
    `
    : `
      <div class="card completion-card" id="completion-card">
        <h2 class="card-title">所有题目已作答</h2>
        <p class="muted">点击下方按钮结束面试并生成总结报告。</p>
        <div class="actions">
          <button id="complete-finish" type="button" class="btn btn-primary">结束并生成报告</button>
        </div>
      </div>
    `;

  container.innerHTML = `
    <section class="page">
      <div id="interview-notice" class="alert hidden" role="alert"></div>
      <div id="offline-hint" class="alert alert-warning hidden" role="status" aria-live="polite">网络已断开：提交与评分要等网络恢复，本题草稿仍会自动保存，请不要关闭标签页。</div>
      ${
        mediaAllowed
          ? ""
          : '<div class="alert alert-info" role="status">已关闭音视频采集，当前为纯文本作答模式；可在「个人中心 → 授权管理」重新开启。</div>'
      }

      <div class="card interview-head">
        <div class="interview-title-row">
          <div>
            <h1>${esc(jobTitle)}${isStress ? ' <span class="badge verdict-reject">压力面试</span>' : ""}</h1>
            <p class="page-sub">第 ${esc(currentQuestion ? currentQuestion.idx : total)} / ${esc(total)} 题 · 已完成 ${esc(answeredCount)} 题</p>
            <div class="tag-row interview-config-chips">
              ${configChips.map((item) => `<span class="tag tag-neutral">${esc(item)}</span>`).join("")}
            </div>
          </div>
          <div class="actions interview-actions">
            <span id="elapsed-chip" class="timer-chip elapsed-chip" title="累计已用时长（暂停不计时）">已用 00:00</span>
            <button id="pause-btn" type="button" class="btn btn-secondary">暂停</button>
            <button id="finish-btn" type="button" class="btn btn-danger">${esc(finishLabel)}</button>
          </div>
        </div>
        <div class="progress-block">
          <div class="progress-top">
            <span>已完成 ${esc(answeredCount)} / ${esc(total)} 题</span>
            <span>${esc(percent)}%</span>
          </div>
          <div class="progress-track"><div class="progress-fill" style="width: ${percent}%"></div></div>
        </div>
      </div>

      ${renderMediaTools(speechTarget, settings)}
      ${reviewSection}
      ${currentSection}
      <div id="subtitle-bar" class="subtitle-bar hidden" aria-live="polite"></div>
      <div id="pause-overlay" class="pause-overlay hidden" role="dialog" aria-label="面试已暂停">
        <div class="pause-panel">
          <p class="pause-title">面试已暂停</p>
          <p class="muted">倒计时已挂起，回答输入已禁用；点击下方按钮继续。</p>
          <button id="resume-btn" type="button" class="btn btn-primary">继续面试</button>
        </div>
      </div>
    </section>
  `;

  const notice = container.querySelector("#interview-notice");
  const finishButton = container.querySelector("#finish-btn");
  const completeFinish = container.querySelector("#complete-finish");
  const pauseButton = container.querySelector("#pause-btn");
  const resumeButton = container.querySelector("#resume-btn");
  const pauseOverlay = container.querySelector("#pause-overlay");
  activeNoticeEl = notice;
  // 重绘后横幅会被重建，按当前网络状态补一次显隐（进入页面时已经离线的话也要立刻看到）。
  offlineHintEl = container.querySelector("#offline-hint");
  syncOfflineHint();

  // 已用时长：每秒累计；暂停时不增加；离开页面由 hashchange 统一清理。
  const elapsedChip = container.querySelector("#elapsed-chip");
  const renderElapsed = () => {
    elapsedState.seconds = elapsedTotal();
    if (elapsedChip) {
      elapsedChip.textContent = `已用 ${formatClock(elapsedState.seconds)}`;
    }
  };
  renderElapsed();
  clearElapsedTimer();
  elapsedState.handle = setInterval(() => {
    if (elapsedState.paused) {
      return;
    }
    renderElapsed();
  }, 1000);

  // 暂停 / 继续：挂起倒计时并禁用回答、追问、提交、跳过、重置与结束等控件。
  let paused = false;
  const pauseTargets = () =>
    container.querySelectorAll(
      "#answer-input, textarea[id^='follow-up-input-'], #submit-answer, " +
        "[data-follow-up-submit], [data-retake-question], #skip-question, #reset-answer, #finish-btn, " +
        "#complete-finish, #voice-answer-toggle, #camera-toggle, #speech-replay, " +
        "#speech-voice, #speech-rate, #speech-toggle, #subtitle-toggle, #live-caption-toggle",
    );
  const setPaused = (next) => {
    if (paused === next) {
      return;
    }
    paused = next;
    elapsedState.paused = next;
    if (next) {
      elapsedState.base = elapsedTotal();
      elapsedState.anchor = null;
      // 以截止时间为准：本地 remaining 可能被后台节流拖慢，暂停时会把过期的值带回来。
      timerState.pausedRemaining = Number.isFinite(timerState.deadline)
        ? secondsLeft(timerState.deadline)
        : Number(timerState.remaining) || 0;
      clearInterviewTimer();
      stopSpeaking();
      pauseTargets().forEach((el) => {
        el.dataset.pausedDisabled = el.disabled ? "1" : "0";
        el.disabled = true;
      });
      pauseButton.textContent = "继续面试";
      pauseOverlay.classList.remove("hidden");
    } else {
      elapsedState.anchor = Date.now();
      pauseTargets().forEach((el) => {
        if (el.dataset.pausedDisabled !== "1") {
          el.disabled = false;
        }
        delete el.dataset.pausedDisabled;
      });
      pauseButton.textContent = "暂停";
      pauseOverlay.classList.add("hidden");
      if (
        typeof timerState.resume === "function" &&
        Number(timerState.pausedRemaining) > 0
      ) {
        timerState.resume();
      }
    }
  };
  pauseButton.addEventListener("click", () => setPaused(!paused));
  resumeButton.addEventListener("click", () => setPaused(false));

  bindMediaTools(container, speechTarget);
  updateSubtitle(speechTarget && speechTarget.text);
  // 自动播报新题目 / 新追问（开启语音播报且未关闭 AI 评估授权时）。
  if (
    aiEvalAllowed &&
    mediaState.speechOn &&
    speechTarget &&
    mediaState.spokenKey !== speechTarget.key
  ) {
    speakText(speechTarget.text);
    mediaState.spokenKey = speechTarget.key;
  }

  // 服务端下发计时参数；刷新页面后依据 started_at 恢复剩余时间。
  const timing = data.timing || {};
  const prepSeconds = Number(timing.prep_seconds ?? data.prep_seconds ?? 30) || 30;
  const answerSeconds = Number(timing.answer_seconds ?? data.answer_seconds ?? 180) || 180;
  const followupSeconds = Number(timing.followup_seconds ?? data.followup_seconds ?? 90) || 90;

  const submitWithTimeout = async (payload) => {
    if (timerState.fired) {
      return;
    }
    // 别的动作还在处理中就先放行：本轮重绘后计时器会重新触发一次自动提交。
    if (!beginAction(container, notice)) {
      return;
    }
    timerState.fired = true;
    clearInterviewTimer();
    startWait(notice, "作答时间已到，正在自动提交并评分…");
    try {
      await submitAnswer(id, payload);
      if ("follow_up_answer" in payload || "follow_up2_answer" in payload) {
        clearDraft(id, "fu", pending ? pending.idx : "");
      } else {
        clearDraft(id, "q", currentQuestion ? currentQuestion.idx : "");
      }
      // 主回答超时自动提交同样落库；追问超时不覆盖本题主回答录像。
      if (
        mediaState.recordingIndex !== null &&
        !("follow_up_answer" in payload) &&
        !("follow_up2_answer" in payload)
      ) {
        persistRecording(id, mediaState.recordingIndex, payload.answer || "");
      }
      const fresh = await getInterview(id);
      stopWait();
      if (fresh.status === "finished") {
        navigate(`#/report/${id}`);
        return;
      }
      paint(container, id, fresh, true);
      announceProgress(container, fresh, true);
    } catch (error) {
      stopWait();
      showNotice(notice, `自动提交失败：${error.message}`);
      timerState.fired = false;
    } finally {
      endAction(container);
    }
  };

  // 回到前台先和服务端对一次账：多标签页操作过同一场面试时，本地界面可能已经落后。
  // 只在进度指纹变化时重绘，指纹没变就保留当前输入，不打断作答。
  resyncOnReturn = async () => {
    // 提交/评分请求在飞时不重绘，否则会和请求返回后的重绘撞车。
    if (timerState.resyncing || paused || waitState.handle !== null) {
      return;
    }
    timerState.resyncing = true;
    try {
      const fresh = await getInterview(id);
      if (fresh.status === "finished") {
        navigate(`#/report/${id}`);
        return;
      }
      if (interviewSignature(fresh) !== interviewSignature(data)) {
        paint(container, id, fresh, true);
        announceProgress(container, fresh);
      }
    } catch (error) {
      showNotice(notice, `同步面试进度失败：${error.message}`, "warning", 6000);
    } finally {
      timerState.resyncing = false;
    }
  };

  pruneFollowUpDrafts(id, pending ? pending.idx : -1);

  if (pending) {
    const timerEl = container.querySelector(
      `#follow-up-timer-${pending.round}-${pending.idx}`
    );
    // 追问待答时本题不再走主作答计时，题面计时条不能停在模板默认的「准备中…」。
    const questionChip = container.querySelector("#question-timer");
    if (questionChip) {
      questionChip.className = "timer-chip";
      questionChip.textContent = "追问作答中";
    }
    let deadline = anchorDeadline(followupSeconds);
    const renderFollowUpTimer = () => {
      if (!timerEl) {
        return;
      }
      const remaining = secondsLeft(deadline);
      timerEl.textContent = `追问作答 ${formatClock(remaining)}`;
      timerEl.classList.toggle("timer-urgent", remaining <= 30);
    };
    const startFollowUpLoop = () => {
      clearInterviewTimer();
      timerState.deadline = deadline;
      timerState.remaining = secondsLeft(deadline);
      timerState.handle = setInterval(() => {
        const remaining = secondsLeft(deadline);
        timerState.remaining = remaining;
        if (remaining <= 0) {
          clearInterviewTimer();
          renderFollowUpTimer();
          if (!strictTiming) {
            if (timerEl) {
              timerEl.textContent = `追问超时 · 可继续作答`;
              timerEl.classList.remove("timer-urgent");
            }
            // 追问计时条本身已常驻显示超时，不再抢用公共提示条。
            return;
          }
          // 主回答超时会取输入框内容，追问超时也得一样，别把已经打的字丢掉。
          const followUpInput = container.querySelector(`#follow-up-input-${pending.idx}`);
          const typed = followUpInput ? followUpInput.value.trim() : "";
          submitWithTimeout(
            pending.round === 2
              ? { answer: "", follow_up2_answer: typed, timeout: true }
              : { answer: "", follow_up_answer: typed, timeout: true },
          );
          return;
        }
        renderFollowUpTimer();
      }, 1000);
    };
    timerState.resume = () => {
      deadline = anchorDeadline(timerState.pausedRemaining);
      renderFollowUpTimer();
      startFollowUpLoop();
    };
    renderFollowUpTimer();
    startFollowUpLoop();
  } else if (currentQuestion) {
    const timerEl = container.querySelector("#question-timer");
    const timeoutHint = container.querySelector("#timeout-hint");
    const markTimeout = () => {
      if (timeoutHint) {
        timeoutHint.classList.remove("hidden");
      }
    };
    const phase = timing.phase || "answer";
    const serverRemaining = Number(timing.remaining_seconds);
    const initialRemaining =
      phase === "prep" || phase === "idle"
        ? // 准备阶段的剩余时间之后再接完整的作答窗口。
          (Number.isFinite(serverRemaining) ? serverRemaining : prepSeconds) + answerSeconds
        : Number.isFinite(serverRemaining)
          ? serverRemaining
          : prepSeconds + answerSeconds;
    let deadline = anchorDeadline(initialRemaining);
    const renderQuestionTimer = () => {
      timerState.remaining = secondsLeft(deadline);
      if (!timerEl) {
        return;
      }
      const remaining = timerState.remaining;
      if (remaining > answerSeconds) {
        const prepRemaining = remaining - answerSeconds;
        timerEl.className = prepRemaining <= 30
          ? "timer-chip timer-urgent"
          : "timer-chip";
        timerEl.textContent = `准备 ${formatClock(prepRemaining)}`;
      } else {
        timerEl.className = remaining <= 30
          ? "timer-chip timer-answer timer-urgent"
          : "timer-chip timer-answer";
        timerEl.textContent = `作答 ${formatClock(remaining)}`;
      }
    };
    const startQuestionLoop = () => {
      clearInterviewTimer();
      timerState.deadline = deadline;
      renderQuestionTimer();
      timerState.handle = setInterval(() => {
        // 每 tick 用真实时间差取值：标签页被后台节流时也不会让倒计时越跑越慢。
        const remaining = secondsLeft(deadline);
        timerState.remaining = remaining;
        renderQuestionTimer();
        if (remaining <= 0) {
          clearInterviewTimer();
          if (!strictTiming) {
            if (timerEl) {
              timerEl.className = "timer-chip timer-answer";
              timerEl.textContent = "已超时 · 可继续作答";
            }
            // 超时状态挂在题面上常驻，不占用会被别的提示顶掉的公共提示条。
            markTimeout();
            return;
          }
          const textarea = container.querySelector("#answer-input");
          const answer = textarea ? textarea.value.trim() : "";
          submitWithTimeout({ answer, timeout: true });
        }
      }, 1000);
    };
    timerState.resume = () => {
      deadline = anchorDeadline(timerState.pausedRemaining);
      timerState.deadline = deadline;
      renderQuestionTimer();
      startQuestionLoop();
    };
    renderQuestionTimer();
    if (phase === "expired") {
      if (strictTiming) {
        submitWithTimeout({ answer: "", timeout: true });
      } else {
        if (timerEl) {
          timerEl.className = "timer-chip timer-answer";
          timerEl.textContent = "已超时 · 可继续作答";
        }
        markTimeout();
      }
    } else {
      startQuestionLoop();
    }
    // 重置作答：清空回答并把本题计时拨回当前阶段初始值（仅作答阶段展示）。
    const resetButton = container.querySelector("#reset-answer");
    if (resetButton) {
      resetButton.addEventListener("click", () => {
        if (paused) {
          return;
        }
        const textarea = container.querySelector("#answer-input");
        if (textarea) {
          textarea.value = "";
        }
        // 重置不留草稿，否则下次渲染会把刚清掉的内容又带回来。
        clearDraft(id, "q", currentQuestion.idx);
        const draftFlag = container.querySelector("#answer-draft");
        if (draftFlag) {
          draftFlag.classList.add("hidden");
        }
        const countEl = container.querySelector("#answer-count");
        const warningEl = container.querySelector("#answer-warning");
        if (countEl) {
          countEl.textContent = "0 字";
        }
        if (warningEl) {
          warningEl.classList.remove("hidden");
        }
        deadline = anchorDeadline(
          secondsLeft(deadline) > answerSeconds
            ? prepSeconds + answerSeconds
            : answerSeconds,
        );
        timerState.remaining = secondsLeft(deadline);
        startQuestionLoop();
        // 重置后计时重新走起来，超时提示也就不成立了。
        if (timeoutHint) {
          timeoutHint.classList.add("hidden");
        }
        showNotice(notice, "");
      });
    }
  }

  async function handleFinish(button) {
    const total = Array.isArray(data.questions) ? data.questions.length : 0;
    const answered = (data.questions || []).filter((item) =>
      String(item.answer_text || "").trim(),
    ).length;
    const rest = Math.max(0, total - answered);
    const detail = rest
      ? `已完成 ${answered} / ${total} 题，未作答的 ${rest} 题将按未作答计分。`
      : `已完成全部 ${total} 题。`;
    const usedSeconds = Math.max(0, Math.floor(elapsedState.seconds));
    const usedText = `\n本次已用时 ${Math.floor(usedSeconds / 60)} 分 ${usedSeconds % 60} 秒`;
    const ok = window.confirm(
      `确认结束本次面试并生成报告？\n\n${detail}${currentQuestion ? "\n当前题目尚未提交，将不计入得分。" : ""}${usedText}`,
    );
    if (!ok) {
      return;
    }
    if (!beginAction(container, notice)) {
      return;
    }
    setBusy(button, true, "生成报告中…");
    startWait(notice, "正在汇总本场面试并生成报告…");
    try {
      await finishInterview(id, finishPayload());
      clearInterviewDrafts(id);
      navigate(`#/report/${id}`);
    } catch (error) {
      stopWait();
      showNotice(notice, error.message);
      setBusy(button, false);
    } finally {
      endAction(container);
    }
  }

  finishButton.addEventListener("click", () => handleFinish(finishButton));
  if (completeFinish) {
    completeFinish.addEventListener("click", () => handleFinish(completeFinish));
  }

  // 跳过此题：二次确认 → 计 0 分并推进下一题；连续跳过 3 题时提示是否结束。
  const skipButton = container.querySelector("#skip-question");
  if (skipButton) {
    skipButton.addEventListener("click", async () => {
      if (paused) {
        return;
      }
      if (
        !window.confirm("确认跳过本题？本题将计 0 分并标注「已跳过」。")
      ) {
        return;
      }
      if (!beginAction(container, notice)) {
        return;
      }
      setBusy(skipButton, true, "跳过中…");
      startWait(notice, "正在跳过本题并进入下一题…");
      try {
        const result = await skipInterview(id);
        const skipInput = container.querySelector("#answer-input");
        clearDraft(id, "q", currentQuestion.idx);
        persistRecording(id, currentQuestion.idx, skipInput ? skipInput.value.trim() : "");
        consecutiveSkips += 1;
        if (result.all_done) {
          if (
            window.confirm("全部题目已处理，是否立即结束面试并生成报告？")
          ) {
            setBusy(skipButton, true, "生成报告中…");
            startWait(notice, "正在生成报告，约需 1 分钟…");
            await finishInterview(id, finishPayload());
            navigate(`#/report/${id}`);
            return;
          }
        } else if (consecutiveSkips >= 3) {
          if (window.confirm("已连续跳过 3 题，是否结束面试？")) {
            setBusy(skipButton, true, "生成报告中…");
            startWait(notice, "正在生成报告，约需 1 分钟…");
            await finishInterview(id, finishPayload());
            navigate(`#/report/${id}`);
            return;
          }
        }
        const fresh = await getInterview(id);
        stopWait();
        if (fresh.status === "finished") {
          navigate(`#/report/${id}`);
          return;
        }
        paint(container, id, fresh, true);
        announceProgress(container, fresh);
      } catch (error) {
        stopWait();
        showNotice(notice, error.message);
        setBusy(skipButton, false);
      } finally {
        endAction(container);
      }
    });
  }

  // 重录本题：二次确认 → 调 retake → 服务端回退到该题，重新拉取后回到作答态。
  container.querySelectorAll("[data-retake-question]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (paused) {
        return;
      }
      if (
        !window.confirm("确认重录本题？原回答与评分会被新提交覆盖，已生成的追问会被清空。")
      ) {
        return;
      }
      if (!beginAction(container, notice)) {
        return;
      }
      setBusy(button, true, "重录中…");
      startWait(notice, "正在回到本题作答状态…");
      try {
        await retakeInterview(id);
        const fresh = await getInterview(id);
        stopWait();
        if (fresh.status === "finished") {
          navigate(`#/report/${id}`);
          return;
        }
        paint(container, id, fresh, true);
        showNotice(notice, "已回到本题，可重新作答。", "info", 5000);
      } catch (error) {
        stopWait();
        showNotice(notice, error.message);
        setBusy(button, false);
        if (error.status === 409) {
          button.disabled = true;
          button.textContent = "重录本题（已达上限）";
        }
      } finally {
        endAction(container);
      }
    });
  });

  if (currentQuestion) {
    const form = container.querySelector("#answer-form");
    const textarea = container.querySelector("#answer-input");
    const countEl = container.querySelector("#answer-count");
    const warningEl = container.querySelector("#answer-warning");
    const submitButton = container.querySelector("#submit-answer");

    const updateCount = () => {
      const length = textarea.value.replace(/\s+/g, "").length;
      countEl.textContent = `${length} 字`;
      warningEl.classList.toggle("hidden", length >= 20);
    };
    bindDraft(id, "q", currentQuestion.idx, textarea, container.querySelector("#answer-draft"), updateCount);

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const answer = textarea.value.trim();
      if (!answer) {
        showNotice(notice, "请先填写回答内容");
        textarea.focus();
        return;
      }
      if (!beginAction(container, notice)) {
        return;
      }
      setBusy(submitButton, true, "提交中…");
      timerState.fired = true;
      startWait(notice, "正在评估作答并生成追问…");
      try {
        await submitAnswer(id, { answer });
        clearDraft(id, "q", currentQuestion.idx);
        persistRecording(id, currentQuestion.idx, answer);
        consecutiveSkips = 0;
        const fresh = await getInterview(id);
        stopWait();
        if (fresh.status === "finished") {
          navigate(`#/report/${id}`);
          return;
        }
        paint(container, id, fresh, true);
        announceProgress(container, fresh);
      } catch (error) {
        stopWait();
        showNotice(notice, error.message);
        setBusy(submitButton, false);
        timerState.fired = false;
      } finally {
        endAction(container);
      }
    });
  }

  container.querySelectorAll("[data-follow-up-count]").forEach((countEl) => {
    const idx = countEl.dataset.followUpCount;
    const textarea = container.querySelector(`#follow-up-input-${idx}`);
    if (!textarea) {
      return;
    }
    const updateCount = () => {
      const length = textarea.value.replace(/\s+/g, "").length;
      countEl.textContent = `${length} 字`;
    };
    bindDraft(
      id,
      "fu",
      idx,
      textarea,
      container.querySelector(`[data-follow-up-draft="${idx}"]`),
      updateCount,
    );
  });

  container.querySelectorAll("[data-follow-up-submit]").forEach((button) => {
    button.addEventListener("click", async () => {
      const idx = button.dataset.followUpSubmit;
      const round = Number(button.dataset.followUpRound || 1);
      const textarea = container.querySelector(`#follow-up-input-${idx}`);
      const answer = textarea ? textarea.value.trim() : "";
      if (!answer) {
        showNotice(notice, "请先填写追问回答");
        if (textarea) {
          textarea.focus();
        }
        return;
      }
      if (!beginAction(container, notice)) {
        return;
      }
      setBusy(button, true, "提交中…");
      timerState.fired = true;
      startWait(notice, "正在评估追问回答…");
      try {
        const payload =
          round === 2
            ? { answer: "", follow_up2_answer: answer }
            : { answer: "", follow_up_answer: answer };
        await submitAnswer(id, payload);
        clearDraft(id, "fu", idx);
        const fresh = await getInterview(id);
        stopWait();
        if (fresh.status === "finished") {
          navigate(`#/report/${id}`);
          return;
        }
        paint(container, id, fresh, true);
        announceProgress(container, fresh);
      } catch (error) {
        stopWait();
        showNotice(notice, error.message);
        setBusy(button, false);
        timerState.fired = false;
      } finally {
        endAction(container);
      }
    });
  });

  if (scrollToCurrent) {
    const target =
      container.querySelector("#current-question") ||
      container.querySelector("#completion-card");
    if (target) {
      const top = target.getBoundingClientRect().top + window.scrollY - 96;
      window.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    }
  }
}
