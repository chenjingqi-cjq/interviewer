<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { autocompletePositions, getPosition, listPositions } from "@/api/index.js";
import { formatDate } from "@/utils/format.js";
import { INTERVIEW_PRESET_KEY } from "@/stores/ui.js";
import { useNotice } from "@/composables/ui.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import AutocompleteSelect from "@/components/ui/AutocompleteSelect.vue";
import LoadingBlock from "@/components/ui/LoadingBlock.vue";
import TagList from "@/components/ui/TagList.vue";
import Pager from "@/components/ui/Pager.vue";

const PAGE_SIZE = 12;

const FILTER_FIELDS = [
  { key: "industry", label: "行业", source: "industries" },
  { key: "city", label: "城市", source: "cities" },
  { key: "education", label: "学历", source: "educations" },
  { key: "experience", label: "经验", source: "experiences" },
];

// 岗位来源标识：真实来源展示具体渠道，历史演示数据明确标注，避免误导。
const SOURCE_LABELS = {
  gov_mohrss: "人社部招聘",
  dataset: "公开数据集",
  enterprise: "企业数据",
  api: "第三方 API",
  manual: "人工录入",
  generated: "示例数据",
};

function sourceLabel(source) {
  return SOURCE_LABELS[source] || source || "未知来源";
}

function listOf(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}

/** 与原生版同 key、同存储（sessionStorage），上传页一次性消费。 */
function saveInterviewPreset(preset) {
  try {
    sessionStorage.setItem(INTERVIEW_PRESET_KEY, JSON.stringify(preset || {}));
  } catch (_error) {
    // 隐私模式下不可用时忽略，不影响正常流程。
  }
}

const route = useRoute();
const router = useRouter();
const { notice, clear } = useNotice();

const jobId = computed(() => route.params.id);
const isDetail = computed(() => Boolean(jobId.value));

/* ---------------- 详情 ---------------- */
const detail = ref(null);
const detailLoading = ref(false);
const detailError = ref(null);

async function loadDetail() {
  clear();
  detailError.value = null;
  detail.value = null;
  detailLoading.value = true;
  try {
    detail.value = await getPosition(jobId.value);
  } catch (error) {
    detailError.value = error;
  } finally {
    detailLoading.value = false;
  }
}

const detailSkills = computed(() => listOf(detail.value && detail.value.skills));
const detailJdText = computed(() => (detail.value && detail.value.jd_text) || "");
const detailAnalysis = computed(() => {
  const a = detail.value && detail.value.analysis;
  return a && typeof a === "object" ? a : {};
});
const detailSourceUrl = computed(() => {
  const raw = String((detail.value && detail.value.source_url) || "").trim();
  return /^https?:\/\//i.test(raw) ? raw : "";
});
const analysisKeywords = computed(() => listOf(detailAnalysis.value.keywords));
const analysisAbilities = computed(() => listOf(detailAnalysis.value.core_abilities));
const analysisRisks = computed(() => listOf(detailAnalysis.value.risks));

const detailIndustryLine = computed(() => {
  const pos = detail.value || {};
  const base = pos.industry ? `所属行业：${pos.industry}` : "行业未标注";
  const suffix = pos.updated_at ? ` · 更新于 ${formatDate(pos.updated_at)}` : "";
  return base + suffix;
});

const detailSub = computed(() => {
  const pos = detail.value || {};
  const parts = [
    pos.company || "公司未标注",
    pos.city || "城市不限",
    pos.experience || "经验不限",
    pos.education || "学历不限",
  ];
  if (pos.salary) parts.push(pos.salary);
  return parts.join(" · ");
});

const detailSourceLabel = computed(() =>
  detail.value && detail.value.source ? sourceLabel(detail.value.source) : "",
);

const detailNotFound = computed(() => detailError.value && detailError.value.status === 404);

function startInterview() {
  saveInterviewPreset({ job_title: (detail.value && detail.value.title) || "", jd_text: detailJdText.value });
  router.push("/upload");
}

/* ---------------- 列表 ---------------- */
const filters = ref({ q: "", industry: "", city: "", education: "", experience: "" });
// 筛选组默认全部收起，用户自己点开当前要选的那一组，避免首屏铺满几十个按钮。
const openGroups = ref({});

function toggleGroup(key) {
  openGroups.value = { ...openGroups.value, [key]: !openGroups.value[key] };
}
const list = ref([]);
const total = ref(0);
const page = ref(1);
const filterOptions = ref({ industries: [], cities: [], educations: [], experiences: [] });
const listLoading = ref(false);
const listError = ref("");

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)));
const summaryText = computed(() =>
  total.value ? `共 ${total.value} 个岗位，当前第 ${page.value} 页` : "没有匹配的岗位",
);

async function loadList(targetPage) {
  clear();
  listError.value = "";
  listLoading.value = true;
  try {
    const data = await listPositions({
      q: filters.value.q,
      industry: filters.value.industry,
      city: filters.value.city,
      education: filters.value.education,
      experience: filters.value.experience,
      page: targetPage,
      page_size: PAGE_SIZE,
    });
    filterOptions.value = data.filters || {};
    list.value = Array.isArray(data.items) ? data.items : [];
    total.value = Number(data.total) || 0;
  } catch (error) {
    list.value = [];
    total.value = 0;
    listError.value = error.message || "岗位加载失败";
  } finally {
    listLoading.value = false;
  }
}

function onPageChange(newPage) {
  page.value = newPage;
  loadList(newPage);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function onSearch() {
  page.value = 1;
  loadList(1);
}

function onFilterChange() {
  page.value = 1;
  loadList(1);
}

/* 左侧筛选栏：点选某个条件值即生效（空串 = 不限）。 */
function pickFilter(key, value) {
  if (filters.value[key] === value) return;
  filters.value[key] = value;
  onFilterChange();
}

function resetFilters() {
  filters.value = { q: "", industry: "", city: "", education: "", experience: "" };
  page.value = 1;
  loadList(1);
}

/* 在列表 / 详情之间切换（同一组件复用）时重新加载。 */
watch(jobId, () => {
  if (isDetail.value) loadDetail();
  else {
    page.value = 1;
    loadList(1);
  }
});

onMounted(() => {
  if (isDetail.value) loadDetail();
  else loadList(1);
});
</script>

<template>
  <section class="page">
    <!-- 详情 -->
    <template v-if="isDetail">
      <AlertBox :tone="notice.tone" :message="notice.message" />

      <LoadingBlock v-if="detailLoading" text="加载中…" />

      <div v-else-if="detailError" class="empty-state">
        <div class="empty-title">{{ detailNotFound ? "岗位不存在或已下架" : "岗位加载失败" }}</div>
        <p class="empty-text">{{ detailError.message || "请稍后重试" }}</p>
        <div class="actions">
          <router-link class="btn btn-primary" to="/jobs">返回岗位库</router-link>
        </div>
      </div>

      <template v-else-if="detail">
        <div class="page-head">
          <div>
            <h1 data-no-i18n>{{ detail.title || "岗位详情" }}</h1>
            <p class="page-sub" data-no-i18n>{{ detailSub }}</p>
          </div>
          <div class="actions">
            <router-link class="btn btn-secondary" to="/jobs">返回岗位库</router-link>
            <button type="button" class="btn btn-primary" @click="startInterview">开始面试</button>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">岗位信息</h2>
              <p class="muted">{{ detailIndustryLine }}</p>
              <p v-if="detailSourceLabel" class="muted jobs-detail-source">
                来源：{{ detailSourceLabel }}
                <span v-if="detail.source === 'generated'" class="jobs-demo-hint">
                  （仅用于功能演示，非真实招聘）
                </span>
                <template v-if="detail.published_at"> · 发布 {{ detail.published_at }}</template>
                <a v-if="detailSourceUrl" :href="detailSourceUrl" target="_blank" rel="noopener">
                  查看原始岗位
                </a>
              </p>
            </div>
          </div>
          <TagList :items="detailSkills" tone="neutral" empty-text="未标注技能关键词" />
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">岗位 JD</h2>
              <p class="muted">开始面试后，题目与报告都会围绕这份 JD 生成。</p>
            </div>
          </div>
          <div class="jd-text" data-no-i18n>
            <template v-if="detailJdText">{{ detailJdText }}</template>
            <span v-else class="muted">该岗位暂未提供完整 JD。</span>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">岗位分析</h2>
              <p class="muted">由 JD 规则提取，仅作准备参考。</p>
            </div>
          </div>
          <div class="analysis-grid">
            <div class="analysis-block">
              <p class="label">岗位关键词</p>
              <TagList v-if="analysisKeywords.length" :items="analysisKeywords" tone="neutral" empty-text="暂无关键词" />
              <p v-else class="muted">JD 中未识别到明确关键词</p>
            </div>
            <div class="analysis-block">
              <p class="label">核心能力</p>
              <ul v-if="analysisAbilities.length" class="plain-list">
                <li v-for="(item, idx) in analysisAbilities" :key="idx">{{ item }}</li>
              </ul>
              <p v-else class="muted">JD 中未识别到明确的任职要求</p>
            </div>
            <div class="analysis-block">
              <p class="label">风险提示</p>
              <ul v-if="analysisRisks.length" class="plain-list weakness">
                <li v-for="(item, idx) in analysisRisks" :key="idx">{{ item }}</li>
              </ul>
              <p v-else class="muted">暂未识别到明显门槛或额外条件</p>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="actions">
            <button type="button" class="btn btn-primary" @click="startInterview">开始面试</button>
            <router-link class="btn btn-secondary" to="/jobs">再看看其他岗位</router-link>
          </div>
          <p class="field-hint">点击后会把岗位名称与 JD 带入新建面试页，上传简历即可开始。</p>
        </div>
      </template>
    </template>

    <!-- 列表 -->
    <template v-else>
      <div class="page-head">
        <div>
          <h1>岗位库</h1>
          <p class="page-sub">按关键词与条件筛选岗位，查看 JD 与岗位分析，一键带入模拟面试。</p>
        </div>
      </div>

      <AlertBox :tone="notice.tone" :message="notice.message" />

      <div class="jobs-shell">
        <aside class="jobs-aside" aria-label="岗位筛选">
          <div class="jobs-search-field">
            <span class="label">关键词</span>
            <AutocompleteSelect
              v-model="filters.q"
              :fetch-suggestions="autocompletePositions"
              placeholder="岗位名、公司或技能…"
              @select="onSearch"
            />
            <div class="jobs-search-actions">
              <button type="button" class="link-btn jobs-reset" @click="resetFilters">清空全部筛选</button>
              <button type="button" class="jobs-search-submit" @click="onSearch">搜索</button>
            </div>
          </div>

          <div v-for="field in FILTER_FIELDS" :key="field.key" class="jobs-aside-group">
            <button
              type="button"
              class="jobs-aside-toggle"
              :aria-expanded="openGroups[field.key] ? 'true' : 'false'"
              @click="toggleGroup(field.key)"
            >
              <span class="jobs-aside-title">{{ field.label }}</span>
              <span class="jobs-aside-value">{{ filters[field.key] || "不限" }}</span>
              <span class="jobs-aside-caret" aria-hidden="true"></span>
            </button>
            <div v-show="openGroups[field.key]" class="jobs-aside-opts">
              <button
                type="button"
                class="jobs-aside-opt"
                :class="{ active: !filters[field.key] }"
                @click="pickFilter(field.key, '')"
              >不限</button>
              <button
                v-for="opt in (filterOptions[field.source] || []).filter((item) => item !== '不限')"
                :key="opt"
                type="button"
                class="jobs-aside-opt"
                :class="{ active: filters[field.key] === opt }"
                @click="pickFilter(field.key, opt)"
              >{{ opt }}</button>
            </div>
          </div>
        </aside>

        <div>
          <div class="jobs-list-head">
            <h2 class="card-title">岗位列表</h2>
            <p class="muted">{{ summaryText }}</p>
          </div>

          <LoadingBlock v-if="listLoading" text="加载中…" />

          <template v-else-if="listError">
            <p class="muted">{{ listError }}</p>
          </template>

          <template v-else-if="!list.length">
            <div class="empty-state">
              <div class="empty-title">没有匹配的岗位</div>
              <p class="empty-text">试试减少筛选条件，或换一个关键词重新搜索。</p>
              <div class="actions">
                <button type="button" class="btn btn-secondary btn-small" @click="resetFilters">清空筛选</button>
              </div>
            </div>
          </template>

          <template v-else>
            <div class="jobs-list">
              <router-link v-for="item in list" :key="item.id" class="jobs-row" :to="`/jobs/${item.id}`">
                <div class="jobs-row-main">
                  <strong class="jobs-row-title">{{ item.title || "未命名岗位" }}</strong>
                  <div class="jobs-row-sub">
                    <span>{{ item.company || "公司未标注" }}</span>
                    <span>{{ item.city || "城市不限" }}</span>
                    <span>{{ item.experience || "经验不限" }}</span>
                    <span>{{ item.education || "学历不限" }}</span>
                    <span v-if="item.salary">{{ item.salary }}</span>
                    <span v-if="item.industry">{{ item.industry }}</span>
                    <span v-if="item.source" class="jobs-source-badge" :class="{ 'jobs-source-badge--demo': item.source === 'generated' }">{{ sourceLabel(item.source) }}</span>
                  </div>
                </div>
                <div class="jobs-row-side">
                  <TagList v-if="listOf(item.skills).length" class="jobs-row-tags" :items="listOf(item.skills).slice(0, 4)" tone="neutral" empty-text="" />
                  <span class="jobs-row-go mono" aria-hidden="true">JD →</span>
                </div>
              </router-link>
            </div>
            <Pager
              v-if="totalPages > 1"
              :page="page"
              :total="total"
              :total-pages="totalPages"
              @update:page="onPageChange"
            />
          </template>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
/* 岗位库改版层：编辑式行列表，行高 88px、1px 细线分隔，
   选中/悬停行浅玉绿底 + 左侧 3px 珊瑚线（基础类在 global.css）。 */
.jobs-reset {
  align-self: flex-start;
  font-size: 12px;
  color: var(--text-muted);
}

.jobs-search-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 6px;
}

.jobs-search-submit {
  flex: none;
  height: 30px;
  padding: 0 15px;
  border-radius: 999px;
  background: var(--signal);
  color: var(--on-accent);
  font-size: 12px;
  font-weight: 600;
  transition: background 0.15s ease;
}

.jobs-search-submit:hover {
  background: var(--signal-deep);
}

.jobs-reset:hover {
  color: var(--signal);
}

.jobs-row {
  border-bottom: 1px solid var(--line);
  border-radius: 0;
}

.jobs-row:last-child {
  border-bottom: 1px solid var(--line);
}

.jobs-row-go {
  color: var(--muted);
  font-size: 11px;
  letter-spacing: 0.08em;
  transition: color 0.15s ease, transform 0.15s ease;
}

.jobs-row:hover .jobs-row-go {
  color: var(--signal);
  transform: translateX(2px);
}

.tag {
  border-radius: 2px;
}

.jobs-source-badge {
  padding: 1px 7px;
  border: 1px solid var(--line);
  border-radius: 999px;
  color: var(--text-muted);
  font-size: 10px;
  line-height: 16px;
}

.jobs-source-badge--demo {
  border-color: var(--warning-line);
  background: var(--warning-soft);
  color: var(--warning);
}

.jobs-demo-hint {
  color: var(--warning);
}

.jobs-detail-source a {
  margin-left: 8px;
  color: var(--signal);
}

/* 折叠式筛选组：默认只露一行标题，点开后再展示选项。 */
.jobs-aside-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 40px;
  padding: 8px 0;
  border: 0;
  border-bottom: 1px solid var(--line);
  background: transparent;
  color: var(--ink);
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.jobs-aside-toggle:hover {
  color: var(--signal);
}

.jobs-aside-toggle .jobs-aside-title {
  margin: 0;
}

.jobs-aside-value {
  max-width: 104px;
  margin-left: auto;
  overflow: hidden;
  color: var(--text-muted);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.jobs-aside-caret {
  flex: none;
  width: 8px;
  height: 8px;
  border-right: 1.5px solid currentColor;
  border-bottom: 1.5px solid currentColor;
  color: var(--text-muted);
  transform: rotate(45deg);
  transition: transform 0.15s ease;
}

.jobs-aside-toggle[aria-expanded="true"] .jobs-aside-caret {
  transform: rotate(-135deg);
}

/* 展开的选项区独立滚动：滚轮只滚这一块，不带着旁边的岗位列表一起动。 */
.jobs-aside-opts {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: min(46vh, 360px);
  padding: 8px 4px 4px 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}

/* 桌面端整条筛选栏也独立滚动，长列表不会把整页撑高。 */
@media (min-width: 901px) {
  .jobs-aside {
    max-height: calc(100vh - 120px);
    padding-right: 6px;
    overflow-y: auto;
    overscroll-behavior: contain;
    scrollbar-gutter: stable;
  }
}

@media (max-width: 760px) {
  .jobs-shell {
    gap: 14px;
  }

  .jobs-aside {
    gap: 12px;
  }

  .jobs-aside-group {
    flex: 1 1 100%;
  }

  .jobs-aside-toggle {
    min-height: 44px;
  }

  .jobs-aside-opt {
    padding: 10px 8px;
    min-height: 44px;
  }

  .jobs-row {
    min-height: 84px;
    grid-template-columns: minmax(0, 1fr);
    padding: 14px 10px;
  }

  .jobs-row-side {
    align-items: flex-start;
    flex-direction: row;
    flex-wrap: wrap;
    justify-content: flex-start;
  }
}

@media (prefers-reduced-motion: reduce) {
  .jobs-row:hover .jobs-row-go {
    transform: none;
  }
}
</style>
