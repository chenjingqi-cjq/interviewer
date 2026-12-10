/**
 * 实时语音链路客户端（P1）。
 *
 * 两种上行模式：
 * - browser：浏览器 SpeechRecognition 产出文本，经 WebSocket 发给服务端；
 * - server：采集麦克风 PCM（16k/16bit 单声道）分片上传，由服务端 ASR 转写。
 *
 * 服务端配置 TTS 后会下发 tts.start / tts.delta / tts.end，这里按队列播放并支持打断。
 */
import { ref } from "vue";
import { getToken } from "@/api/token.js";
import { applyPreferredSpeaker, getMicStream } from "@/utils/audioDevices.js";

const SILENCE_STOP_MS = 1200;
const SpeechRecognitionCtor =
  typeof window !== "undefined"
    ? window.SpeechRecognition || window.webkitSpeechRecognition
    : null;

function wsUrl() {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/api/voice/ws`;
}

function wsProtocols() {
  const token = getToken() || "";
  // 浏览器 WebSocket 不能自定义 Header；用子协议携带 token，避免落在 URL 与访问日志里。
  return token ? ["teae-v1", `bearer.${token}`] : ["teae-v1"];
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
  const ttsEnabled = ref(false);
  const speaking = ref(false);
  const turns = ref([]);

  let socket = null;
  let recognition = null;
  let silenceTimer = null;
  let stopping = false;
  let pcm = null;
  let pcmStarting = false;
  let pendingResolve = null;
  let pendingReject = null;
  let readyTimer = null;
  // 断线重连：最多 3 次，指数退避；主动断开不重连。
  const MAX_RECONNECT = 3;
  let storedOptions = null;
  let manualClose = false;
  let reconnectTimer = null;
  let reconnectAttempt = 0;
  const reconnecting = ref(false);
  const audioQueue = [];
  let audioPlaying = false;
  let currentAudio = null;
  let currentAudioUrl = "";

  function cleanupAudio() {
    audioQueue.length = 0;
    audioPlaying = false;
    speaking.value = false;
    if (currentAudio) {
      try {
        currentAudio.pause();
        currentAudio.src = "";
      } catch (_error) {
        // 忽略
      }
      currentAudio = null;
    }
    if (currentAudioUrl) {
      try {
        URL.revokeObjectURL(currentAudioUrl);
      } catch (_error) {
        // 忽略
      }
      currentAudioUrl = "";
    }
  }

  function drainAudio() {
    if (audioPlaying || !audioQueue.length) return;
    const item = audioQueue.shift();
    if (!item) return;
    audioPlaying = true;
    speaking.value = true;
    let url = "";
    try {
      url = URL.createObjectURL(item.blob);
    } catch (_error) {
      audioPlaying = false;
      drainAudio();
      return;
    }
    currentAudioUrl = url;
    const audio = new Audio(url);
    currentAudio = audio;
    const finish = () => {
      audio.onended = null;
      audio.onerror = null;
      try {
        URL.revokeObjectURL(url);
      } catch (_error) {
        // 忽略
      }
      if (currentAudio === audio) currentAudio = null;
      if (currentAudioUrl === url) currentAudioUrl = "";
      audioPlaying = false;
      if (!audioQueue.length) speaking.value = false;
      drainAudio();
    };
    audio.onended = finish;
    audio.onerror = finish;
    applyPreferredSpeaker(audio).finally(() => {
      if (currentAudio !== audio) return;
      const played = audio.play();
      if (played && typeof played.catch === "function") played.catch(finish);
    });
  }

  function enqueueAudio(base64, mime) {
    if (!base64) return;
    try {
      const binary = atob(base64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
      audioQueue.push({ blob: new Blob([bytes], { type: mime || "audio/mpeg" }) });
      drainAudio();
    } catch (_error) {
      // 单句解码失败不影响后续句子
    }
  }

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
      case "tts.start":
        ttsEnabled.value = true;
        speaking.value = true;
        break;
      case "tts.delta":
        enqueueAudio(data.audio, data.mime);
        break;
      case "tts.end":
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
        cleanupAudio();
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

  function onOnline() {
    // 网络恢复时立即重连，不等退避计时器。
    if (manualClose || socket || !storedOptions) return;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    reconnectAttempt = 0;
    connect(storedOptions, { resetAttempt: false }).catch(() => {});
  }

  function connect(options = {}, { resetAttempt = true } = {}) {
    disconnect();
    manualClose = false;
    storedOptions = { ...options };
    if (resetAttempt) reconnectAttempt = 0;
    reconnecting.value = false;
    if (typeof window !== "undefined") {
      window.addEventListener("online", onOnline);
    }
    error.value = "";
    reply.value = "";
    finalText.value = "";
    partial.value = "";
    status.value = "connecting";
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(wsUrl(), wsProtocols());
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
        if (socket !== ws) return;
        send({
          type: "session.start",
          interview_id: options.interviewId || null,
          question_index: options.questionIndex || null,
          topic: options.topic || "实时语音预览",
          question: options.question || "请先做一个简短的自我介绍。",
          mode: options.mode || "chat",
          asr_mode: options.asrMode || "browser",
          sample_rate: 16000,
          tts_voice: options.ttsVoice || "female_warm",
          tts_rate: options.ttsRate || 1,
          language: options.language || "zh",
        });
      };

      ws.onmessage = (event) => {
        // 换题时会先断开旧连接再建新连接，旧连接的回调不能影响新会话。
        if (socket !== ws) return;
        if (typeof event.data !== "string") return;
        let data;
        try {
          data = JSON.parse(event.data);
        } catch (_error) {
          return;
        }
        if (data.type === "session.ready") {
          connected.value = true;
          reconnecting.value = false;
          reconnectAttempt = 0;
          if (reconnectTimer) {
            clearTimeout(reconnectTimer);
            reconnectTimer = null;
          }
          status.value = "ready";
          engine.value = data.llm_engine || "";
          ttsEnabled.value = Boolean(data.tts_configured);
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
        if (socket !== ws) return;
        setError("实时语音连接失败，请确认后端已启动");
      };

      ws.onclose = () => {
        // 旧连接的关闭事件不应清空新连接状态，也不应拒绝新连接的 Promise。
        if (socket !== ws) return;
        connected.value = false;
        stopRecognition(true);
        stopPcm(false);
        cleanupAudio();
        if (readyTimer) {
          clearTimeout(readyTimer);
          readyTimer = null;
        }
        pendingReject?.(new Error("实时语音连接已关闭"));
        pendingResolve = null;
        pendingReject = null;
        socket = null;
        if (manualClose) {
          status.value = "idle";
          return;
        }
        if (reconnectAttempt >= MAX_RECONNECT) {
          reconnecting.value = false;
          setError("实时语音连接已断开，请检查网络后重试");
          return;
        }
        reconnectAttempt += 1;
        reconnecting.value = true;
        status.value = "reconnecting";
        error.value = `连接中断，正在重连（${reconnectAttempt}/${MAX_RECONNECT}）`;
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          if (manualClose) return;
          // 重连不能重置计数，否则 MAX_RECONNECT 永远不会触发。
          connect(storedOptions || {}, { resetAttempt: false }).catch(() => {});
        }, Math.min(30000, 800 * 2 ** Math.max(0, reconnectAttempt - 1)));
      };
    });
  }

  function disconnect() {
    manualClose = true;
    reconnecting.value = false;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (typeof window !== "undefined") {
      window.removeEventListener("online", onOnline);
    }
    clearSilenceTimer();
    stopRecognition(true);
    stopPcm(false);
    cleanupAudio();
    // 主动断开时清空挂起的 Promise，避免把“用户切换题目”当成连接失败。
    if (readyTimer) {
      clearTimeout(readyTimer);
      readyTimer = null;
    }
    pendingResolve = null;
    pendingReject = null;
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

  function startListening(options = {}) {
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
    recognitionInstance.lang = options.lang || "zh-CN";
    recognitionInstance.continuous = true;
    recognitionInstance.interimResults = true;
    recognitionInstance.onspeechstart = () => {
      clearSilenceTimer();
      if (typeof options.onSpeechStart === "function") options.onSpeechStart();
    };
    recognitionInstance.onspeechend = () => {
      if (typeof options.onSpeechEnd === "function") options.onSpeechEnd();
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

  /** 只停止收音，不发送 turn.end（用于暂停 / 切题时静默收尾）。 */
  function stopListening() {
    if (status.value === "listening") stopRecognition(false);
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
    cleanupAudio();
    send({ type: "interrupt" });
  }

  /* ---------------- 服务端 ASR：麦克风 PCM 上行 ---------------- */
  async function startPcm() {
    if (!connected.value) {
      setError("请先连接实时语音服务");
      return;
    }
    // pcm 在多个 await 之后才赋值，用 starting 防止重复建流与 AudioContext 泄漏。
    if (pcm || pcmStarting) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setError("当前浏览器不支持麦克风采集");
      return;
    }
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      setError("当前浏览器不支持音频处理");
      return;
    }
    pcmStarting = true;
    let stream = null;
    let ctx = null;
    try {
      stream = await getMicStream({ echoCancellation: true, noiseSuppression: true, channelCount: 1 });
      ctx = new AudioCtx();
      await ctx.resume();
    } catch (_error) {
      if (stream) stream.getTracks().forEach((track) => track.stop());
      if (ctx) {
        try {
          ctx.close();
        } catch (_closeError) {
          // 忽略
        }
      }
      pcmStarting = false;
      setError("麦克风权限被拒绝或设备不可用");
      return;
    }
    try {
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
    } catch (_error) {
      stream.getTracks().forEach((track) => track.stop());
      try {
        ctx.close();
      } catch (_closeError) {
        // 忽略
      }
      setError("麦克风启动失败，请重试");
    } finally {
      pcmStarting = false;
    }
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
    reconnecting,
    partial,
    finalText,
    reply,
    error,
    engine,
    latency,
    interrupted,
    ttsEnabled,
    speaking,
    turns,
    connect,
    disconnect,
    startListening,
    stopListening,
    finishTurn,
    sendText,
    interrupt,
    startPcm,
    stopPcm,
  };
}
