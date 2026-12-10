<script setup>
import { computed, onMounted, ref } from "vue";
import { getSkillProfile } from "@/api/index.js";
import { DIMENSION_LABELS_EN } from "@/utils/labels.js";
import { formatDate } from "@/utils/format.js";
import { localeState } from "@/i18n/index.js";
import DimensionRadar from "@/components/report/DimensionRadar.vue";

const english = computed(() => localeState.locale === "en");
const loading = ref(true);
const errorText = ref("");
const data = ref(null);
const selectedTitle = ref("");

function dimensionLabel(label) {
  return english.value ? DIMENSION_LABELS_EN[label] || label : label;
}

const jobs = computed(() => (data.value && Array.isArray(data.value.jobs) ? data.value.jobs : []));
const selected = computed(
  () => jobs.value.find((item) => item.job_title === selectedTitle.value) || jobs.value[0] || null,
);
const radarDimensions = computed(() => {
  const list = (selected.value && selected.value.dimension_list) || [];
  return list.map((item) => ({
    key: item.key,
    label: dimensionLabel(item.label),
    value: Math.round(Number(item.value) || 0),
  }));
});
const overallDimensions = computed(() => {
  const list = (data.value && Array.isArray(data.value.dimensions) ? data.value.dimensions : []);
  return list.map((item) => ({
    key: item.key,
    label: dimensionLabel(item.label),
    value: Math.round(Number(item.value) || 0),
  }));
});
const skills = computed(() => (data.value && Array.isArray(data.value.skills) ? data.value.skills : []));
const maxAvg = computed(() =>
  jobs.value.reduce((max, item) => Math.max(max, Number(item.avg_score) || 0), 0),
);
const latestAt = computed(() =>
  jobs.value.reduce((latest, item) => (item.latest_at > latest ? item.latest_at : latest), ""),
);

function widthOf(value) {
  return Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
}

function selectJob(title) {
  selectedTitle.value = title;
}

onMounted(async () => {
  try {
    data.value = await getSkillProfile();
    selectedTitle.value = jobs.value[0]?.job_title || "";
  } catch (error) {
    errorText.value = (error && error.message) || "技能画像加载失败";
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <div class="page skills-page">
    <div class="page-head">
      <div>
        <h1>跨岗位技能画像</h1>
        <p class="page-sub">把不同岗位的练习放在一起看：哪些能力通用，哪些短板反复出现。</p>
      </div>
      <router-link to="/growth" class="btn btn-secondary">同岗位成长</router-link>
    </div>

    <div v-if="loading" class="card"><div class="loading">正在汇总跨岗位数据…</div></div>
    <div v-else-if="errorText" class="card">
      <div class="alert-box error">{{ errorText }}</div>
    </div>
    <div v-else-if="!jobs.length" class="empty-state">
      <div class="empty-title">还没有可汇总的练习记录</div>
      <p class="empty-text">完成一场面试后，这里会按岗位汇总六维得分与共性短板。</p>
      <router-link to="/start" class="btn btn-primary">先练一场</router-link>
    </div>
    <template v-else>
      <div class="skills-stats">
        <div class="skill-stat">
          <span class="skill-stat-label">覆盖岗位</span>
          <strong>{{ data.job_count }}</strong>
          <span class="skill-stat-hint">有报告记录的岗位</span>
        </div>
        <div class="skill-stat">
          <span class="skill-stat-label">练习场次</span>
          <strong>{{ data.sessions }}</strong>
          <span class="skill-stat-hint">{{ english ? `Latest ${latestAt ? formatDate(latestAt) : "—"}` : `最近一场 ${latestAt ? formatDate(latestAt) : "—"}` }}</span>
        </div>
        <div class="skill-stat">
          <span class="skill-stat-label">跨岗位均分</span>
          <strong>{{ data.overall.avg_score ?? "—" }}</strong>
          <span class="skill-stat-hint">全部已完成报告</span>
        </div>
      </div>

      <div class="skills-grid">
        <section class="card skills-jobs">
          <div class="card-head">
            <div>
              <h2 class="card-title">岗位对比</h2>
              <p class="muted">点一个岗位，右侧切换到该岗位的六维。</p>
            </div>
          </div>
          <button
            v-for="job in jobs"
            :key="job.job_title"
            type="button"
            class="job-line"
            :class="{ active: selected && job.job_title === selected.job_title }"
            @click="selectJob(job.job_title)"
          >
            <span class="job-line-head">
              <span class="job-line-name">{{ job.job_title }}</span>
              <span class="job-line-score">{{ job.avg_score }} 分</span>
            </span>
            <span class="job-line-meta">{{ english ? `${job.sessions} ${job.sessions === 1 ? "session" : "sessions"} · latest ${job.latest_score}` : `${job.sessions} 场 · 最近 ${job.latest_score} 分` }}</span>
            <span class="job-line-track">
              <i :style="{ width: `${maxAvg ? widthOf((job.avg_score / maxAvg) * 100) : 0}%` }"></i>
            </span>
          </button>
        </section>

        <section class="card skills-radar">
          <div class="card-head">
            <div>
              <h2 class="card-title">{{ selected ? selected.job_title : "全部岗位" }}</h2>
              <p class="muted">六维平均分，基于该岗位的已完成报告。</p>
            </div>
            <span class="badge badge-neutral">{{ english ? `${selected ? selected.sessions : 0} ${(selected ? selected.sessions : 0) === 1 ? "session" : "sessions"}` : `${selected ? selected.sessions : 0} 场` }}</span>
          </div>
          <DimensionRadar :dimensions="radarDimensions" />
          <div class="dim-list">
            <div v-for="item in radarDimensions" :key="item.key" class="dim-line">
              <span class="dim-line-name">{{ item.label }}</span>
              <span class="dim-line-track"><i :style="{ width: `${widthOf(item.value)}%` }"></i></span>
              <strong class="dim-line-value">{{ item.value }}</strong>
            </div>
          </div>
        </section>
      </div>

      <section class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">跨岗位共性短板</h2>
            <p class="muted">按知识点平均分从低到高排列，同一知识点出现在多个岗位时会合并。</p>
          </div>
          <span class="badge badge-neutral">{{ english ? `All roles · ${overallDimensions.length} dimensions` : `全部岗位 · ${overallDimensions.length} 维` }}</span>
        </div>
        <p v-if="!skills.length" class="muted">报告里还没有可汇总的知识点。</p>
        <div v-else class="skill-list">
          <div v-for="item in skills" :key="item.name" class="skill-row">
            <div class="skill-main">
              <span class="skill-name">{{ item.name }}</span>
              <span class="skill-meta">{{ english ? `${item.count} ${item.count === 1 ? "appearance" : "appearances"} · ${item.jobs.join(" / ")}` : `${item.count} 次出现 · ${item.jobs.join(" / ")}` }}</span>
              <span class="skill-track"><i :style="{ width: `${widthOf(item.score)}%` }"></i></span>
            </div>
            <strong class="skill-score">{{ item.score }}</strong>
          </div>
        </div>
      </section>

      <div class="actions skills-footer">
        <router-link to="/start" class="btn btn-primary btn-small">再练一场</router-link>
        <router-link to="/wrong-book" class="btn btn-ghost btn-small">去错题本</router-link>
      </div>
    </template>
  </div>
</template>

<style scoped>
.skills-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}

.skill-stat {
  padding: 18px 20px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.skill-stat-label {
  display: block;
  color: var(--text-muted);
  font-size: 12.5px;
}

.skill-stat strong {
  display: block;
  margin: 6px 0 2px;
  font-size: 30px;
  line-height: 1.1;
  letter-spacing: -0.02em;
}

.skill-stat-hint {
  color: var(--text-muted);
  font-size: 12px;
}

.skills-grid {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}

.skills-jobs {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.job-line {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease;
}

.job-line:hover {
  border-color: var(--text-soft);
}

.job-line.active {
  border-color: #4f46e5;
  background: color-mix(in srgb, #4f46e5 8%, var(--surface));
}

.job-line-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.job-line-name {
  font-size: 14px;
  font-weight: 600;
}

.job-line-score {
  font-size: 13px;
  font-weight: 700;
  color: #4f46e5;
}

.job-line-meta {
  color: var(--text-muted);
  font-size: 12px;
}

.job-line-track,
.dim-line-track,
.skill-track {
  display: block;
  height: 5px;
  border-radius: 999px;
  background: var(--surface-soft);
  overflow: hidden;
}

.job-line-track i,
.dim-line-track i,
.skill-track i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, #4f46e5, #7c73f2);
}

.skills-radar .card-head {
  border-bottom: 0;
  padding-bottom: 0;
}

.dim-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 14px;
}

.dim-line {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr) 40px;
  align-items: center;
  gap: 10px;
  font-size: 12.5px;
}

.dim-line-name {
  color: var(--text-soft);
}

.dim-line-value {
  text-align: right;
  font-size: 13px;
}

.skill-list {
  display: flex;
  flex-direction: column;
}

.skill-row {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 12px 0;
  border-bottom: 1px solid var(--border);
}

.skill-row:last-child {
  border-bottom: 0;
}

.skill-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.skill-name {
  font-size: 14px;
  font-weight: 600;
}

.skill-meta {
  color: var(--text-muted);
  font-size: 12px;
  overflow-wrap: anywhere;
}

.skill-score {
  min-width: 40px;
  font-size: 18px;
  text-align: right;
}

.skills-footer {
  margin-top: 18px;
}

@media (max-width: 900px) {
  .skills-grid {
    grid-template-columns: 1fr;
  }

  .skills-jobs {
    flex-direction: row;
    flex-wrap: wrap;
  }

  .skills-jobs .card-head {
    width: 100%;
  }

  .job-line {
    width: calc(50% - 4px);
  }
}

@media (max-width: 640px) {
  .skills-page > .page-head > .btn {
    width: 100%;
    min-height: 44px;
  }

  .skills-stats {
    grid-template-columns: 1fr;
    gap: 10px;
  }

  .job-line {
    width: 100%;
    min-height: 52px;
  }

  .dim-line {
    grid-template-columns: 76px minmax(0, 1fr) 36px;
  }

  .skills-footer .btn {
    min-height: 44px;
  }
}
</style>
