<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { getInterview } from "@/api/index.js";
import { track } from "@/utils/track.js";
import { ensureConsents } from "@/composables/useConsents.js";
import { useQuickStart } from "@/composables/useQuickStart.js";
import { useInterviewMedia, describeMediaError, recognitionSupported } from "@/composables/useInterviewMedia.js";
import { detectServerAsr } from "@/composables/useServerAsr.js";
import { useConsentModalStore } from "@/stores/consentModal.js";
import { useNotice } from "@/composables/ui.js";
import {
  applyPreferredSpeakerToContext,
  getPreferredMicId,
  getPreferredSpeakerId,
  listAudioDevices,
  micConstraints,
  setPreferredMicId,
  setPreferredSpeakerId,
} from "@/utils/audioDevices.js";
import AlertBox from "@/components/ui/AlertBox.vue";

const route = useRoute();
const router = useRouter();
const id = computed(() => route.params.id || "");
const isQuick = computed(() => !id.value && route.query.quick === "1");
const { notice, show, clear } = useNotice();

const phase = ref(isQuick.value ? "quick" : "loading"); // loading | notfound | ready | quick
const data = ref(null);
// 手机端默认收起设备检测，把首屏留给面试信息与进入按钮；桌面端保持展开。
const deviceOpen = ref(!window.matchMedia("(max-width: 640px)").matches);
const errorMessage = ref("");
let interviewStarted = false;

/* ---------------- 极速体验（无需面试 id） ---------------- */
const { jobs: QUICK_JOBS, busy: quickBusy, error: quickError, needRegister: quickNeedRegister, startQuick } = useQuickStart();
// 报告页复练会带 job 参数：优先预选，不在内置岗位里时临时加入可选列表。
const jobParam = String(route.query.job || "").trim().slice(0, 20);
const quickJobs = ref(
  jobParam && !QUICK_JOBS.includes(jobParam) ? [jobParam, ...QUICK_JOBS] : [...QUICK_JOBS],
);
const quickJob = ref(jobParam || QUICK_JOBS[0]);
const quickAnswerMode = ref(recognitionSupported ? "voice" : "text"); // text | voice
const serverAsrReady = ref(false);
const quickVoiceSupported = computed(() => recognitionSupported || serverAsrReady.value);

/** 作答方式切换：同步采集偏好，并记录选择位置。 */
function chooseQuickAnswerMode(mode) {
  if (mode === "voice" && !quickVoiceSupported.value) return;
  quickAnswerMode.value = mode;
  useConsentModalStore().preferMedia = mode === "voice";
  track("voice_mode_selected", { source: "prepare", mode });
}

async function startSelectedQuick() {
  clear();
  // 选了语音问答时，进场授权弹窗默认勾选音视频采集。
  useConsentModalStore().preferMedia = quickAnswerMode.value === "voice";
  const created = await startQuick(quickJob.value, {
    source: "prepare",
    speechInput: quickAnswerMode.value === "voice",
  });
  if (created && created.interview_id) {
    router.replace(`/interview/${created.interview_id}?mode=quick`);
  } else if (quickError.value) {
    show(quickError.value);
  }
}

const { notice: _n, ...media } = useInterviewMedia({ onNotice: show });

const caps = reactive({
  camera: "unknown",
  microphone: "unknown",
  speaker: "unknown",
  speakerLabel: "未检测",
  browserSupported: true,
  browserCpu: false,
  browserMemory: false,
  browserCores: 0,
  browserMemoryLabel: "未知",
});
const audioDevices = reactive({
  inputs: [],
  outputs: [],
  outputSelectable: true,
});

async function refreshAudioDevices() {
  const data = await listAudioDevices();
  audioDevices.inputs = data.inputs;
  audioDevices.outputs = data.outputs;
  audioDevices.outputSelectable = data.outputSelectable;
}

function chooseMic(deviceId) {
  setPreferredMicId(deviceId);
  if (env.running) startCheck();
}

function chooseSpeaker(deviceId) {
  setPreferredSpeakerId(deviceId);
}
const env = reactive({
  running: false,
  brightness: null,
  noise: null,
  face: null,
  multi: null,
  statusText: "",
  speed: null,
  speedText: "",
  trialRecording: null,
  videoStarted: false,
});

let checkStream = null;
let audioContext = null;
let analyser = null;
let dataArray = null;
let detectTimer = null;
let faceDetector = null;
let trialTimer = null;

const modeLabel = computed(() => {
  const map = {
    quick: "快速面试",
    standard: "标准面试",
    deep: "深度面试",
    normal: "标准面试",
    practice: "专项练习",
    stress: "压力面试",
  };
  return map[data.value && data.value.mode] || "模拟面试";
});
const settings = computed(() => (data.value && data.value.settings) || {});
const answerMinutes = computed(() => Math.round((Number(settings.value.answer_seconds) || 180) / 60));
const canStart = computed(() => {
  if (!data.value) return false;
  if (data.value.status === "finished") return false;
  const c = media.consent();
  if (c.media) {
    return caps.camera !== "checking" && env.videoStarted;
  }
  return true;
});

function goHistory() {
  router.push("/history");
}

let loadSeq = 0;

async function load() {
  const seq = ++loadSeq;
  clear();
  if (!id.value) {
    phase.value = "notfound";
    errorMessage.value = "缺少面试编号，无法加载面试。";
    return;
  }
  phase.value = "loading";
  const ok = await ensureConsents();
  if (seq !== loadSeq) return;
  if (!ok) {
    router.back();
    return;
  }
  try {
    const interview = await getInterview(id.value);
    if (seq !== loadSeq) return;
    if (interview.status === "finished") {
      router.replace(`/report/${id.value}`);
      return;
    }
    data.value = interview;
    checkBrowserCaps();
    checkDevices();
    refreshAudioDevices();
    runSpeedTest();
    phase.value = "ready";
    track("prepare_start", { mode: interview.mode });
    if (media.consent().media) {
      startCheck();
    }
  } catch (error) {
    if (seq !== loadSeq) return;
    if (error.status === 404) {
      phase.value = "notfound";
      errorMessage.value = error.message || "面试不存在或已被删除。";
      return;
    }
    phase.value = "notfound";
    errorMessage.value = error.message || "面试加载失败";
  }
}

watch(id, () => {
  stopCheck();
  load();
});
onMounted(() => {
  navigator.mediaDevices?.addEventListener?.("devicechange", refreshAudioDevices);
  detectServerAsr().then((ok) => {
    serverAsrReady.value = ok;
    if (ok && !recognitionSupported) quickAnswerMode.value = "voice";
  });
  if (isQuick.value) {
    phase.value = "quick";
    return;
  }
  load();
});
onUnmounted(() => {
  navigator.mediaDevices?.removeEventListener?.("devicechange", refreshAudioDevices);
  if (id.value && data.value && !interviewStarted) {
    track("prepare_abandon", { mode: data.value.mode });
  }
  stopCheck();
});

/* ---------------- 浏览器能力 ---------------- */
function checkBrowserCaps() {
  caps.browserSupported = Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  const mem = navigator.deviceMemory || 0;
  caps.browserMemory = mem >= 4;
  caps.browserMemoryLabel = mem ? `${mem} GB` : "未知";
  caps.browserCores = navigator.hardwareConcurrency || 0;
  caps.browserCpu = caps.browserCores >= 4;
}

/* ---------------- 设备枚举 ---------------- */
async function checkDevices() {
  if (!(navigator.mediaDevices && navigator.mediaDevices.enumerateDevices)) {
    caps.camera = caps.microphone = caps.speaker = "unsupported";
    caps.speakerLabel = "浏览器不支持设备检测";
    return;
  }
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    const cameras = devices.filter((d) => d.kind === "videoinput");
    const mics = devices.filter((d) => d.kind === "audioinput");
    const speakers = devices.filter((d) => d.kind === "audiooutput");
    caps.camera = cameras.length ? "ok" : "missing";
    caps.microphone = mics.length ? "ok" : "missing";
    if (speakers.length) {
      caps.speaker = "ok";
      caps.speakerLabel = speakers[0].label || "检测到扬声器";
    } else {
      caps.speaker = "missing";
      caps.speakerLabel = "未检测到扬声器";
    }
  } catch (_error) {
    caps.camera = caps.microphone = caps.speaker = "unknown";
    caps.speakerLabel = "设备检测失败";
  }
}

/* ---------------- 网速测试 ---------------- */
async function runSpeedTest() {
  const start = Date.now();
  try {
    await fetch("/api/health", { cache: "no-store" });
    const ms = Date.now() - start;
    env.speed = ms;
    env.speedText = ms < 300 ? `网络良好（约 ${ms}ms）` : ms < 800 ? `网络一般（约 ${ms}ms）` : `网络较慢（约 ${ms}ms）`;
  } catch (_error) {
    env.speed = null;
    env.speedText = "网速检测失败";
  }
}

/* ---------------- 环境检测 ---------------- */
function stopCheck() {
  if (detectTimer) {
    clearInterval(detectTimer);
    detectTimer = null;
  }
  if (trialTimer) {
    clearTimeout(trialTimer);
    trialTimer = null;
  }
  if (analyser) {
    try {
      analyser.disconnect();
    } catch (_error) {
      // 忽略
    }
    analyser = null;
  }
  if (audioContext && audioContext.state !== "closed") {
    audioContext.close().catch(() => {});
  }
  audioContext = null;
  if (checkStream) {
    checkStream.getTracks().forEach((track) => track.stop());
    checkStream = null;
  }
  env.running = false;
  env.videoStarted = false;
  media.releaseMedia();
}

function detectBrightness(video, canvas, context) {
  context.drawImage(video, 0, 0, 160, 120);
  let brightness = 0;
  try {
    const imageData = context.getImageData(0, 0, 160, 120).data;
    for (let i = 0; i < imageData.length; i += 4) {
      brightness += (imageData[i] + imageData[i + 1] + imageData[i + 2]) / 3;
    }
    const avg = brightness / (imageData.length / 4);
    env.brightness = Math.round(avg);
    return avg;
  } catch (_error) {
    return null;
  }
}

function detectNoise() {
  if (!analyser) return;
  analyser.getByteTimeDomainData(dataArray);
  let sum = 0;
  for (let i = 0; i < dataArray.length; i += 1) {
    const v = (dataArray[i] - 128) / 128;
    sum += v * v;
  }
  const rms = Math.sqrt(sum / dataArray.length);
  env.noise = Math.round(rms * 100);
}

async function detectFace(video) {
  try {
    if (!faceDetector) {
      if (typeof window.FaceDetector !== "function") {
        env.face = null;
        env.multi = null;
        return;
      }
      faceDetector = new window.FaceDetector();
    }
    const faces = await faceDetector.detect(video);
    const count = Array.isArray(faces) ? faces.length : 0;
    env.face = count > 0;
    env.multi = count > 1;
  } catch (_error) {
    env.face = null;
    env.multi = null;
  }
}

function startTrialRecording(video) {
  if (!media.cameraSupported || !checkStream) return;
  const videoTrack = checkStream.getVideoTracks()[0];
  const audioTrack = checkStream.getAudioTracks()[0];
  if (!videoTrack) return;
  const trialStream = new MediaStream([videoTrack]);
  if (audioTrack) trialStream.addTrack(audioTrack);
  if (!window.MediaRecorder) {
    env.trialRecording = { size: 0, started: false };
    return;
  }
  const mime = ["video/webm;codecs=vp8,opus", "video/webm", "video/mp4"].find(
    (m) => MediaRecorder.isTypeSupported(m),
  );
  let recorder;
  try {
    recorder = new MediaRecorder(trialStream, mime ? { mimeType: mime } : undefined);
  } catch (_error) {
    env.trialRecording = { size: 0, started: false };
    return;
  }
  const chunks = [];
  recorder.ondataavailable = (event) => {
    if (event.data && event.data.size) chunks.push(event.data);
  };
  recorder.onstop = () => {
    const blob = new Blob(chunks, { type: mime || "video/webm" });
    env.trialRecording = { size: blob.size, started: true };
    video.srcObject = checkStream;
    video.play().catch(() => {});
  };
  try {
    recorder.start();
  } catch (_error) {
    env.trialRecording = { size: 0, started: false };
    return;
  }
  trialTimer = setTimeout(() => {
    if (recorder && recorder.state !== "inactive") {
      try {
        recorder.stop();
      } catch (_error) {
        // 忽略
      }
    }
  }, 10000);
}

async function startCheck() {
  stopCheck();
  env.running = true;
  env.statusText = "正在请求摄像头与麦克风权限…";
  try {
    checkStream = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 640 } },
      audio: micConstraints(),
    });
  } catch (error) {
    if (error && error.name === "OverconstrainedError" && getPreferredMicId()) {
      setPreferredMicId("");
    }
    env.statusText = describeMediaError(error);
    env.running = false;
    return;
  }
  refreshAudioDevices();
  const canvas = document.createElement("canvas");
  canvas.width = 160;
  canvas.height = 120;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  try {
    audioContext = new AudioCtx();
    const source = audioContext.createMediaStreamSource(checkStream);
    analyser = audioContext.createAnalyser();
    analyser.fftSize = 1024;
    source.connect(analyser);
    dataArray = new Uint8Array(analyser.fftSize);
  } catch (_error) {
    analyser = null;
  }
  env.statusText = "检测中…";
  detectTimer = setInterval(() => {
    const videoEl = document.getElementById("env-preview");
    if (!videoEl || videoEl.readyState < 2) return;
    const brightness = detectBrightness(videoEl, canvas, context);
    detectNoise();
    detectFace(videoEl);
    let text = "环境检测中…";
    if (brightness !== null) {
      if (brightness < 35) text = "光线偏暗";
      else if (brightness > 230) text = "光线过亮";
      else text = "光线正常";
    }
    if (env.noise !== null) {
      text += env.noise > 50 ? " · 环境较吵" : " · 环境安静";
    }
    if (env.face === false) text += " · 未检测到人脸";
    if (env.multi) text += " · 检测到多人";
    env.statusText = text;
  }, 1500);
  const videoEl = document.getElementById("env-preview");
  if (videoEl) {
    videoEl.srcObject = checkStream;
    videoEl.play().catch(() => {});
    env.videoStarted = true;
  }
  // 延迟启动录音也要纳入 trialTimer，否则 2 秒内切设备/重开检测会残留一条录音流。
  trialTimer = setTimeout(() => startTrialRecording(videoEl), 2000);
}

/* ---------------- 扬声器自检（播放一段 1 秒正弦音） ---------------- */
async function testSpeaker() {
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) {
    show("当前浏览器不支持音频播放自检。", "warning");
    return;
  }
  try {
    const ctx = new AudioCtx();
    await applyPreferredSpeakerToContext(ctx);
    const oscillator = ctx.createOscillator();
    const gain = ctx.createGain();
    oscillator.frequency.value = 440;
    oscillator.type = "sine";
    gain.gain.value = 0.05;
    oscillator.connect(gain);
    gain.connect(ctx.destination);
    oscillator.start();
    oscillator.stop(ctx.currentTime + 1);
    oscillator.onended = () => {
      ctx.close().catch(() => {});
    };
    show("已播放提示音，如果没听到请检查音量或扬声器连接。", "info");
  } catch (_error) {
    show("扬声器自检失败。", "warning");
  }
}

function startInterview() {
  interviewStarted = true;
  router.push(`/interview/${id.value}`);
}
function skipToInterview() {
  interviewStarted = true;
  router.push(`/interview/${id.value}`);
}
</script>

<template>
  <section class="page">
    <AlertBox :tone="notice.tone" :message="notice.message" />

    <template v-if="phase === 'loading'">
      <p class="muted">加载中…</p>
    </template>

    <template v-else-if="phase === 'quick'">
      <div class="page-head">
        <div>
          <h1>5 分钟极速体验</h1>
          <p class="page-sub">不用上传简历，选一个岗位就能开始。</p>
        </div>
      </div>

      <div class="card quick-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">极速体验</h2>
            <p class="muted">5 道核心题 · 约 5 分钟 · 默认语音作答 · 无需上传文件</p>
          </div>
        </div>
        <div class="quick-jobs">
          <button
            v-for="job in quickJobs"
            :key="job"
            type="button"
            class="quick-job"
            :class="{ active: quickJob === job }"
            :disabled="quickBusy"
            @click="quickJob = job"
          >
            {{ job }}
          </button>
        </div>
        <p class="muted">作答方式</p>
        <div class="quick-jobs">
          <button
            type="button"
            class="quick-job"
            :class="{ active: quickAnswerMode === 'voice' }"
            :disabled="quickBusy || !quickVoiceSupported"
            @click="chooseQuickAnswerMode('voice')"
          >
            语音作答{{ quickVoiceSupported ? "（推荐）" : "（当前浏览器不支持）" }}
          </button>
          <button
            type="button"
            class="quick-job"
            :class="{ active: quickAnswerMode === 'text' }"
            :disabled="quickBusy"
            @click="chooseQuickAnswerMode('text')"
          >
            文字作答
          </button>
        </div>
        <div class="actions">
          <button type="button" class="btn btn-primary btn-large" :disabled="quickBusy" @click="startSelectedQuick">
            {{ quickBusy ? "正在为你准备 5 道题…" : "开始 5 分钟体验" }}
          </button>
          <router-link class="btn btn-ghost" to="/report/sample">先看看示例报告</router-link>
        </div>
        <p v-if="quickNeedRegister" class="field-hint">
          游客体验次数已用完，<router-link to="/login">注册</router-link>后可继续练习并保留记录。
        </p>
        <p class="field-hint">游客可直接体验 2 场；登录后可解锁完整面试与报告。</p>
      </div>
    </template>

    <template v-else-if="phase === 'notfound'">
      <AlertBox tone="error" :message="errorMessage" />
      <div class="actions">
        <router-link class="btn btn-primary" to="/history">返回历史记录</router-link>
        <router-link class="btn btn-secondary" to="/upload">新建面试</router-link>
      </div>
    </template>

    <template v-else-if="phase === 'ready' && data">
      <div class="page-head">
        <div>
          <h1>面试准备</h1>
          <p class="page-sub">先检查设备和网络。检测都在本机完成，画面不会上传。</p>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">面试信息</h2>
            <p class="muted">确认岗位和题量，没问题就开始。</p>
          </div>
        </div>
        <dl class="info-list">
          <div><dt>岗位</dt><dd>{{ data.job_title || "模拟面试" }}</dd></div>
          <div><dt>模式</dt><dd>{{ modeLabel }}<span v-if="data.mode === 'stress'" class="badge verdict-reject">压力面试</span></dd></div>
          <div><dt>语言</dt><dd>{{ data.language_label || (data.language === 'en' ? 'English' : data.language === 'bilingual' ? '中英双语' : '中文') }}</dd></div>
          <div><dt>题量</dt><dd>{{ data.question_total || data.questions?.length || 0 }} 题</dd></div>
          <div><dt>单题时长</dt><dd>{{ answerMinutes }} 分钟 / 题（含准备）</dd></div>
          <div><dt>动态追问</dt><dd>{{ settings.dynamic_followup === false ? "关闭" : "开启" }}</dd></div>
          <div><dt>视频录制</dt><dd>{{ settings.video_recording ? "开启" : "关闭" }}</dd></div>
          <div><dt>作答方式</dt><dd>{{ settings.speech_input ? "语音问答（麦克风）" : "文字作答" }}<template v-if="settings.dual_assessment"> · 技术双考核（代码文本）</template></dd></div>
          <div><dt>计时方式</dt><dd>{{ settings.strict_timing === false ? "宽松（超时可继续作答）" : "严格（超时自动提交）" }}</dd></div>
        </dl>
      </div>

      <div class="card" v-if="media.consent().media">
        <div class="card-head">
          <div>
            <h2 class="card-title">设备与环境检测</h2>
            <p class="muted">画面和声音只在本机检测，不保存，也不上传。</p>
          </div>
          <button type="button" class="btn btn-ghost btn-small" @click="deviceOpen = !deviceOpen">
            {{ deviceOpen ? "收起检测" : "展开检测" }}
          </button>
        </div>

        <div v-show="deviceOpen" class="device-body">
        <div class="device-grid">
          <div class="device-item">
            <div class="device-name">摄像头</div>
            <div class="device-status" :class="`status-${caps.camera}`">
              {{ caps.camera === "ok" ? "正常" : caps.camera === "missing" ? "未检测到" : caps.camera === "checking" ? "检测中" : "未知" }}
            </div>
          </div>
          <div class="device-item">
            <div class="device-name">麦克风</div>
            <div class="device-status" :class="`status-${caps.microphone}`">
              {{ caps.microphone === "ok" ? "正常" : caps.microphone === "missing" ? "未检测到" : "未知" }}
            </div>
            <select
              class="device-select"
              aria-label="选择麦克风"
              :value="getPreferredMicId()"
              @change="chooseMic($event.target.value)"
            >
              <option value="">系统默认麦克风</option>
              <option v-for="(item, index) in audioDevices.inputs" :key="item.deviceId" :value="item.deviceId">
                {{ item.label || `麦克风 ${index + 1}` }}
              </option>
            </select>
          </div>
          <div class="device-item">
            <div class="device-name">扬声器</div>
            <div class="device-status" :class="`status-${caps.speaker}`">{{ caps.speakerLabel }}</div>
            <select
              class="device-select"
              aria-label="选择扬声器"
              :value="getPreferredSpeakerId()"
              :disabled="!audioDevices.outputSelectable"
              @change="chooseSpeaker($event.target.value)"
            >
              <option value="">{{ audioDevices.outputSelectable ? "系统默认扬声器" : "当前浏览器不支持选择扬声器" }}</option>
              <option v-for="(item, index) in audioDevices.outputs" :key="item.deviceId" :value="item.deviceId">
                {{ item.label || `扬声器 ${index + 1}` }}
              </option>
            </select>
            <button type="button" class="btn btn-ghost btn-small" @click="testSpeaker">播放测试音</button>
          </div>
          <div class="device-item">
            <div class="device-name">浏览器</div>
            <div class="device-status" :class="caps.browserSupported ? 'status-ok' : 'status-missing'">
              {{ caps.browserSupported ? "支持" : "不支持摄像头 API" }}
            </div>
            <span class="muted">CPU {{ caps.browserCores }} 核 · 内存 {{ caps.browserMemoryLabel }}</span>
          </div>
        </div>
        <p class="field-hint">语音作答、实时语音和服务端识别用所选麦克风；浏览器自带语音识别由系统默认设备决定。面试官语音（服务端合成）和测试音走所选扬声器；浏览器朗读由系统默认设备决定。</p>

        <div v-if="env.running || env.videoStarted" class="env-preview-wrap">
          <video id="env-preview" class="camera-preview" autoplay playsinline muted></video>
        </div>

        <div class="env-list">
          <div class="env-row">
            <span class="env-label">光线</span>
            <span class="env-value">{{ env.brightness === null ? "检测中" : env.brightness < 35 ? "偏暗" : env.brightness > 230 ? "过亮" : "正常" }}</span>
          </div>
          <div class="env-row">
            <span class="env-label">环境噪音</span>
            <span class="env-value">{{ env.noise === null ? "检测中" : env.noise > 50 ? "较吵" : "安静" }}</span>
          </div>
          <div class="env-row">
            <span class="env-label">人脸检测</span>
            <span class="env-value">{{ env.face === null ? "不支持" : env.face ? "已检测到" : "未检测到" }}</span>
          </div>
          <div class="env-row">
            <span class="env-label">多人检测</span>
            <span class="env-value">{{ env.multi === null ? "不支持" : env.multi ? "检测到多人" : "正常" }}</span>
          </div>
          <div class="env-row">
            <span class="env-label">网速</span>
            <span class="env-value">{{ env.speedText || "检测中" }}</span>
          </div>
          <div class="env-row">
            <span class="env-label">试录 10 秒</span>
            <span class="env-value">
              <template v-if="env.trialRecording">{{ env.trialRecording.started ? `成功（${(env.trialRecording.size / 1024).toFixed(1)} KB）` : "录制未启动" }}</template>
              <template v-else>等待中…</template>
            </span>
          </div>
        </div>
        <p class="field-hint" v-if="env.statusText">{{ env.statusText }}</p>
        </div>
      </div>

      <div class="card" v-else>
        <div class="card-head">
          <div>
            <h2 class="card-title">纯文本作答模式</h2>
            <p class="muted">已关闭音视频采集授权，将跳过设备与环境检测，直接以纯文本作答。可在「个人中心 → 授权管理」重新开启。</p>
          </div>
        </div>
      </div>

      <div class="actions">
        <button type="button" class="btn btn-primary" :disabled="!canStart" @click="startInterview">{{ settings.speech_input ? "开始语音面试" : "开始面试" }}</button>
        <button type="button" class="btn btn-secondary" @click="skipToInterview">跳过检测，直接开始</button>
        <router-link class="btn btn-ghost" to="/history">返回历史记录</router-link>
      </div>
    </template>
  </section>
</template>

<style scoped>
.quick-jobs {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin: 4px 0 16px;
}

.quick-job {
  padding: 12px 22px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-soft);
  color: inherit;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease, color 0.15s ease;
}

.quick-job:hover:not(:disabled) {
  border-color: var(--primary);
}

.quick-job.active {
  border-color: var(--text);
  background: var(--text);
  color: var(--bg);
}

.quick-job:disabled {
  cursor: not-allowed;
  opacity: 0.7;
}

@media (max-width: 640px) {
  .quick-jobs {
    flex-direction: column;
  }

  .quick-job {
    width: 100%;
  }

  /* 进入面试间是这一页唯一的主动作，固定在拇指可达区。 */
  .actions {
    position: sticky;
    bottom: 0;
    z-index: 5;
    gap: 8px;
    padding: 12px 0 calc(12px + env(safe-area-inset-bottom, 0px));
    background: linear-gradient(180deg, transparent, var(--bg) 22%);
  }
}
</style>
