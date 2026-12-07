/**
 * 实时语音链路客户端（P1）。
 *
 * 两种上行模式：
 * - browser：浏览器 SpeechRecognition 产出文本，经 WebSocket 发给服务端；
 * - server：采集麦克风 PCM（16k/16bit 单声道）分片上传，由服务端 ASR 转写。
 *
 * P1 只接收文本增量（llm.delta），不处理 TTS 音频；音频播报在 P2 接入。
 */
import { ref } from "vue";
import { getToken } from "@/api/token.js";

const SILENCE_STOP_MS = 1200;
const SpeechRecognitionCtor =
  typeof window !== "undefined"
    ? window.SpeechRecognition || window.webkitSpeechRecognition
    : null;

function wsUrl() {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const token = encodeURIComponent(getToken() || "");
  return `${protocol}//${window.location.host}/api/voice/ws?token=${token}`;
}

export function useRealtimeVoice() {
  const status = ref("idle"); // idle | connecting | ready | listening | thinking | streaming | error
  const connected = ref(false);
  const partial = ref("");
  const finalText = ref("");
  const reply = ref("");
  const error = ref("");
  const engine = ref("");
  const latency = ref(null);
  const interrupted = ref(false);
  const turns = ref([]);

  let socket = null;
  let recognition = null;
  let silenceTimer = null;
  let stopping = false;
  let pcm = null;
  let pendingResolve = null;
  let pendingReject = null;
  let readyTimer = null;

  function send(payload) {
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify(payload));
    }
  }

  function sendBinary(buffer) {
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(buffer);
    }
  }

  function clearSilenceTimer() {
    if (silenceTimer) {
      clearTimeout(silenceTimer);
      silenceTimer = null;
    }
  }

  function setError(message) {
    error.value = message;
    status.value = "error";
  }

  function handleEvent(data) {
    if (!data || typeof data !== "object") return;
    switch (data.type) {
      case "asr.final":
        if (data.text) {
          finalText.value = finalText.value
            ? `${finalText.value} ${data.text}`
            : data.text;
        }
        break;
      case "llm.delta":
        status.value = "streaming";
        reply.value += data.text || "";
        break;
      case "turn.complete":
        status.value = "ready";
        engine.value = data.engine || engine.value;
        latency.value = Number.isFinite(data.latency_ms) ? data.latency_ms : null;
        reply.value = data.text || reply.value;
        turns.value.push({
          answer: finalText.value.trim(),
          reply: data.text || reply.value,
          engine: data.engine || "",
          latency_ms: data.latency_ms ?? null,
        });
        break;
      case "turn.interrupted":
        status.value = "ready";
        interrupted.value = true;
        break;
      case "error":
        error.value = data.message || "实时语音服务返回错误";
        if (!data.fatal && ["thinking", "streaming", "listening"].includes(status.value)) {
          status.value = "ready";
        }
        if (data.fatal) status.value = "error";
        break;
      default:
        break;
    }
  }

  function connect(options = {}) {
    disconnect();
    error.value = "";
    reply.value = "";
    finalText.value = "";
    partial.value = "";
    status.value = "connecting";
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(wsUrl());
      socket = ws;
      pendingResolve = resolve;
      pendingReject = reject;
      readyTimer = setTimeout(() => {
        pendingReject?.(new Error("实时语音连接超时"));
        pendingResolve = null;
        pendingReject = null;
        setError("实时语音连接超时，请检查后端 WebSocket 服务");
        try {
          ws.close();
        } catch (_error) {
          // 忽略
        }
      }, 12000);

      ws.onopen = () => {
        send({
          type: "session.start",
          interview_id: options.interviewId || null,
          question_index: options.questionIndex || null,
          topic: options.topic || "实时语音预览",
          question: options.question || "请先做一个简短的自我介绍。",
          asr_mode: options.asrMode || "browser",
          sample_rate: 16000,
        });
      };

      ws.onmessage = (event) => {
        if (typeof event.data !== "string") return;
        let data;
        try {
          data = JSON.parse(event.data);
        } catch (_error) {
          return;
        }
        if (data.type === "session.ready") {
          connected.value = true;
          status.value = "ready";
          engine.value = data.llm_engine || "";
          if (readyTimer) {
            clearTimeout(readyTimer);
            readyTimer = null;
          }
          pendingResolve?.(data);
          pendingResolve = null;
          pendingReject = null;
          return;
        }
        if (data.type === "error" && data.fatal) {
          if (readyTimer) {
            clearTimeout(readyTimer);
            readyTimer = null;
          }
          setError(data.message || "语音服务不可用");
          pendingReject?.(new Error(data.message || "语音服务不可用"));
          pendingResolve = null;
          pendingReject = null;
          return;
        }
        handleEvent(data);
      };

      ws.onerror = () => {
        setError("实时语音连接失败，请确认后端已启动");
      };

      ws.onclose = () => {
        connected.value = false;
        stopRecognition(true);
        stopPcm(false);
        if (readyTimer) {
          clearTimeout(readyTimer);
          readyTimer = null;
        }
        if (status.value !== "error") status.value = "idle";
        pendingReject?.(new Error("实时语音连接已关闭"));
        pendingResolve = null;
        pendingReject = null;
        socket = null;
      };
    });
  }

  function disconnect() {
    clearSilenceTimer();
    stopRecognition(true);
    stopPcm(false);
    if (socket) {
      try {
        if (socket.readyState === WebSocket.OPEN) {
          socket.send(JSON.stringify({ type: "session.end" }));
        }
      } catch (_error) {
        // 忽略
      }
      try {
        socket.close();
      } catch (_error) {
        // 忽略
      }
      socket = null;
    }
    connected.value = false;
    status.value = "idle";
  }

  function armSilenceStop() {
    clearSilenceTimer();
    silenceTimer = setTimeout(() => {
      silenceTimer = null;
      finishTurn();
    }, SILENCE_STOP_MS);
  }

  function stopRecognition(silent) {
    clearSilenceTimer();
    stopping = true;
    if (recognition) {
      try {
        // 先摘掉回调，避免旧实例的 onend 在新一轮里把识别器重新拉起来。
        recognition.onresult = null;
        recognition.onerror = null;
        recognition.onend = null;
        recognition.onspeechstart = null;
        recognition.onspeechend = null;
        recognition.stop();
      } catch (_error) {
        // 忽略
      }
      recognition = null;
    }
    if (!silent) status.value = "ready";
  }

  function startListening() {
    if (!connected.value) {
      setError("请先连接实时语音服务");
      return;
    }
    if (!SpeechRecognitionCtor) {
      setError("当前浏览器不支持语音识别，请改用键盘输入或服务端 ASR");
      return;
    }
    if (status.value === "thinking" || status.value === "streaming") {
      setError("面试官正在回复，请先打断");
      return;
    }
    stopRecognition(true);
    stopping = false;
    error.value = "";
    partial.value = "";
    finalText.value = "";
    reply.value = "";
    interrupted.value = false;

    const recognitionInstance = new SpeechRecognitionCtor();
    recognitionInstance.lang = "zh-CN";
    recognitionInstance.continuous = true;
    recognitionInstance.interimResults = true;
    recognitionInstance.onspeechstart = () => {
      clearSilenceTimer();
    };
    recognitionInstance.onspeechend = () => {
      if (status.value === "listening") armSilenceStop();
    };
    recognitionInstance.onresult = (event) => {
      clearSilenceTimer();
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const text = result[0] && result[0].transcript ? result[0].transcript : "";
        if (result.isFinal) {
          if (text.trim()) {
            finalText.value = finalText.value
              ? `${finalText.value} ${text.trim()}`
              : text.trim();
            send({ type: "asr.final", text: text.trim() });
          }
        } else {
          interim += text;
        }
      }
      partial.value = interim.trim();
      if (interim.trim()) send({ type: "asr.partial", text: interim.trim() });
      if (finalText.value) armSilenceStop();
    };
    recognitionInstance.onerror = (event) => {
      if (event.error === "no-speech") return;
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        setError("麦克风权限被拒绝，请在浏览器中允许后重试");
      } else if (event.error === "audio-capture") {
        setError("没有检测到可用麦克风");
      } else if (event.error === "network") {
        setError("语音识别网络异常，请改用键盘输入或服务端 ASR");
      } else {
        setError("语音识别异常，请重试");
      }
      stopRecognition(true);
    };
    recognitionInstance.onend = () => {
      if (status.value === "listening" && !stopping) {
        try {
          recognitionInstance.start();
        } catch (_error) {
          stopRecognition(true);
          status.value = "ready";
        }
      }
    };

    recognition = recognitionInstance;
    status.value = "listening";
    try {
      recognitionInstance.start();
    } catch (_error) {
      setError("语音识别启动失败，请重试或改用键盘输入");
    }
  }

  function finishTurn() {
    if (status.value !== "listening") return;
    clearSilenceTimer();
    const answer = finalText.value.trim();
    stopRecognition(true);
    if (!answer) {
      status.value = "ready";
      error.value = "没有识别到内容，请再说一次";
      return;
    }
    status.value = "thinking";
    send({ type: "turn.end" });
  }

  function sendText(text) {
    const value = String(text || "").trim();
    if (!value) return;
    if (!connected.value) {
      setError("请先连接实时语音服务");
      return;
    }
    if (status.value === "thinking" || status.value === "streaming") {
      setError("面试官正在回复，请先打断");
      return;
    }
    stopRecognition(true);
    stopPcm(false);
    error.value = "";
    partial.value = "";
    finalText.value = value;
    reply.value = "";
    interrupted.value = false;
    status.value = "thinking";
    send({ type: "asr.final", text: value });
    send({ type: "turn.end" });
  }

  function interrupt() {
    if (!connected.value) return;
    send({ type: "interrupt" });
  }

  /* ---------------- 服务端 ASR：麦克风 PCM 上行 ---------------- */
  async function startPcm() {
    if (!connected.value) {
      setError("请先连接实时语音服务");
      return;
    }
    if (pcm) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setError("当前浏览器不支持麦克风采集");
      return;
    }
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      setError("当前浏览器不支持音频处理");
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
      });
    } catch (_error) {
      setError("麦克风权限被拒绝或设备不可用");
      return;
    }
    const ctx = new AudioCtx();
    await ctx.resume();
    const source = ctx.createMediaStreamSource(stream);
    const processor = ctx.createScriptProcessor(4096, 1, 1);
    const step = Math.max(1, ctx.sampleRate / 16000);
    error.value = "";
    reply.value = "";
    finalText.value = "";
    partial.value = "";
    interrupted.value = false;

    processor.onaudioprocess = (event) => {
      const input = event.inputBuffer.getChannelData(0);
      const frames = Math.floor(input.length / step);
      if (!frames) return;
      const output = new Int16Array(frames);
      for (let i = 0; i < frames; i += 1) {
        const start = Math.floor(i * step);
        const end = Math.min(input.length, Math.floor((i + 1) * step));
        let sum = 0;
        for (let j = start; j < end; j += 1) sum += input[j];
        const average = end > start ? sum / (end - start) : 0;
        output[i] = Math.max(-1, Math.min(1, average)) * 0x7fff;
      }
      sendBinary(output.buffer);
    };
    source.connect(processor);
    processor.connect(ctx.destination);
    pcm = { ctx, stream, source, processor };
    status.value = "listening";
  }

  function stopPcm(sendEnd = true) {
    if (pcm) {
      try {
        pcm.processor.disconnect();
        pcm.source.disconnect();
      } catch (_error) {
        // 忽略
      }
      try {
        pcm.ctx.close();
      } catch (_error) {
        // 忽略
      }
      pcm.stream.getTracks().forEach((track) => track.stop());
      pcm = null;
    }
    if (sendEnd && connected.value && status.value === "listening") {
      status.value = "thinking";
      send({ type: "turn.end" });
    }
  }

  return {
    status,
    connected,
    partial,
    finalText,
    reply,
    error,
    engine,
    latency,
    interrupted,
    turns,
    connect,
    disconnect,
    startListening,
    finishTurn,
    sendText,
    interrupt,
    startPcm,
    stopPcm,
  };
}
