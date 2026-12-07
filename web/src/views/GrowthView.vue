<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { getGrowth, listInterviewJobTitles } from "@/api/index.js";
import { useQuickStart } from "@/composables/useQuickStart.js";
import { useLatestOnly } from "@/composables/ui.js";
import { INTERVIEW_PRESET_KEY } from "@/stores/ui.js";
import { formatDate } from "@/utils/format.js";
import ScoreTrendChart from "@/components/growth/ScoreTrendChart.vue";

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

const jobOptions = ref([]);
const selectedJob = ref("");
const growth = ref(null);
const loading = ref(true);
const error = ref("");

const sessions = computed(() => Number(growth.value && growth.value.sessions) || 0);
const summary = computed(() => (growth.value && growth.value.summary) || null);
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
  const created = await startQuick(selectedJob.value, {
    source: "growth",
    speechInput: true,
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
}

onMounted(init);
</script>

<template>
  <main class="growth-page">
    <section class="wrap">
      <header class="page-head growth-head">
        <p class="kicker mono">同岗位成长 / GROWTH</p>
        <div class="head-row">
          <div>
            <h1>成长</h1>
            <p class="sub">
              按岗位汇总最近 10 场已完成面试，看分数走势、六维变化和仍需补齐的薄弱点。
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
                {{ item.job_title }}（{{ item.count }} 场）
              </option>
            </select>
          </div>
        </div>
      </header>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="quickError" class="error" role="alert">{{ quickError }}</p>

      <div v-if="loading" class="empty">正在汇总成长数据…</div>

      <template v-else-if="!error && growth">
        <div v-if="sessions === 0" class="empty-card">
          <p class="empty-title">
            {{ selectedJob ? `「${selectedJob}」还没有已完成的面试` : "还没有可复盘的面试" }}
          </p>
          <p class="muted">
            完成至少一场面试后，这里会汇总分数走势、六维变化与薄弱点。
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

          <p v-if="sessions === 1" class="hint-line">
            再完成 1 场「{{ selectedJob || "同岗位" }}」面试，就能看到成长曲线。
          </p>

          <section class="panel">
            <div class="panel-head">
              <h2>得分曲线</h2>
              <span class="mono muted">最近 {{ sessions }} 场</span>
            </div>
            <ScoreTrendChart :items="timeline" />
          </section>

          <div class="two-col">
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
                  <span class="dim-name">{{ item.label }}</span>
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

          <section class="panel">
            <div class="panel-head">
              <h2>下一步练什么</h2>
            </div>
            <ol v-if="nextFocus.length" class="focus-list">
              <li v-for="(item, index) in nextFocus" :key="index">{{ item }}</li>
            </ol>
            <p v-else class="muted">暂无明确建议，先再练一场。</p>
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

          <section class="panel">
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
</style>
