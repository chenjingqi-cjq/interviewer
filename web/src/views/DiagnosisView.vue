<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { diagnoseResume, getResumeAnalysis } from "@/api/index.js";
import { clamp, formatDate } from "@/utils/format.js";
import { localeState } from "@/i18n/index.js";
import { useBusyFlag, useNotice } from "@/composables/ui.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import ScoreRing from "@/components/ScoreRing.vue";

const DIMENSION_KEYS = ["job_match", "structure", "formatting", "sincerity", "highlights"];
const DIMENSION_LABELS = {
  job_match: "职位匹配",
  structure: "结构完整度",
  formatting: "排版规范",
  sincerity: "真诚度",
  highlights: "亮点呈现",
};
function scoreTone(score) {
  if (score >= 75) return "pass";
  if (score >= 60) return "hold";
  return "reject";
}
function listOf(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}

const route = useRoute();
const { notice, show, clear } = useNotice();
const refreshBusy = useBusyFlag();

const resumeId = computed(() => route.params.id);
const data = ref(null);
const loading = ref(true);
const loadingText = ref("正在加载诊断结果…");
const language = computed(() => (localeState.locale === "en" ? "en" : "zh"));

const overall = computed(() => Math.round(Number(data.value && data.value.overall_score) || 0));
const dimensions = computed(() => (data.value && data.value.dimensions) || {});
const labels = computed(() => (data.value && data.value.dimension_labels) || {});
const engineLabel = computed(() => {
  if (data.value && data.value.engine === "llm") return "LLM 生成";
  if (data.value && data.value.engine === "mock") return "模拟引擎";
  return "规则引擎";
});
const highlights = computed(() => listOf(data.value && data.value.highlights));
const strengths = computed(() => listOf(data.value && data.value.strengths));
const weaknesses = computed(() => listOf(data.value && data.value.weaknesses));

function dimensionRow(key) {
  const item = dimensions.value && typeof dimensions.value[key] === "object" ? dimensions.value[key] : {};
  const score = Math.round(Number(item.score) || 0);
  const label = (labels.value && labels.value[key]) || DIMENSION_LABELS[key];
  return { key, score, label, comment: item.comment || "暂无评语", tone: scoreTone(score), width: clamp(score, 0, 100) };
}

async function load(force) {
  clear();
  if (!resumeId.value) {
    data.value = null;
    loading.value = false;
    return;
  }
  loading.value = true;
  loadingText.value = force ? "正在重新诊断…" : "正在加载诊断结果…";
  let result = null;
  if (!force) {
    try {
      result = await getResumeAnalysis(resumeId.value, language.value);
    } catch (error) {
      if (error.code === "NO_ANALYSIS") {
        result = null;
      } else {
        show(error.message || "诊断结果加载失败");
        loading.value = false;
        return;
      }
    }
  }
  if (!result) {
    try {
      result = await diagnoseResume(resumeId.value, { language: language.value });
    } catch (error) {
      show(error.message || "诊断失败，请稍后重试");
      loading.value = false;
      return;
    }
  }
  data.value = result || {};
  loading.value = false;
}

onMounted(() => load(false));
// 切换产品语言时按新语言重新取诊断文案。
watch([language, resumeId], () => load(false));
</script>

<template>
  <section class="page">
    <template v-if="!resumeId">
      <div class="empty-state">
        <div class="empty-title">缺少简历编号</div>
        <p class="empty-text">请从个人中心的简历列表进入简历诊断。</p>
        <div class="actions"><router-link class="btn btn-primary" to="/profile">返回个人中心</router-link></div>
      </div>
    </template>
    <template v-else>
      <div class="page-head">
        <div>
          <h1>简历诊断</h1>
          <p class="page-sub">五维规则诊断：职位匹配、结构完整度、排版规范、真诚度与亮点呈现。</p>
        </div>
        <div class="actions">
          <button class="btn btn-primary" type="button" :disabled="refreshBusy.busy.value" @click="refreshBusy.run(() => load(true))">{{ refreshBusy.busy.value ? '诊断中…' : '重新诊断' }}</button>
          <router-link class="btn btn-secondary" to="/profile">返回个人中心</router-link>
        </div>
      </div>

      <AlertBox :tone="notice.tone" :message="notice.message" />

      <div v-if="loading"><p class="muted">{{ loadingText }}</p></div>
      <template v-else-if="data">
        <div class="card">
          <div class="score-panel">
            <ScoreRing :score="overall" :tone="scoreTone(overall)" unit="总分 / 100" :aria-label="`简历总分 ${overall}`" />
            <div class="score-side">
              <div class="report-meta">
                <span class="badge badge-neutral">{{ engineLabel }}</span>
                <span class="badge badge-neutral">生成于 {{ formatDate(data.created_at) }}</span>
              </div>
              <h2>简历综合诊断</h2>
              <p class="muted">{{ data.summary || '暂无总结' }}</p>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">五维评分</h2>
              <p class="muted">按规则检查简历的结构、排版和内容。</p>
            </div>
          </div>
          <div class="diagnosis-dimensions">
            <div v-for="key in DIMENSION_KEYS" :key="key" class="diagnosis-row">
              <div class="diagnosis-row-head">
                <span class="diagnosis-dimension">{{ dimensionRow(key).label }}</span>
                <span class="badge" :class="`verdict-${dimensionRow(key).tone}`">{{ dimensionRow(key).score }} 分</span>
              </div>
              <div class="bar-track"><div class="bar-fill" :style="{ width: dimensionRow(key).width + '%' }"></div></div>
              <p class="field-hint">{{ dimensionRow(key).comment }}</p>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">简历亮点</h2>
              <p class="muted">可直接放进自我介绍或面试表达中的加分项。</p>
            </div>
          </div>
          <p v-if="!highlights.length" class="muted">暂未识别到明显亮点</p>
          <div v-else class="tag-list">
            <span v-for="(item, idx) in highlights" :key="idx" class="tag tag-success">{{ item }}</span>
          </div>
        </div>

        <div class="report-grid">
          <div class="report-card">
            <h3>优势</h3>
            <p v-if="!strengths.length" class="muted">暂无优势记录</p>
            <ul v-else class="plain-list"><li v-for="(item, idx) in strengths" :key="idx">{{ item }}</li></ul>
          </div>
          <div class="report-card">
            <h3>改进建议</h3>
            <p v-if="!weaknesses.length" class="muted">暂无改进建议</p>
            <ul v-else class="plain-list weakness"><li v-for="(item, idx) in weaknesses" :key="idx">{{ item }}</li></ul>
          </div>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
@media (max-width: 760px) {
  .page-head {
    flex-direction: column;
    align-items: stretch;
    gap: 12px;
  }

  .report-grid {
    grid-template-columns: 1fr;
  }

  .score-panel {
    gap: 20px;
  }
}

@media (max-width: 640px) {
  .page {
    overflow-wrap: anywhere;
  }

  .actions .btn {
    min-height: 44px;
    height: auto;
  }

  .score-panel {
    flex-direction: column;
    align-items: stretch;
    gap: 18px;
  }

  .score-side {
    flex: 1 1 100%;
  }

  .score-side h2 {
    font-size: 18px;
  }

  :deep(.score-ring) {
    margin-right: auto;
    margin-left: auto;
  }

  .diagnosis-row-head {
    flex-wrap: wrap;
  }
}
</style>
