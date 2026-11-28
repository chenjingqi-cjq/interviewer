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

export const speechSupported =
  typeof window !== "undefined" && "speechSynthesis" in window;
export const SpeechRecognitionCtor =
  typeof window !== "undefined"
    ? window.SpeechRecognition || window.webkitSpeechRecognition
    : null;
export const cameraSupported =
  typeof navigator !== "undefined" &&
  Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

export const CAMERA_LOST_TEXT =
  "摄像头信号中断：重新插上设备后再开一次；之前题目的录像不受影响。";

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

  // 模板绑定用的响应式状态
  const cameraOn = ref(false);
  const recordOn = ref(false);
  const recognizing = ref(false);
  const recordingUrl = ref("");
  const cameraHint = ref("");
  const voiceHint = ref("");
  const liveCaption = ref("");
  const liveCaptionOn = ref(true);
  const envEvents = ref([]);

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

  /* ---------------- 语音播报 ---------------- */
  function stopSpeaking() {
    if (speechSupported) {
      window.speechSynthesis.cancel();
    }
  }
  function speakText(text) {
    if (!speechSupported || !text) return;
    stopSpeaking();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "zh-CN";
    utterance.rate = internal.rate;
    utterance.pitch = internal.pitch || 1;
    window.speechSynthesis.speak(utterance);
  }
  function setSpeechPrefs({ voice, rate, pitch, speechOn }) {
    if (voice !== undefined) {
      internal.voice = voice;
      internal.pitch = pitch === undefined ? internal.pitch : pitch;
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
  function stopRecognition() {
    internal.recognizing = false;
    recognizing.value = false;
    clearLiveCaption();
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
    if (!SpeechRecognitionCtor) {
      voiceHint.value = "当前浏览器不支持语音作答（可尝试 Chrome / Edge），请直接键盘输入。";
      return null;
    }
    const recognition = new SpeechRecognitionCtor();
    recognition.lang = "zh-CN";
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.onresult = (event) => {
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
      setLiveCaption(interim.trim());
    };
    recognition.onerror = (event) => {
      clearLiveCaption();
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
      clearLiveCaption();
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
    liveCaption,
    liveCaptionOn,
    envEvents,
    // state accessors (read internals when needed by view logic)
    isSpeechOn: () => internal.speechOn,
    getVoice: () => internal.voice,
    getRate: () => internal.rate,
    getPitch: () => internal.pitch,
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
    releaseMedia,
  };
}
