<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { getGrowth, getWeeklyReport, listInterviewJobTitles, listWrongQuestions } from "@/api/index.js";
import { useQuickStart } from "@/composables/useQuickStart.js";
import { recognitionSupported } from "@/composables/useInterviewMedia.js";
import { detectServerAsr } from "@/composables/useServerAsr.js";
import { useConsentModalStore } from "@/stores/consentModal.js";
import { useLatestOnly } from "@/composables/ui.js";
import { INTERVIEW_PRESET_KEY } from "@/stores/ui.js";
import { formatDate } from "@/utils/format.js";
import { track } from "@/utils/track.js";
import { DIMENSION_LABELS_EN, GROWTH_LEVEL_NAMES_EN } from "@/utils/labels.js";
import { localeState } from "@/i18n/index.js";
import ScoreTrendChart from "@/components/growth/ScoreTrendChart.vue";
import GrowthLadder from "@/components/growth/GrowthLadder.vue";

const MODE_LABELS = {
  quick: "快速",
  standard: "标准",
  deep: "深度",
  practice: "专项练习",
  normal: "标准",
  stress: "压力",
};

const STATUS_META = {
  improved: { label: "改善", tone: "verdict-pass" },
  remaining: { label: "仍需练", tone: "verdict-reject" },
  new: { label: "新出现", tone: "verdict-hold" },
};

const route = useRoute();
const router = useRouter();
const latest = useLatestOnly();
const { busy: quickBusy, error: quickError, startQuick } = useQuickStart();
const english = computed(() => localeState.locale === "en");

const jobOptions = ref([]);
const selectedJob = ref("");
const growth = ref(null);
const loading = ref(true);
const error = ref("");
const activeTab = ref("ladder");
// 周报与错题入口：数量懒加载一次，失败只隐藏数量。
const wrongOpen = ref(null);
const weeklyCount = ref(null);
async function loadQuickEntries() {
  try {
    const data = await listWrongQuestions({ status: "open", page_size: 1 });
    wrongOpen.value = Number(data && data.total) || 0;
  } catch (_error) {
    wrongOpen.value = null;
  }
  try {
    const data = await getWeeklyReport();
    weeklyCount.value = Number(data && data.current && data.current.interviews) || 0;
  } catch (_error) {
    weeklyCount.value = null;
  }
}
// 语音作答能力与当前选择：任一识别可用即可选语音，发起前可切换一次。
const serverAsrReady = ref(false);
const voiceSupported = computed(() => recognitionSupported || serverAsrReady.value);
const answerMode = ref(recognitionSupported ? "voice" : "text");

function chooseAnswerMode(mode) {
  if (mode === "voice" && !voiceSupported.value) return;
  answerMode.value = mode;
  useConsentModalStore().preferMedia = mode === "voice";
  track("voice_mode_selected", { source: "growth", mode });
}

const growthLevel = computed(() =>
  growth.value && growth.value.growth_level ? growth.value.growth_level : null,
);
const levelHistoryMap = computed(() => {
  const map = new Map();
  const history = (growthLevel.value && growthLevel.value.history) || [];
  history.forEach((item) => map.set(item.interview_id, item));
  return map;
});
const timelineWithLevels = computed(() =>
  timeline.value.map((item) => {
    const level = levelHistoryMap.value.get(item.interview_id);
    return {
      ...item,
      level: level ? level.code : "",
      promoted: level ? level.promoted : false,
    };
  }),
);

const sessions = computed(() => Number(growth.value && growth.value.sessions) || 0);
const summary = computed(() => (growth.value && growth.value.summary) || null);
const reference = computed(() => (growth.value && growth.value.reference) || null);
const timeline = computed(() =>
  growth.value && Array.isArray(growth.value.timeline) ? growth.value.timeline : [],
);
const dimensions = computed(() =>
  growth.value && Array.isArray(growth.value.dimensions) ? growth.value.dimensions : [],
);
const weakPoints = computed(() =>
  growth.value && Array.isArray(growth.value.weak_points) ? growth.value.weak_points : [],
);
const nextFocus = computed(() =>
  growth.value && Array.isArray(growth.value.next_focus) ? growth.value.next_focus : [],
);
const knownJob = computed(() =>
  jobOptions.value.some((item) => item.job_title === selectedJob.value),
);

/** 后端只回中文的维度名/等级名，英文模式在这里映射，避免页面中英混排。 */
function dimensionLabel(label) {
  return english.value ? DIMENSION_LABELS_EN[label] || label : label;
}

function levelLabel(level) {
  if (!level) return "";
  const name = english.value ? GROWTH_LEVEL_NAMES_EN[level.code] || level.name : level.name;
  return `${level.code} ${name}`;
}

const growthHint = computed(() => {
  const job = selectedJob.value || (english.value ? "this role" : "同岗位");
  return english.value
    ? `Complete one more interview for "${job}" to see your growth curve.`
    : `再完成 1 场「${job}」面试，就能看到成长曲线。`;
});

function deltaText(value) {
  if (value === null || value === undefined) return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return number > 0 ? `+${number}` : String(number);
}

function deltaClass(value) {
  if (value === null || value === undefined) return "";
  const number = Number(value);
  if (!Number.isFinite(number) || number === 0) return "";
  return number > 0 ? "up" : "down";
}

function modeLabel(mode) {
  return MODE_LABELS[mode] || mode || "面试";
}

function statusLabel(status) {
  return (STATUS_META[status] && STATUS_META[status].label) || "仍需练";
}

function statusTone(status) {
  return (STATUS_META[status] && STATUS_META[status].tone) || "verdict-hold";
}

async function loadJobTitles() {
  try {
    const data = await listInterviewJobTitles();
    jobOptions.value = (Array.isArray(data.items) ? data.items : [])
      .map((item) => ({
        job_title: String(item.job_title || "").trim(),
        count: Number(item.count) || 0,
      }))
      .filter((item) => item.job_title);
  } catch (_error) {
    jobOptions.value = [];
  }
}

async function loadGrowth(job) {
  error.value = "";
  loading.value = true;
  try {
    const data = await latest.guard(() => getGrowth(job, 10));
    if (data === undefined) return;
    growth.value = data;
    loading.value = false;
  } catch (err) {
    error.value = (err && err.message) || "成长数据加载失败";
    growth.value = null;
    loading.value = false;
  }
}

function onJobChange() {
  loadGrowth(selectedJob.value);
}

async function startGrowth() {
  if (!selectedJob.value || quickBusy.value) return;
  const useVoice = answerMode.value === "voice" && voiceSupported.value;
  useConsentModalStore().preferMedia = useVoice;
  const created = await startQuick(selectedJob.value, {
    source: "growth",
    speechInput: useVoice,
  });
  if (created && created.interview_id) {
    router.push(`/interview/${created.interview_id}?mode=quick&source=growth`);
  }
}

function startFull() {
  try {
    sessionStorage.setItem(
      INTERVIEW_PRESET_KEY,
      JSON.stringify({ jobTitle: selectedJob.value }),
    );
  } catch (_error) {
    // 隐私模式下忽略
  }
  router.push("/upload");
}

async function init() {
  await loadJobTitles();
  const fromQuery = typeof route.query.job === "string" ? route.query.job.trim() : "";
  if (fromQuery) {
    selectedJob.value = fromQuery;
  } else if (jobOptions.value.length) {
    selectedJob.value = jobOptions.value[0].job_title;
  }
  await loadGrowth(selectedJob.value);
  loadQuickEntries();
}

onMounted(() => {
  detectServerAsr().then((ok) => {
    serverAsrReady.value = ok;
    if (ok && !recognitionSupported) answerMode.value = "voice";
  });
  init();
});
</script>

<template>
  <main class="growth-page">
    <section class="wrap">
      <header class="page-head growth-head">
        <p class="kicker mono">同岗位成长</p>
        <div class="head-row">
          <div>
            <h1>成长</h1>
            <p class="sub">
              把最近 10 场同岗位面试放在一起，看分数走势和还没补上的点。
            </p>
          </div>
          <div v-if="jobOptions.length" class="job-picker">
            <label class="label" for="growth-job">岗位</label>
            <select id="growth-job" v-model="selectedJob" @change="onJobChange">
              <option v-if="selectedJob && !knownJob" :value="selectedJob">
                {{ selectedJob }}
              </option>
              <option
                v-for="item in jobOptions"
                :key="item.job_title"
                :value="item.job_title"
              >
                {{ item.job_title }}{{ english ? ` (${item.count} sessions)` : `（${item.count} 场）` }}
              </option>
            </select>
          </div>
          <div class="answer-mode">
            <span class="label">作答方式</span>
            <button
              type="button"
              class="btn btn-ghost btn-small"
              :disabled="!voiceSupported"
              @click="chooseAnswerMode(answerMode === 'voice' ? 'text' : 'voice')"
            >
              {{ answerMode === "voice" ? "语音（切换为文字）" : "文字（切换为语音）" }}
            </button>
            <span v-if="!voiceSupported" class="muted">当前环境不支持语音，将使用文字作答</span>
          </div>
        </div>
      </header>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="quickError" class="error" role="alert">{{ quickError }}</p>

      <div class="actions quick-entry-row">
        <router-link class="btn btn-ghost btn-small" to="/weekly" @click="track('entry_click', { source: 'growth_weekly' })">
          {{ english ? "This week's practice" : "本周训练" }}{{ weeklyCount != null ? (english ? ` (${weeklyCount} sessions)` : `（${weeklyCount} 场）`) : "" }}
        </router-link>
        <router-link class="btn btn-ghost btn-small" to="/wrong-book" @click="track('entry_click', { source: 'growth_wrong' })">
          {{ english ? "Wrong answers" : "错题本" }}{{ wrongOpen != null ? (english ? ` (${wrongOpen} questions)` : `（${wrongOpen} 题）`) : "" }}
        </router-link>
        <router-link class="btn btn-ghost btn-small" to="/skills" @click="track('entry_click', { source: 'growth_skills' })">
          {{ english ? "Cross-role profile" : "跨岗位画像" }}
        </router-link>
      </div>

      <div v-if="loading" class="empty">正在汇总成长数据…</div>

      <template v-else-if="!error && growth">
        <GrowthLadder :level="growthLevel" />

        <div v-if="sessions === 0" class="empty-card">
          <p class="empty-title">
            {{ selectedJob ? (english ? `No completed interviews for "${selectedJob}" yet` : `「${selectedJob}」还没有已完成的面试`) : (english ? "No interviews to review yet" : "还没有可复盘的面试") }}
          </p>
          <p class="muted">
            先完成一场面试，这里会有分数走势和薄弱点。
          </p>
          <div class="actions">
            <button
              v-if="selectedJob"
              type="button"
              class="btn btn-primary btn-small"
              :disabled="quickBusy"
              @click="startGrowth"
            >
              {{ quickBusy ? "正在创建…" : "再练同岗位" }}
            </button>
            <button
              type="button"
              class="btn btn-secondary btn-small"
              @click="startFull"
            >
              完整面试
            </button>
          </div>
        </div>

        <template v-else>
          <div class="stats">
            <div class="stat">
              <span class="stat-label mono">场次</span>
              <strong>{{ sessions }}</strong>
              <span class="stat-hint">已完成面试</span>
            </div>
            <div class="stat">
              <span class="stat-label mono">最近得分</span>
              <strong>{{ summary ? summary.latest_score : "—" }}</strong>
              <span class="stat-hint">{{ summary ? formatDate(summary.latest_at) : "" }}</span>
            </div>
            <div class="stat">
              <span class="stat-label mono">最佳得分</span>
              <strong>{{ summary ? summary.best_score : "—" }}</strong>
              <span class="stat-hint">历史最高</span>
            </div>
            <div class="stat">
              <span class="stat-label mono">较首场变化</span>
              <strong :class="deltaClass(summary && summary.total_delta)">
                {{ summary ? deltaText(summary.total_delta) : "—" }}
              </strong>
              <span class="stat-hint">
                首场 {{ summary ? summary.first_score : "—" }} 分
              </span>
            </div>
          </div>

          <p v-if="reference" class="hint-line">
            同岗位参考带 {{ reference.low }}–{{ reference.high }} 分（本人 {{ reference.sessions }} 场均分 {{ reference.average }}，非行业标准）
          </p>

          <nav class="growth-tabs" aria-label="成长数据分段">
            <button type="button" :class="{ on: activeTab === 'ladder' }" @click="activeTab = 'ladder'">阶梯</button>
            <button type="button" :class="{ on: activeTab === 'trend' }" @click="activeTab = 'trend'">趋势</button>
            <button type="button" :class="{ on: activeTab === 'weak' }" @click="activeTab = 'weak'">薄弱</button>
            <button type="button" :class="{ on: activeTab === 'sessions' }" @click="activeTab = 'sessions'">场次</button>
          </nav>

          <p v-if="sessions === 1" class="hint-line">
            {{ growthHint }}
          </p>

          <section v-show="activeTab === 'trend'" class="panel">
            <div class="panel-head">
              <h2>得分曲线</h2>
              <span class="mono muted">最近 {{ sessions }} 场</span>
            </div>
            <ScoreTrendChart :items="timelineWithLevels" />
          </section>

          <div v-show="['trend', 'weak'].includes(activeTab)" class="two-col">
            <section class="panel">
              <div class="panel-head">
                <h2>六维变化</h2>
                <span class="mono muted">首次 → 最近</span>
              </div>
              <p v-if="!dimensions.length" class="muted">暂无维度数据。</p>
              <div v-else class="dimension-list">
                <div
                  v-for="item in dimensions"
                  :key="item.key"
                  class="dimension-row"
                >
                  <span class="dim-name">{{ dimensionLabel(item.label) }}</span>
                  <span class="dim-value">
                    {{ item.first ?? "—" }} → {{ item.latest ?? "—" }}
                  </span>
                  <span class="dim-delta" :class="deltaClass(item.delta)">
                    {{ deltaText(item.delta) }}
                  </span>
                </div>
              </div>
            </section>

            <section class="panel">
              <div class="panel-head">
                <h2>薄弱点状态</h2>
                <span class="mono muted">最多 8 条</span>
              </div>
              <p v-if="!weakPoints.length" class="muted">
                完成更多面试后会自动汇总薄弱知识点。
              </p>
              <div v-else class="weak-list">
                <div
                  v-for="item in weakPoints"
                  :key="item.name"
                  class="weak-row"
                >
                  <span class="weak-name">{{ item.name }}</span>
                  <span class="badge" :class="statusTone(item.status)">
                    {{ statusLabel(item.status) }}
                  </span>
                  <span class="weak-score">{{ item.score }} 分</span>
                  <span class="weak-count">作答 {{ item.count }} 次</span>
                  <span class="weak-delta" :class="deltaClass(item.delta)">
                    {{ deltaText(item.delta) }}
                  </span>
                </div>
              </div>
            </section>
          </div>

          <section v-show="activeTab === 'weak'" class="panel">
            <div class="panel-head">
              <h2>下一步练什么</h2>
            </div>
            <ol v-if="nextFocus.length" class="focus-list">
              <li v-for="(item, index) in nextFocus" :key="index">{{ item }}</li>
            </ol>
            <p v-else class="muted">还没有明确建议，再练一场看看。</p>
            <div class="actions">
              <button
                v-if="selectedJob"
                type="button"
                class="btn btn-primary btn-small"
                :disabled="quickBusy"
                @click="startGrowth"
              >
                {{ quickBusy ? "正在创建…" : "再练同岗位" }}
              </button>
              <button
                type="button"
                class="btn btn-secondary btn-small"
                @click="startFull"
              >
                完整面试
              </button>
            </div>
          </section>

          <section v-show="activeTab === 'sessions'" class="panel">
            <div class="panel-head">
              <h2>场次时间线</h2>
              <span class="mono muted">最近 {{ sessions }} 场</span>
            </div>
            <div class="timeline">
              <router-link
                v-for="item in timeline"
                :key="item.interview_id"
                class="timeline-row"
                :to="`/report/${item.interview_id}`"
              >
                <span class="time-date">{{ formatDate(item.created_at) }}</span>
                <span class="time-mode">{{ modeLabel(item.mode) }}</span>
                <span v-if="levelHistoryMap.get(item.interview_id)" class="time-level">
                  {{ levelLabel(levelHistoryMap.get(item.interview_id)) }}
                  <b v-if="levelHistoryMap.get(item.interview_id).promoted">{{ english ? "Promoted" : "晋级" }}</b>
                </span>
                <span class="time-score">{{ item.total_score }} 分</span>
                <span class="time-delta" :class="deltaClass(item.delta)">
                  {{ deltaText(item.delta) }}
                </span>
                <span class="time-link">查看报告 →</span>
              </router-link>
            </div>
          </section>
        </template>
      </template>
    </section>
  </main>
</template>

<style scoped>
.growth-page {
  min-height: calc(100vh - 64px);
  padding: 48px 0 96px;
}

.wrap {
  width: min(1080px, calc(100% - 48px));
  margin: 0 auto;
}

.kicker {
  margin: 0 0 12px;
  color: var(--signal);
  font-size: 11px;
  letter-spacing: 0.16em;
}

.head-row {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
}

.growth-head {
  display: block;
}

.growth-head h1 {
  margin: 0;
  color: var(--ink);
  font-family: var(--serif);
  font-size: clamp(34px, 4.6vw, 56px);
  font-weight: 600;
  letter-spacing: -0.04em;
  line-height: 1.08;
}

.sub {
  max-width: 620px;
  margin: 16px 0 0;
  color: var(--muted);
  font-size: 14px;
  line-height: 1.85;
}

.job-picker {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 0 0 auto;
  min-width: 200px;
  max-width: 100%;
}

.job-picker select {
  width: 100%;
  padding: 8px 10px;
}

.answer-mode {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 0 0 auto;
}

.answer-mode .btn {
  white-space: nowrap;
}

.quick-entry-row {
  margin: 12px 0 4px;
}

.stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 1px;
  margin: 32px 0 28px;
  border: 1px solid var(--line);
  background: var(--line);
}

.stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 18px 20px;
  background: var(--paper);
}

.stat-label {
  color: var(--muted);
  font-size: 10px;
  letter-spacing: 0.1em;
}

.stat strong {
  color: var(--ink);
  font-family: var(--serif);
  font-size: 34px;
  font-weight: 600;
  line-height: 1;
}

.stat-hint {
  color: var(--muted);
  font-size: 11px;
}

.stat strong.up,
.dim-delta.up,
.weak-delta.up,
.time-delta.up {
  color: #2f7d4a;
}

.stat strong.down,
.dim-delta.down,
.weak-delta.down,
.time-delta.down {
  color: #b42318;
}

.hint-line {
  margin: -8px 0 20px;
  color: var(--muted);
  font-size: 12px;
}

.panel {
  margin-top: 18px;
  padding: 22px 24px;
  border: 1px solid var(--line);
  background: var(--paper);
}

.panel-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.panel-head h2 {
  margin: 0;
  color: var(--ink);
  font-family: var(--serif);
  font-size: 22px;
  font-weight: 600;
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}

.dimension-list {
  display: grid;
  gap: 10px;
}

.dimension-row {
  display: grid;
  grid-template-columns: 74px 1fr auto;
  align-items: center;
  gap: 12px;
}

.dim-name {
  color: var(--ink-2);
  font-size: 12px;
}

.dim-value {
  color: var(--ink);
  font-family: var(--mono);
  font-size: 13px;
}

.dim-delta {
  color: var(--muted);
  font-family: var(--mono);
  font-size: 12px;
  text-align: right;
}

.weak-list {
  display: grid;
  gap: 0;
}

.weak-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding: 10px 0;
  border-bottom: 1px solid var(--line);
}

.weak-row:last-child {
  border-bottom: 0;
}

.weak-name {
  flex: 1 1 120px;
  color: var(--ink);
  font-size: 13px;
  overflow-wrap: anywhere;
}

.weak-score {
  color: var(--signal);
  font-family: var(--mono);
  font-size: 13px;
}

.weak-count {
  color: var(--muted);
  font-size: 11px;
}

.weak-delta {
  color: var(--muted);
  font-family: var(--mono);
  font-size: 12px;
}

.focus-list {
  margin: 0;
  padding-left: 20px;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.95;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 18px;
}

.timeline {
  display: grid;
}

.timeline-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px 14px;
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
  color: var(--ink-2);
  text-decoration: none;
}

.timeline-row:last-child {
  border-bottom: 0;
}

.timeline-row:hover {
  color: var(--ink);
}

.time-date {
  flex: 1 1 150px;
  font-size: 13px;
}

.time-mode {
  color: var(--muted);
  font-size: 11px;
}

.time-score {
  color: var(--ink);
  font-family: var(--mono);
  font-size: 13px;
}

.time-delta {
  color: var(--muted);
  font-family: var(--mono);
  font-size: 12px;
}

.time-link {
  margin-left: auto;
  color: var(--ink-2);
  font-size: 12px;
}

.empty-card {
  margin-top: 24px;
  padding: 44px 24px;
  border: 1px solid var(--line);
  text-align: center;
}

.empty-title {
  margin: 0 0 6px;
  color: var(--ink);
  font-family: var(--serif);
  font-size: 24px;
}

.empty {
  padding: 52px 0;
  color: var(--muted);
  text-align: center;
}

.muted {
  color: var(--muted);
  font-size: 12px;
}

.error {
  color: #b42318;
  font-size: 13px;
}

@media (max-width: 820px) {
  .head-row {
    flex-direction: column;
    align-items: flex-start;
  }

  .job-picker {
    width: 100%;
    min-width: 0;
  }

  .stats {
    grid-template-columns: repeat(2, 1fr);
  }

  .two-col {
    grid-template-columns: 1fr;
  }

  .dimension-row {
    grid-template-columns: 64px 1fr auto;
    gap: 8px;
  }
}

@media (max-width: 520px) {
  .growth-page {
    padding-top: 28px;
  }

  .wrap {
    width: calc(100% - 32px);
  }

  .panel {
    padding: 18px 16px;
  }

  .panel-head {
    flex-wrap: wrap;
    align-items: flex-start;
  }

  .stats {
    grid-template-columns: 1fr;
  }

  .actions .btn {
    width: 100%;
    min-height: 44px;
  }
}

.growth-tabs {
  display: flex;
  gap: 8px;
  margin: 18px 0 4px;
  overflow-x: auto;
}

.growth-tabs button {
  min-height: 38px;
  padding: 0 16px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface);
  color: var(--ink-2);
  font-size: 13px;
  white-space: nowrap;
  cursor: pointer;
}

.growth-tabs button.on {
  border-color: var(--signal);
  background: var(--signal);
  color: var(--on-accent);
}

.time-level {
  color: var(--signal);
  font-size: 11px;
}

.time-level b {
  margin-left: 4px;
  padding: 1px 5px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--signal) 12%, transparent);
  font-weight: 600;
}
</style>

<style scoped>
/* ==== STUDIO GRID：成长页最终视觉层 ==== */
.growth-page {
  background: var(--bg);
  color: var(--text);
}

.growth-page .wrap {
  width: min(1240px, calc(100% - 48px));
}

.growth-head h1 {
  font-family: var(--sans);
  font-weight: 800;
  letter-spacing: -0.05em;
  color: var(--text);
}

.kicker {
  color: var(--accent);
  font-family: var(--mono);
}

.sub {
  color: var(--text-muted);
}

.stats {
  border-color: var(--border);
  background: var(--border);
}

.stat {
  background: var(--surface);
}

.stat strong {
  font-family: var(--sans);
  font-weight: 800;
  color: var(--text);
}

.stat-label,
.stat-hint {
  color: var(--text-muted);
  font-family: var(--mono);
}

.panel {
  border-color: var(--border);
  border-radius: var(--r);
  background: var(--surface);
}

.panel-head h2 {
  font-family: var(--sans);
  font-weight: 800;
  color: var(--text);
}

.empty-card {
  border-color: var(--border);
  border-radius: var(--r);
  background: var(--surface);
}

.empty-title {
  font-family: var(--sans);
  color: var(--text);
}

.dim-name,
.focus-list,
.timeline-row {
  color: var(--text-soft);
}

.weak-name,
.time-score {
  color: var(--text);
}

.growth-tabs button {
  border-radius: var(--r-sm);
  border-color: var(--border);
  background: var(--surface);
  color: var(--text-soft);
}

.growth-tabs button.on {
  border-color: var(--accent);
  background: var(--accent);
  color: var(--on-accent);
}
</style>
