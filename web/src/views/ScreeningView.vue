<script setup>
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { createInterview } from "@/api/index.js";
import { isEnglish } from "@/i18n/index.js";
import { SCREENING_VERDICTS } from "@/utils/labels.js";
import { clamp, formatDate } from "@/utils/format.js";
import { useBusyFlag, useNotice } from "@/composables/ui.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import ScoreRing from "@/components/ScoreRing.vue";

const SCREENING_STORAGE_KEY = "ai-interviewer:last-screening";
function loadStoredScreening() {
  try {
    const raw = sessionStorage.getItem(SCREENING_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed && parsed.result ? parsed : null;
  } catch (_error) {
    return null;
  }
}
function listOf(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}

const router = useRouter();
const { notice, show, clear } = useNotice();
const startBusy = useBusyFlag();

const stored = ref(loadStoredScreening());
const mode = ref("normal");

const result = computed(() => (stored.value && stored.value.result) || {});
const resume = computed(() => (stored.value && stored.value.resume) || {});
const resumeId = computed(() => resume.value.id ?? result.value.resume_id);
const jobTitle = computed(() => result.value.job_title || "");
const jdText = computed(() => result.value.jd_text || "");
const score = computed(() => Math.round(Number(result.value.score) || 0));
const verdict = computed(
  () => SCREENING_VERDICTS[result.value.verdict] || { label: result.value.verdict || "未知", tone: "hold" },
);
const matchedSkills = computed(() => listOf(result.value.matched_skills));
const missingSkills = computed(() => listOf(result.value.missing_skills));
const risks = computed(() => listOf(result.value.risks));
const summary = computed(() => result.value.summary || "暂无结论摘要");
const details = computed(() => (Array.isArray(result.value.details) ? result.value.details : []));
const engineLabel = computed(() => {
  if (result.value.engine === "llm") return "LLM 生成";
  if (result.value.engine === "mock") return "模拟引擎";
  return "规则引擎";
});
const filename = computed(() => resume.value.filename || "上次上传的简历");
const createdAt = computed(() => formatDate(result.value.created_at || (stored.value && stored.value.saved_at)));

function detailPercent(detail) {
  const s = Number(detail.score);
  const max = Number(detail.max);
  return max > 0 && Number.isFinite(s) ? clamp((s / max) * 100, 0, 100) : 0;
}

async function onStart() {
  if (!resumeId.value) {
    show("简历信息缺失，请重新上传简历后再开始面试");
    return;
  }
  clear();
  await startBusy.run(async () => {
    try {
      const english = isEnglish();
      const created = await createInterview({
        resume_id: resumeId.value,
        job_title: jobTitle.value,
        jd_text: jdText.value,
        question_count: 6,
        mode: mode.value,
        language: english ? "en" : "zh",
        settings: {
          language: english ? "en" : "zh",
          persona: english ? "global" : "warm_hr",
          voice: english ? "female_en" : "female_warm",
          rate: 1,
        },
      });
      router.push(`/interview/${created.interview_id}`);
    } catch (error) {
      show(error.message || "创建面试失败");
    }
  });
}

onMounted(() => {});
</script>

<template>
  <section class="page">
    <template v-if="!stored">
      <div class="empty-state">
        <div class="empty-title">请先上传简历并生成筛选报告</div>
        <p class="empty-text">先上传简历、填好岗位 JD，再生成筛选报告。</p>
        <div class="actions">
          <button type="button" class="btn btn-primary" @click="router.push('/upload')">返回上传页</button>
        </div>
      </div>
    </template>
    <template v-else>
      <div class="page-head">
        <div>
          <h1>筛选报告</h1>
          <p class="page-sub">简历和 JD 的匹配结果。确认后开始面试。</p>
        </div>
        <div class="actions">
          <router-link class="btn btn-secondary" to="/upload">重新上传</router-link>
        </div>
      </div>

      <AlertBox :tone="notice.tone" :message="notice.message" />

      <div class="card">
        <div class="score-panel">
          <ScoreRing :score="score" :tone="verdict.tone" unit="匹配分 / 100" :aria-label="`匹配分 ${score}`" />
          <div class="score-side">
            <div class="report-meta">
              <span class="badge" :class="`verdict-${verdict.tone}`">{{ verdict.label }}</span>
              <span class="badge badge-neutral">{{ engineLabel }}</span>
            </div>
            <h2>{{ jobTitle || '未填写岗位名称' }}</h2>
            <p class="summary-text">{{ summary }}</p>
            <p class="muted">简历：{{ filename }} · 生成时间：{{ createdAt }}</p>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">技能匹配</h2>
            <p class="muted">命中 {{ matchedSkills.length }} 项 · 缺失 {{ missingSkills.length }} 项</p>
          </div>
        </div>
        <div class="split-grid">
          <div class="pill-block">
            <p class="section-title">命中技能</p>
            <div class="tag-list">
              <span v-if="!matchedSkills.length" class="muted">暂无命中技能</span>
              <span v-for="(item, idx) in matchedSkills" :key="idx" class="tag tag-matched">{{ item }}</span>
            </div>
          </div>
          <div class="pill-block">
            <p class="section-title">缺失技能</p>
            <div class="tag-list">
              <span v-if="!missingSkills.length" class="muted">暂无缺失技能</span>
              <span v-for="(item, idx) in missingSkills" :key="idx" class="tag tag-missing">{{ item }}</span>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">风险点</h2>
            <p class="muted">共 {{ risks.length }} 项需要留意</p>
          </div>
        </div>
        <p v-if="!risks.length" class="muted">未发现明显风险点。</p>
        <ul v-else class="risk-list">
          <li v-for="(item, idx) in risks" :key="idx">{{ item }}</li>
        </ul>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">维度明细</h2>
            <p class="muted">每个维度怎么算、得了多少分</p>
          </div>
        </div>
        <p v-if="!details.length" class="muted">暂无维度明细</p>
        <div v-else>
          <div v-for="(detail, idx) in details" :key="idx" class="bar-row">
            <div class="bar-top">
              <span>{{ detail.name || '未命名维度' }}</span>
              <span class="bar-value">{{ Number.isFinite(Number(detail.score)) ? detail.score : 0 }} / {{ Number.isFinite(Number(detail.max)) ? detail.max : '—' }}</span>
            </div>
            <div class="bar-track"><div class="bar-fill" :style="{ width: detailPercent(detail).toFixed(1) + '%' }"></div></div>
            <p v-if="detail.note" class="bar-note">{{ detail.note }}</p>
          </div>
        </div>
      </div>

      <div class="actions">
        <label class="label" for="screening-mode" style="margin: 0;">面试模式</label>
        <select id="screening-mode" v-model="mode" aria-label="面试模式">
          <option value="normal">常规面试</option>
          <option value="stress">压力面试（困难题 + 连续追问）</option>
        </select>
        <button type="button" class="btn btn-primary" :disabled="startBusy.busy.value" @click="onStart">{{ startBusy.busy.value ? '创建面试中…' : '开始面试' }}</button>
        <router-link class="btn btn-secondary" to="/history">查看历史记录</router-link>
      </div>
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

  .card-head {
    flex-wrap: wrap;
  }
}

@media (max-width: 640px) {
  .page {
    overflow-wrap: anywhere;
  }

  .split-grid {
    grid-template-columns: 1fr;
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

  .actions .btn {
    min-height: 44px;
    height: auto;
  }

  .actions select {
    width: 100%;
    min-height: 44px;
    padding: 10px 12px;
    font-size: 16px;
  }

  .bar-top {
    flex-wrap: wrap;
  }

  .bar-value {
    white-space: normal;
  }
}
</style>
