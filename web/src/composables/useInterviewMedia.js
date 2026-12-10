/**
 * 面试相关的本机媒体能力：摄像头预览、逐题录像（本地 IndexedDB + 服务端各存一份）、
 * 语音播报、语音识别、画面亮度/动作/无人检测、环境事件记录。
 *
 * 这份逻辑原生版在 prepare.js / interview.js 里各写了一份，这里合并成一个组合式函数，
 * 行为与原生保持一致：录像在 onstop 里落库并 fire-and-forget 上传，失败只警告一次。
 */
import { ref } from "vue";
import { getConsent } from "@/api/token.js";
import { MAX_RECORDING_SIZE, saveRecording } from "@/utils/recordings.js";
import { uploadRecording } from "@/api/index.js";
import { loadTtsStatus, synthesizeSpeech } from "@/api/tts.js";
import {
  applyPreferredSpeaker,
  getMicStream,
  getPreferredSpeakerId,
} from "@/utils/audioDevices.js";
import {
  cleanSpeechText,
  loadVoices,
  resolveVoice,
  speakWithBrowser,
  speechSupported,
  splitSpeechText,
  stopBrowserSpeech,
} from "@/utils/speech.js";

export { speechSupported };
export const SpeechRecognitionCtor =
  typeof window !== "undefined"
    ? window.SpeechRecognition || window.webkitSpeechRecognition
    : null;
export const recognitionSupported = Boolean(SpeechRecognitionCtor);
export const cameraSupported =
  typeof navigator !== "undefined" &&
  Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

export const CAMERA_LOST_TEXT =
  "摄像头信号中断：重新插上设备后再开一次；之前题目的录像不受影响。";

// 语音转写的常见识别错误纠正表：点击提示即可把误识别词替换成正确写法。
const TERM_FIXES = [
  { from: "缓村", to: "缓存" },
  { from: "缩引", to: "索引" },
  { from: "数据裤", to: "数据库" },
  { from: "算发", to: "算法" },
  { from: "代马", to: "代码" },
  { from: "复载均衡", to: "负载均衡" },
  { from: "并法", to: "并发" },
  { from: "分布试", to: "分布式" },
];
// 口头语检测：累计出现 3 次以上时提示精简。
const FILLER_WORDS = ["嗯", "呃", "啊", "那个", "就是说"];
// 相邻重复片段，如「然后然后」「我们我们」。
const REPEAT_PATTERN = /([\u4e00-\u9fa5]{2,4})\1+/g;

// 静音自动结束：识别到说话结束后再等 1.2 秒，确认没有继续说话再停止收音。
const SILENCE_STOP_MS = 1200;
// 播报打断：麦克风音量连续 3 帧超过阈值，判定用户开始说话。
const BARGE_RMS_THRESHOLD = 0.035;
const BARGE_HIT_FRAMES = 3;
const BARGE_GRACE_MS = 600;

const RECORDING_MIME_CANDIDATES = [
  "video/webm;codecs=vp8,opus",
  "video/webm",
  "video/mp4",
];

export function pickRecordingMime() {
  if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) {
    return "";
  }
  return RECORDING_MIME_CANDIDATES.find((mime) => MediaRecorder.isTypeSupported(mime)) || "";
}

export function describeMediaError(error) {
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

export function cameraHintText(recordOn) {
  return recordOn
    ? "画面正常 · 正在录制，本题结束后上传服务器保存，按留存策略到期后自动清理。"
    : "画面正常 · 仅本地预览，不上传、不录制。";
}

export function useInterviewMedia(options = {}) {
  // 视图层提供的回调：警告提示与无人画面事件（面试页用于 finish 上报）。
  const onNotice = options.onNotice || (() => {});
  const onFaceMissing = options.onFaceMissing || (() => {});
  const onBargeIn = typeof options.onBargeIn === "function" ? options.onBargeIn : null;

  // 原生对象（stream / recorder / recognition）不放进响应式，避免被代理后行为异常。
  const internal = {
    speechOn: false,
    rate: 1,
    pitch: 1,
    voice: "female_warm",
    spokenKey: null,
    recognizing: false,
    recognition: null,
    cameraOn: false,
    cameraStarting: false,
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
    speakerWarned: false,
    // 实时转写：当前回答框、最终文本缓存与输入监听
    transcriptTarget: null,
    transcriptHandler: null,
    sessionFinal: "",
    // P0 实时语音：静音自动结束与播报打断
    silenceTimer: null,
    hadSpeech: false,
    speakToken: 0,
    speakSession: null,
    speechSessionActive: false,
    voiceName: "",
    // 服务端 TTS：未配置时保持 false，全部走浏览器播报。
    tts: { configured: false, profiles: {}, voices: [], maxChars: 300 },
    ttsResolved: false,
    ttsReady: null,
    audioEl: null,
    audioUrl: null,
    audioAbort: null,
    // 表达力：语音作答时长、停顿与填充词，提交时随答案一起上报。
    delivery: { active: false, startedAt: 0, speechStartedAt: 0, lastSpeechEnd: 0, speechMs: 0, pauseMs: 0, pauseCount: 0 },
    barge: null,
  };

  // 模板绑定用的响应式状态
  const cameraOn = ref(false);
  const recordOn = ref(false);
  const recognizing = ref(false);
  const recordingUrl = ref("");
  const cameraHint = ref("");
  const voiceHint = ref("");
  const voiceActual = ref("");
  const liveCaption = ref("");
  const liveCaptionOn = ref(true);
  const liveFinal = ref("");
  const liveInterim = ref("");
  const corrections = ref([]);
  const envEvents = ref([]);

  // Chrome 的音色列表异步加载，提前预热，避免第一次播报退回系统默认音。
  if (speechSupported) loadVoices().catch(() => {});
  // 服务端 TTS 状态只在启动时拉一次；失败静默保持浏览器播报。
  // 首题播报会先等这个状态返回，避免抢先用浏览器本地机械音色读题。
  internal.ttsReady = loadTtsStatus()
    .then((status) => {
      internal.tts = {
        configured: Boolean(status && status.configured),
        profiles: (status && status.profiles) || {},
        voices: (status && status.voices) || [],
        maxChars: Math.max(60, (status && status.maxChars) || 300),
      };
    })
    .catch(() => {})
    .finally(() => {
      internal.ttsResolved = true;
    });

  let lastFaceMissingAt = 0;
  const objectUrls = [];

  function revokeRecordingUrl() {
    if (internal.recordingUrl) {
      try {
        URL.revokeObjectURL(internal.recordingUrl);
      } catch (_error) {
        // 忽略
      }
      internal.recordingUrl = null;
    }
    recordingUrl.value = "";
  }

  function consent() {
    const value = getConsent();
    return {
      media: Boolean(value && value.media),
      aiEval: Boolean(value && value.ai_eval),
    };
  }

  /* ---------------- 语音播报 / 打断 ---------------- */
  function stopBargeMonitor() {
    const state = internal.barge;
    if (!state) return;
    internal.barge = null;
    if (state.raf) cancelAnimationFrame(state.raf);
    try {
      state.ctx.close();
    } catch (_error) {
      // 上下文已关闭时忽略
    }
    state.stream.getTracks().forEach((track) => track.stop());
  }

  /** 播报期间监听麦克风音量，用户开口即停止播报（P0 抢占打断）。 */
  async function startBargeMonitor(token) {
    // 正在语音识别时由识别结果负责打断，避免重复占用麦克风。
    if (internal.recognizing) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    let stream;
    try {
      stream = await getMicStream({
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      });
    } catch (_error) {
      return; // 无麦克风权限时静默跳过，不影响播报
    }
    if (token !== internal.speakToken) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    let ctx;
    try {
      ctx = new AudioCtx();
    } catch (_error) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    const source = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    source.connect(analyser);
    const data = new Uint8Array(analyser.fftSize);
    const state = { token, stream, ctx, raf: 0, hits: 0, startedAt: Date.now() };
    internal.barge = state;
    const tick = () => {
      if (!internal.barge || internal.barge.token !== token) return;
      if (Date.now() - state.startedAt < BARGE_GRACE_MS) {
        state.raf = requestAnimationFrame(tick);
        return;
      }
      // 播报已结束但没触发 onend 时，及时释放麦克风，避免长期占用。
      // 分句播报在句间会有短暂空档，需用 speechSessionActive 标记整场播报尚未结束。
      if (
        !internal.speechSessionActive &&
        !window.speechSynthesis.speaking &&
        !window.speechSynthesis.pending
      ) {
        stopBargeMonitor();
        return;
      }
      analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i += 1) {
        const value = (data[i] - 128) / 128;
        sum += value * value;
      }
      const rms = Math.sqrt(sum / data.length);
      state.hits = rms > BARGE_RMS_THRESHOLD ? state.hits + 1 : 0;
      if (state.hits >= BARGE_HIT_FRAMES) {
        stopSpeaking();
        voiceHint.value = "检测到你在说话，已暂停播报。";
        if (onBargeIn) onBargeIn();
        return;
      }
      state.raf = requestAnimationFrame(tick);
    };
    state.raf = requestAnimationFrame(tick);
  }

  function stopServerAudio() {
    if (internal.audioAbort) {
      try {
        internal.audioAbort.abort();
      } catch (_error) {
        // 忽略
      }
      internal.audioAbort = null;
    }
    if (internal.audioEl) {
      try {
        internal.audioEl.pause();
      } catch (_error) {
        // 忽略
      }
      internal.audioEl.src = "";
      internal.audioEl = null;
    }
    if (internal.audioUrl) {
      try {
        URL.revokeObjectURL(internal.audioUrl);
      } catch (_error) {
        // 忽略
      }
      internal.audioUrl = null;
    }
  }

  function stopSpeaking() {
    internal.speakToken += 1;
    internal.speechSessionActive = false;
    stopBargeMonitor();
    if (internal.speakSession) {
      try {
        internal.speakSession.cancel();
      } catch (_error) {
        // 忽略
      }
      internal.speakSession = null;
    }
    stopServerAudio();
    stopBrowserSpeech();
  }

  function startBrowserSpeech(text, token, options = {}) {
    if (!speechSupported) return false;
    stopBargeMonitor();
    const voiceKey = options.voice || internal.voice;
    const voice = resolveVoice(voiceKey) || null;
    internal.voiceName = voice ? voice.name : "系统默认音色";
    voiceActual.value = internal.voiceName;
    const session = speakWithBrowser(text, {
      profileKey: voiceKey,
      rate: internal.rate,
      voice,
      onEnd: () => {
        internal.speechSessionActive = false;
        stopBargeMonitor();
        // 手动停止/切题会递增 token，只有正常播报结束才触发回调。
        if (token === internal.speakToken && typeof options.onEnd === "function") {
          options.onEnd();
        }
      },
      onError: () => {
        internal.speechSessionActive = false;
      },
    });
    internal.speakSession = session;
    internal.speechSessionActive = true;
    // 首读题目时不允许打断；只有重听/试听才监听麦克风做 barge-in。
    if (options.allowBargeIn !== false) startBargeMonitor(token);
    return true;
  }

  function playAudioBlob(blob, token) {
    return new Promise((resolve) => {
      if (token !== internal.speakToken) {
        resolve(false);
        return;
      }
      let url = "";
      try {
        url = URL.createObjectURL(blob);
      } catch (_error) {
        resolve(false);
        return;
      }
      const audio = new Audio(url);
      internal.audioEl = audio;
      internal.audioUrl = url;
      let settled = false;
      const finish = (ok) => {
        if (settled) return;
        settled = true;
        audio.onended = null;
        audio.onerror = null;
        try {
          audio.pause();
        } catch (_error) {
          // 忽略
        }
        try {
          URL.revokeObjectURL(url);
        } catch (_error) {
          // 忽略
        }
        if (internal.audioEl === audio) internal.audioEl = null;
        if (internal.audioUrl === url) internal.audioUrl = null;
        resolve(ok);
      };
      audio.onended = () => finish(true);
      audio.onerror = () => finish(false);
      applyPreferredSpeaker(audio)
        .then((applied) => {
          // 选了具体扬声器但切换失败时提示一次，避免用户以为设备已生效。
          if (!applied && getPreferredSpeakerId() && !internal.speakerWarned) {
            internal.speakerWarned = true;
            warnOnce("所选扬声器不可用，已切回系统默认输出。");
          }
        })
        .finally(() => {
          if (internal.audioEl !== audio || token !== internal.speakToken) {
            finish(false);
            return;
          }
          const played = audio.play();
          if (played && typeof played.catch === "function") {
            played.catch(() => finish(false));
          }
        });
    });
  }

  async function startServerSpeech(text, token, options = {}) {
    const chunks = splitSpeechText(cleanSpeechText(text), internal.tts.maxChars || 300);
    if (!chunks.length) {
      if (typeof options.onEnd === "function") options.onEnd();
      return;
    }
    const voiceKey = options.voice || internal.voice;
    const voiceId = internal.tts.profiles[voiceKey] || voiceKey;
    const matched = internal.tts.voices.find((item) => item.id === voiceId);
    internal.voiceName = matched ? matched.label : "服务端音色";
    voiceActual.value = internal.voiceName;
    internal.speechSessionActive = true;
    // 首读题目时不允许打断；只有重听/试听才监听麦克风做 barge-in。
    if (options.allowBargeIn !== false) startBargeMonitor(token);

    let index = 0;
    while (index < chunks.length) {
      if (token !== internal.speakToken || !internal.speechSessionActive) return;
      const controller = new AbortController();
      internal.audioAbort = controller;
      let blob = null;
      try {
        blob = await synthesizeSpeech(chunks[index], {
          voice: voiceId,
          rate: internal.rate,
          signal: controller.signal,
        });
      } catch (_error) {
        if (token !== internal.speakToken) return;
        internal.audioAbort = null;
        internal.speechSessionActive = false;
        // 服务端失败：把当前及剩余句子交给浏览器播报。
        if (startBrowserSpeech(chunks.slice(index).join(" "), token, options)) return;
        if (typeof options.onEnd === "function") options.onEnd();
        return;
      }
      internal.audioAbort = null;
      if (token !== internal.speakToken) return;
      const played = await playAudioBlob(blob, token);
      if (!played) {
        if (token !== internal.speakToken) return;
        internal.speechSessionActive = false;
        if (startBrowserSpeech(chunks.slice(index).join(" "), token, options)) return;
        if (typeof options.onEnd === "function") options.onEnd();
        return;
      }
      index += 1;
    }
    if (token !== internal.speakToken) return;
    internal.speechSessionActive = false;
    stopBargeMonitor();
    if (typeof options.onEnd === "function") options.onEnd();
  }

  function speakText(text, options = {}) {
    if (!text) return;
    stopSpeaking();
    const token = internal.speakToken;
    const start = () => {
      if (token !== internal.speakToken) return;
      if (internal.tts.configured) {
        startServerSpeech(text, token, options);
        return;
      }
      startBrowserSpeech(text, token, options);
    };
    // 音色状态尚未返回时先等它：否则第一题会用浏览器本地的机械音色播报。
    if (internal.ttsResolved) {
      start();
      return;
    }
    if (internal.ttsReady) {
      // 状态接口再慢也不能卡住念题：4 秒内没结果就先用浏览器音色，避免 narration
      // 永远停在 first、用户无法开始语音作答。
      let started = false;
      const run = () => {
        if (started) return;
        started = true;
        start();
      };
      const timer = setTimeout(run, 4000);
      internal.ttsReady.finally(() => {
        clearTimeout(timer);
        run();
      });
      return;
    }
    start();
  }
  function setSpeechPrefs({ voice, rate, pitch, speechOn }) {
    if (voice !== undefined) {
      internal.voice = voice;
      // 保留 pitch 参数以兼容旧调用，但不再用它伪造音色。
      internal.pitch = pitch === undefined ? 1 : 1;
    }
    if (rate !== undefined) internal.rate = Number(rate) || 1;
    if (speechOn !== undefined) {
      internal.speechOn = speechOn;
      if (!speechOn) stopSpeaking();
    }
  }

  /* ---------------- 实时字幕 ---------------- */
  function setLiveCaption(text) {
    const visible = Boolean(internal.liveCaptionOn && text);
    liveCaption.value = visible ? `实时字幕：${text}` : "";
  }
  function clearLiveCaption() {
    liveCaption.value = "";
  }
  function setLiveCaptionOn(value) {
    internal.liveCaptionOn = Boolean(value);
    liveCaptionOn.value = internal.liveCaptionOn;
    if (!internal.liveCaptionOn) clearLiveCaption();
  }

  /* ---------------- 实时转写 / 纠错提示 ---------------- */
  /** 根据当前转写文本重新计算纠错提示（识别错误、重复表达、口头语）。 */
  function computeCorrections(text) {
    const value = String(text || "");
    const items = [];
    TERM_FIXES.forEach((rule) => {
      if (!value.includes(rule.from)) return;
      items.push({
        kind: "replace",
        from: rule.from,
        to: rule.to,
        message: `「${rule.from}」疑似识别错误，点击替换为「${rule.to}」`,
      });
    });
    const repeated = value.match(REPEAT_PATTERN) || [];
    repeated.slice(0, 2).forEach((segment) => {
      const half = segment.slice(0, segment.length / 2);
      items.push({
        kind: "replace",
        from: segment,
        to: half,
        message: `重复表达「${segment}」，点击精简为「${half}」`,
      });
    });
    const fillerHits = FILLER_WORDS.map((word) => ({
      word,
      count: value.split(word).length - 1,
    })).filter((item) => item.count > 0);
    const fillerTotal = fillerHits.reduce((sum, item) => sum + item.count, 0);
    if (fillerTotal >= 3) {
      items.push({
        kind: "warn",
        message: `口头语偏多（${fillerHits.map((item) => `${item.word}×${item.count}`).join("、")}），建议删掉后补成完整句子`,
      });
    }
    corrections.value = items.slice(0, 4);
  }

  function detachTranscript() {
    if (internal.transcriptTarget && internal.transcriptHandler) {
      internal.transcriptTarget.removeEventListener("input", internal.transcriptHandler);
    }
    internal.transcriptHandler = null;
  }

  /** 清空实时转写状态；切题、提交或重置作答时调用。 */
  function resetTranscript() {
    detachTranscript();
    internal.transcriptTarget = null;
    internal.sessionFinal = "";
    liveFinal.value = "";
    liveInterim.value = "";
    corrections.value = [];
  }

  /** 应用一条纠错提示：把误识别片段替换成建议写法。 */
  function applyCorrection(item) {
    const target = internal.transcriptTarget;
    if (!target || !item || !item.to || !item.from) return;
    target.value = String(target.value).split(item.from).join(item.to);
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.focus();
  }

  /* ---------------- 表达力指标（语音作答） ---------------- */
  function resetDelivery() {
    internal.delivery = {
      active: false,
      startedAt: 0,
      speechStartedAt: 0,
      lastSpeechEnd: 0,
      speechMs: 0,
      pauseMs: 0,
      pauseCount: 0,
    };
  }

  function markDeliveryStart() {
    resetDelivery();
    internal.delivery.active = true;
    internal.delivery.startedAt = Date.now();
  }

  function markDeliverySpeechStart() {
    const state = internal.delivery;
    if (!state.active) return;
    const now = Date.now();
    if (state.lastSpeechEnd) {
      const gap = now - state.lastSpeechEnd;
      if (gap >= 600) {
        state.pauseMs += gap;
        state.pauseCount += 1;
      }
      state.lastSpeechEnd = 0;
    }
    if (!state.speechStartedAt) state.speechStartedAt = now;
  }

  function markDeliverySpeechEnd() {
    const state = internal.delivery;
    if (!state.active) return;
    const now = Date.now();
    if (state.speechStartedAt) {
      state.speechMs += now - state.speechStartedAt;
      state.speechStartedAt = 0;
    }
    state.lastSpeechEnd = now;
  }

  /** 提交时取出本次语音作答的表达力；文字作答返回 null。 */
  function takeDelivery(text) {
    const state = internal.delivery;
    if (!state.active || !state.startedAt) return null;
    const now = Date.now();
    if (state.speechStartedAt) {
      state.speechMs += now - state.speechStartedAt;
    }
    const totalSeconds = Math.max(0, (now - state.startedAt) / 1000);
    const speechSeconds = Math.max(0, state.speechMs / 1000);
    const value = String(text || "");
    const chars = value.replace(/[\s，。！？；：、,.!?;:（）()【】\[\]]/g, "").length;
    const perMinute = speechSeconds >= 3 ? Math.round((chars / speechSeconds) * 60) : null;
    const fillerCount = FILLER_WORDS.reduce(
      (sum, word) => sum + value.split(word).length - 1,
      0
    );
    const repeats = (value.match(REPEAT_PATTERN) || []).length;
    const starKeywords = ["背景", "任务", "目标", "行动", "做法", "结果", "数据", "指标", "复盘", "总结"];
    const starHits = starKeywords.filter((word) => value.includes(word));
    const result = {
      source: "speech",
      duration_seconds: Math.round(totalSeconds),
      speech_seconds: Math.round(speechSeconds),
      pause_ms: Math.round(state.pauseMs),
      pause_count: state.pauseCount,
      chars,
      chars_per_minute: perMinute,
      filler_count: fillerCount,
      filler_per_minute: speechSeconds >= 3 ? Math.round((fillerCount / speechSeconds) * 60) : null,
      repeat_count: repeats,
      pace: perMinute === null ? "unknown" : perMinute < 180 ? "slow" : perMinute > 320 ? "fast" : "ok",
      structure_keywords: starHits,
    };
    resetDelivery();
    return result;
  }

  /* ---------------- 环境事件 ---------------- */
  function recordEnvEvent(type, atSeconds) {
    envEvents.value.push({ type, at_seconds: Math.max(0, Math.floor(Number(atSeconds) || 0)) });
  }
  // 同一事件类型至少间隔 60 秒，避免重复上报。
  function recordFaceMissing(atSeconds) {
    const now = Date.now();
    if (now - lastFaceMissingAt < 60000) return;
    lastFaceMissingAt = now;
    recordEnvEvent("face_missing", atSeconds);
    onFaceMissing();
  }
  function finishPayload() {
    return envEvents.value.length ? { env_events: envEvents.value } : null;
  }
  function resetSession(interviewId) {
    internal.interviewId = interviewId;
    internal.lastSavedIndex = null;
    internal.recordingIndex = null;
    internal.speakerWarned = false;
    envEvents.value = [];
    lastFaceMissingAt = 0;
  }

  /* ---------------- 摄像头 ---------------- */
  function setCameraHint(text) {
    cameraHint.value = text || "";
  }

  function stopRecording() {
    if (internal.recorder && internal.recorder.state !== "inactive") {
      try {
        internal.recorder.stop();
      } catch (_error) {
        // 忽略停止异常
      }
    }
  }

  function stopCamera() {
    stopRecording();
    internal.cameraOn = false;
    cameraOn.value = false;
    if (internal.detectTimer) {
      clearInterval(internal.detectTimer);
      internal.detectTimer = null;
    }
    internal.lastFrame = null;
    internal.stillCount = 0;
    if (internal.stream) {
      internal.stream.getTracks().forEach((track) => track.stop());
      internal.stream = null;
    }
  }

  function turnCameraOff(hintText) {
    stopCamera();
    setCameraHint(hintText);
  }

  function watchTrackLive(stream) {
    const track = stream.getVideoTracks()[0];
    if (!track) return;
    track.addEventListener("ended", () => {
      if (!internal.cameraOn || internal.stream !== stream) return;
      turnCameraOff(CAMERA_LOST_TEXT);
    });
  }

  function startCameraDetect(videoEl) {
    const canvas = document.createElement("canvas");
    canvas.width = 160;
    canvas.height = 120;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    if (internal.detectTimer) {
      clearInterval(internal.detectTimer);
    }
    internal.detectTimer = setInterval(() => {
      if (!internal.cameraOn) return;
      const tracks = internal.stream ? internal.stream.getVideoTracks() : [];
      if (!tracks.length || tracks.every((track) => track.readyState !== "live")) {
        turnCameraOff(CAMERA_LOST_TEXT);
        return;
      }
      if (videoEl.readyState < 2) return;
      context.drawImage(videoEl, 0, 0, canvas.width, canvas.height);
      let data;
      try {
        data = context.getImageData(0, 0, canvas.width, canvas.height).data;
      } catch (_error) {
        return;
      }
      let brightness = 0;
      let changed = 0;
      const total = data.length / 4;
      for (let i = 0; i < data.length; i += 4) {
        const gray = (data[i] + data[i + 1] + data[i + 2]) / 3;
        brightness += gray;
        if (internal.lastFrame && Math.abs(gray - internal.lastFrame[i / 4]) > 25) {
          changed += 1;
        }
      }
      const avgBrightness = brightness / total;
      const motionRatio = internal.lastFrame ? changed / total : 1;
      internal.lastFrame = internal.lastFrame || new Float32Array(total);
      for (let i = 0, p = 0; i < data.length; i += 4, p += 1) {
        internal.lastFrame[p] = (data[i] + data[i + 1] + data[i + 2]) / 3;
      }
      if (avgBrightness < 35) {
        setCameraHint("画面过暗，请改善光线或检查摄像头。");
        internal.stillCount = 0;
      } else if (motionRatio > 0.02) {
        setCameraHint(cameraHintText(internal.recordOn));
        internal.stillCount = 0;
      } else {
        internal.stillCount += 1;
        if (internal.stillCount >= 5) {
          setCameraHint("长时间未检测到动作，是否离开了座位？");
          recordFaceMissing(options.elapsedSeconds ? options.elapsedSeconds() : 0);
        } else {
          setCameraHint(cameraHintText(internal.recordOn));
        }
      }
    }, 2000);
  }

  async function startCamera(videoEl) {
    // 快速双击会并发进入：前一次 getUserMedia 未返回时直接忽略，避免两条流泄漏。
    if (internal.cameraStarting || internal.cameraOn) return;
    internal.cameraStarting = true;
    try {
      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 640 } },
          audio: false,
        });
      } catch (error) {
        if (error && error.name === "OverconstrainedError") {
          try {
            stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
          } catch (retryError) {
            setCameraHint(describeMediaError(retryError));
            return;
          }
        } else {
          setCameraHint(describeMediaError(error));
          return;
        }
      }
      // 仍持有旧流时先停掉，保证只剩一条活跃视频轨。
      if (internal.stream && internal.stream !== stream) {
        internal.stream.getTracks().forEach((track) => track.stop());
      }
      internal.stream = stream;
      internal.cameraOn = true;
      cameraOn.value = true;
      videoEl.srcObject = stream;
      videoEl.classList.remove("hidden");
      try {
        await videoEl.play();
      } catch (_error) {
        // 自动播放被拦时预览不动，但录制读的是 stream，不受影响。
      }
      setCameraHint(cameraHintText(internal.recordOn));
      watchTrackLive(stream);
      startCameraDetect(videoEl);
    } finally {
      internal.cameraStarting = false;
    }
  }

  /* ---------------- 录像 ---------------- */
  function warnOnce(message) {
    onNotice(message, "warning", 8000);
  }

  function startRecording() {
    if (!internal.recordOn || !internal.stream || internal.recorder) return;
    if (!window.MediaRecorder) {
      if (!internal.recordWarned) {
        internal.recordWarned = true;
        warnOnce("本浏览器不支持录像，答案仍会正常提交，只是没有回放录像。");
      }
      return;
    }
    try {
      internal.chunks = [];
      internal.recordingIndex = internal.currentQuestionIndex;
      internal.recordingStartedAt = Date.now();
      const mimeType = pickRecordingMime();
      const recorder = new MediaRecorder(
        internal.stream,
        mimeType ? { mimeType } : undefined,
      );
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size) {
          internal.chunks.push(event.data);
        }
      };
      recorder.onstop = () => {
        internal.recorder = null;
        const pending = internal.pendingSave;
        internal.pendingSave = null;
        const chunks = internal.chunks;
        internal.chunks = [];
        if (chunks.length) {
          const blob = new Blob(chunks, { type: recorder.mimeType || "video/webm" });
          revokeRecordingUrl();
          internal.recordingUrl = URL.createObjectURL(blob);
          objectUrls.push(internal.recordingUrl);
          recordingUrl.value = internal.recordingUrl;
          if (pending) {
            storeRecording(pending, blob, recorder.mimeType || "video/webm");
          }
        }
        // 下一题继续录制（同一题仍有追问时停留在当前题）。
        if (internal.cameraOn && internal.recordOn && internal.currentQuestionIndex !== null) {
          startRecording();
        }
      };
      recorder.start();
      internal.recorder = recorder;
    } catch (_error) {
      const live =
        internal.stream &&
        internal.stream.getVideoTracks().some((track) => track.readyState === "live");
      if (!internal.recordWarned && live) {
        internal.recordWarned = true;
        warnOnce("录像启动失败，已降级为仅预览；答案不受影响，可以继续作答。");
      }
    }
  }

  async function storeRecording(pending, blob, mime) {
    if (blob.size > MAX_RECORDING_SIZE) {
      warnOnce("本题录像过大，已跳过保存");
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
      if (!internal.uploadWarned) {
        internal.uploadWarned = true;
        warnOnce("录像暂未同步到服务器（本机已存好），联网后打开报告页会自动补传。");
      }
    });
  }

  /** 结束当前题的录制片段并落库；下一题由 onstop 自动重新开始。 */
  function persistRecording(interviewId, questionIndex, transcript) {
    if (!internal.recorder || internal.recorder.state === "inactive") return;
    internal.pendingSave = {
      interviewId,
      questionIndex: Number(questionIndex),
      transcript: String(transcript || ""),
      duration: Math.max(
        1,
        Math.round((Date.now() - (internal.recordingStartedAt || Date.now())) / 1000),
      ),
    };
    internal.lastSavedIndex = Number(questionIndex);
    stopRecording();
  }

  /** 切题时收尾上一题的录制：已保存过主回答的追问片段直接丢弃。 */
  function rollRecording(interviewId, nextIndex) {
    if (internal.pendingSave || internal.recordingIndex === null) return;
    if (internal.recordingIndex === nextIndex) return;
    if (internal.lastSavedIndex === internal.recordingIndex) {
      if (internal.recorder && internal.recorder.state !== "inactive") {
        stopRecording();
      }
      return;
    }
    persistRecording(interviewId, internal.recordingIndex, "");
  }

  function setRecordOn(value) {
    internal.recordOn = Boolean(value);
    recordOn.value = internal.recordOn;
    if (internal.recordOn && internal.cameraOn && !internal.recorder) {
      startRecording();
    }
    if (internal.cameraOn) {
      setCameraHint(cameraHintText(internal.recordOn));
    }
  }

  function setCurrentQuestionIndex(index) {
    internal.currentQuestionIndex = index;
  }

  /* ---------------- 语音识别 ---------------- */
  function clearSilenceTimer() {
    if (internal.silenceTimer) {
      clearTimeout(internal.silenceTimer);
      internal.silenceTimer = null;
    }
  }

  /** 说话结束后延时收尾；期间再次开口会取消，避免打断用户思路。 */
  function armSilenceStop() {
    clearSilenceTimer();
    internal.silenceTimer = setTimeout(() => {
      internal.silenceTimer = null;
      if (!internal.recognizing) return;
      stopRecognition();
      voiceHint.value = "已检测到你停止说话，语音输入自动结束；确认转写内容后点提交。";
    }, SILENCE_STOP_MS);
  }

  function stopRecognition() {
    clearSilenceTimer();
    internal.hadSpeech = false;
    internal.recognizing = false;
    recognizing.value = false;
    clearLiveCaption();
    liveInterim.value = "";
    detachTranscript();
    if (internal.recognition) {
      try {
        // 停止后不再接收旧会话的结果，避免切题后写入新的回答框。
        internal.recognition.onresult = null;
        internal.recognition.onerror = null;
        internal.recognition.onend = null;
        internal.recognition.stop();
      } catch (_error) {
        // 已停止时忽略
      }
      internal.recognition = null;
    }
  }

  function bindRecognition(textarea) {
    stopRecognition();
    markDeliveryStart();
    if (!SpeechRecognitionCtor) {
      voiceHint.value = "当前浏览器不支持语音作答（可尝试 Chrome / Edge），请直接键盘输入。";
      return null;
    }
    // 从现有回答框内容开始转写；输入变化时同步刷新纠错提示。
    internal.transcriptTarget = textarea || null;
    internal.sessionFinal = textarea ? textarea.value : "";
    liveFinal.value = internal.sessionFinal;
    computeCorrections(internal.sessionFinal);
    if (textarea) {
      internal.transcriptHandler = () => {
        internal.sessionFinal = textarea.value;
        liveFinal.value = textarea.value;
        computeCorrections(textarea.value);
      };
      textarea.addEventListener("input", internal.transcriptHandler);
    }
    const recognition = new SpeechRecognitionCtor();
    const asrLangRaw =
      typeof options.asrLang === "function" ? options.asrLang() : options.asrLang;
    recognition.lang = asrLangRaw || "zh-CN";
    recognition.continuous = true;
    recognition.interimResults = true;
    // 浏览器自带语音端点检测：说话结束 1.2 秒后没有新内容就自动停止收音。
    recognition.onspeechstart = () => {
      internal.hadSpeech = true;
      markDeliverySpeechStart();
      clearSilenceTimer();
    };
    recognition.onspeechend = () => {
      markDeliverySpeechEnd();
      if (!internal.recognizing || !internal.hadSpeech) return;
      armSilenceStop();
    };
    recognition.onresult = (event) => {
      clearSilenceTimer();
      let interim = "";
      let heard = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const transcript = result[0] && result[0].transcript ? result[0].transcript : "";
        if (result.isFinal) {
          const confidence = Number(result[0] && result[0].confidence) || 0;
          // 浏览器给出置信度时，低于 0.6 提醒用户核对这句转写。
          if (confidence > 0 && confidence < 0.6) {
            voiceHint.value = "有一句识别把握不高，请核对转写内容。";
          }
          if (transcript.trim()) {
            heard = heard || transcript.trim();
            textarea.value = `${textarea.value}${textarea.value.endsWith(" ") || !textarea.value ? "" : " "}${transcript.trim()} `;
            textarea.dispatchEvent(new Event("input", { bubbles: true }));
          }
        } else {
          interim += transcript;
        }
      }
      // 播报过程中用户直接开口：识别到内容就停止播报，实现主动打断。
      if (
        (heard || interim.trim()) &&
        (internal.speechSessionActive || (speechSupported && window.speechSynthesis.speaking))
      ) {
        stopSpeaking();
        voiceHint.value = "检测到你在说话，已暂停播报。";
      }
      // 部分浏览器不触发 onspeechend，用最终结果作为兜底：再有 1.2 秒静默就收尾。
      if (heard) armSilenceStop();
      liveInterim.value = interim.trim();
      setLiveCaption(interim.trim());
    };
    recognition.onerror = (event) => {
      clearLiveCaption();
      liveInterim.value = "";
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        voiceHint.value = "麦克风权限被拒绝，请在浏览器中允许后重试。";
        stopRecognition();
        return;
      }
      if (event.error === "audio-capture") {
        voiceHint.value = "没有检测到可用麦克风：接好耳麦后重试，或直接用键盘输入。";
        stopRecognition();
        return;
      }
      if (event.error === "network") {
        voiceHint.value = "语音识别连不上服务：联网后再试，或先用键盘输入答案。";
        stopRecognition();
        return;
      }
      if (event.error === "no-speech") {
        voiceHint.value = "没听清，可以靠近麦克风再说一遍，或直接键盘输入。";
      }
    };
    recognition.onend = () => {
      clearSilenceTimer();
      internal.hadSpeech = false;
      clearLiveCaption();
      liveInterim.value = "";
      if (internal.recognizing) {
        try {
          recognition.start();
        } catch (_error) {
          stopRecognition();
          voiceHint.value = "语音识别已停止，可重新开始。";
        }
      }
    };
    internal.recognition = recognition;
    internal.recognizing = true;
    recognizing.value = true;
    try {
      recognition.start();
    } catch (_error) {
      stopRecognition();
      voiceHint.value = "语音识别启动失败，请重试，或直接键盘输入。";
      return null;
    }
    voiceHint.value = "正在聆听，识别结果会自动填入回答框。";
    return recognition;
  }

  function releaseMedia() {
    stopSpeaking();
    stopRecognition();
    stopCamera();
    internal.recordingIndex = null;
    objectUrls.forEach((url) => {
      try {
        URL.revokeObjectURL(url);
      } catch (_error) {
        // 忽略
      }
    });
    objectUrls.length = 0;
    if (internal.recordingUrl) {
      try {
        URL.revokeObjectURL(internal.recordingUrl);
      } catch (_error) {
        // 忽略
      }
      internal.recordingUrl = null;
    }
    recordingUrl.value = "";
  }

  return {
    // feature flags
    speechSupported,
    recognitionSupported: Boolean(SpeechRecognitionCtor),
    cameraSupported,
    // reactive refs
    cameraOn,
    recordOn,
    recognizing,
    recordingUrl,
    cameraHint,
    voiceHint,
    voiceActual,
    liveCaption,
    liveCaptionOn,
    liveFinal,
    liveInterim,
    corrections,
    envEvents,
    // state accessors (read internals when needed by view logic)
    isSpeechOn: () => internal.speechOn,
    getVoice: () => internal.voice,
    getRate: () => internal.rate,
    getPitch: () => 1,
    getVoiceName: () => internal.voiceName,
    isServerTts: () => internal.tts.configured,
    /** 切换扬声器后立即作用到正在播放的语音；没有正在播放的音频时返回 false。 */
    applySpeakerToCurrentAudio: () =>
      internal.audioEl ? applyPreferredSpeaker(internal.audioEl) : Promise.resolve(false),
    // 表达力实时估算：视图每秒读取一次，提交时再以服务端统计为准。
    getDelivery: () => ({ ...internal.delivery }),
    spokenKey: () => internal.spokenKey,
    setSpokenKey: (key) => {
      internal.spokenKey = key;
    },
    // actions
    consent,
    setSpeechPrefs,
    speakText,
    stopSpeaking,
    setLiveCaptionOn,
    clearLiveCaption,
    recordEnvEvent,
    resetSession,
    finishPayload,
    startCamera,
    stopCamera,
    turnCameraOff,
    setRecordOn,
    setCurrentQuestionIndex,
    persistRecording,
    rollRecording,
    bindRecognition,
    stopRecognition,
    markDeliveryStart,
    markDeliverySpeechStart,
    markDeliverySpeechEnd,
    takeDelivery,
    resetTranscript,
    applyCorrection,
    releaseMedia,
  };
}
