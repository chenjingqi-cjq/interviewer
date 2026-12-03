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
  return `${pos.company || "公司未标注"} · ${pos.city || "城市不限"} · ${pos.experience || "经验不限"} · ${pos.education || "学历不限"}`;
});

const detailNotFound = computed(() => detailError.value && detailError.value.status === 404);

function startInterview() {
  saveInterviewPreset({ job_title: (detail.value && detail.value.title) || "", jd_text: detailJdText.value });
  router.push("/upload");
}

/* ---------------- 列表 ---------------- */
const filters = ref({ q: "", industry: "", city: "", education: "", experience: "" });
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
            <h1>{{ detail.title || "岗位详情" }}</h1>
            <p class="page-sub">{{ detailSub }}</p>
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
          <div class="jd-text">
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
            <h2 class="jobs-aside-title">{{ field.label }}</h2>
            <button
              type="button"
              class="jobs-aside-opt"
              :class="{ active: !filters[field.key] }"
              @click="pickFilter(field.key, '')"
            >不限</button>
            <button
              v-for="opt in (filterOptions[field.source] || [])"
              :key="opt"
              type="button"
              class="jobs-aside-opt"
              :class="{ active: filters[field.key] === opt }"
              @click="pickFilter(field.key, opt)"
            >{{ opt }}</button>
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
                    <span v-if="item.industry">{{ item.industry }}</span>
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
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  transition: background 0.15s ease;
}

.jobs-search-submit:hover {
  background: var(--signal-strong, #d94322);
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

@media (max-width: 760px) {
  .jobs-shell {
    gap: 14px;
  }

  .jobs-aside {
    gap: 12px;
  }

  .jobs-aside-group {
    flex: 1 1 130px;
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
