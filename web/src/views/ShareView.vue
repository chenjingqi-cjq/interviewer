<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { getShare } from "@/api/index.js";
import { DIMENSION_LABELS_EN, DIMENSION_NAMES, DIMENSION_NAMES_EN, HIRE_VERDICTS } from "@/utils/labels.js";
import { clamp, formatDate } from "@/utils/format.js";
import { localeState } from "@/i18n/index.js";
import ScoreRing from "@/components/ScoreRing.vue";

const route = useRoute();
const english = computed(() => localeState.locale === "en");

/** 报告里存的是中文维度名，英文界面下映射；其他题目标签仍按报告原文展示。 */
function dimensionText(label) {
  return english.value ? DIMENSION_LABELS_EN[label] || label : label;
}

const errorState = ref(null); // { title, text }
const payload = ref(null);
const loading = ref(true);

const interview = computed(() => (payload.value && payload.value.interview) || {});
const report = computed(() => (payload.value && payload.value.report) || {});
const verdict = computed(
  () => HIRE_VERDICTS[report.value.hire_verdict] || { label: report.value.hire_verdict || "未知", tone: "hold" },
);
const totalScore = computed(() => Math.round(Number(report.value.total_score) || 0));
const total = computed(() => Number(interview.value.question_total) || 0);
const answered = computed(() => Number(interview.value.answered_count) || 0);
const questions = computed(() => (Array.isArray(report.value.questions) ? report.value.questions : []));
const knowledgePoints = computed(() => report.value.knowledge_points || report.value.weak_points || []);
const trainingPoints = computed(() => report.value.training_points || report.value.training_plan_names || []);

const dimensionRows = computed(() => {
  const scores = report.value.dimension_scores && typeof report.value.dimension_scores === "object"
    ? report.value.dimension_scores
    : {};
  return Object.keys(DIMENSION_NAMES).map((key) => {
    const raw = Number(scores[key]);
    const value = Number.isFinite(raw) ? Math.round(raw) : 0;
    return { key, label: english.value ? DIMENSION_NAMES_EN[key] || DIMENSION_NAMES[key] : DIMENSION_NAMES[key], value, width: clamp(value, 0, 100) };
  });
});

// 首屏「3 条关键改进」：直接取报告自带的改进建议数组，不足 3 条按实际条数展示。
const keyImprovements = computed(() =>
  (Array.isArray(report.value.suggestions) ? report.value.suggestions : [])
    .map((item) => (typeof item === "string" ? item : item && item.text))
    .filter(Boolean)
    .slice(0, 3),
);

const trainingGroups = computed(() =>
  (Array.isArray(report.value.training_plan) ? report.value.training_plan : []).filter(
    (group) => group && Array.isArray(group.days) && group.days.length,
  ),
);
// 首屏「7 天训练计划」：取薄弱优先级最高的知识点，按天列出最多 7 天。
const primaryPlan = computed(() => trainingGroups.value[0] || null);
const planDays = computed(() => (primaryPlan.value ? primaryPlan.value.days.slice(0, 7) : []));

const trainingNames = computed(() => {
  const fromPlan = trainingGroups.value
    .map((group) => group.knowledge_point)
    .filter(Boolean);
  if (fromPlan.length) return fromPlan;
  return (Array.isArray(trainingPoints.value) ? trainingPoints.value : [])
    .map((item) => (typeof item === "string" ? item : item && (item.name || item.knowledge_point)))
    .filter(Boolean);
});

function scoreTone(value) {
  if (value < 60) return "reject";
  if (value < 80) return "hold";
  return "pass";
}
function listOf(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}
function improvementList(items) {
  return Array.isArray(items) ? items.filter((item) => item && item.text) : [];
}
function weakList(items) {
  return Array.isArray(items) ? items.filter(Boolean).slice(0, 8) : [];
}
function weakScore(item) {
  return Math.round(Number(item && item.score) || 0);
}

onMounted(async () => {
  const token = route.params.token;
  if (!token) {
    errorState.value = { title: "链接不存在或已撤销", text: "缺少分享标识。" };
    loading.value = false;
    return;
  }
  try {
    payload.value = await getShare(token);
  } catch (error) {
    if (error.status === 410 || error.code === "SHARE_EXPIRED") {
      errorState.value = { title: "链接已过期", text: "该分享链接已超过有效期，如需查看请向分享者索取新链接。" };
    } else if (error.status === 404) {
      errorState.value = { title: "链接不存在或已撤销", text: "该分享链接不存在，或已被分享者撤销。" };
    } else {
      errorState.value = { title: "加载失败", text: error.message || "分享内容加载失败" };
    }
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <section class="page">
    <div v-if="loading"><p class="muted">加载中…</p></div>
    <div v-else-if="errorState" class="empty-state">
      <div class="empty-title">{{ errorState.title }}</div>
      <p class="empty-text">{{ errorState.text }}</p>
    </div>
    <template v-else>
      <div class="page-head">
        <div>
          <h1>面试报告（分享）</h1>
          <p class="page-sub">{{ interview.job_title || '模拟面试' }} · {{ formatDate(interview.created_at) }} · 只读脱敏内容</p>
        </div>
      </div>

      <!-- 首屏 1/3：六维分值 -->
      <div class="card share-hero">
        <div class="score-panel">
          <ScoreRing :score="totalScore" :tone="verdict.tone" unit="总分 / 100" :aria-label="`总分 ${totalScore}`" />
          <div class="score-side">
            <div class="report-meta">
              <span class="badge" :class="`verdict-${verdict.tone}`">{{ verdict.label }}</span>
              <span v-if="total" class="badge badge-neutral">完成 {{ answered }} / {{ total }} 题</span>
            </div>
            <h2>{{ interview.job_title || '模拟面试' }}</h2>
            <p class="muted">本页为只读分享：不含简历原文与作答全文。</p>
          </div>
        </div>
        <div class="share-cta">
          <span>想练同岗位？不用上传简历，先答 5 题看看。</span>
          <router-link
            class="btn btn-primary btn-small"
            :to="{ path: '/start', query: { job: interview.job_title || '' } }"
          >
            练同款岗位
          </router-link>
        </div>
        <div class="share-dim-grid">
          <div v-for="row in dimensionRows" :key="row.key" class="share-dim-item">
            <span class="share-dim-label">{{ row.label }}</span>
            <span class="share-dim-value" :class="`tone-${scoreTone(row.value)}`">{{ row.value }}<small>分</small></span>
            <div class="bar-track"><div class="bar-fill" :style="{ width: row.width + '%' }"></div></div>
          </div>
        </div>
      </div>

      <!-- 首屏 2/3：3 条关键改进 -->
      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">3 条关键改进</h2>
            <p class="muted">基于本次六维得分与作答反馈，优先改进以下要点。</p>
          </div>
        </div>
        <p v-if="!keyImprovements.length" class="muted">本次报告未生成关键改进建议。</p>
        <ol v-else class="share-improve-list">
          <li v-for="(item, idx) in keyImprovements" :key="idx">
            <span class="share-improve-index">{{ idx + 1 }}</span>
            <p>{{ item }}</p>
          </li>
        </ol>
      </div>

      <!-- 首屏 3/3：7 天训练计划 -->
      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">7 天训练计划</h2>
            <p class="muted">
              <template v-if="primaryPlan">围绕「{{ primaryPlan.knowledge_point }}」的知识点巩固任务。</template>
              <template v-else>按薄弱知识点自动生成。</template>
            </p>
          </div>
        </div>
        <p v-if="!planDays.length" class="muted">本次报告未生成训练计划。</p>
        <details v-else class="share-plan-details" open>
          <summary>7 天任务（可折叠）</summary>
          <ol class="share-plan-list">
            <li v-for="day in planDays" :key="day.id || day.day_index">
              <span class="badge badge-neutral">第 {{ day.day_index }} 天</span>
              <span class="share-plan-text">{{ day.task_text }}</span>
            </li>
          </ol>
        </details>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">逐题表现</h2>
            <p class="muted">仅展示题目、得分与反馈建议，不含回答原文。</p>
          </div>
        </div>
        <p v-if="!questions.length" class="muted">暂无题目数据</p>
        <div v-else>
          <div v-for="q in questions" :key="q.idx" class="card share-question-card">
            <div class="chat-meta">
              <span class="badge badge-neutral">第 {{ q.idx }} 题</span>
              <span v-if="q.skipped" class="badge badge-neutral badge-skipped">已跳过</span>
              <span v-if="q.category_label" class="tag tag-neutral">{{ q.category_label }}</span>
              <span v-if="q.dimension_label" class="tag tag-neutral">{{ dimensionText(q.dimension_label) }}</span>
              <span v-if="q.difficulty" class="tag tag-neutral">{{ q.difficulty }}</span>
              <span class="qa-summary-score">
                <template v-if="q.skipped"><span class="badge badge-neutral">0 分</span></template>
                <template v-else-if="q.score !== null && q.score !== undefined">{{ q.score }} 分</template>
                <template v-else>未作答</template>
              </span>
            </div>
            <p class="question-text">{{ q.text }}</p>
            <div class="feedback-columns">
              <div>
                <p class="qa-label">做得好的地方</p>
                <p v-if="!listOf(q.strengths).length" class="muted">暂无反馈</p>
                <ul v-else class="feedback-list"><li v-for="(item, i) in listOf(q.strengths)" :key="i">{{ item }}</li></ul>
              </div>
              <div>
                <p class="qa-label">可以改进</p>
                <p v-if="!improvementList(q.improvement_items).length" class="muted">暂无反馈</p>
                <ul v-else class="feedback-list improvements">
                  <li v-for="(item, i) in improvementList(q.improvement_items)" :key="i">
                    <span>{{ item.text }}</span>
                    <blockquote v-if="item.evidence" class="evidence-quote" data-no-i18n>依据：{{ item.evidence }}</blockquote>
                    <p v-else class="evidence-missing">建议进一步确认</p>
                  </li>
                </ul>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div><h2 class="card-title">薄弱知识点</h2></div>
        </div>
        <p v-if="!weakList(knowledgePoints).length" class="muted">暂无知识点数据</p>
        <div v-else class="knowledge-list">
          <template v-for="(item, idx) in weakList(knowledgePoints)" :key="idx">
            <div v-if="typeof item === 'string'" class="knowledge-row">
              <div class="knowledge-top"><span>{{ item }}</span></div>
            </div>
            <div v-else class="knowledge-row">
              <div class="knowledge-top">
                <span>{{ item.name }}</span>
                <span class="badge" :class="weakScore(item) < 60 ? 'verdict-reject' : weakScore(item) < 80 ? 'verdict-hold' : 'verdict-pass'">{{ item.level || '' }} {{ weakScore(item) }} 分</span>
              </div>
              <div class="bar-track"><div class="bar-fill" :style="{ width: clamp(weakScore(item), 0, 100) + '%' }"></div></div>
            </div>
          </template>
        </div>
      </div>

      <div v-if="trainingNames.length" class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">建议训练知识点</h2>
            <p class="muted">按薄弱项自动推荐的训练方向。</p>
          </div>
        </div>
        <div class="tag-list">
          <span v-for="(name, idx) in trainingNames" :key="idx" class="tag tag-neutral">{{ name }}</span>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.share-hero {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.share-cta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--surface);
  color: var(--muted);
  font-size: 12.5px;
}

.share-dim-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.share-dim-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-soft);
}

.share-dim-label {
  font-size: 13px;
  color: var(--text-soft);
}

.share-dim-value {
  font-size: 22px;
  font-weight: 700;
  line-height: 1.1;
}

.share-dim-value small {
  margin-left: 2px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-muted);
}

.share-dim-value.tone-pass { color: var(--success); }
.share-dim-value.tone-hold { color: var(--warning); }
.share-dim-value.tone-reject { color: var(--danger); }

.share-improve-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.share-improve-list li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: 14px;
  color: var(--text-soft);
}

.share-improve-index {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: var(--primary-soft);
  color: var(--primary);
  font-size: 12.5px;
  font-weight: 700;
}

.share-improve-list p {
  margin: 0;
  overflow-wrap: anywhere;
}

.share-plan-details summary {
  cursor: pointer;
  font-size: 13px;
  color: var(--text-muted);
  user-select: none;
}

.share-plan-details summary:hover {
  color: var(--text-soft);
}

.share-plan-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 10px 0 0;
  padding: 0;
  list-style: none;
}

.share-plan-list li {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 13.5px;
  color: var(--text-soft);
}

.share-plan-text {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}

@media (max-width: 760px) {
  .share-dim-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

/* 移动端：单列卡片、压缩间距、长文本换行 */
@media (max-width: 640px) {
  .share-hero {
    gap: 14px;
  }

  .share-dim-grid {
    gap: 8px;
  }

  .share-dim-item {
    padding: 10px 12px;
  }

  .share-dim-value {
    font-size: 20px;
  }

  .card-head {
    margin-bottom: 12px;
  }

  .share-question-card {
    padding: 14px;
  }

  .question-text {
    font-size: 15.5px;
  }

  .feedback-list {
    font-size: 12.5px;
  }

  .share-plan-details summary {
    padding: 10px 0;
  }

  .knowledge-top {
    flex-wrap: wrap;
    gap: 6px;
  }
}

@media (max-width: 400px) {
  .share-dim-grid {
    grid-template-columns: 1fr;
  }
}
</style>
