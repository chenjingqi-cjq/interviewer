<script setup>
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { getCoverage } from "@/api/index.js";
import { localeState } from "@/i18n/index.js";

// 行业名是题库原始数据，英文界面下按固定词表映射。
const INDUSTRY_EN = {
  "制造业": "Manufacturing",
  "金融": "Finance",
  "医疗健康": "Healthcare",
  "IT互联网": "IT & Internet",
  "农林牧渔": "Agriculture & fisheries",
  "餐饮住宿": "Hospitality",
  "文化传媒": "Media & culture",
  "教育培训": "Education",
  "零售": "Retail",
  "体育健身": "Sports & fitness",
  "建筑房产": "Construction & real estate",
  "交通物流": "Transport & logistics",
  "其他": "Other",
};
const english = computed(() => localeState.locale === "en");

function industryLabel(value) {
  const text = String(value || "").trim();
  if (!text) return english.value ? "Uncategorized" : "未分类";
  return english.value ? INDUSTRY_EN[text] || text : text;
}

// 7 种题型固定列顺序，避免后端字段顺序影响展示。
const TYPE_DEFS = [
  { key: "technical", label: "技术", labelEn: "Technical" },
  { key: "design", label: "设计", labelEn: "Design" },
  { key: "problem_solving", label: "问题解决", labelEn: "Problem solving" },
  { key: "collab", label: "协作", labelEn: "Collaboration" },
  { key: "project", label: "项目", labelEn: "Project" },
  { key: "motivation", label: "动机", labelEn: "Motivation" },
  { key: "self_intro", label: "自我介绍", labelEn: "Self-introduction" },
];

const loading = ref(false);
const errorText = ref("");
const payload = ref(null);

async function load() {
  loading.value = true;
  errorText.value = "";
  try {
    const data = await getCoverage();
    payload.value = data && typeof data === "object" ? data : null;
  } catch (error) {
    errorText.value = (error && error.message) || "加载失败";
  } finally {
    loading.value = false;
  }
}
onMounted(load);

const domains = computed(() => {
  const list = payload.value && payload.value.domains;
  return Array.isArray(list) ? list : [];
});

function countOf(row, key) {
  const n = Number(row && row.by_type && row.by_type[key]);
  return Number.isFinite(n) ? n : 0;
}

const totals = computed(() => {
  const source = (payload.value && payload.value.totals) || {};
  const list = domains.value;
  const fallbackIndustries = new Set(list.map((item) => item.industry).filter(Boolean)).size;
  const fallbackPositions = list.reduce((sum, item) => sum + (Number(item.positions) || 0), 0);
  const fallbackQuestions = list.reduce((sum, item) => sum + (Number(item.questions) || 0), 0);
  const typesCovered = TYPE_DEFS.filter((def) =>
    list.some((row) => countOf(row, def.key) > 0),
  ).length;

  const valueOf = (backend, fallback) => {
    const n = Number(backend);
    return Number.isFinite(n) ? n : fallback;
  };

  return [
    { label: "行业数", value: valueOf(source.industries, fallbackIndustries) },
    { label: "岗位数", value: valueOf(source.positions, fallbackPositions) },
    { label: "题量", value: valueOf(source.questions, fallbackQuestions) },
    { label: "题型覆盖", value: `${typesCovered} / ${TYPE_DEFS.length}` },
  ];
});

// 题量分档：0 灰、1-2、3-5、6-10、11+ 逐级加深。
function cellLevel(row, key) {
  if (!(Number(row && row.questions) > 0)) return 0;
  const n = countOf(row, key);
  if (n <= 0) return 0;
  if (n <= 2) return 1;
  if (n <= 5) return 2;
  if (n <= 10) return 3;
  return 4;
}

function cellText(row, key) {
  const n = countOf(row, key);
  return n > 0 ? String(n) : "·";
}

function cellTitle(row, def) {
  const domain = row.domain || (english.value ? "Unknown industry" : "未知行业");
  const industry = industryLabel(row.industry);
  const type = english.value ? def.labelEn : def.label;
  return english.value
    ? `${domain} (${industry}) · ${type}: ${countOf(row, def.key)} questions`
    : `${domain}（${industry}） · ${type}：${countOf(row, def.key)} 题`;
}
</script>

<template>
  <div class="page coverage-page">
    <div class="page-head">
      <div>
        <h1>行业覆盖</h1>
        <p class="page-sub">实时统计题库中的行业、岗位与题型分布，数据来自公开只读接口。</p>
      </div>
      <RouterLink to="/" class="btn btn-secondary">返回首页</RouterLink>
    </div>

    <div v-if="loading" class="card"><div class="loading">加载中…</div></div>
    <div v-else-if="errorText" class="card">
      <div class="alert-box error">
        加载失败：{{ errorText }}
        <button type="button" class="btn btn-secondary btn-small" style="margin-left: 10px" @click="load">
          重试
        </button>
      </div>
    </div>
    <div v-else-if="!domains.length" class="empty-state">
      <div class="empty-title">暂无覆盖数据</div>
      <p class="empty-text">题库尚未录入行业与题目，请稍后再来查看。</p>
    </div>
    <template v-else>
      <div class="coverage-stats">
        <div v-for="item in totals" :key="item.label" class="coverage-stat">
          <div class="coverage-stat-value">{{ item.value }}</div>
          <div class="coverage-stat-label">{{ item.label }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">行业 × 题型热力图</h2>
            <p class="muted">单元格数字为该行业下该题型的题量，颜色越深题量越多；空行业显示灰色。</p>
          </div>
        </div>

        <div class="coverage-scroll">
          <div class="coverage-grid">
            <div class="coverage-corner">行业 / 题型</div>
            <div v-for="def in TYPE_DEFS" :key="def.key" class="coverage-head-cell">
              {{ english ? def.labelEn : def.label }}
            </div>

            <template v-for="row in domains" :key="row.domain">
              <div class="coverage-label" :title="`${row.domain || (english ? 'Unknown industry' : '未知行业')} · ${industryLabel(row.industry)}`">
                <span class="coverage-domain">{{ row.domain || (english ? "Unknown industry" : "未知行业") }}</span>
                <span class="coverage-industry">{{ industryLabel(row.industry) }}</span>
              </div>
              <div
                v-for="def in TYPE_DEFS"
                :key="`${row.domain}-${def.key}`"
                class="coverage-cell"
                :class="`level-${cellLevel(row, def.key)}`"
                :title="cellTitle(row, def)"
              >
                {{ cellText(row, def.key) }}
              </div>
            </template>
          </div>
        </div>

        <div class="coverage-legend">
          <span class="coverage-legend-item"><i class="coverage-swatch level-0"></i>0 题</span>
          <span class="coverage-legend-item"><i class="coverage-swatch level-1"></i>1-2 题</span>
          <span class="coverage-legend-item"><i class="coverage-swatch level-2"></i>3-5 题</span>
          <span class="coverage-legend-item"><i class="coverage-swatch level-3"></i>6-10 题</span>
          <span class="coverage-legend-item"><i class="coverage-swatch level-4"></i>11+ 题</span>
        </div>
      </div>
    </template>

    <div class="actions coverage-footer">
      <RouterLink to="/catalog" class="btn btn-secondary btn-small">看岗位题目样例</RouterLink>
      <RouterLink to="/feedback-wall" class="btn btn-ghost btn-small">看看用户反馈墙</RouterLink>
    </div>
  </div>
</template>

<style scoped>
.coverage-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.coverage-stat {
  padding: 22px 20px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
  text-align: center;
}

.coverage-stat-value {
  font-size: 34px;
  font-weight: 800;
  line-height: 1.15;
  letter-spacing: -0.02em;
}

.coverage-stat-label {
  margin-top: 6px;
  color: var(--text-muted);
  font-size: 13px;
}

.coverage-scroll {
  overflow-x: auto;
  padding-bottom: 4px;
}

.coverage-grid {
  display: grid;
  grid-template-columns: 190px repeat(7, minmax(66px, 1fr));
  gap: 6px;
  min-width: 700px;
}

.coverage-corner,
.coverage-head-cell {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 9px 8px;
  border-radius: var(--radius-sm);
  background: var(--surface-soft);
  color: var(--text-soft);
  font-size: 12.5px;
  font-weight: 600;
  text-align: center;
}

.coverage-corner {
  position: sticky;
  left: 0;
  z-index: 1;
  justify-content: flex-start;
  background: var(--surface-soft);
}

.coverage-label {
  position: sticky;
  left: 0;
  z-index: 1;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 1px;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: var(--surface);
  box-shadow: 6px 0 10px -8px rgba(0, 0, 0, 0.45);
}

.coverage-domain {
  font-size: 13px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.coverage-industry {
  color: var(--text-muted);
  font-size: 11.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.coverage-cell {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 42px;
  border-radius: var(--radius-sm);
  font-size: 13px;
  font-weight: 600;
  transition: transform 0.12s ease;
}

.coverage-cell:hover {
  transform: scale(1.04);
}

.coverage-cell.level-0 {
  background: var(--surface-soft);
  color: var(--text-muted);
}

.coverage-cell.level-1 {
  background: color-mix(in srgb, var(--text) 10%, var(--surface));
  color: var(--text);
}

.coverage-cell.level-2 {
  background: color-mix(in srgb, var(--text) 26%, var(--surface));
  color: var(--text);
}

.coverage-cell.level-3 {
  background: color-mix(in srgb, var(--text) 65%, var(--surface));
  color: var(--bg);
}

.coverage-cell.level-4 {
  background: color-mix(in srgb, var(--text) 88%, var(--surface));
  color: var(--bg);
}

.coverage-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px;
  margin-top: 16px;
  color: var(--text-muted);
  font-size: 12.5px;
}

.coverage-legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.coverage-swatch {
  width: 14px;
  height: 14px;
  border-radius: 4px;
}

.coverage-swatch.level-0 {
  background: var(--surface-soft);
}

.coverage-swatch.level-1 {
  background: color-mix(in srgb, var(--text) 10%, var(--surface));
}

.coverage-swatch.level-2 {
  background: color-mix(in srgb, var(--text) 26%, var(--surface));
}

.coverage-swatch.level-3 {
  background: color-mix(in srgb, var(--text) 65%, var(--surface));
}

.coverage-swatch.level-4 {
  background: color-mix(in srgb, var(--text) 88%, var(--surface));
}

@media (max-width: 760px) {
  .coverage-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .coverage-stat-value {
    font-size: 28px;
  }

  .coverage-grid {
    grid-template-columns: 150px repeat(7, minmax(58px, 1fr));
    min-width: 620px;
  }
}

/* 移动端：返回入口全宽，热力图改为自适应列宽，容器内不再横向滚动 */
@media (max-width: 640px) {
  .coverage-page > .page-head > .btn {
    width: 100%;
    min-height: 44px;
  }

  .coverage-footer .btn {
    min-height: 44px;
  }

  .coverage-stats {
    gap: 10px;
  }

  .coverage-stat {
    padding: 16px 12px;
  }

  .coverage-stat-value {
    font-size: 24px;
  }

  /* 收紧卡片内边距，给 7 列题型留出足够宽度 */
  .coverage-page .card {
    padding: 14px;
  }

  .coverage-scroll {
    max-width: 100%;
    -webkit-overflow-scrolling: touch;
  }

  .coverage-grid {
    grid-template-columns: 64px repeat(7, minmax(0, 1fr));
    gap: 4px;
    min-width: 0;
  }

  .coverage-corner,
  .coverage-head-cell {
    padding: 6px 2px;
    font-size: 10px;
    line-height: 1.15;
    overflow-wrap: anywhere;
  }

  .coverage-label {
    padding: 6px;
  }

  .coverage-cell {
    min-height: 34px;
    font-size: 11.5px;
  }

  .coverage-domain,
  .coverage-industry {
    white-space: normal;
    overflow-wrap: anywhere;
    font-size: 10.5px;
  }
}
</style>
