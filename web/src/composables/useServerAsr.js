/**
 * 服务端 ASR 录音兜底：浏览器不支持 SpeechRecognition 时使用。
 *
 * 只负责录音与上传，不参与评分、TTS 与实时 WebSocket 链路；
 * 识别的文本由调用方写回现有答题框，保持原有提交逻辑不变。
 */
import { ref } from "vue";
import { getAsrStatus, transcribeAudio } from "@/api/asr.js";
import { getMicStream } from "@/utils/audioDevices.js";

let statusPromise = null;

export function detectServerAsr(force = false) {
  if (!statusPromise || force) {
    statusPromise = getAsrStatus()
      .then((data) => Boolean(data && data.configured))
      .catch(() => false);
  }
  return statusPromise;
}

function canRecord() {
  return (
    typeof MediaRecorder !== "undefined" &&
    Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)
  );
}

function pickMimeType() {
  if (typeof MediaRecorder === "undefined" || !MediaRecorder.isTypeSupported) return "";
  const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/wav"];
  return candidates.find((type) => MediaRecorder.isTypeSupported(type)) || "";
}

function writeAscii(view, offset, value) {
  for (let index = 0; index < value.length; index += 1) {
    view.setUint8(offset + index, value.charCodeAt(index));
  }
}

function encodeWav(samples, sampleRate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeAscii(view, 8, "WAVE");
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeAscii(view, 36, "data");
  view.setUint32(40, samples.length * 2, true);
  let offset = 44;
  for (let index = 0; index < samples.length; index += 1) {
    const sample = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(offset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    offset += 2;
  }
  return new Blob([view], { type: "audio/wav" });
}

/** 把浏览器录制的 webm/mp4 转成 16k 单声道 WAV，服务端 Vosk 才能直接识别。 */
async function toWavBlob(blob) {
  const AudioCtor = window.AudioContext || window.webkitAudioContext;
  const OfflineCtor = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  if (!AudioCtor || !OfflineCtor) return { blob, name: "answer.webm" };
  let context = null;
  try {
    context = new AudioCtor();
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const rate = 16000;
    const frames = Math.max(1, Math.ceil(decoded.duration * rate));
    const offline = new OfflineCtor(1, frames, rate);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const rendered = await offline.startRendering();
    return { blob: encodeWav(rendered.getChannelData(0), rate), name: "answer.wav" };
  } catch (_error) {
    return { blob, name: "answer.webm" };
  } finally {
    // 解码失败也要释放 AudioContext，浏览器同时可用的上下文数量有限。
    if (context) {
      try {
        await context.close();
      } catch (_error) {
        // 已关闭或尚未创建完成时忽略。
      }
    }
  }
}

export function useServerAsr() {
  const available = ref(false);
  const checking = ref(false);
  const recording = ref(false);
  const busy = ref(false);
  const error = ref("");

  let recorder = null;
  let chunks = [];
  let stream = null;
  let starting = false;

  async function detect(force = false) {
    checking.value = true;
    try {
      available.value = await detectServerAsr(force);
      return available.value;
    } finally {
      checking.value = false;
    }
  }

  function stopTracks() {
    if (stream) {
      stream.getTracks().forEach((track) => track.stop());
      stream = null;
    }
  }

  async function start() {
    // recording 在 await 之后才置位；用 starting 挡住快速双击造成的重复录音流。
    if (recording.value || starting) return;
    starting = true;
    try {
      error.value = "";
      if (!available.value) await detect();
      if (!available.value) throw new Error("服务端语音识别未配置");
      if (!canRecord()) throw new Error("当前浏览器不支持录音");
      stream = await getMicStream({ channelCount: 1 });
      const mimeType = pickMimeType();
      recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      chunks = [];
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size) chunks.push(event.data);
      };
      recorder.start();
      recording.value = true;
    } catch (err) {
      recorder = null;
      chunks = [];
      stopTracks();
      throw err;
    } finally {
      starting = false;
    }
  }

  function cancel() {
    if (recorder) {
      try {
        recorder.onstop = null;
        recorder.onerror = null;
        if (recorder.state !== "inactive") recorder.stop();
      } catch (_error) {
        // 已停止时忽略。
      }
    }
    recorder = null;
    chunks = [];
    recording.value = false;
    stopTracks();
  }

  async function stop() {
    if (!recorder || !recording.value) return "";
    busy.value = true;
    error.value = "";
    try {
      const blob = await new Promise((resolve, reject) => {
        recorder.onstop = () => {
          resolve(new Blob(chunks, { type: recorder.mimeType || "audio/webm" }));
        };
        recorder.onerror = () => reject(new Error("录音失败，请重试"));
        recorder.stop();
      });
      recording.value = false;
      stopTracks();
      if (!blob.size) throw new Error("录音内容为空，请再说一次");

      const converted = await toWavBlob(blob);
      const form = new FormData();
      form.append("file", converted.blob, converted.name);
      const result = await transcribeAudio(form);
      const text = String((result && result.text) || "").trim();
      if (!text) throw new Error("没有识别到内容，请再说一次");
      return text;
    } catch (err) {
      error.value = (err && err.message) || "语音识别失败";
      throw err;
    } finally {
      busy.value = false;
      recording.value = false;
      chunks = [];
      recorder = null;
      stopTracks();
    }
  }

  return { available, checking, recording, busy, error, detect, start, stop, cancel };
}
