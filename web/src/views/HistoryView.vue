<script setup>
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  clearInterviews,
  compareInterviews,
  deleteInterview,
  deleteResume,
  listInterviewJobTitles,
  listInterviews,
  listResumes,
  listScoreTrend,
  listTemplates,
  listWeakPoints,
  screenResume,
} from "@/api/index.js";
import { deleteAllRecordings, deleteRecordings } from "@/utils/recordings.js";
import { DIMENSION_LABELS_EN, SCREENING_STORAGE_KEY } from "@/utils/labels.js";
import { fetchJdSuggestions, fetchPositionSuggestions, resolveJdItem } from "@/utils/positionSearch.js";
import { INTERVIEW_PRESET_KEY } from "@/stores/ui.js";
import { localeState } from "@/i18n/index.js";
import { formatDate } from "@/utils/format.js";
import { useLatestOnly, useNotice } from "@/composables/ui.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import AutocompleteSelect from "@/components/ui/AutocompleteSelect.vue";
import Pager from "@/components/ui/Pager.vue";

const PAGE_SIZE = 20;
const english = computed(() => localeState.locale === "en");
const HISTORY_VIEW_KEY = "teae-history-view";
const FILTER_STATUS_VALUES = new Set(["", "finished", "ongoing", "expired"]);
const FILTER_SCORE_VALUES = new Set(["", "80-100", "60-79", "0-59"]);
const FILTER_DAYS_VALUES = new Set(["", "7", "30", "90"]);

function readHistoryView() {
  try {
    const raw = sessionStorage.getItem(HISTORY_VIEW_KEY);
    const data = raw ? JSON.parse(raw) : null;
    return data && typeof data === "object" ? data : {};
  } catch (_error) {
    return {};
  }
}
function writeHistoryView(patch) {
  try {
    sessionStorage.setItem(HISTORY_VIEW_KEY, JSON.stringify({ ...readHistoryView(), ...patch }));
  } catch (_error) {
    // 隐私模式下忽略
  }
}
function engineLabel(engine) {
  return engine === "llm" ? "LLM" : "规则引擎";
}
function scoreTone(score) {
  return score >= 75 ? "pass" : score >= 60 ? "hold" : "reject";
}
function saveScreening(result, resume) {
  try {
    sessionStorage.setItem(SCREENING_STORAGE_KEY, JSON.stringify({ result, resume, saved_at: Date.now() }));
  } catch (_error) {
    // 忽略
  }
}
function saveInterviewPreset(preset) {
  try {
    sessionStorage.setItem(INTERVIEW_PRESET_KEY, JSON.stringify(preset || {}));
  } catch (_error) {
    // 忽略
  }
}
function trendY(value) {
  return 20 + ((100 - value) / 100) * (150 - 20 * 2);
}
function trendX(index, count) {
  const step = count > 1 ? (320 - 26 * 2) / (count - 1) : 0;
  return 26 + step * index;
}

const router = useRouter();
const { notice, show, clear, showError } = useNotice();

const saved = readHistoryView();
const savedFilters = saved.filters && typeof saved.filters === "object" ? saved.filters : {};

const filters = ref({
  jobTitle: typeof savedFilters.jobTitle === "string" ? savedFilters.jobTitle : "",
  status: FILTER_STATUS_VALUES.has(savedFilters.status) ? savedFilters.status : "",
  score: FILTER_SCORE_VALUES.has(savedFilters.score) ? savedFilters.score : "",
  days: FILTER_DAYS_VALUES.has(savedFilters.days) ? savedFilters.days : "",
});
const filtersForApi = computed(() => {
  const f = {
    jobTitle: filters.value.jobTitle.trim(),
    status: filters.value.status,
    days: filters.value.days,
  };
  if (filters.value.score) {
    const [min, max] = filters.value.score.split("-");
    f.minScore = Number(min);
    f.maxScore = Number(max);
  }
  return f;
});
function persistFilters() {
  writeHistoryView({
    filters: {
      jobTitle: filters.value.jobTitle.trim(),
      status: filters.value.status,
      score: filters.value.score,
      days: filters.value.days,
    },
  });
}

/* 简历列表 */
const resumePage = ref(Number(saved.resumePage) || 1);
const resumes = ref([]);
const resumeTotal = ref(0);
const resumeTotalPages = ref(0);
const resumeError = ref("");
const resumeLatest = useLatestOnly();

/* 面试列表 */
const interviewPage = ref(Number(saved.interviewPage) || 1);
const interviews = ref([]);
const interviewTotal = ref(0);
const interviewTotalPages = ref(0);
const interviewError = ref("");
const interviewLatest = useLatestOnly();

/* 缓存：模板 / 历史岗位名（筛选框候选不只列当前页） */
const templates = ref([]);
const jobTitleCache = ref([]);
const fetchFilterJobOptions = async (q, limit = 15) => {
  const kw = String(q || "").trim().toLowerCase();
  const local = jobTitleCache.value
    .filter((t) => t.toLowerCase().includes(kw))
    .slice(0, 5)
    .map((t, idx) => ({ id: `job-${idx}-${t}`, title: t, company: "历史岗位", domain: "" }));
  let remote = [];
  try {
    remote = await fetchPositionSuggestions(q, Math.max(1, limit - local.length));
  } catch (_error) {
    remote = [];
  }
  return [...local, ...remote].slice(0, limit);
};

/* 趋势 / 薄弱点 */
const trendLoading = ref(true);
const trend = ref(null);
const trendError = ref("");
const weakLoading = ref(true);
const weakPoints = ref([]);
const weakError = ref("");

/* 对比 */
const compareSelection = ref(new Set());
const compareResult = ref(null);
const compareLoading = ref(false);
const compareError = ref("");
const compareBusy = ref(false);

/* 慢操作互斥：清空 / 删除 / 翻页不能并发踩踏 */
const historyBusy = ref(false);
function beginAction() {
  if (historyBusy.value) {
    show("上一步还没完成，稍等一下。", "warning");
    return false;
  }
  historyBusy.value = true;
  return true;
}
function endAction() {
  historyBusy.value = false;
}

/* 简历内联筛选表单 */
const openScreenResumeId = ref(null);
const screenForms = ref({});
function ensureScreenForm(id) {
  if (!screenForms.value[id]) {
    screenForms.value[id] = { jobTitle: "", jdText: "", jdSearch: "" };
  }
  return screenForms.value[id];
}
function screenFormJobTitle(form) {
  return (form.jobTitle || "").trim();
}
const fetchScreenJdOptions = (q, limit) => fetchJdSuggestions(q, limit, templates.value);
async function onScreenJdSelect(id, item) {
  const form = ensureScreenForm(id);
  try {
    const { jdText, title } = await resolveJdItem(item);
    form.jdText = jdText;
    if (!screenFormJobTitle(form) && title) form.jobTitle = title;
  } catch (error) {
    showError(error);
  }
}

async function loadResumes(page) {
  const target = Math.max(1, Number(page) || 1);
  resumeError.value = "";
  try {
    const data = await resumeLatest.guard(() => listResumes(target, PAGE_SIZE));
    if (data === undefined) return;
    const items = Array.isArray(data.items) ? data.items : [];
    const lastPage = Math.max(1, Number(data.total_pages) || 1);
    if (!items.length && target > 1 && lastPage < target) {
      loadResumes(lastPage);
      return;
    }
    resumePage.value = Number(data.page) || target;
    resumeTotal.value = Number(data.total) || 0;
    resumeTotalPages.value = Number(data.total_pages) || 0;
    resumes.value = items;
    writeHistoryView({ resumePage: resumePage.value });
  } catch (error) {
    resumeError.value = error.message || "简历加载失败";
    resumes.value = [];
  }
}
function onResumePage(newPage) {
  if (historyBusy.value) return;
  loadResumes(newPage);
}

async function loadInterviews(page) {
  const target = Math.max(1, Number(page) || 1);
  interviewError.value = "";
  try {
    const data = await interviewLatest.guard(() => listInterviews(target, PAGE_SIZE, filtersForApi.value));
    if (data === undefined) return;
    const items = Array.isArray(data.items) ? data.items : [];
    const lastPage = Math.max(1, Number(data.total_pages) || 1);
    if (!items.length && target > 1 && lastPage < target) {
      loadInterviews(lastPage);
      return;
    }
    interviewPage.value = Number(data.page) || target;
    interviewTotal.value = Number(data.total) || 0;
    interviewTotalPages.value = Number(data.total_pages) || 0;
    interviews.value = items;
    writeHistoryView({ interviewPage: interviewPage.value });
  } catch (error) {
    interviewError.value = error.message || "面试记录加载失败";
    interviews.value = [];
  }
}
function onInterviewPage(newPage) {
  if (historyBusy.value) return;
  loadInterviews(newPage);
}

async function loadTemplates() {
  try {
    const data = await listTemplates();
    templates.value = Array.isArray(data.items) ? data.items : [];
  } catch (_error) {
    templates.value = [];
  }
}
async function loadJobTitles() {
  try {
    const data = await listInterviewJobTitles();
    jobTitleCache.value = (Array.isArray(data.items) ? data.items : [])
      .map((i) => String(i.job_title || "").trim())
      .filter(Boolean);
  } catch (_error) {
    jobTitleCache.value = [];
  }
}
let trendSeq = 0;

async function loadTrend() {
  const seq = ++trendSeq;
  trendLoading.value = true;
  trendError.value = "";
  try {
    const data = await listScoreTrend(filters.value.jobTitle.trim(), 10);
    if (seq !== trendSeq) return;
    trend.value = data;
  } catch (error) {
    if (seq !== trendSeq) return;
    trendError.value = error.message;
    trend.value = null;
  } finally {
    if (seq === trendSeq) trendLoading.value = false;
  }
}
async function loadWeakPoints() {
  weakLoading.value = true;
  weakError.value = "";
  try {
    const data = await listWeakPoints(6);
    weakPoints.value = Array.isArray(data.items) ? data.items : [];
  } catch (error) {
    weakError.value = error.message;
    weakPoints.value = [];
  } finally {
    weakLoading.value = false;
  }
}

/* 面试项动作 */
function viewInterview(item) {
  const hasReport = Boolean(item && item.report_id);
  router.push(hasReport ? `/report/${item.id}` : `/interview/${item.id}`);
}
async function removeInterview(item) {
  const title = item.job_title || `#${item.id}`;
  if (!window.confirm(`确认删除面试「${title}」？问答与报告会一并删除。`)) return;
  if (!beginAction()) return;
  try {
    await deleteInterview(item.id);
    await deleteRecordings(item.id);
    compareSelection.value.delete(item.id);
    compareSelection.value = new Set(compareSelection.value);
    await Promise.all([loadInterviews(interviewPage.value), loadJobTitles(), loadTrend(), loadWeakPoints()]);
    show(`已删除面试「${title}」`, "success");
  } catch (error) {
    showError(error);
  } finally {
    endAction();
  }
}

/* 简历项动作 */
function toggleScreenForm(id) {
  openScreenResumeId.value = openScreenResumeId.value === id ? null : id;
}
const screenSubmitBusy = ref(false);
async function submitScreen(id) {
  const form = ensureScreenForm(id);
  const jobTitle = screenFormJobTitle(form);
  const jdText = (form.jdText || "").trim();
  if (!jobTitle) {
    show("请选择岗位，或填写自定义岗位名称");
    return;
  }
  if (!jdText) {
    show("请从岗位模板填充 JD，或直接填写岗位 JD");
    return;
  }
  if (screenSubmitBusy.value) return;
  screenSubmitBusy.value = true;
  clear();
  try {
    const item = resumes.value.find((r) => Number(r.id) === Number(id));
    const result = await screenResume(id, { job_title: jobTitle, jd_text: jdText });
    saveScreening(result, { id, filename: item ? item.filename : "" });
    router.push("/screening");
  } catch (error) {
    showError(error);
  } finally {
    screenSubmitBusy.value = false;
  }
}
async function removeResume(item) {
  const filename = item.filename || `#${item.id}`;
  if (!window.confirm(`确认删除简历「${filename}」？其筛选报告与面试记录会一并删除。`)) return;
  if (!beginAction()) return;
  try {
    await deleteResume(item.id);
    show(`已删除简历「${filename}」`, "success");
    await Promise.all([loadResumes(resumePage.value), loadInterviews(interviewPage.value)]);
  } catch (error) {
    showError(error);
  } finally {
    endAction();
  }
}

/* 对比 */
const compareEnabled = computed(() => compareSelection.value.size === 2 && !compareBusy.value);
function toggleCompare(id, checked) {
  const next = new Set(compareSelection.value);
  if (checked) {
    if (next.size >= 2) {
      show("最多选择两份已完成报告进行对比");
      return;
    }
    next.add(id);
  } else {
    next.delete(id);
  }
  compareSelection.value = next;
}
async function runCompare() {
  const ids = Array.from(compareSelection.value);
  if (ids.length !== 2) return;
  const rows = ids
    .map((id) => interviews.value.find((i) => Number(i.id) === Number(id)))
    .filter(Boolean)
    .sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
  const pair = rows.length === 2 ? rows.map((r) => Number(r.id)) : ids;
  compareBusy.value = true;
  compareLoading.value = true;
  compareError.value = "";
  compareResult.value = null;
  try {
    compareResult.value = await compareInterviews(pair[0], pair[1]);
  } catch (error) {
    compareError.value = error.message;
  } finally {
    compareBusy.value = false;
    compareLoading.value = false;
  }
}

/* 筛选表单 */
function onFilterSubmit() {
  persistFilters();
  compareSelection.value = new Set();
  compareResult.value = null;
  interviewPage.value = 1;
  loadInterviews(1);
  loadTrend();
}
function onFilterReset() {
  filters.value = { jobTitle: "", status: "", score: "", days: "" };
  persistFilters();
  compareSelection.value = new Set();
  compareResult.value = null;
  interviewPage.value = 1;
  loadInterviews(1);
  loadTrend();
}

/* 清空全部面试 */
const clearBusy = ref(false);
async function clearAllInterviews() {
  if (!window.confirm("将删除全部面试、题目与报告（含训练计划），简历保留。确认清空？")) return;
  if (!beginAction()) return;
  clearBusy.value = true;
  try {
    const result = await clearInterviews();
    await deleteAllRecordings();
    compareSelection.value = new Set();
    compareResult.value = null;
    clear();
    show(`已清空 ${Number(result.deleted) || 0} 条面试记录，简历已保留`, "success");
    await Promise.all([loadInterviews(1), loadJobTitles(), loadWeakPoints(), loadTrend()]);
  } catch (error) {
    showError(error);
  } finally {
    clearBusy.value = false;
    endAction();
  }
}

/* 薄弱点 → 专项练习 */
function practiceWeakPoint(name) {
  saveInterviewPreset({ mode: "practice", focusKnowledge: name });
  router.push("/upload");
}

/* 趋势图模型 */
const trendItems = computed(() => (trend.value && Array.isArray(trend.value.items) ? trend.value.items : []));
const trendScores = computed(() => trendItems.value.map((i) => Math.round(Number(i.total_score) || 0)));
const trendLine = computed(() =>
  trendScores.value.map((v, i) => `${trendX(i, trendItems.value.length)},${trendY(v)}`).join(" "),
);
const trendDots = computed(() =>
  trendScores.value.map((v, i) => ({ cx: trendX(i, trendItems.value.length), cy: trendY(v), value: v, label: i + 1 })),
);
const trendDimensionRows = computed(() => {
  const labels = (trend.value && trend.value.dimension_labels) || {};
  const first = (trendItems.value[0] && trendItems.value[0].dimension_scores) || {};
  const last = (trendItems.value[trendItems.value.length - 1] && trendItems.value[trendItems.value.length - 1].dimension_scores) || {};
  return Object.keys(labels)
    .map((key) => {
      const before = Number(first[key]);
      const after = Number(last[key]);
      if (!Number.isFinite(before) || !Number.isFinite(after)) return null;
      const delta = after - before;
      const label = labels[key];
      return {
        label: english.value ? DIMENSION_LABELS_EN[label] || label : label,
        delta,
        tone: delta > 0 ? "pass" : delta < 0 ? "reject" : "hold",
        sign: delta > 0 ? `+${delta}` : String(delta),
      };
    })
    .filter(Boolean);
});
const trendSpanText = computed(() => {
  const items = trendItems.value;
  if (!items.length) return "";
  if (items.length > 1) {
    const firstDate = formatDate(items[0].created_at);
    const lastDate = formatDate(items[items.length - 1].created_at);
    return english.value
      ? `Session 1 ${firstDate} → Session ${items.length} ${lastDate}`
      : `第 1 次 ${firstDate} → 第 ${items.length} 次 ${lastDate}`;
  }
  const date = formatDate(items[0].created_at);
  return english.value ? `Only 1 record (${date})` : `仅 1 次记录（${date}）`;
});

/* 对比模型 */
const compareDimensions = computed(() => (compareResult.value && compareResult.value.comparison && Array.isArray(compareResult.value.comparison.dimensions)) ? compareResult.value.comparison.dimensions : []);
const compareKnowledge = computed(() => {
  const k = (compareResult.value && compareResult.value.comparison && compareResult.value.comparison.knowledge) || [];
  return k.slice(0, 8);
});
const compareDelta = computed(() => Number(compareResult.value && compareResult.value.comparison && compareResult.value.comparison.total_delta) || 0);
const compareDeltaTone = computed(() => (compareDelta.value > 0 ? "pass" : compareDelta.value < 0 ? "reject" : "hold"));
const compareLeft = computed(() => (compareResult.value && compareResult.value.left) || {});
const compareRight = computed(() => (compareResult.value && compareResult.value.right) || {});

onMounted(() => {
  Promise.all([
    loadTemplates(),
    loadJobTitles(),
    loadResumes(resumePage.value),
    loadInterviews(interviewPage.value),
    loadWeakPoints(),
    loadTrend(),
  ]);
});
</script>

<template>
  <section class="page">
    <div class="page-head">
      <div>
        <h1>历史记录</h1>
        <p class="page-sub">看已上传的简历和练过的面试，接着答或看报告。</p>
      </div>
      <div class="actions">
        <router-link class="btn btn-secondary" to="/growth">成长曲线</router-link>
        <router-link class="btn btn-primary" to="/upload">上传新简历</router-link>
      </div>
    </div>

    <AlertBox :tone="notice.tone" :message="notice.message" />

    <!-- 简历 -->
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">简历</h2>
          <p class="muted">管理已解析的简历，可直接发起筛选或删除。</p>
        </div>
      </div>
      <p v-if="resumeError" class="muted">{{ resumeError }}</p>
      <div v-else-if="!resumes.length" class="list">
        <div class="empty-state">
          <div class="empty-title">暂无简历</div>
          <p class="empty-text">上传简历后，可以生成筛选报告，也可以直接开始面试。</p>
          <div class="actions"><router-link class="btn btn-primary" to="/upload">去上传简历</router-link></div>
        </div>
      </div>
      <div v-else class="list">
        <div v-for="item in resumes" :key="item.id" class="list-item">
          <div class="list-main">
            <div class="list-title">{{ item.filename || "未命名简历" }}</div>
            <div class="list-meta">
              <span class="badge badge-neutral">{{ String(item.file_type || "").toUpperCase() || "未知格式" }}</span>
              <span>{{ (item.parsed && item.parsed.name) || "未识别姓名" }}</span>
              <span>{{ formatDate(item.created_at) }}</span>
            </div>
            <p class="list-desc">{{ item.text_preview || "暂无文本摘要" }}</p>
          </div>
          <div class="item-actions">
            <button type="button" class="btn btn-secondary btn-small" :disabled="historyBusy" @click="toggleScreenForm(item.id)">{{ openScreenResumeId === item.id ? "收起" : "生成筛选报告" }}</button>
            <button type="button" class="btn btn-danger btn-small" :disabled="historyBusy" @click="removeResume(item)">删除</button>
          </div>
          <div v-if="openScreenResumeId === item.id" class="inline-form">
            <label class="label" :for="`job-title-${item.id}`">岗位名称<span class="required-mark" aria-hidden="true">*</span></label>
            <AutocompleteSelect
              v-model="ensureScreenForm(item.id).jobTitle"
              :fetchSuggestions="fetchPositionSuggestions"
              label="岗位名称"
              placeholder="输入关键词搜索岗位…"
            />
            <div class="template-fill">
              <AutocompleteSelect
                v-model="ensureScreenForm(item.id).jdSearch"
                :fetchSuggestions="fetchScreenJdOptions"
                label="岗位 JD"
                placeholder="搜索岗位或模板，选中后自动填充 JD…"
                @select="(picked) => onScreenJdSelect(item.id, picked)"
              />
            </div>
            <label class="label" :for="`jd-input-${item.id}`">岗位 JD</label>
            <textarea :id="`jd-input-${item.id}`" v-model="ensureScreenForm(item.id).jdText" rows="4" placeholder="可手动填写，或搜索岗位自动填充"></textarea>
            <div class="actions">
              <button type="button" class="btn btn-primary btn-small" :disabled="screenSubmitBusy" @click="submitScreen(item.id)">{{ screenSubmitBusy ? "生成中…" : "确认生成" }}</button>
              <button type="button" class="btn btn-ghost btn-small" @click="openScreenResumeId = null">取消</button>
            </div>
          </div>
        </div>
      </div>
      <Pager v-if="resumeTotalPages > 1" :page="resumePage" :total="resumeTotal" :total-pages="resumeTotalPages" @update:page="onResumePage" />
    </div>

    <!-- 面试 -->
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">面试</h2>
          <p class="muted">查看进行中的面试或已生成的面试报告。</p>
        </div>
        <button type="button" class="btn btn-danger btn-small" :disabled="historyBusy || clearBusy" @click="clearAllInterviews">{{ clearBusy ? "清空中…" : "清空全部面试记录" }}</button>
      </div>

      <form class="filter-bar" novalidate @submit.prevent="onFilterSubmit" @reset.prevent="onFilterReset">
        <div class="filter-field">
          <label class="label" for="filter-job">岗位</label>
          <AutocompleteSelect
            id="filter-job"
            v-model="filters.jobTitle"
            :fetchSuggestions="fetchFilterJobOptions"
            label="岗位"
            placeholder="输入岗位关键词，可留空"
          />
        </div>
        <div class="filter-field">
          <label class="label" for="filter-status">状态</label>
          <select id="filter-status" v-model="filters.status">
            <option value="">全部</option>
            <option value="finished">已结束</option>
            <option value="ongoing">进行中</option>
            <option value="expired">已过期</option>
          </select>
        </div>
        <div class="filter-field">
          <label class="label" for="filter-score">分数区间</label>
          <select id="filter-score" v-model="filters.score">
            <option value="">不限</option>
            <option value="80-100">80–100 分</option>
            <option value="60-79">60–79 分</option>
            <option value="0-59">60 分以下</option>
          </select>
        </div>
        <div class="filter-field">
          <label class="label" for="filter-days">时间</label>
          <select id="filter-days" v-model="filters.days">
            <option value="">不限</option>
            <option value="7">最近 7 天</option>
            <option value="30">最近 30 天</option>
            <option value="90">最近 90 天</option>
          </select>
        </div>
        <div class="actions filter-actions">
          <button type="submit" class="btn btn-primary btn-small">筛选</button>
          <button type="reset" class="btn btn-ghost btn-small">重置</button>
        </div>
      </form>

      <p v-if="interviewError" class="muted">{{ interviewError }}</p>
      <div v-else-if="!interviews.length" class="list">
        <div class="empty-state">
          <div class="empty-title">暂无面试记录</div>
          <p class="empty-text">上传简历、生成筛选报告，就可以开始面试。</p>
          <div class="actions"><router-link class="btn btn-primary" to="/upload">去新建面试</router-link></div>
        </div>
      </div>
      <div v-else class="list">
        <div v-for="item in interviews" :key="item.id" class="list-item">
          <div class="list-main">
            <div class="list-title">{{ item.job_title || "未命名岗位" }}</div>
            <div class="list-meta">
              <span class="badge" :class="item.status === 'finished' ? 'badge-finished' : item.status === 'expired' ? 'badge-expired' : 'badge-ongoing'">{{ item.status === 'finished' ? '已结束' : item.status === 'expired' ? '已过期' : '进行中' }}</span>
              <span class="badge" :class="item.mode === 'stress' ? 'verdict-reject' : 'badge-neutral'">{{ item.mode_label || (item.mode === 'stress' ? '压力面试' : '面试') }}</span>
              <span v-if="item.total_score !== null && item.total_score !== undefined" class="badge" :class="`verdict-${scoreTone(Math.round(Number(item.total_score)))}`">{{ Math.round(Number(item.total_score)) }} 分</span>
              <span>{{ Number(item.answered_count) || 0 }} / {{ Number(item.question_total) || 0 }} 题</span>
              <span>{{ formatDate(item.created_at) }}</span>
              <span>引擎：{{ engineLabel(item.engine) }}</span>
            </div>
            <p class="list-desc">{{ item.jd_text || "未填写岗位 JD" }}</p>
          </div>
          <div class="item-actions">
            <label v-if="item.status === 'finished'" class="check-row compare-check">
              <input type="checkbox" :checked="compareSelection.has(item.id)" :disabled="historyBusy" @change="toggleCompare(item.id, $event.target.checked)">
              <span>对比</span>
            </label>
            <button type="button" class="btn btn-secondary btn-small" @click="viewInterview(item)">查看</button>
            <button type="button" class="btn btn-danger btn-small" :disabled="historyBusy" @click="removeInterview(item)">删除</button>
          </div>
        </div>
      </div>

      <Pager v-if="interviewTotalPages > 1" :page="interviewPage" :total="interviewTotal" :total-pages="interviewTotalPages" @update:page="onInterviewPage" />

      <div class="compare-bar">
        <span class="muted">勾选两份已完成报告，查看六维与知识点变化。</span>
        <button type="button" class="btn btn-secondary btn-small" :disabled="!compareEnabled" @click="runCompare">{{ compareBusy ? "对比中…" : "对比选中面试" }}</button>
      </div>
      <div id="compare-result">
        <p v-if="compareLoading" class="muted">正在生成对比…</p>
        <div v-else-if="compareError" class="alert alert-error" role="alert">{{ compareError }}</div>
        <div v-else-if="compareResult" class="compare-result-card">
          <div class="compare-head">
            <div>
              <p class="label">较早面试</p>
              <strong>{{ compareLeft.job_title || "未命名岗位" }}</strong>
              <p class="field-hint">{{ formatDate(compareLeft.created_at) }} · {{ compareLeft.mode_label || "" }} · {{ compareLeft.total_score }} 分</p>
            </div>
            <span class="badge" :class="`verdict-${compareDeltaTone}`">总分 {{ compareDelta > 0 ? `+${compareDelta}` : compareDelta }}</span>
            <div>
              <p class="label">较新面试</p>
              <strong>{{ compareRight.job_title || "未命名岗位" }}</strong>
              <p class="field-hint">{{ formatDate(compareRight.created_at) }} · {{ compareRight.mode_label || "" }} · {{ compareRight.total_score }} 分</p>
            </div>
          </div>
          <div class="compare-tables">
            <div>
              <p class="label">六维变化</p>
              <div class="table-scroll">
              <table class="compare-table">
                <thead><tr><th>维度</th><th>较早</th><th>较新</th><th>变化</th></tr></thead>
                <tbody>
                  <tr v-if="!compareDimensions.length"><td colspan="4">暂无维度数据</td></tr>
                  <tr v-for="(row, idx) in compareDimensions" :key="idx">
                    <td data-label="维度">{{ row.name }}</td><td data-label="较早">{{ row.left }}</td><td data-label="较新">{{ row.right }}</td>
                    <td data-label="变化"><span class="badge" :class="`verdict-${row.delta > 0 ? 'pass' : row.delta < 0 ? 'reject' : 'hold'}`">{{ row.delta > 0 ? `+${row.delta}` : row.delta }}</span></td>
                  </tr>
                </tbody>
              </table>
              </div>
            </div>
            <div>
              <p class="label">知识点变化</p>
              <div class="table-scroll">
              <table class="compare-table">
                <thead><tr><th>知识点</th><th>较早</th><th>较新</th><th>变化</th></tr></thead>
                <tbody>
                  <tr v-if="!compareKnowledge.length"><td colspan="4">暂无知识点数据</td></tr>
                  <tr v-for="(row, idx) in compareKnowledge" :key="idx">
                    <td data-label="知识点">{{ row.name }}</td>
                    <td data-label="较早">{{ row.left === null || row.left === undefined ? "—" : row.left }}</td>
                    <td data-label="较新">{{ row.right === null || row.right === undefined ? "—" : row.right }}</td>
                    <td data-label="变化"><span class="badge" :class="`verdict-${row.delta > 0 ? 'pass' : row.delta < 0 ? 'reject' : 'hold'}`">{{ row.delta > 0 ? `+${row.delta}` : row.delta }}</span></td>
                  </tr>
                </tbody>
              </table>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 分数趋势 -->
    <div class="card history-insight-card">
      <div class="card-head">
        <div>
          <h2 class="card-title">分数趋势</h2>
          <p class="muted">最近 10 次同岗位面试的总分和六维变化；没有同岗位就取全部已完成。</p>
        </div>
      </div>
      <div id="score-trend">
        <p v-if="trendLoading" class="muted">加载中…</p>
        <p v-else-if="trendError" class="muted">{{ trendError }}</p>
        <p v-else-if="!trendItems.length" class="muted">暂无已完成面试，完成 2 次后即可看到趋势。</p>
        <template v-else>
          <svg class="trend-chart" viewBox="0 0 320 150" role="img" aria-label="最近面试总分趋势">
            <line v-for="g in [0, 50, 100]" :key="g" class="trend-grid" :x1="26" :y1="trendY(g)" :x2="294" :y2="trendY(g)" />
            <text v-for="g in [0, 50, 100]" :key="`t${g}`" class="trend-axis" x="4" :y="trendY(g) + 4">{{ g }}</text>
            <polyline v-if="trendItems.length > 1" class="trend-line" :points="trendLine" />
            <g v-for="dot in trendDots" :key="dot.label">
              <circle class="trend-dot" :cx="dot.cx" :cy="dot.cy" r="3" />
              <text class="trend-value" :x="dot.cx" :y="dot.cy - 8" text-anchor="middle">{{ dot.value }}</text>
              <text class="trend-axis" :x="dot.cx" y="146" text-anchor="middle">{{ dot.label }}</text>
            </g>
          </svg>
          <p class="field-hint">{{ trendSpanText }}{{ trend.job_title ? (english ? ` · Role “${trend.job_title}”` : ` · 岗位「${trend.job_title}」`) : (english ? " · All roles" : " · 全部岗位") }}</p>
          <p class="label bp-label-gap">六维变化（首次 → 最近）</p>
          <div class="tag-list">
            <span v-if="!trendDimensionRows.length" class="muted">暂无维度数据</span>
            <span v-for="(row, idx) in trendDimensionRows" :key="idx" class="badge" :class="`verdict-${row.tone}`">{{ row.label }} {{ row.sign }}</span>
          </div>
        </template>
      </div>
    </div>

    <!-- 薄弱知识点 -->
    <div class="card history-insight-card">
      <div class="card-head">
        <div>
          <h2 class="card-title">薄弱知识点排行</h2>
          <p class="muted">汇总全部已完成面试。分数越低越该先补；右侧是最早到最近的变化。</p>
        </div>
      </div>
      <div id="weak-points">
        <p v-if="weakLoading" class="muted">加载中…</p>
        <p v-else-if="weakError" class="muted">{{ weakError }}</p>
        <p v-else-if="!weakPoints.length" class="muted">数据还不够。完成 2–3 次面试后，这里会汇总薄弱知识点。</p>
        <div v-else class="knowledge-list">
          <div v-for="(item, idx) in weakPoints" :key="idx" class="knowledge-row">
            <div class="knowledge-top">
              <span>{{ item.name }}</span>
              <span class="knowledge-top-actions">
                <span class="badge" :class="Number(item.score) < 60 ? 'verdict-reject' : Number(item.score) < 80 ? 'verdict-hold' : 'verdict-pass'">{{ item.level }} {{ item.score }} 分</span>
                <button type="button" class="btn btn-secondary btn-small" @click="practiceWeakPoint(item.name)">专项练习</button>
              </span>
            </div>
            <div class="bar-track"><div class="bar-fill" :style="{ width: Math.max(0, Math.min(100, Number(item.score) || 0)) + '%' }"></div></div>
            <p class="field-hint">作答 {{ item.count }} 次 · 变化 <span :class="Number(item.delta) > 0 ? 'delta-up' : Number(item.delta) < 0 ? 'delta-down' : ''">{{ Number(item.delta) > 0 ? `+${item.delta}` : item.delta }}</span></p>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
/* 移动端历史页只保留记录与对比；趋势/薄弱点完整内容改到成长页查看。 */
@media (max-width: 640px) {
  .history-insight-card {
    display: none;
  }
}

/* 移动端：两次对比表改为卡片行，避免横向滚动 */
@media (max-width: 760px) {
  .table-scroll {
    overflow: visible;
  }

  .compare-table {
    min-width: 0;
    width: 100%;
  }

  .compare-table thead {
    display: none;
  }

  .compare-table,
  .compare-table tbody,
  .compare-table tr,
  .compare-table td {
    display: block;
    width: 100%;
  }

  .compare-table tr {
    padding: 10px 0;
    border-bottom: 1px solid var(--line);
  }

  .compare-table tr:last-child {
    border-bottom: 0;
  }

  .compare-table td {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 4px 0;
    border: 0;
  }

  .compare-table td::before {
    content: attr(data-label);
    flex: 0 0 64px;
    color: var(--muted);
    font-size: 12px;
  }
}
</style>
