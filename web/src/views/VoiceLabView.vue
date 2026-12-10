<script setup>
/**
 * P1 实时语音链路预览页。
 * 不写入面试数据，只验证 WebSocket 建连、转写上行与 LLM 文本流式回推。
 */
import { computed, onUnmounted, ref } from "vue";
import { useRealtimeVoice } from "@/composables/useRealtimeVoice.js";

const question = ref("请用一分钟介绍一下你最近做过的项目，以及你个人负责的部分。");
const topic = ref("实时语音预览");
const mode = ref("browser");
const typed = ref("");

const {
  status,
  connected,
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
  finishTurn,
  sendText,
  interrupt,
  startPcm,
  stopPcm,
} = useRealtimeVoice();

const STATUS_LABELS = {
  idle: "未连接",
  connecting: "连接中",
  reconnecting: "重连中",
  ready: "就绪",
  listening: "正在聆听",
  thinking: "思考中",
  streaming: "回复中",
  error: "连接异常",
};

const statusText = computed(() => STATUS_LABELS[status.value] || status.value);
const listening = computed(() => status.value === "listening");
const busy = computed(() => ["connecting", "reconnecting", "thinking", "streaming"].includes(status.value));
const canListen = computed(() => mode.value === "browser" && !busy.value);

async function connectVoice() {
  try {
    await connect({ asrMode: mode.value, question: question.value, topic: topic.value });
  } catch (_error) {
    // 失败信息已由组合式函数写入 error。
  }
}

function toggleListen() {
  if (listening.value) finishTurn();
  else startListening();
}

function togglePcm() {
  if (listening.value) stopPcm(true);
  else startPcm();
}

function sendTyped() {
  const value = typed.value.trim();
  if (!value) return;
  sendText(value);
  typed.value = "";
}

function closeSession() {
  disconnect();
}

onUnmounted(() => disconnect());
</script>

<template>
  <section class="rt-page">
    <header class="rt-head">
      <p class="rt-kicker">实时语音</p>
      <h1>实时语音预览</h1>
      <p class="rt-sub">
        WebSocket 网关 + 流式 LLM + 流式 TTS。主面试流程已接入 ack 模式；评分与落库仍走原面试流程。
      </p>
    </header>

    <div class="rt-grid">
      <section class="rt-card">
        <div class="rt-field">
          <label class="rt-label" for="rt-question">当前题目</label>
          <textarea
            id="rt-question"
            v-model="question"
            rows="3"
            :disabled="connected"
            placeholder="输入一道面试题"
          ></textarea>
        </div>

        <div class="rt-field">
          <label class="rt-label" for="rt-mode">上行模式</label>
          <select id="rt-mode" v-model="mode" :disabled="connected">
            <option value="browser">浏览器识别（推荐，无需 ASR 配置）</option>
            <option value="server">服务端 ASR（需配置 ASR_PROVIDER）</option>
          </select>
        </div>

        <div class="rt-actions">
          <button type="button" class="rt-btn rt-btn-primary" :disabled="busy" @click="connectVoice">
            {{ connected ? "重新连接" : "连接语音服务" }}
          </button>
          <template v-if="mode === 'browser'">
            <button type="button" class="rt-btn" :disabled="!connected || !canListen" @click="toggleListen">
              {{ listening ? "结束本轮" : "开始说话" }}
            </button>
          </template>
          <template v-else>
            <button type="button" class="rt-btn" :disabled="!connected || busy" @click="togglePcm">
              {{ listening ? "结束本轮" : "开始录音" }}
            </button>
          </template>
          <button type="button" class="rt-btn" :disabled="!connected" @click="interrupt">打断</button>
          <button type="button" class="rt-btn rt-btn-ghost" :disabled="!connected" @click="closeSession">断开</button>
        </div>

        <div class="rt-field">
          <label class="rt-label" for="rt-text">直接输入文本</label>
          <div class="rt-send">
            <input
              id="rt-text"
              v-model="typed"
              :disabled="!connected || busy"
              placeholder="没有麦克风时可直接输入一句回答"
              @keydown.enter="sendTyped"
            />
            <button type="button" class="rt-btn rt-btn-small" :disabled="!connected || busy || !typed.trim()" @click="sendTyped">
              发送
            </button>
          </div>
        </div>

        <div class="rt-meta">
          <span class="rt-pill" :class="`is-${status}`">
            <span class="rt-dot" aria-hidden="true"></span>{{ statusText }}
          </span>
          <span class="rt-meta-item">引擎：{{ engine || "-" }}</span>
          <span class="rt-meta-item">耗时：{{ latency === null ? "-" : `${latency}ms` }}</span>
          <span class="rt-meta-item">服务端 TTS：{{ ttsEnabled ? (speaking ? "播报中" : "已启用") : "未配置" }}</span>
        </div>

        <p v-if="error" class="rt-error" role="status">{{ error }}</p>
        <p v-else-if="interrupted" class="rt-hint">上一轮回复已打断，可以继续说话或输入。</p>
        <p v-else class="rt-hint">
          P1 验收点：建连成功、转写回填、回复逐字出现、可打断。TTS 与自动评分在后续阶段接入。
        </p>
      </section>

      <section class="rt-card rt-stage">
        <div class="rt-block">
          <div class="rt-block-head">
            <h2>实时转写</h2>
            <span>{{ finalText.length }} 字</span>
          </div>
          <p class="rt-transcript">
            <span v-if="finalText">{{ finalText }}</span>
            <span v-if="partial" class="rt-partial">{{ finalText ? " " : "" }}{{ partial }}<span class="rt-caret" aria-hidden="true"></span></span>
            <span v-if="!finalText && !partial" class="rt-placeholder">连接后点「开始说话」，识别内容会出现在这里。</span>
          </p>
        </div>

        <div class="rt-block">
          <div class="rt-block-head">
            <h2>面试官回复</h2>
            <span v-if="status === 'streaming'">流式输出中</span>
          </div>
          <p class="rt-reply">
            {{ reply || "回复会逐字出现在这里。" }}<span v-if="status === 'streaming'" class="rt-caret" aria-hidden="true"></span>
          </p>
        </div>

        <div v-if="turns.length" class="rt-history">
          <h3>本轮记录</h3>
          <div v-for="(turn, index) in turns" :key="index" class="rt-turn">
            <p class="rt-turn-q">Q{{ index + 1 }} · {{ turn.answer }}</p>
            <p class="rt-turn-a">{{ turn.reply }}</p>
            <p class="rt-turn-meta">{{ turn.engine }} · {{ turn.latency_ms }}ms</p>
          </div>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.rt-page {
  max-width: 1080px;
  margin: 0 auto;
  padding: 40px 20px 80px;
  color: var(--cue-ink, #1d1d1f);
}

.rt-head {
  margin-bottom: 24px;
}

.rt-kicker {
  margin: 0 0 10px;
  font-size: 11px;
  letter-spacing: 0.22em;
  color: var(--cue-muted, #7a7368);
}

.rt-head h1 {
  margin: 0;
  font-size: 34px;
  line-height: 1.15;
  letter-spacing: -0.02em;
}

.rt-sub {
  margin: 10px 0 0;
  max-width: 640px;
  font-size: 14px;
  line-height: 1.7;
  color: var(--cue-muted, #7a7368);
}

.rt-grid {
  display: grid;
  grid-template-columns: 1.02fr 0.98fr;
  gap: 18px;
  align-items: start;
}

.rt-card {
  padding: 22px;
  border: 1px solid var(--cue-line, #e3ddd2);
  border-radius: 18px;
  background: var(--cue-paper, #faf7f1);
  box-shadow: 0 16px 40px rgba(35, 28, 18, 0.05);
}

.rt-field {
  margin-bottom: 16px;
}

.rt-label {
  display: block;
  margin-bottom: 7px;
  font-size: 12px;
  letter-spacing: 0.08em;
  color: var(--cue-muted, #7a7368);
}

.rt-field textarea,
.rt-field select,
.rt-send input {
  width: 100%;
  box-sizing: border-box;
  padding: 11px 12px;
  border: 1px solid var(--cue-line, #e3ddd2);
  border-radius: 10px;
  background: #fff;
  color: inherit;
  font: inherit;
  font-size: 14px;
  line-height: 1.6;
}

.rt-field textarea {
  resize: vertical;
}

.rt-field textarea:focus,
.rt-field select:focus,
.rt-send input:focus {
  outline: 2px solid rgba(164, 52, 42, 0.18);
  outline-offset: 1px;
}

.rt-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 16px;
}

.rt-btn {
  padding: 9px 14px;
  border: 1px solid var(--cue-line, #e3ddd2);
  border-radius: 999px;
  background: #fff;
  color: inherit;
  font: inherit;
  font-size: 13px;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease, opacity 0.15s ease;
}

.rt-btn:hover:not(:disabled) {
  background: #f2ece2;
}

.rt-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.rt-btn-primary {
  border-color: var(--cue-ink, #1d1d1f);
  background: var(--cue-ink, #1d1d1f);
  color: var(--cue-paper, #faf7f1);
}

.rt-btn-primary:hover:not(:disabled) {
  background: #333;
}

.rt-btn-ghost {
  border-style: dashed;
}

.rt-btn-small {
  padding: 8px 12px;
  white-space: nowrap;
}

.rt-send {
  display: flex;
  gap: 8px;
}

.rt-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 14px;
  align-items: center;
  padding-top: 12px;
  border-top: 1px dashed var(--cue-line, #e3ddd2);
  font-size: 12px;
  color: var(--cue-muted, #7a7368);
}

.rt-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border: 1px solid var(--cue-line, #e3ddd2);
  border-radius: 999px;
  background: #fff;
}

.rt-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #b9b1a4;
}

.rt-pill.is-ready .rt-dot,
.rt-pill.is-listening .rt-dot,
.rt-pill.is-streaming .rt-dot {
  background: #3f8f5a;
}

.rt-pill.is-thinking .rt-dot,
.rt-pill.is-connecting .rt-dot {
  background: #c58a2a;
}

.rt-pill.is-error .rt-dot {
  background: var(--cue-red-deep, #a4342a);
}

.rt-error {
  margin: 12px 0 0;
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(164, 52, 42, 0.08);
  color: var(--cue-red-deep, #a4342a);
  font-size: 13px;
  line-height: 1.6;
}

.rt-hint {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--cue-muted, #7a7368);
}

.rt-stage {
  min-height: 420px;
}

.rt-block + .rt-block {
  margin-top: 20px;
  padding-top: 20px;
  border-top: 1px dashed var(--cue-line, #e3ddd2);
}

.rt-block-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.rt-block-head h2 {
  margin: 0;
  font-size: 15px;
  letter-spacing: 0.02em;
}

.rt-block-head span {
  font-size: 11px;
  color: var(--cue-muted, #7a7368);
}

.rt-transcript,
.rt-reply {
  margin: 0;
  min-height: 92px;
  font-size: 15px;
  line-height: 1.8;
  white-space: pre-wrap;
  word-break: break-word;
}

.rt-partial {
  color: var(--cue-muted, #7a7368);
}

.rt-placeholder {
  color: #b3aa9c;
}

.rt-reply {
  padding-left: 14px;
  border-left: 2px solid var(--cue-red-deep, #a4342a);
}

.rt-caret {
  display: inline-block;
  width: 2px;
  height: 1em;
  margin-left: 2px;
  vertical-align: -0.12em;
  background: currentColor;
  animation: rt-blink 1s steps(2, start) infinite;
}

@keyframes rt-blink {
  to {
    visibility: hidden;
  }
}

.rt-history {
  margin-top: 22px;
  padding-top: 18px;
  border-top: 1px dashed var(--cue-line, #e3ddd2);
}

.rt-history h3 {
  margin: 0 0 10px;
  font-size: 12px;
  letter-spacing: 0.12em;
  color: var(--cue-muted, #7a7368);
}

.rt-turn + .rt-turn {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid rgba(227, 221, 210, 0.6);
}

.rt-turn-q,
.rt-turn-a {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
}

.rt-turn-q {
  color: var(--cue-muted, #7a7368);
}

.rt-turn-a {
  margin-top: 4px;
}

.rt-turn-meta {
  margin: 5px 0 0;
  font-size: 11px;
  color: #b3aa9c;
}

@media (max-width: 860px) {
  .rt-grid {
    grid-template-columns: 1fr;
  }

  .rt-head h1 {
    font-size: 28px;
  }
}
</style>
