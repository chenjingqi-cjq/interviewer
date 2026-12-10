<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  createBatch,
  deleteBatch,
  downloadBatchCsv,
  getBatch,
  listBatches,
  listTemplates,
} from "@/api/index.js";
import { CUSTOM_JOB, jobTitleOptions, SCREENING_VERDICTS } from "@/utils/labels.js";
import { fetchJdSuggestions, fetchPositionSuggestions, resolveJdItem } from "@/utils/positionSearch.js";
import { formatDate } from "@/utils/format.js";
import { useNotice } from "@/composables/ui.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import AutocompleteSelect from "@/components/ui/AutocompleteSelect.vue";
import LoadingBlock from "@/components/ui/LoadingBlock.vue";

const MAX_BATCH_FILES = 20;
const ALLOWED_EXTENSIONS = [".txt", ".md", ".pdf", ".docx"];

const JOB_TITLE_OPTIONS = jobTitleOptions();
const ALL_JOB_VALUES = JOB_TITLE_OPTIONS.flatMap((group) => group.jobs.map((job) => job.value));

function verdictMeta(verdict) {
  return SCREENING_VERDICTS[verdict] || { label: verdict || "未筛选", tone: "hold" };
}
function statusLabel(batch) {
  return batch.status === "finished" ? "已完成" : "筛选中";
}

const route = useRoute();
const router = useRouter();
const { notice, show, clear, showError } = useNotice();

const batchId = computed(() => route.params.id);
const isDetail = computed(() => Boolean(batchId.value));

/* ---------------- 详情（排行 + 轮询） ---------------- */
const batch = ref(null);
const detailLoading = ref(false);
const detailError = ref(null);
let pollTimer = null;
let unmounted = false;

function stopPolling() {
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
}

const items = computed(() => (batch.value && Array.isArray(batch.value.items) ? batch.value.items : []));
const running = computed(() => Boolean(batch.value && batch.value.status !== "finished"));

async function pollDetail() {
  stopPolling();
  detailLoading.value = true;
  detailError.value = null;
  try {
    const data = await getBatch(batchId.value);
    if (unmounted) return;
    batch.value = data;
    if (data.status !== "finished" && !unmounted) {
      pollTimer = setTimeout(pollDetail, 2000);
    }
  } catch (error) {
    if (!unmounted) detailError.value = error;
  } finally {
    if (!unmounted) detailLoading.value = false;
  }
}

async function exportCsv() {
  try {
    const blob = await downloadBatchCsv(batchId.value);
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `batch-${batchId.value}.csv`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    showError(error);
  }
}

/* ---------------- 列表 + 新建批次 ---------------- */
const filesInput = ref(null);
const selectedFiles = ref([]);
const dragover = ref(false);
const templates = ref([]);
const form = ref({ jobTitle: "", jobTitleCustom: "", jdText: "" });
const jdSearchText = ref(""); // 岗位 JD 搜索框文本
const submitting = ref(false);

const batches = ref([]);
const listLoading = ref(false);
const listError = ref("");

const isCustomJob = computed(() => form.value.jobTitle === CUSTOM_JOB);

function getJobTitle() {
  return isCustomJob.value ? form.value.jobTitleCustom.trim() : (form.value.jobTitle || "").trim();
}

function applyJobTitle(title) {
  if (ALL_JOB_VALUES.includes(title)) {
    form.value.jobTitle = title;
    form.value.jobTitleCustom = "";
  } else {
    form.value.jobTitle = CUSTOM_JOB;
    form.value.jobTitleCustom = title;
  }
}

function onJobTitleChange() {
  if (!isCustomJob.value) {
    form.value.jobTitleCustom = "";
  }
}

const fetchJdOptions = (q, limit) => fetchJdSuggestions(q, limit, templates.value);
async function onJdFillSelect(item) {
  try {
    const { jdText, title } = await resolveJdItem(item);
    form.value.jdText = jdText;
    if (!getJobTitle() && title) {
      applyJobTitle(title);
    }
    show(`已填充「${title || item.title}」的岗位 JD`, "success");
  } catch (error) {
    showError(error);
  }
}

function addFiles(fileList) {
  const incoming = Array.from(fileList || []);
  for (const file of incoming) {
    const name = String(file.name || "").toLowerCase();
    if (!ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext))) {
      show(`「${file.name}」格式不支持，仅接受 .txt/.md/.pdf/.docx`);
      continue;
    }
    if (file.size > 5 * 1024 * 1024) {
      show(`「${file.name}」超过 5MB，已跳过`);
      continue;
    }
    selectedFiles.value.push(file);
  }
  if (selectedFiles.value.length > MAX_BATCH_FILES) {
    show(`一次最多 ${MAX_BATCH_FILES} 份，已截取前 ${MAX_BATCH_FILES} 份`);
    selectedFiles.value = selectedFiles.value.slice(0, MAX_BATCH_FILES);
  }
}

function onFilesChange(event) {
  addFiles(event.target.files);
}

function onDropzoneClick() {
  filesInput.value && filesInput.value.click();
}

function onDropzoneKeydown(event) {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    onDropzoneClick();
  }
}

function onDrop(event) {
  dragover.value = false;
  addFiles(event.dataTransfer && event.dataTransfer.files);
}

async function onSubmit() {
  if (!selectedFiles.value.length) {
    show("请先选择至少一份简历文件");
    return;
  }
  const jobTitle = getJobTitle();
  if (!jobTitle) {
    show(isCustomJob.value ? "请填写自定义岗位名称" : "请选择岗位名称");
    return;
  }
  if (!form.value.jdText.trim()) {
    show("批量筛选需要岗位 JD，请先填写");
    return;
  }
  const formData = new FormData();
  selectedFiles.value.forEach((file) => formData.append("files", file));
  formData.append("job_title", jobTitle);
  formData.append("jd_text", form.value.jdText.trim());
  submitting.value = true;
  clear();
  try {
    const created = await createBatch(formData);
    router.push(`/batches/${created.id}`);
  } catch (error) {
    showError(error);
  } finally {
    submitting.value = false;
  }
}

async function loadList() {
  listLoading.value = true;
  listError.value = "";
  try {
    const data = await listBatches();
    batches.value = Array.isArray(data.items) ? data.items : [];
  } catch (error) {
    batches.value = [];
    listError.value = error.message || "批次加载失败";
  } finally {
    listLoading.value = false;
  }
}

async function loadTemplates() {
  try {
    const data = await listTemplates();
    templates.value = Array.isArray(data.items) ? data.items : [];
  } catch (_error) {
    templates.value = [];
  }
}

async function removeBatch(id) {
  if (!window.confirm("确认删除该批次？批次内上传的简历与筛选记录会一并删除。")) {
    return;
  }
  try {
    await deleteBatch(id);
    show("批次已删除", "success");
    await loadList();
  } catch (error) {
    showError(error);
  }
}

/* 列表 / 详情切换时重新加载并复位轮询。 */
watch(batchId, (val) => {
  stopPolling();
  batch.value = null;
  if (val) {
    pollDetail();
  } else {
    loadList();
  }
});

onMounted(() => {
  loadTemplates();
  if (isDetail.value) {
    pollDetail();
  } else {
    loadList();
  }
});

onUnmounted(() => {
  unmounted = true;
  stopPolling();
});
</script>

<template>
  <section class="page">
    <AlertBox :tone="notice.tone" :message="notice.message" />

    <!-- 详情 -->
    <template v-if="isDetail">
      <LoadingBlock v-if="detailLoading && !batch" text="加载中…" />

      <div v-else-if="detailError" class="empty-state">
        <div class="empty-title">批次加载失败</div>
        <p class="empty-text">{{ detailError.message || "请稍后重试" }}</p>
        <div class="actions">
          <router-link class="btn btn-primary" to="/batches">返回批次列表</router-link>
        </div>
      </div>

      <template v-else-if="batch">
        <div class="page-head">
          <div>
            <h1>筛选排行 · {{ batch.job_title }}</h1>
            <p class="page-sub">
              {{ batch.domain_label || "" }} · {{ formatDate(batch.created_at) }} ·
              {{ running ? `筛选中 ${batch.finished_count}/${batch.total}` : "已完成" }}
            </p>
          </div>
          <div class="actions">
            <button type="button" class="btn btn-secondary" @click="exportCsv">导出 CSV</button>
            <router-link class="btn btn-secondary" to="/batches">返回批次列表</router-link>
          </div>
        </div>

        <div class="batch-stats">
          <div class="stat-chip"><strong>{{ batch.total }}</strong>简历总数</div>
          <div class="stat-chip"><strong>{{ batch.pass_count }}</strong>通过</div>
          <div class="stat-chip"><strong>{{ batch.hold_count }}</strong>待定</div>
          <div class="stat-chip"><strong>{{ batch.reject_count }}</strong>不通过</div>
        </div>

        <div class="card">
          <div class="table-scroll">
          <table class="rank-table">
            <thead>
              <tr><th>名次</th><th>文件名</th><th>匹配分</th><th>结论</th><th>摘要 / 备注</th></tr>
            </thead>
            <tbody>
              <tr v-if="!items.length"><td colspan="5" class="muted">暂无数据</td></tr>
              <tr v-for="(item, index) in items" :key="item.id || index">
                <td data-label="名次">{{ item.status === "done" ? index + 1 : "—" }}</td>
                <td data-label="文件名">{{ item.filename }}</td>
                <td data-label="匹配分">
                  <template v-if="item.score === null || item.score === undefined">—</template>
                  <strong v-else>{{ item.score }}</strong>
                </td>
                <td data-label="结论">
                  <span v-if="item.status === 'done'" class="badge" :class="`verdict-${verdictMeta(item.verdict).tone}`">{{ verdictMeta(item.verdict).label }}</span>
                  <span v-else-if="item.status === 'pending'" class="badge badge-ongoing">排队中</span>
                  <span v-else class="badge verdict-reject">失败</span>
                </td>
                <td data-label="摘要 / 备注">
                  <span v-if="item.error" class="muted">{{ item.error }}</span>
                  <template v-else>{{ item.summary || "" }}</template>
                </td>
              </tr>
            </tbody>
          </table>
          </div>
        </div>
        <p v-if="running" class="muted">筛选进行中，页面会自动刷新…</p>
      </template>
    </template>

    <!-- 列表 -->
    <template v-else>
      <div class="page-head">
        <div>
          <h1>批量筛选</h1>
          <p class="page-sub">一次上传多份简历（最多 {{ MAX_BATCH_FILES }} 份），后台串行筛选并生成匹配度排行。</p>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">新建批次</h2>
            <p class="muted">同一批次使用同一份岗位名称与 JD 进行筛选。</p>
          </div>
        </div>
        <form class="upload-form" novalidate @submit.prevent="onSubmit">
          <p class="label">简历文件<span class="required-mark" aria-hidden="true">*</span></p>
          <div
            class="dropzone"
            :class="{ dragover }"
            tabindex="0"
            role="button"
            @click="onDropzoneClick"
            @keydown="onDropzoneKeydown"
            @dragover.prevent="dragover = true"
            @dragleave.prevent="dragover = false"
            @drop.prevent="onDrop"
          >
            <p class="dropzone-title">点击选择多份简历，或拖拽到此处</p>
            <p class="dropzone-hint">支持 .txt / .md / .pdf / .docx，单份不超过 5MB，最多 {{ MAX_BATCH_FILES }} 份</p>
          </div>
          <input ref="filesInput" type="file" accept=".txt,.md,.pdf,.docx" multiple hidden @change="onFilesChange">
          <ul v-if="selectedFiles.length" class="multi-file-list">
            <li v-for="(file, idx) in selectedFiles" :key="`${file.name}-${idx}`">{{ file.name }} · {{ (file.size / 1024).toFixed(1) }} KB</li>
          </ul>

          <div class="form-grid">
            <div class="field">
              <label class="label" for="batch-job-title">岗位名称<span class="required-mark" aria-hidden="true">*</span></label>
              <AutocompleteSelect
                id="batch-job-title"
                v-model="form.jobTitle"
                :fetchSuggestions="fetchPositionSuggestions"
                label="岗位名称"
                placeholder="输入关键词搜索岗位（如：后端、产品、算法）…"
                @input="onJobTitleChange"
                @select="onJobTitleChange"
              />
              <input
                v-if="isCustomJob"
                v-model="form.jobTitleCustom"
                type="text"
                maxlength="80"
                placeholder="请输入岗位名称"
                aria-required="true"
              >
              <p class="field-hint">整批简历按同一岗位方向（IT 类 / 水生医学类）筛选。</p>
            </div>
          </div>

          <div class="field">
            <label class="label" for="batch-jd-text">岗位 JD<span class="required-mark" aria-hidden="true">*</span></label>
            <div class="template-fill">
              <AutocompleteSelect
                v-model="jdSearchText"
                :fetchSuggestions="fetchJdOptions"
                label="岗位 JD"
                placeholder="搜索岗位或模板，选中后自动填充 JD…"
                @select="onJdFillSelect"
              />
            </div>
            <textarea id="batch-jd-text" v-model="form.jdText" rows="6" placeholder="粘贴岗位描述，说明职责、必备技能与经验要求"></textarea>
          </div>

          <div class="actions">
            <button type="submit" class="btn btn-primary" :disabled="submitting">{{ submitting ? "创建中…" : "开始批量筛选" }}</button>
          </div>
        </form>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">历史批次</h2>
            <p class="muted">点击查看排行明细与导出 CSV。</p>
          </div>
        </div>
        <div class="list">
          <LoadingBlock v-if="listLoading" text="加载中…" />
          <p v-else-if="listError" class="muted">{{ listError }}</p>
          <div v-else-if="!batches.length" class="empty-state">
            <div class="empty-title">暂无批次</div>
            <p class="empty-text">创建第一个批量筛选批次，快速比较多份简历。</p>
          </div>
          <div v-for="b in batches" v-else :key="b.id" class="list-item">
            <div class="list-main">
              <div class="list-title">{{ b.job_title }}</div>
              <div class="list-meta">
                <span class="badge" :class="b.status === 'finished' ? 'badge-finished' : 'badge-ongoing'">{{ statusLabel(b) }}</span>
                <span>{{ b.finished_count }} / {{ b.total }} 份</span>
                <span>通过 {{ b.pass_count }} · 待定 {{ b.hold_count }} · 不通过 {{ b.reject_count }}</span>
                <span>{{ formatDate(b.created_at) }}</span>
              </div>
            </div>
            <div class="item-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="router.push(`/batches/${b.id}`)">查看排行</button>
              <button type="button" class="btn btn-danger btn-small" @click="removeBatch(b.id)">删除</button>
            </div>
          </div>
        </div>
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

  .page-head h1 {
    overflow-wrap: anywhere;
  }

  .card-head {
    flex-wrap: wrap;
  }
}

@media (max-width: 640px) {
  .page {
    overflow-wrap: anywhere;
  }

  .batch-stats {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  .stat-chip {
    padding: 10px 12px;
  }

  .list-item {
    padding: 14px;
  }

  .item-actions {
    width: 100%;
  }

  .item-actions .btn {
    min-height: 44px;
    height: auto;
  }

  .actions .btn {
    min-height: 44px;
    height: auto;
  }

  .field input[type="text"],
  .field textarea {
    width: 100%;
    min-height: 44px;
    font-size: 16px;
  }

  :deep(.autocomplete-input) {
    min-height: 44px;
    font-size: 16px;
  }

  .multi-file-list li {
    overflow-wrap: anywhere;
    word-break: break-word;
  }

  .rank-table {
    font-size: 13px;
  }

  .rank-table th,
  .rank-table td {
    padding: 10px;
  }
}

/* 移动端：排名表转为卡片列表，避免横向滚动 */
@media (max-width: 760px) {
  .table-scroll {
    overflow: visible;
  }

  .rank-table {
    min-width: 0;
    width: 100%;
  }

  .rank-table thead {
    display: none;
  }

  .rank-table,
  .rank-table tbody,
  .rank-table tr,
  .rank-table td {
    display: block;
    width: 100%;
  }

  .rank-table tr {
    padding: 12px 0;
    border-bottom: 1px solid var(--line);
  }

  .rank-table tr:last-child {
    border-bottom: 0;
  }

  .rank-table td {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 14px;
    padding: 5px 0;
    border: 0;
    overflow-wrap: anywhere;
  }

  .rank-table td::before {
    content: attr(data-label);
    flex: 0 0 76px;
    color: var(--text-soft, var(--muted));
    font-size: 12px;
  }
}
</style>
