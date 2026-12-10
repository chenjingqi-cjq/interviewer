<script setup>
import { computed, onMounted, ref } from "vue";
import { getPracticeStreak, getWeeklyReport } from "@/api/index.js";
import { localeState } from "@/i18n/index.js";
import { DIMENSION_LABELS_EN } from "@/utils/labels.js";

const data = ref(null);
const streak = ref(null);
const loading = ref(true);
const errorMessage = ref("");
const english = computed(() => localeState.locale === "en");
const WEEKLY_DIMENSION_EN = { ...DIMENSION_LABELS_EN, "应变能力": "Adaptability" };

/** 周报维度名由后端按中文返回，英文模式下在这里映射。 */
function dimensionLabel(label) {
  return english.value ? WEEKLY_DIMENSION_EN[label] || label : label;
}

const current = computed(() => (data.value && data.value.current) || {});
const hasData = computed(() => Number(current.value.interviews) > 0);
const scoreDelta = computed(() => {
  const value = data.value && data.value.score_delta;
  return value === null || value === undefined ? null : Number(value);
});
const trainingPct = computed(() => {
  const training = (data.value && data.value.training) || {};
  const total = Number(training.total) || 0;
  return total ? Math.round((Number(training.done) / total) * 100) : 0;
});

async function load() {
  loading.value = true;
  errorMessage.value = "";
  try {
    data.value = await getWeeklyReport();
    try {
      streak.value = await getPracticeStreak();
    } catch (_error) {
      streak.value = null;
    }
  } catch (error) {
    errorMessage.value = error.message || "本周报告加载失败";
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <main class="weekly-page">
    <section class="wrap">
      <header class="page-head">
        <p class="kicker mono">本周训练报告</p>
        <h1>这一周，你练得怎么样？</h1>
        <p class="sub">最近 7 天的练习量、分数变化、薄弱技能和训练完成情况。</p>
      </header>

      <p v-if="errorMessage" class="error" role="alert">{{ errorMessage }}</p>
      <div v-if="loading" class="empty">正在汇总本周数据…</div>

      <template v-else-if="data">
        <div class="stats">
          <div class="stat">
            <span class="stat-label mono">完成面试</span>
            <strong>{{ current.interviews || 0 }}</strong>
            <span class="stat-hint">最近 7 天</span>
          </div>
          <div class="stat">
            <span class="stat-label mono">平均分</span>
            <strong>{{ current.avg_score ?? "—" }}</strong>
            <span class="stat-hint" :class="{ up: scoreDelta > 0, down: scoreDelta < 0 }">
              <template v-if="scoreDelta !== null">{{ scoreDelta > 0 ? "+" : "" }}{{ scoreDelta }} vs 上周</template>
              <template v-else>暂无上周对比</template>
            </span>
          </div>
          <div class="stat">
            <span class="stat-label mono">训练完成</span>
            <strong>{{ trainingPct }}%</strong>
            <span class="stat-hint">{{ data.training.done }} / {{ data.training.total }} 项</span>
          </div>
          <div class="stat">
            <span class="stat-label mono">待攻克</span>
            <strong>{{ data.wrong_open }}</strong>
            <span class="stat-hint">错题本</span>
          </div>
          <div class="stat">
            <span class="stat-label mono">连续练习</span>
            <strong>{{ streak ? streak.current : "—" }} 天</strong>
            <span class="stat-hint">{{ streak ? `最长 ${streak.longest} 天` : "暂无记录" }}</span>
          </div>
        </div>

        <div v-if="!hasData" class="empty-card">
          <p class="empty-title">本周还没有完成的面试</p>
          <p class="muted">先练一场，下周就能看到分数变化和薄弱技能。</p>
          <router-link class="btn btn-primary btn-large" to="/upload">开始一场面试</router-link>
        </div>

        <template v-else>
          <section class="panel">
            <div class="panel-head">
              <h2>六维变化</h2>
              <span class="mono muted">本周 vs 上周</span>
            </div>
            <div class="dimension-list">
              <div v-for="item in data.dimensions" :key="item.key" class="dimension-row">
                <span class="dim-name">{{ dimensionLabel(item.label) }}</span>
                <div class="dim-track">
                  <span class="dim-fill" :style="{ width: `${Math.min(100, Math.max(0, item.current || 0))}%` }"></span>
                </div>
                <strong class="dim-value">{{ item.current ?? "—" }}</strong>
                <span class="dim-delta" :class="{ up: item.delta > 0, down: item.delta < 0 }">
                  {{ item.delta === null ? "—" : `${item.delta > 0 ? "+" : ""}${item.delta}` }}
                </span>
              </div>
            </div>
          </section>

          <div class="two-col">
            <section class="panel">
              <div class="panel-head">
                <h2>最该补的 5 个技能</h2>
                <router-link class="text-link" to="/wrong-book">去错题本 →</router-link>
              </div>
              <p v-if="!data.weak_skills.length" class="muted">本周没有明显薄弱技能。</p>
              <ul v-else class="skill-list">
                <li v-for="item in data.weak_skills" :key="item.name">
                  <span class="skill-name">{{ item.name }}</span>
                  <span class="skill-score">{{ item.score }} 分</span>
                  <span class="skill-count">出现 {{ item.count }} 次</span>
                </li>
              </ul>
            </section>

            <section class="panel">
              <div class="panel-head">
                <h2>下周先做这几件</h2>
              </div>
              <ol class="next-list">
                <li v-if="data.weak_skills[0]">把「{{ data.weak_skills[0].name }}」相关错题重练一遍。</li>
                <li v-else>选一个目标岗位，完整跑一场标准面试。</li>
                <li>完成训练计划里剩下的 {{ Math.max(0, data.training.total - data.training.done) }} 项任务。</li>
                <li>再练一场，重点看平均分是否高于本周 {{ current.avg_score }} 分。</li>
              </ol>
              <div class="actions">
                <router-link class="btn btn-primary btn-small" to="/upload">再练一场</router-link>
                <router-link class="btn btn-secondary btn-small" to="/history">看历史记录</router-link>
              </div>
            </section>
          </div>
        </template>
      </template>
    </section>
  </main>
</template>

<style scoped>
.weekly-page {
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

h1 {
  margin: 0;
  color: var(--ink);
  font-family: var(--serif);
  font-size: clamp(34px, 4.6vw, 56px);
  font-weight: 600;
  letter-spacing: -0.04em;
  line-height: 1.08;
}

.sub {
  max-width: 700px;
  margin: 16px 0 0;
  color: var(--muted);
  font-size: 14px;
  line-height: 1.85;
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

.stat-hint.up,
.dim-delta.up {
  color: #2f7d4a;
}

.stat-hint.down,
.dim-delta.down {
  color: #b42318;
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

.dimension-list {
  display: grid;
  gap: 10px;
}

.dimension-row {
  display: grid;
  grid-template-columns: 70px 1fr 36px 44px;
  align-items: center;
  gap: 12px;
}

.dim-name {
  color: var(--ink-2);
  font-size: 12px;
}

.dim-track {
  height: 6px;
  overflow: hidden;
  background: var(--paper-2);
}

.dim-fill {
  display: block;
  height: 100%;
  background: var(--ink);
}

.dim-value {
  color: var(--ink);
  font-family: var(--mono);
  font-size: 13px;
  text-align: right;
}

.dim-delta {
  color: var(--muted);
  font-family: var(--mono);
  font-size: 11px;
  text-align: right;
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18px;
}

.skill-list {
  display: grid;
  gap: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}

.skill-list li {
  display: grid;
  grid-template-columns: 1fr auto auto;
  gap: 10px;
  padding: 10px 0;
  border-bottom: 1px solid var(--line);
  font-size: 13px;
}

.skill-list li:last-child {
  border-bottom: 0;
}

.skill-name {
  color: var(--ink);
}

.skill-score {
  color: var(--signal);
  font-family: var(--mono);
  font-size: 12px;
}

.skill-count {
  color: var(--muted);
  font-size: 11px;
}

.next-list {
  margin: 0;
  padding-left: 18px;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.9;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 18px;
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

.text-link {
  color: var(--ink-2);
  font-size: 12px;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.error {
  color: #b42318;
  font-size: 13px;
}

@media (max-width: 820px) {
  .stats {
    grid-template-columns: repeat(2, 1fr);
  }

  .two-col {
    grid-template-columns: 1fr;
  }

  .dimension-row {
    grid-template-columns: 62px 1fr 32px 40px;
    gap: 8px;
  }
}

@media (max-width: 520px) {
  .weekly-page {
    padding-top: 28px;
  }

  .stats {
    grid-template-columns: 1fr;
  }
}

/* 手机端收尾：单列阅读、触控目标 ≥44px */
@media (max-width: 640px) {
  .wrap {
    width: 100%;
  }

  .page-head h1 {
    font-size: 30px;
  }

  .panel {
    padding: 18px 16px;
  }

  .panel-head {
    flex-wrap: wrap;
    gap: 6px 12px;
  }

  .stat strong {
    font-size: 30px;
  }

  .skill-name {
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .actions .btn {
    min-height: 44px;
    height: auto;
  }

  .text-link {
    display: inline-flex;
    align-items: center;
    min-height: 44px;
  }

  .empty-card {
    padding: 32px 16px;
  }

  .next-list {
    padding-left: 20px;
  }
}
</style>
