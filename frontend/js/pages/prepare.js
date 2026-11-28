import { getInterview } from "../api.js";
import { getConsent } from "../auth.js";
import { ensureConsents } from "../components/consent-modal.js";
import { DIMENSION_NAMES, esc, navigate, setNotice } from "../utils.js";

/* ---------------- 浏览器能力（仅本地检测，不上传） ---------------- */

const mediaSupported =
  typeof navigator !== "undefined" &&
  Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
const recorderSupported = typeof window !== "undefined" && "MediaRecorder" in window;
const speechSupported = typeof window !== "undefined" && "speechSynthesis" in window;
const recognitionSupported =
  typeof window !== "undefined" &&
  Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);
const fullscreenSupported =
  typeof document !== "undefined" &&
  Boolean(document.documentElement && document.documentElement.requestFullscreen);

const BROWSER_CAPS = [
  { label: "语音播报", ok: speechSupported, desc: "面试官播报题目依赖系统语音，不支持时仅显示文字。" },
  { label: "语音识别", ok: recognitionSupported, desc: "用于语音作答，不支持时可改用键盘输入。" },
  { label: "视频录制", ok: recorderSupported, desc: "用于本地试录回放，不支持时无法试录。" },
  { label: "全屏模式", ok: fullscreenSupported, desc: "可选功能，不支持时无法一键全屏。" },
];

/** 与后端 NOTICE_ITEMS 语义一致的须知摘要。 */
const NOTICE_SUMMARY = [
  "摄像头、麦克风与试录画面仅在本机使用，不会上传或进入报告。",
  "请独立作答，不要查阅资料或让他人代答，练习以真实水平为准。",
  "每题按「准备 → 作答 → 追问」计时，严格计时模式下超时会自动提交。",
  "评分由规则引擎与 AI 综合生成，仅用于练习参考，不构成录用结论。",
  "可随时点击「结束面试」提前结束，已作答内容会计入评分。",
];

/* ---------------- 本地媒体状态与资源清理 ---------------- */

const prepareState = {
  disposed: true,
  streams: [],
  audioContext: null,
  analyser: null,
  audioRaf: null,
  recorder: null,
  chunks: [],
  recordUrl: null,
  countdownTimer: null,
};

const checkState = {
  camera: { status: "pending", message: "" },
  mic: { status: "pending", message: "" },
};

function setBadge(element, status, label) {
  if (!element) {
    return;
  }
  element.className = `status-badge status-${status}`;
  element.textContent = label;
}

function stopTrialRecording() {
  if (prepareState.recorder && prepareState.recorder.state !== "inactive") {
    try {
      prepareState.recorder.stop();
    } catch (_error) {
      // 已停止时忽略
    }
  }
  prepareState.recorder = null;
  if (prepareState.countdownTimer !== null) {
    clearInterval(prepareState.countdownTimer);
    prepareState.countdownTimer = null;
  }
}

function releasePrepareMedia() {
  prepareState.disposed = true;
  stopEnvironmentCheck();
  stopTrialRecording();
  if (prepareState.audioRaf !== null) {
    cancelAnimationFrame(prepareState.audioRaf);
    prepareState.audioRaf = null;
  }
  if (prepareState.audioContext) {
    try {
      prepareState.audioContext.close();
    } catch (_error) {
      // 已关闭时忽略
    }
    prepareState.audioContext = null;
  }
  prepareState.analyser = null;
  prepareState.streams.forEach((stream) => {
    stream.getTracks().forEach((track) => track.stop());
  });
  prepareState.streams = [];
  prepareState.chunks = [];
  if (prepareState.recordUrl) {
    URL.revokeObjectURL(prepareState.recordUrl);
    prepareState.recordUrl = null;
  }
}

/* ---------------- 摄像头 / 麦克风检测 ---------------- */

async function detectCamera(video, badge, hint) {
  if (!mediaSupported) {
    checkState.camera = { status: "fail", message: "摄像头不可用（浏览器不支持）" };
    setBadge(badge, "na", "不支持");
    hint.textContent = "当前浏览器不支持摄像头采集，面试将以纯文本模式进行。";
    return;
  }
  setBadge(badge, "pending", "检测中");
  hint.textContent = "正在请求摄像头权限…";
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 640 } },
      audio: false,
    });
    if (prepareState.disposed) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    prepareState.streams.push(stream);
    video.srcObject = stream;
    video.classList.remove("hidden");
    await video.play().catch(() => {});
    checkState.camera = { status: "ok", message: "" };
    setBadge(badge, "ok", "正常");
    hint.textContent = "画面正常 · 仅本地预览，不上传、不录制。";
  } catch (_error) {
    checkState.camera = { status: "fail", message: "摄像头未授权" };
    setBadge(badge, "fail", "未授权");
    hint.textContent =
      "无法访问摄像头：请点击浏览器地址栏的权限图标重新允许后刷新页面；也可跳过检测直接开始。";
  }
}

function startMicMeter(stream, fillEl, hintEl) {
  const Ctor = window.AudioContext || window.webkitAudioContext;
  if (!Ctor || !fillEl) {
    if (hintEl) {
      hintEl.textContent = "已授权麦克风；音量指示在当前浏览器不可用，但不影响面试。";
    }
    return;
  }
  try {
    const context = new Ctor();
    prepareState.audioContext = context;
    const source = context.createMediaStreamSource(stream);
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    source.connect(analyser);
    // 环境噪音检测复用同一个 AnalyserNode。
    prepareState.analyser = analyser;
    const buffer = new Uint8Array(analyser.fftSize);
    const tick = () => {
      if (prepareState.disposed || prepareState.audioContext !== context) {
        return;
      }
      analyser.getByteTimeDomainData(buffer);
      let sum = 0;
      for (let i = 0; i < buffer.length; i += 1) {
        const value = (buffer[i] - 128) / 128;
        sum += value * value;
      }
      const rms = Math.sqrt(sum / buffer.length);
      fillEl.style.width = `${Math.min(100, Math.round(rms * 320))}%`;
      prepareState.audioRaf = requestAnimationFrame(tick);
    };
    prepareState.audioRaf = requestAnimationFrame(tick);
  } catch (_error) {
    if (hintEl) {
      hintEl.textContent = "已授权麦克风；音量指示启动失败，但不影响面试。";
    }
  }
}

async function detectMic(badge, hint, fillEl) {
  if (!mediaSupported) {
    checkState.mic = { status: "fail", message: "麦克风不可用（浏览器不支持）" };
    setBadge(badge, "na", "不支持");
    hint.textContent = "当前浏览器不支持麦克风采集，请直接键盘输入回答。";
    return;
  }
  setBadge(badge, "pending", "检测中");
  hint.textContent = "正在请求麦克风权限…";
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    if (prepareState.disposed) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    prepareState.streams.push(stream);
    checkState.mic = { status: "ok", message: "" };
    setBadge(badge, "ok", "正常");
    hint.textContent = "已就绪 · 对着说话时下方音量条应有波动，仅本地采样，不上传。";
    startMicMeter(stream, fillEl, hint);
  } catch (_error) {
    checkState.mic = { status: "fail", message: "麦克风未授权" };
    setBadge(badge, "fail", "未授权");
    hint.textContent =
      "无法访问麦克风：请点击浏览器地址栏的权限图标重新允许后刷新页面；也可跳过检测直接开始。";
  }
}

/* ---------------- 环境检测（亮度 / 噪音 / 人脸在框 / 多人） ---------------- */

const ENV_BRIGHTNESS_INTERVAL = 1500;
const ENV_NOISE_INTERVAL = 500;
const ENV_FACE_INTERVAL = 2000;
const ENV_NOISE_THRESHOLD = 45;
const ENV_NOISE_SUSTAIN_MS = 3000;
const FACE_CENTER_RATIO = 0.6;
const FACE_UNSUPPORTED_TEXT =
  "当前浏览器不支持人脸检测（已跳过），已降级为「亮度 + 噪音」两项检测。";

const envCheckState = {
  refs: null,
  disabled: false,
  timers: [],
  canvas: null,
  context: null,
  noiseBuffer: null,
  noiseHighSince: null,
  faceBusy: false,
  faceSupported: typeof window !== "undefined" && "FaceDetector" in window,
  faceDetector: null,
  brightness: { status: "pending", message: "" },
  noise: { status: "pending", message: "" },
  face: { status: "pending", message: "" },
  multi: { status: "pending", message: "" },
};

function updateEnvSummary() {
  const refs = envCheckState.refs;
  const summaryEl = refs && refs.summary;
  if (!summaryEl) {
    return;
  }
  if (envCheckState.disabled) {
    summaryEl.className = "alert alert-info env-summary";
    summaryEl.textContent = "已关闭音视频采集，环境检测已跳过。";
    return;
  }
  // 人脸检测不支持或摄像头不可用时，降级为「亮度 + 噪音」两项。
  const faceKeys =
    envCheckState.faceSupported && checkState.camera.status !== "fail"
      ? ["face", "multi"]
      : [];
  const keys = ["brightness", "noise", ...faceKeys];
  const total = keys.length;
  const passed = keys.filter((key) => envCheckState[key].status === "ok").length;
  const pending = keys.some((key) => envCheckState[key].status === "pending");
  const issues = keys
    .filter((key) => ["warn", "fail"].includes(envCheckState[key].status))
    .map((key) => envCheckState[key].message)
    .filter(Boolean);
  const skipNote = envCheckState.faceSupported ? "" : FACE_UNSUPPORTED_TEXT;

  if (pending) {
    summaryEl.className = "alert alert-info env-summary";
    summaryEl.textContent = `环境检测进行中，已通过 ${passed}/${total} 项…`;
    return;
  }
  if (!issues.length && keys.some((key) => envCheckState[key].status === "na")) {
    summaryEl.className = "alert alert-info env-summary";
    summaryEl.textContent = `环境检测完成，通过 ${passed}/${total} 项（部分项目已跳过）。${skipNote}`;
    return;
  }
  if (!issues.length) {
    summaryEl.className = "alert alert-success env-summary";
    summaryEl.textContent = `环境检测全部通过（${passed}/${total} 项）。${skipNote}`;
    return;
  }
  summaryEl.className = "alert alert-warning env-summary";
  summaryEl.innerHTML = [esc(`环境检测通过 ${passed}/${total} 项。`), esc(issues.join(" ")), esc(skipNote)]
    .filter(Boolean)
    .join("<br>");
}

function setEnvStatus(key, status, label, message) {
  if (!envCheckState.refs) {
    return;
  }
  envCheckState[key] = { status, message: message || "" };
  const badge = envCheckState.refs[`${key}Badge`];
  if (badge) {
    setBadge(badge, status, label);
  }
  const hint = envCheckState.refs[`${key}Hint`];
  if (hint && message) {
    hint.textContent = message;
  }
  updateEnvSummary();
}

function ensureEnvCanvas() {
  if (!envCheckState.canvas) {
    envCheckState.canvas = document.createElement("canvas");
    envCheckState.canvas.width = 200;
    envCheckState.canvas.height = 150;
  }
  if (!envCheckState.context) {
    envCheckState.context = envCheckState.canvas.getContext("2d", {
      willReadFrequently: true,
    });
  }
  return envCheckState.context;
}

function tickBrightness() {
  if (prepareState.disposed || !envCheckState.refs) {
    return;
  }
  const { video, brightnessFill, brightnessValue } = envCheckState.refs;
  if (!video || video.readyState < 2 || !video.videoWidth) {
    if (checkState.camera.status === "fail") {
      setEnvStatus("brightness", "fail", "不可用", "无法检测光线：摄像头未授权或不可用。");
    } else if (checkState.camera.status === "pending") {
      setEnvStatus("brightness", "pending", "等待画面", "正在等待摄像头画面…");
    } else if (video && !video.classList.contains("hidden")) {
      setEnvStatus("brightness", "pending", "等待画面", "正在等待摄像头画面…");
    } else {
      setEnvStatus("brightness", "na", "跳过", "未启用摄像头，无法检测光线亮度。");
    }
    return;
  }
  const context = ensureEnvCanvas();
  let average = null;
  if (context) {
    try {
      context.drawImage(video, 0, 0, 200, 150);
      const data = context.getImageData(0, 0, 200, 150).data;
      let sum = 0;
      for (let i = 0; i < data.length; i += 4) {
        sum += data[i] * 0.299 + data[i + 1] * 0.587 + data[i + 2] * 0.114;
      }
      average = sum / (data.length / 4);
    } catch (_error) {
      average = null;
    }
  }
  if (average === null) {
    setEnvStatus("brightness", "na", "跳过", "无法读取摄像头画面，已跳过光线检测。");
    return;
  }
  const value = Math.round(average);
  if (brightnessValue) {
    brightnessValue.textContent = `亮度 ${value}/255`;
  }
  if (brightnessFill) {
    brightnessFill.style.width = `${Math.round((value / 255) * 100)}%`;
    brightnessFill.className =
      value < 40
        ? "volume-fill env-fill-fail"
        : value <= 90
          ? "volume-fill env-fill-warn"
          : "volume-fill";
  }
  if (value > 90) {
    setEnvStatus("brightness", "ok", "正常", `当前亮度 ${value}/255，光线充足。`);
  } else if (value >= 40) {
    setEnvStatus("brightness", "warn", "偏暗", "光线偏暗，建议靠近光源或打开补光。");
  } else {
    setEnvStatus("brightness", "fail", "过暗", "光线过暗，请打开灯光或靠近光源后重新检测。");
  }
}

function readNoiseLevel() {
  const analyser = prepareState.analyser;
  if (!analyser) {
    return null;
  }
  if (!envCheckState.noiseBuffer || envCheckState.noiseBuffer.length !== analyser.fftSize) {
    envCheckState.noiseBuffer = new Uint8Array(analyser.fftSize);
  }
  analyser.getByteTimeDomainData(envCheckState.noiseBuffer);
  let sum = 0;
  for (let i = 0; i < envCheckState.noiseBuffer.length; i += 1) {
    const value = (envCheckState.noiseBuffer[i] - 128) / 128;
    sum += value * value;
  }
  const rms = Math.sqrt(sum / envCheckState.noiseBuffer.length);
  return Math.min(100, Math.round(rms * 400));
}

function tickNoise() {
  if (prepareState.disposed || !envCheckState.refs) {
    return;
  }
  const { noiseFill, noiseValue } = envCheckState.refs;
  const level = readNoiseLevel();
  if (level === null) {
    envCheckState.noiseHighSince = null;
    if (checkState.mic.status === "fail") {
      setEnvStatus("noise", "fail", "不可用", "无法检测环境噪音：麦克风未授权。");
    } else if (checkState.mic.status === "ok" && !prepareState.analyser) {
      setEnvStatus("noise", "na", "跳过", "音量采样不可用，已跳过噪音检测。");
    } else {
      setEnvStatus("noise", "pending", "等待麦克风", "正在等待麦克风数据…");
    }
    return;
  }
  if (noiseValue) {
    noiseValue.textContent = `音量 ${level}/100`;
  }
  if (noiseFill) {
    noiseFill.style.width = `${level}%`;
    noiseFill.className =
      level >= ENV_NOISE_THRESHOLD ? "volume-fill env-fill-warn" : "volume-fill";
  }
  if (level < ENV_NOISE_THRESHOLD) {
    envCheckState.noiseHighSince = null;
    setEnvStatus("noise", "ok", "安静", "环境噪音正常，适合作答。");
    return;
  }
  const now = Date.now();
  if (envCheckState.noiseHighSince === null) {
    envCheckState.noiseHighSince = now;
  }
  if (now - envCheckState.noiseHighSince >= ENV_NOISE_SUSTAIN_MS) {
    setEnvStatus("noise", "warn", "较吵", "环境较吵，建议安静环境后重新检测。");
  } else {
    setEnvStatus("noise", "pending", "噪音偏高", "检测到噪音偏高，持续 3 秒将提示。");
  }
}

async function tickFace() {
  if (prepareState.disposed || !envCheckState.refs) {
    return;
  }
  if (!envCheckState.faceSupported) {
    setEnvStatus("face", "na", "已跳过", FACE_UNSUPPORTED_TEXT);
    setEnvStatus("multi", "na", "已跳过", FACE_UNSUPPORTED_TEXT);
    return;
  }
  if (envCheckState.faceBusy) {
    return;
  }
  const { video } = envCheckState.refs;
  if (!video || video.readyState < 2 || !video.videoWidth) {
    if (checkState.camera.status === "fail") {
      setEnvStatus("face", "na", "跳过", "摄像头未授权，无法进行人脸检测。");
      setEnvStatus("multi", "na", "跳过", "摄像头未授权，无法进行多人检测。");
    } else {
      setEnvStatus("face", "pending", "等待画面", "正在等待摄像头画面…");
      setEnvStatus("multi", "pending", "等待画面", "正在等待摄像头画面…");
    }
    return;
  }
  envCheckState.faceBusy = true;
  let faces = null;
  try {
    if (!envCheckState.faceDetector) {
      envCheckState.faceDetector = new window.FaceDetector({
        fastMode: true,
        maxDetectedFaces: 5,
      });
    }
    faces = await envCheckState.faceDetector.detect(video);
  } catch (_error) {
    envCheckState.faceSupported = false;
    envCheckState.faceDetector = null;
  } finally {
    envCheckState.faceBusy = false;
  }
  if (prepareState.disposed || !envCheckState.refs) {
    return;
  }
  if (!envCheckState.faceSupported || !Array.isArray(faces)) {
    setEnvStatus("face", "na", "已跳过", FACE_UNSUPPORTED_TEXT);
    setEnvStatus("multi", "na", "已跳过", FACE_UNSUPPORTED_TEXT);
    return;
  }
  const count = faces.length;
  if (count === 0) {
    setEnvStatus("face", "fail", "未检测到", "未检测到人脸，请正对摄像头。");
  } else if (count > 1) {
    setEnvStatus("face", "ok", "检测到", `检测到 ${count} 张人脸。`);
  } else {
    const box = faces[0] && faces[0].boundingBox;
    const width = video.videoWidth || video.clientWidth || 0;
    const height = video.videoHeight || video.clientHeight || 0;
    const marginX = width * ((1 - FACE_CENTER_RATIO) / 2);
    const marginY = height * ((1 - FACE_CENTER_RATIO) / 2);
    const centerX = box ? box.x + box.width / 2 : 0;
    const centerY = box ? box.y + box.height / 2 : 0;
    const centered =
      width > 0 &&
      height > 0 &&
      centerX >= marginX &&
      centerX <= width - marginX &&
      centerY >= marginY &&
      centerY <= height - marginY;
    if (centered) {
      setEnvStatus("face", "ok", "在框", "人脸位于画面中央，构图良好。");
    } else {
      setEnvStatus("face", "warn", "偏离中心", "请将人脸移到画面中央的 60% 区域内。");
    }
  }
  if (count > 1) {
    setEnvStatus("multi", "warn", "多人", "画面中有多人，请注意隐私。");
  } else {
    setEnvStatus(
      "multi",
      "ok",
      "单人",
      count === 0 ? "未检测到多人入镜。" : "画面中仅 1 人，符合要求。",
    );
  }
}

function stopEnvironmentCheck() {
  envCheckState.timers.forEach((timer) => clearInterval(timer));
  envCheckState.timers = [];
  envCheckState.refs = null;
  envCheckState.noiseHighSince = null;
  envCheckState.faceBusy = false;
  envCheckState.faceDetector = null;
  envCheckState.canvas = null;
  envCheckState.context = null;
  envCheckState.noiseBuffer = null;
}

function startEnvironmentCheck(refs, enabled) {
  stopEnvironmentCheck();
  envCheckState.refs = refs;
  envCheckState.disabled = !enabled;
  envCheckState.faceSupported =
    typeof window !== "undefined" && "FaceDetector" in window;
  envCheckState.faceDetector = null;
  envCheckState.brightness = { status: "pending", message: "" };
  envCheckState.noise = { status: "pending", message: "" };
  envCheckState.face = { status: "pending", message: "" };
  envCheckState.multi = { status: "pending", message: "" };

  if (!enabled) {
    ["brightness", "noise", "face", "multi"].forEach((key) => {
      const badge = refs[`${key}Badge`];
      if (badge) {
        setBadge(badge, "na", "已关闭");
      }
      const hint = refs[`${key}Hint`];
      if (hint) {
        hint.textContent = "已关闭音视频采集，已跳过环境检测。";
      }
    });
    updateEnvSummary();
    return;
  }

  tickBrightness();
  tickNoise();
  tickFace();
  envCheckState.timers.push(setInterval(tickBrightness, ENV_BRIGHTNESS_INTERVAL));
  envCheckState.timers.push(setInterval(tickNoise, ENV_NOISE_INTERVAL));
  if (envCheckState.faceSupported) {
    envCheckState.timers.push(setInterval(tickFace, ENV_FACE_INTERVAL));
  }
}

/* ---------------- 网络测速（下载已知大小资源估算下行带宽，不阻断开始面试） ---------------- */

const SPEED_TEST_URL = "/icons/icon-512.png";
const SPEED_TEST_ROUNDS = 6;
const SPEED_TEST_MAX_MS = 5000;
const SPEED_TEST_GOOD_KBPS = 200;

function formatBandwidth(kbps) {
  if (kbps >= 1000) {
    return `${(kbps / 1000).toFixed(1)} Mbps`;
  }
  return `${kbps} kbps`;
}

async function runSpeedTest(refs) {
  const { badge, value, hint, button } = refs;
  if (button) {
    button.disabled = true;
  }
  setBadge(badge, "pending", "测速中");
  if (value) {
    value.textContent = "测速中…";
  }
  if (hint) {
    hint.textContent = "正在下载测试资源评估下行带宽，测速结果不影响开始面试。";
  }
  let totalBytes = 0;
  const startedAt = performance.now();
  try {
    for (let round = 0; round < SPEED_TEST_ROUNDS; round += 1) {
      const response = await fetch(`${SPEED_TEST_URL}?t=${Date.now()}-${round}`, {
        cache: "no-store",
      });
      if (!response.ok) {
        throw new Error("speed test request failed");
      }
      const buffer = await response.arrayBuffer();
      totalBytes += buffer.byteLength;
      if (performance.now() - startedAt >= SPEED_TEST_MAX_MS) {
        break;
      }
    }
    const elapsedMs = performance.now() - startedAt;
    if (!totalBytes || elapsedMs <= 0) {
      throw new Error("speed test no data");
    }
    const kbps = Math.round((totalBytes * 8) / (elapsedMs / 1000) / 1000);
    if (prepareState.disposed) {
      return;
    }
    if (value) {
      value.textContent = `带宽 ${formatBandwidth(kbps)}`;
    }
    if (kbps >= SPEED_TEST_GOOD_KBPS) {
      setBadge(badge, "ok", "良好");
      if (hint) {
        hint.textContent = `下行带宽约 ${formatBandwidth(kbps)}，网络状态良好。`;
      }
    } else {
      setBadge(badge, "warn", "弱网");
      if (hint) {
        hint.textContent = `下行带宽约 ${formatBandwidth(kbps)}，当前为弱网环境，建议切换网络或降低画质。`;
      }
    }
  } catch (_error) {
    if (prepareState.disposed) {
      return;
    }
    setBadge(badge, "na", "测速失败");
    if (value) {
      value.textContent = "—";
    }
    if (hint) {
      hint.textContent = "测速失败，可继续面试。";
    }
  } finally {
    if (button && !prepareState.disposed) {
      button.disabled = false;
    }
  }
}

/* ---------------- 扬声器试听（SpeechSynthesis） ---------------- */

function bindSpeakerTest(button, badge, hint) {
  if (!speechSupported) {
    setBadge(badge, "na", "不支持");
    button.disabled = true;
    hint.textContent = "当前浏览器不支持语音播报，面试中题目将以纯文字显示。";
    return;
  }
  button.addEventListener("click", () => {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance("扬声器试听：您好，欢迎参加模拟面试");
    utterance.lang = "zh-CN";
    window.speechSynthesis.speak(utterance);
    setBadge(badge, "ok", "正常");
    hint.textContent = "正在播报试听语音，请确认可以听到声音；音量可在系统设置中调节。";
  });
}

/* ---------------- 试录 10 秒（本地回放，不上传） ---------------- */

function startTrialRecording(button, countdownEl, playbackEl, hintEl) {
  if (!recorderSupported) {
    hintEl.textContent = "当前浏览器不支持视频录制，无法试录；不影响开始面试。";
    return;
  }
  const tracks = [];
  prepareState.streams.forEach((stream) => {
    stream.getVideoTracks().forEach((track) => tracks.push(track));
  });
  prepareState.streams.forEach((stream) => {
    stream.getAudioTracks().forEach((track) => tracks.push(track));
  });
  if (!tracks.length) {
    hintEl.textContent = "请先允许摄像头或麦克风权限，再进行试录。";
    return;
  }
  stopTrialRecording();
  // 每次重录前释放上一段本地录像的引用。
  if (prepareState.recordUrl) {
    URL.revokeObjectURL(prepareState.recordUrl);
    prepareState.recordUrl = null;
  }
  playbackEl.removeAttribute("src");
  playbackEl.classList.add("hidden");
  prepareState.chunks = [];
  try {
    const recorder = new MediaRecorder(new MediaStream(tracks));
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size) {
        prepareState.chunks.push(event.data);
      }
    };
    recorder.onstop = () => {
      prepareState.recorder = null;
      if (prepareState.disposed || !prepareState.chunks.length) {
        prepareState.chunks = [];
        return;
      }
      const blob = new Blob(prepareState.chunks, {
        type: recorder.mimeType || "video/webm",
      });
      prepareState.chunks = [];
      prepareState.recordUrl = URL.createObjectURL(blob);
      playbackEl.src = prepareState.recordUrl;
      playbackEl.classList.remove("hidden");
      button.textContent = "重新试录";
      hintEl.textContent = "试录完成，可回放检查画面与声音；试录仅本地回放，不会上传或进入报告。";
    };
    recorder.start();
    prepareState.recorder = recorder;
    button.disabled = true;
    hintEl.textContent = "正在试录 10 秒…请正常说话、调整坐姿与光线。";
    let remaining = 10;
    countdownEl.classList.remove("hidden");
    countdownEl.textContent = `试录中 · 剩余 ${remaining} 秒`;
    prepareState.countdownTimer = setInterval(() => {
      remaining -= 1;
      if (remaining <= 0) {
        stopTrialRecording();
        countdownEl.classList.add("hidden");
        button.disabled = false;
        return;
      }
      countdownEl.textContent = `试录中 · 剩余 ${remaining} 秒`;
    }, 1000);
  } catch (_error) {
    button.disabled = false;
    hintEl.textContent = "试录启动失败，请重试；不影响开始面试。";
  }
}

/* ---------------- 检测汇总提示 ---------------- */

function updateSummary(summaryEl, warningEl, isPractice) {
  if (!summaryEl) {
    return;
  }
  const failing = [];
  if (checkState.camera.status === "fail") {
    failing.push(checkState.camera.message);
  }
  if (checkState.mic.status === "fail") {
    failing.push(checkState.mic.message);
  }
  if (!speechSupported) {
    failing.push("扬声器播报不可用");
  }
  const missingCaps = BROWSER_CAPS.filter((cap) => !cap.ok).map((cap) => cap.label);
  const pending =
    checkState.camera.status === "pending" || checkState.mic.status === "pending";

  if (!failing.length && !missingCaps.length && !pending) {
    summaryEl.className = "alert alert-success";
    summaryEl.textContent = "设备检测全部通过，可以开始面试。";
  } else if (pending && !failing.length) {
    summaryEl.className = "alert alert-info";
    summaryEl.textContent = "正在检测摄像头与麦克风，请留意浏览器权限弹窗…";
  } else {
    const lines = [];
    if (failing.length) {
      lines.push(`未通过：${failing.join("、")}。请允许权限后刷新重试，或直接跳过检测开始。`);
    }
    if (missingCaps.length) {
      lines.push(`以下浏览器能力不支持（不影响开始）：${missingCaps.join("、")}。`);
    }
    if (isPractice) {
      lines.push("练习模式不强制检测，可直接开始。");
    }
    summaryEl.className = "alert alert-warning";
    summaryEl.innerHTML = lines.map((line) => esc(line)).join("<br>");
  }

  if (warningEl) {
    warningEl.classList.toggle("hidden", !(failing.length && !isPractice));
  }
}

/* ---------------- 页面渲染 ---------------- */

function renderNotFound(container, id, message) {
  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>面试前准备</h1>
          <p class="page-sub">无法进入本次面试的准备页。</p>
        </div>
      </div>
      <div id="prep-notice" class="alert hidden" role="alert"></div>
      <div class="card">
        <div class="actions">
          <a class="btn btn-primary" href="#/report/${esc(id)}">去查看报告</a>
          <a class="btn btn-secondary" href="#/upload">去新建面试</a>
        </div>
      </div>
    </section>
  `;
  setNotice(container.querySelector("#prep-notice"), message);
}

function paint(container, id, data) {
  checkState.camera = { status: "pending", message: "" };
  checkState.mic = { status: "pending", message: "" };

  const blueprint = data.blueprint || {};
  const settings = blueprint.settings || data.settings || {};
  const questions = Array.isArray(data.questions) ? data.questions : [];
  const questionCount = Number(blueprint.question_count) || questions.length || 0;
  const prepSeconds = Number(settings.prep_seconds ?? blueprint.prep_seconds ?? 30) || 30;
  const answerSeconds =
    Number(settings.answer_seconds ?? blueprint.answer_seconds ?? 180) || 180;
  const followupSeconds =
    Number(settings.followup_seconds ?? blueprint.followup_seconds ?? 90) || 90;
  const estimatedMinutes = Math.max(
    1,
    Math.round(((prepSeconds + answerSeconds + followupSeconds) * questionCount) / 60),
  );
  const scoringDimensions = Array.isArray(blueprint.scoring_dimensions)
    ? blueprint.scoring_dimensions
    : [];
  const modeLabel = blueprint.mode_label || data.mode_label || "模拟面试";
  const isPractice = (blueprint.mode || data.mode) === "practice";
  const mediaAllowed = getConsent().media;

  const dimensionTags = scoringDimensions.length
    ? scoringDimensions
        .map(
          (item) =>
            `<span class="tag tag-neutral">${esc(
              DIMENSION_NAMES[item.key] || item.label || item.key,
            )}</span>`,
        )
        .join("")
    : '<span class="muted">暂无</span>';

  const capsMarkup = BROWSER_CAPS.map(
    (cap) => `
      <li class="cap-item">
        <span class="cap-label">${esc(cap.label)}</span>
        ${
          cap.ok
            ? '<span class="status-badge status-ok">支持</span>'
            : `<span class="status-badge status-na">不支持</span><span class="cap-desc">${esc(cap.desc)}</span>`
        }
      </li>`,
  ).join("");

  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>面试前准备</h1>
          <p class="page-sub">检测设备、试听试录后再开始；所有检测仅在本机运行，不会上传或进入报告。</p>
        </div>
      </div>

      <div id="prep-notice" class="alert hidden" role="alert"></div>
      <div id="prep-consent-note" class="alert alert-info hidden" role="status"></div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">本次面试信息</h2>
            <p class="muted">确认题量、时长与评分维度，做到心中有数。</p>
          </div>
          <span class="badge badge-neutral">${esc(modeLabel)}</span>
        </div>
        <dl class="info-grid">
          <div class="info-item">
            <dt class="info-label">岗位</dt>
            <dd class="info-value">${esc(data.job_title || "未填写岗位")}</dd>
          </div>
          <div class="info-item">
            <dt class="info-label">模式</dt>
            <dd class="info-value">${esc(modeLabel)}</dd>
          </div>
          <div class="info-item">
            <dt class="info-label">题量</dt>
            <dd class="info-value">${esc(questionCount)} 题</dd>
          </div>
          <div class="info-item">
            <dt class="info-label">预计时长</dt>
            <dd class="info-value">约 ${esc(estimatedMinutes)} 分钟</dd>
          </div>
        </dl>
        <div class="section">
          <p class="section-title">评分维度</p>
          <div class="tag-list">${dimensionTags}</div>
        </div>
        <div class="section">
          <p class="section-title">面试须知</p>
          <ul class="notice-list">
            ${NOTICE_SUMMARY.map((item) => `<li>${esc(item)}</li>`).join("")}
          </ul>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">设备检测</h2>
            <p class="muted">摄像头、麦克风与试录仅在本机运行，不会上传或进入报告。</p>
          </div>
        </div>
        <div class="device-grid">
          <div class="device-item">
            <div class="device-item-head">
              <span class="device-name">摄像头</span>
              <span id="prep-camera-badge" class="status-badge status-pending">检测中</span>
            </div>
            <video id="prep-camera-video" class="prep-camera-preview hidden" autoplay playsinline muted></video>
            <p class="device-hint" id="prep-camera-hint">正在请求摄像头权限…</p>
          </div>
          <div class="device-item">
            <div class="device-item-head">
              <span class="device-name">麦克风</span>
              <span id="prep-mic-badge" class="status-badge status-pending">检测中</span>
            </div>
            <div class="volume-track" id="prep-mic-track">
              <div class="volume-fill" id="prep-mic-fill"></div>
            </div>
            <p class="device-hint" id="prep-mic-hint">正在请求麦克风权限…</p>
          </div>
          <div class="device-item">
            <div class="device-item-head">
              <span class="device-name">扬声器</span>
              <span id="prep-speaker-badge" class="status-badge status-na">待测试</span>
            </div>
            <div class="actions">
              <button id="prep-speaker-btn" type="button" class="btn btn-secondary btn-small">扬声器试听</button>
            </div>
            <p class="device-hint" id="prep-speaker-hint">点击按钮试听系统语音播报。</p>
          </div>
          <div class="device-item device-item-wide">
            <div class="device-item-head">
              <span class="device-name">浏览器能力</span>
            </div>
            <ul class="cap-list">
              ${capsMarkup}
            </ul>
          </div>
        </div>
      </div>

      <div class="card" id="prep-env-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">环境检测</h2>
            <p class="muted">检测光线亮度、环境噪音、人脸是否在框与是否多人入镜；全部在本机完成。</p>
          </div>
          <button id="prep-env-retry" type="button" class="btn btn-secondary btn-small">重新检测</button>
        </div>
        <div class="device-grid">
          <div class="device-item">
            <div class="device-item-head">
              <span class="device-name">光线亮度</span>
              <span id="prep-env-brightness-badge" class="status-badge status-pending">检测中</span>
            </div>
            <div class="env-meter">
              <div class="volume-track"><div id="prep-env-brightness-fill" class="volume-fill"></div></div>
              <span id="prep-env-brightness-value" class="env-value">—</span>
            </div>
            <p class="device-hint" id="prep-env-brightness-hint">正在等待摄像头画面…</p>
          </div>
          <div class="device-item">
            <div class="device-item-head">
              <span class="device-name">环境噪音</span>
              <span id="prep-env-noise-badge" class="status-badge status-pending">检测中</span>
            </div>
            <div class="env-meter">
              <div class="volume-track"><div id="prep-env-noise-fill" class="volume-fill"></div></div>
              <span id="prep-env-noise-value" class="env-value">—</span>
            </div>
            <p class="device-hint" id="prep-env-noise-hint">正在等待麦克风数据…</p>
          </div>
          <div class="device-item">
            <div class="device-item-head">
              <span class="device-name">人脸在框</span>
              <span id="prep-env-face-badge" class="status-badge status-pending">检测中</span>
            </div>
            <p class="device-hint" id="prep-env-face-hint">正在等待摄像头画面…</p>
          </div>
          <div class="device-item">
            <div class="device-item-head">
              <span class="device-name">多人入镜</span>
              <span id="prep-env-multi-badge" class="status-badge status-pending">检测中</span>
            </div>
            <p class="device-hint" id="prep-env-multi-hint">正在等待摄像头画面…</p>
          </div>
          <div class="device-item">
            <div class="device-item-head">
              <span class="device-name">网络测速</span>
              <span id="prep-net-badge" class="status-badge status-pending">待测速</span>
            </div>
            <div class="env-meter">
              <span id="prep-net-value" class="env-value">—</span>
            </div>
            <div class="actions">
              <button id="prep-net-btn" type="button" class="btn btn-secondary btn-small">开始测速</button>
            </div>
            <p class="device-hint" id="prep-net-hint">测速用于评估网络质量，不影响开始面试。</p>
          </div>
        </div>
        <div id="prep-env-summary" class="alert alert-info env-summary" role="status">环境检测进行中…</div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">试录 10 秒</h2>
            <p class="muted">录制 10 秒本地回放，检查画面与声音是否正常。</p>
          </div>
          <span class="timer-chip hidden" id="prep-record-countdown">试录中</span>
        </div>
        <div class="actions">
          <button id="prep-record-btn" type="button" class="btn btn-secondary">开始 10 秒试录</button>
        </div>
        <video id="prep-record-playback" class="prep-playback hidden" controls></video>
        <p class="device-hint" id="prep-record-hint">试录仅本地回放，不会上传或进入报告。</p>
      </div>

      <div id="prep-summary" class="alert alert-info" role="status"></div>

      <div class="card prepare-actions-card">
        <p class="prep-start-warning hidden" id="prep-start-warning">
          当前存在未通过的检测项，强烈建议先修复设备或授权权限；确认设备可用仍可点击「开始面试」。
        </p>
        <div class="actions">
          <button id="prep-start-btn" type="button" class="btn btn-primary">开始面试</button>
          <button id="prep-skip-btn" type="button" class="btn btn-secondary">跳过检测直接开始</button>
          <a class="btn btn-ghost" href="#/history">返回历史记录</a>
        </div>
      </div>
    </section>
  `;

  const video = container.querySelector("#prep-camera-video");
  const cameraBadge = container.querySelector("#prep-camera-badge");
  const cameraHint = container.querySelector("#prep-camera-hint");
  const micBadge = container.querySelector("#prep-mic-badge");
  const micHint = container.querySelector("#prep-mic-hint");
  const micFill = container.querySelector("#prep-mic-fill");
  const summaryEl = container.querySelector("#prep-summary");
  const warningEl = container.querySelector("#prep-start-warning");
  const consentNote = container.querySelector("#prep-consent-note");

  const refreshSummary = () => updateSummary(summaryEl, warningEl, isPractice);
  refreshSummary();

  if (mediaAllowed) {
    detectCamera(video, cameraBadge, cameraHint).then(refreshSummary);
    detectMic(micBadge, micHint, micFill).then(refreshSummary);
  } else {
    checkState.camera = { status: "na", message: "" };
    checkState.mic = { status: "na", message: "" };
    video.classList.add("hidden");
    setBadge(cameraBadge, "na", "已关闭");
    setBadge(micBadge, "na", "已关闭");
    cameraHint.textContent = "已关闭音视频采集，当前为纯文本作答模式。";
    micHint.textContent = "已关闭音视频采集，面试中可直接键盘输入回答。";
    setNotice(
      consentNote,
      "已关闭音视频采集，当前为纯文本作答模式。可在「个人中心 → 授权管理」重新开启。",
      "info",
    );
    summaryEl.className = "alert alert-info";
    summaryEl.textContent = "已关闭音视频采集，当前为纯文本作答模式，可直接开始面试。";
  }

  const envRefs = {
    video,
    summary: container.querySelector("#prep-env-summary"),
    brightnessBadge: container.querySelector("#prep-env-brightness-badge"),
    brightnessFill: container.querySelector("#prep-env-brightness-fill"),
    brightnessValue: container.querySelector("#prep-env-brightness-value"),
    brightnessHint: container.querySelector("#prep-env-brightness-hint"),
    noiseBadge: container.querySelector("#prep-env-noise-badge"),
    noiseFill: container.querySelector("#prep-env-noise-fill"),
    noiseValue: container.querySelector("#prep-env-noise-value"),
    noiseHint: container.querySelector("#prep-env-noise-hint"),
    faceBadge: container.querySelector("#prep-env-face-badge"),
    faceHint: container.querySelector("#prep-env-face-hint"),
    multiBadge: container.querySelector("#prep-env-multi-badge"),
    multiHint: container.querySelector("#prep-env-multi-hint"),
  };
  startEnvironmentCheck(envRefs, mediaAllowed);
  container
    .querySelector("#prep-env-retry")
    .addEventListener("click", () => startEnvironmentCheck(envRefs, mediaAllowed));

  const netRefs = {
    badge: container.querySelector("#prep-net-badge"),
    value: container.querySelector("#prep-net-value"),
    hint: container.querySelector("#prep-net-hint"),
    button: container.querySelector("#prep-net-btn"),
  };
  netRefs.button.addEventListener("click", () => runSpeedTest(netRefs));
  // 进入页面时自动测一次，结果不阻断开始面试。
  runSpeedTest(netRefs);

  bindSpeakerTest(
    container.querySelector("#prep-speaker-btn"),
    container.querySelector("#prep-speaker-badge"),
    container.querySelector("#prep-speaker-hint"),
  );

  const recordButton = container.querySelector("#prep-record-btn");
  if (mediaAllowed) {
    recordButton.addEventListener("click", () => {
      startTrialRecording(
        recordButton,
        container.querySelector("#prep-record-countdown"),
        container.querySelector("#prep-record-playback"),
        container.querySelector("#prep-record-hint"),
      );
    });
  } else {
    recordButton.disabled = true;
    container.querySelector("#prep-record-hint").textContent =
      "已关闭音视频采集，无法试录；开始面试后可直接键盘输入回答。";
  }

  const goInterview = () => {
    releasePrepareMedia();
    navigate(`#/interview/${id}`);
  };
  container.querySelector("#prep-start-btn").addEventListener("click", goInterview);
  container.querySelector("#prep-skip-btn").addEventListener("click", goInterview);
}

export async function render(container, params = {}) {
  const id = params.id;
  // 进入准备页前先确认隐私政策 / 音视频采集 / AI 评估三项授权。
  const consented = await ensureConsents();
  if (!consented) {
    if (window.history.length > 1) {
      window.history.back();
    } else {
      navigate("#/home");
    }
    return;
  }
  // 离开准备页（hash 变化）时停止并释放摄像头 / 麦克风 / 试录等本地资源。
  window.addEventListener("hashchange", releasePrepareMedia, { once: true });
  releasePrepareMedia();
  prepareState.disposed = false;

  if (!id) {
    renderNotFound(container, "", "缺少面试编号，无法进入准备页。");
    return;
  }

  let data;
  try {
    data = await getInterview(id);
  } catch (error) {
    renderNotFound(container, id, error.message || "面试加载失败");
    return;
  }

  if (data.status === "finished") {
    renderNotFound(container, id, "该面试已结束，无法再次进入准备页，请前往报告页查看结果。");
    return;
  }

  paint(container, id, data);
}
