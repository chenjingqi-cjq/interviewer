<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { getCatalogJob, getCatalogJobs } from "@/api/index.js";
import { DIMENSION_NAMES, DIMENSION_NAMES_EN } from "@/utils/labels.js";
import { localeState } from "@/i18n/index.js";

const route = useRoute();
const router = useRouter();
const english = computed(() => localeState.locale === "en");

const list = ref(null);
const detail = ref(null);
const selectedId = ref("");
const loading = ref(true);
const detailLoading = ref(false);
const errorText = ref("");
const detailError = ref("");

const jobs = computed(() => (list.value && Array.isArray(list.value.items) ? list.value.items : []));
const tiers = computed(() => (list.value && Array.isArray(list.value.source_tiers) ? list.value.source_tiers : []));
const feedbackDays = computed(() => Number(list.value && list.value.feedback_sla_days) || 7);
const selectedJob = computed(() => jobs.value.find((item) => item.id === selectedId.value) || null);

function titleOf(job) {
  if (!job) return "";
  return english.value ? job.title_en || job.title : job.title;
}
function dimensionLabel(key) {
  return english.value ? DIMENSION_NAMES_EN[key] || DIMENSION_NAMES[key] || key : DIMENSION_NAMES[key] || key;
}
function difficultyLabel(value) {
  if (!english.value) return value;
  const map = { "基础": "Basic", "进阶": "Advanced", "挑战": "Challenging" };
  return map[value] || value;
}
function sourceLabel(source) {
  if (!source) return "";
  return english.value ? source.label_en || source.label : source.label;
}
function sourceNote(source) {
  if (!source) return "";
  return english.value ? source.note_en || source.note : source.note;
}
function sourceCountText(job) {
  if (!Array.isArray(job.sources) || !job.sources.length) return "";
  return job.sources
    .map((item) => `${english.value ? item.label_en || item.label : item.label} ${item.count}`)
    .join(" · ");
}

async function loadDetail(jobId) {
  if (!jobId) {
    detail.value = null;
    return;
  }
  detailLoading.value = true;
  detailError.value = "";
  try {
    detail.value = await getCatalogJob(jobId, english.value ? "en" : "zh");
  } catch (error) {
    detail.value = null;
    detailError.value = (error && error.message) || "岗位样例加载失败";
  } finally {
    detailLoading.value = false;
  }
}

function selectJob(jobId) {
  if (!jobId || jobId === selectedId.value) return;
  selectedId.value = jobId;
  router.replace({ path: `/catalog/${jobId}` });
  loadDetail(jobId);
}

function startPractice() {
  const job = detail.value || selectedJob.value;
  if (!job) return;
  router.push({ path: "/start", query: { job: job.title } });
}

// 切换语言后重新取一次数据：题目与评分点由接口按 lang 返回英文版本。
watch(english, async () => {
  if (!list.value) return;
  try {
    list.value = await getCatalogJobs(english.value ? "en" : "zh");
  } catch (_error) {
    return;
  }
  if (selectedId.value) loadDetail(selectedId.value);
});

watch(
  () => route.params.id,
  (value) => {
    const id = String(value || "");
    if (id && id !== selectedId.value && jobs.value.some((item) => item.id === id)) {
      selectedId.value = id;
      loadDetail(id);
    }
  },
);

onMounted(async () => {
  try {
    list.value = await getCatalogJobs(english.value ? "en" : "zh");
    const requested = String(route.params.id || "");
    const initial = jobs.value.some((item) => item.id === requested) ? requested : jobs.value[0]?.id || "";
    selectedId.value = initial;
    if (initial) {
      if (!requested) router.replace({ path: `/catalog/${initial}` });
      await loadDetail(initial);
    }
  } catch (error) {
    errorText.value = (error && error.message) || "岗位样例加载失败";
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <div class="page catalog-page">
    <div class="page-head">
      <div>
        <h1>岗位题目样例</h1>
        <p class="page-sub">10 个常见岗位的题目与评分点，每题标注来源类型与每点给分依据。</p>
      </div>
      <router-link to="/coverage" class="btn btn-secondary">行业覆盖</router-link>
    </div>

    <div v-if="loading" class="card"><div class="loading">加载中…</div></div>
    <div v-else-if="errorText" class="card">
      <div class="alert-box error">{{ errorText }}</div>
    </div>
    <template v-else>
      <div class="card catalog-note">
        <div class="note-head">
          <h2 class="card-title">出题与评分口径</h2>
          <span class="badge badge-neutral">{{ english ? `Updated ${list.updated_at || "—"}` : `更新于 ${list.updated_at || "—"}` }}</span>
        </div>
        <p class="muted catalog-statement">{{ list.coverage_statement }}</p>
        <p class="catalog-sla">
          <template v-if="english">
            Question feedback is handled within <strong>{{ feedbackDays }}</strong> days; overdue items trigger an admin reminder.
          </template>
          <template v-else>
            题目反馈承诺 <strong>{{ feedbackDays }}</strong> 天内处理，超时会触发管理员提醒。
          </template>
        </p>
        <div class="tier-list">
          <div v-for="tier in tiers" :key="tier.key" class="tier-item">
            <span class="tier-badge" :class="`tier-${tier.key}`">{{ english ? tier.label_en || tier.label : tier.label }}</span>
            <span class="tier-note">{{ english ? tier.note_en || tier.note : tier.note }}</span>
          </div>
        </div>
      </div>

      <div class="catalog-layout">
        <aside class="card catalog-side">
          <h2 class="card-title">选择岗位</h2>
          <button
            v-for="job in jobs"
            :key="job.id"
            type="button"
            class="job-chip"
            :class="{ active: job.id === selectedId }"
            @click="selectJob(job.id)"
          >
            <span class="job-chip-title">{{ titleOf(job) }}</span>
            <span class="job-chip-meta">{{ english ? `${job.domain} · ${job.question_count} questions` : `${job.domain} · ${job.question_count} 题` }}</span>
          </button>
        </aside>

        <section class="card catalog-main">
          <div v-if="detailLoading" class="loading">正在加载题目…</div>
          <div v-else-if="detailError" class="alert-box error">{{ detailError }}</div>
          <template v-else-if="detail">
            <div class="detail-head">
              <div>
                <h2 class="detail-title">{{ titleOf(detail) }}</h2>
                <p class="muted">{{ detail.summary }}</p>
                <div class="detail-tags">
                  <span class="tag tag-neutral">{{ detail.domain }}</span>
                  <span class="tag tag-neutral">{{ detail.industry }}</span>
                  <span v-for="skill in detail.skills" :key="skill" class="tag tag-neutral">{{ skill }}</span>
                </div>
                <p class="source-mix muted">{{ sourceCountText(detail) }}</p>
              </div>
              <div class="detail-actions">
                <button type="button" class="btn btn-primary" @click="startPractice">用这个岗位练一场</button>
                <router-link to="/report/sample" class="btn btn-ghost">先看示例报告</router-link>
              </div>
            </div>

            <div class="question-list">
              <article v-for="(question, index) in detail.questions" :key="question.id" class="question-card">
                <div class="question-head">
                  <span class="badge badge-neutral">{{ english ? `Question ${index + 1}` : `第 ${index + 1} 题` }}</span>
                  <span class="tag tag-neutral">{{ dimensionLabel(question.dimension) }}</span>
                  <span class="tag tag-neutral">{{ difficultyLabel(question.difficulty) }}</span>
                  <span class="tier-badge" :class="`tier-${question.source.key}`" :title="sourceNote(question.source)">
                    {{ sourceLabel(question.source) }}
                  </span>
                </div>
                <p class="question-text">{{ question.text }}</p>
                <div class="scoring-table">
                  <div class="scoring-head">
                    <span>评分点</span>
                    <span>权重</span>
                  </div>
                  <div v-for="(point, idx) in question.scoring_points" :key="idx" class="scoring-row">
                    <div class="scoring-point">
                      <span class="point-name">{{ point.point }}</span>
                      <span class="point-evidence">{{ point.evidence }}</span>
                    </div>
                    <div class="point-weight">
                      <span class="weight-value">{{ point.weight }}</span>
                      <div class="weight-track"><i :style="{ width: `${point.weight}%` }"></i></div>
                    </div>
                  </div>
                </div>
                <p class="source-line">
                  {{ english
                    ? `Source: ${sourceLabel(question.source)}. ${sourceNote(question.source)}`
                    : `来源：${sourceLabel(question.source)}。${sourceNote(question.source)}` }}
                </p>
              </article>
            </div>
          </template>
        </section>
      </div>
    </template>

    <div class="actions catalog-footer">
      <router-link to="/" class="btn btn-ghost btn-small">返回首页</router-link>
      <router-link to="/feedback-wall" class="btn btn-ghost btn-small">用户反馈墙</router-link>
    </div>
  </div>
</template>

<style scoped>
.catalog-note {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.note-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.catalog-statement {
  margin: 0;
  line-height: 1.7;
}

.catalog-sla {
  margin: 0;
  font-size: 13.5px;
  color: var(--text-soft);
}

.tier-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 4px;
}

.tier-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: 12.5px;
  color: var(--text-muted);
}

.tier-note {
  line-height: 1.55;
}

.tier-badge {
  display: inline-flex;
  align-items: center;
  flex: none;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  background: var(--surface-soft);
  color: var(--text-soft);
}

.tier-standard {
  background: color-mix(in srgb, #4f46e5 14%, var(--surface));
  color: #4f46e5;
}

.tier-enterprise {
  background: color-mix(in srgb, #0e9668 16%, var(--surface));
  color: #0e9668;
}

.tier-industry {
  background: color-mix(in srgb, #a9690b 16%, var(--surface));
  color: #a9690b;
}

.tier-generated {
  background: color-mix(in srgb, #c0392b 14%, var(--surface));
  color: #c0392b;
}

.catalog-layout {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}

.catalog-side {
  display: flex;
  flex-direction: column;
  gap: 8px;
  position: sticky;
  top: 16px;
}

.catalog-side .card-title {
  margin-bottom: 4px;
}

.job-chip {
  display: flex;
  flex-direction: column;
  gap: 2px;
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

.job-chip:hover {
  border-color: var(--text-soft);
}

.job-chip.active {
  border-color: #4f46e5;
  background: color-mix(in srgb, #4f46e5 8%, var(--surface));
}

.job-chip-title {
  font-size: 14px;
  font-weight: 600;
}

.job-chip-meta {
  font-size: 12px;
  color: var(--text-muted);
}

.detail-head {
  display: flex;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}

.detail-title {
  margin: 0 0 6px;
  font-size: 22px;
}

.detail-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}

.source-mix {
  margin: 8px 0 0;
  font-size: 12.5px;
}

.detail-actions {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 170px;
}

.question-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.question-card {
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-soft);
}

.question-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.question-text {
  margin: 10px 0 12px;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.6;
}

.scoring-table {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  overflow: hidden;
  background: var(--surface);
}

.scoring-head {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 120px;
  gap: 10px;
  padding: 8px 12px;
  background: var(--surface-soft);
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 600;
}

.scoring-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 120px;
  gap: 10px;
  align-items: center;
  padding: 10px 12px;
  border-top: 1px solid var(--border);
}

.scoring-point {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.point-name {
  font-size: 13.5px;
  font-weight: 600;
}

.point-evidence {
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.5;
}

.point-weight {
  display: flex;
  align-items: center;
  gap: 8px;
}

.weight-value {
  min-width: 24px;
  font-size: 13px;
  font-weight: 700;
  text-align: right;
}

.weight-track {
  flex: 1;
  height: 6px;
  border-radius: 999px;
  background: var(--surface-soft);
  overflow: hidden;
}

.weight-track i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, #4f46e5, #7c73f2);
}

.source-line {
  margin: 10px 0 0;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.55;
}

.catalog-footer {
  margin-top: 18px;
}

@media (max-width: 900px) {
  .catalog-layout {
    grid-template-columns: 1fr;
  }

  .catalog-side {
    position: static;
    flex-direction: row;
    flex-wrap: wrap;
  }

  .catalog-side .card-title {
    width: 100%;
  }

  .job-chip {
    width: calc(50% - 4px);
  }
}

@media (max-width: 640px) {
  .catalog-page > .page-head > .btn {
    width: 100%;
    min-height: 44px;
  }

  .job-chip {
    width: 100%;
    min-height: 52px;
  }

  .detail-actions {
    width: 100%;
  }

  .detail-actions .btn {
    width: 100%;
    min-height: 44px;
  }

  .scoring-head,
  .scoring-row {
    grid-template-columns: minmax(0, 1fr) 88px;
  }

  .catalog-footer .btn {
    min-height: 44px;
  }
}
</style>
