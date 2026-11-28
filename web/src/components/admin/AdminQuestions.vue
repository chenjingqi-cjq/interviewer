<script setup>
import { computed, reactive, ref } from "vue";
import {
  createAdminQuestion,
  deleteAdminQuestion,
  exportAdminQuestionsUrl,
  importAdminQuestions,
  listAdminQuestions,
  reviewAdminQuestion,
  updateAdminQuestion,
} from "@/api/index.js";
import { getToken } from "@/api/token.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import { CATEGORY_NAMES, DIFFICULTY_NAMES } from "@/utils/labels.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

const DOMAIN_NAMES = { it: "IT 类", aquatic: "水生医学类" };

const { items, total, page, loading, errorText, filters, totalPages, reload, setPage, resetAndReload } =
  useAdminList(
    (p) =>
      listAdminQuestions({
        q: p.q || "",
        status: p.status || "",
        difficulty: p.difficulty || "",
        type: p.type || "",
        page: p.page,
        page_size: p.page_size,
      }),
    { pageSize: PAGE_SIZE },
  );
filters.q = "";
filters.status = "";
filters.difficulty = "";
filters.type = "";

const searchInput = ref("");
const fStatus = ref("");
const fDifficulty = ref("");
const fType = ref("");
function doSearch() {
  filters.q = searchInput.value.trim();
  filters.status = fStatus.value;
  filters.difficulty = fDifficulty.value;
  filters.type = fType.value.trim();
  resetAndReload();
}
reload();

const subtitleHint = `支持筛选、审核、删除与 CSV 导入导出；CSV 需含 text、type 两列，type 取 ${Object.values(CATEGORY_NAMES).join(" / ")}`;

function questionStatusInfo(status) {
  const map = {
    pending: ["待审核", "status-pending"],
    approved: ["已通过", "status-active"],
    rejected: ["已拒绝", "status-rejected"],
    offline: ["已下架", "status-offline"],
  };
  return map[status] || [status || "—", "badge-neutral"];
}
function difficultyLabel(d) {
  return DIFFICULTY_NAMES[d] || d || "—";
}
function reviewActions(q) {
  const actions = [];
  if (q.status !== "approved") actions.push({ status: "approved", label: "通过" });
  if (q.status === "pending") actions.push({ status: "rejected", label: "拒绝" });
  if (q.status === "approved") actions.push({ status: "offline", label: "下架" });
  return actions;
}

/* ---- 新增 / 编辑 ---- */
const modalOpen = ref(false);
const editing = ref(null);
const form = reactive({
  text: "",
  type: "technical",
  difficulty: "mid",
  knowledge_point_id: "",
  domain: "",
  skill_tags: "",
  hint: "",
  reference_answer: "",
});
const categoryOptions = computed(() => {
  const values = Object.keys(CATEGORY_NAMES);
  if (form.type && !values.includes(form.type)) values.push(form.type);
  return values;
});
const domainOptions = computed(() => {
  const values = Object.keys(DOMAIN_NAMES);
  if (form.domain && !values.includes(form.domain)) values.push(form.domain);
  return values;
});
function openCreate() {
  editing.value = null;
  Object.assign(form, { text: "", type: "technical", difficulty: "mid", knowledge_point_id: "", domain: "", skill_tags: "", hint: "", reference_answer: "" });
  modalOpen.value = true;
}
function openEdit(q) {
  editing.value = q;
  Object.assign(form, {
    text: q.text || "",
    type: q.type || "technical",
    difficulty: ["basic", "mid", "hard"].includes(q.difficulty) ? q.difficulty : "mid",
    knowledge_point_id: q.knowledge_point_id == null ? "" : String(q.knowledge_point_id),
    domain: q.domain || "",
    skill_tags: (q.skill_tags || []).join(", "),
    hint: q.hint || "",
    reference_answer: q.reference_answer || "",
  });
  modalOpen.value = true;
}
async function save() {
  const text = form.text.trim();
  if (!text) {
    showError({ message: "请填写题干" });
    return;
  }
  const payload = {
    text,
    type: form.type.trim() || "technical",
    difficulty: form.difficulty || "mid",
    hint: form.hint,
    reference_answer: form.reference_answer,
    skill_tags: form.skill_tags.split(",").map((s) => s.trim()).filter(Boolean),
  };
  const kp = String(form.knowledge_point_id).trim();
  if (kp) payload.knowledge_point_id = Number(kp);
  if (form.domain.trim()) payload.domain = form.domain.trim();
  try {
    if (editing.value) {
      await updateAdminQuestion(editing.value.id, payload);
      show("题目已更新", "success");
    } else {
      await createAdminQuestion(payload);
      show("题目已创建，待审核", "success");
    }
    modalOpen.value = false;
    reload();
  } catch (error) {
    showError(error);
  }
}

async function review(q, status) {
  const labelMap = { approved: "通过", rejected: "拒绝", offline: "下架" };
  try {
    await reviewAdminQuestion(q.id, { status });
    show(`已${labelMap[status] || "处理"}`, "success");
    reload();
  } catch (error) {
    showError(error);
  }
}
async function remove(q) {
  if (!window.confirm("确认删除该题目？")) return;
  try {
    await deleteAdminQuestion(q.id);
    show("题目已删除", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}

/* ---- 导入 CSV ---- */
const importOpen = ref(false);
const importResult = reactive({ imported: 0, skipped: 0, errors: [] });
const fileInput = ref(null);
function triggerImport() {
  fileInput.value?.click();
}
async function onFileChange(event) {
  const file = event.target.files && event.target.files[0];
  event.target.value = "";
  if (!file) return;
  try {
    const result = await importAdminQuestions(file);
    importResult.imported = Number(result && result.imported) || 0;
    importResult.skipped = Number(result && result.skipped) || 0;
    importResult.errors = result && Array.isArray(result.errors) ? result.errors : [];
    if (importResult.errors.length) {
      importOpen.value = true;
    } else {
      show(`导入完成：成功 ${importResult.imported} 条，跳过 ${importResult.skipped} 条`, "success");
    }
  } catch (error) {
    showError(error);
  } finally {
    reload();
  }
}

/* ---- 导出 CSV ---- */
const exporting = ref(false);
async function exportCsv() {
  exporting.value = true;
  try {
    const url = exportAdminQuestionsUrl({ status: filters.status || "" });
    const headers = { Accept: "text/csv" };
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await fetch(url, { headers });
    if (!response.ok) throw new Error(`导出失败（HTTP ${response.status}）`);
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = "question_bank.csv";
    anchor.target = "_blank";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
    show("已开始导出 CSV", "success");
  } catch (error) {
    showError(error);
  } finally {
    exporting.value = false;
  }
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">题库管理</h2>
        <p class="muted">{{ subtitleHint }}</p>
      </div>
      <div class="admin-filter-group">
        <button type="button" class="btn btn-secondary btn-small" @click="triggerImport">导入 CSV</button>
        <button type="button" class="btn btn-secondary btn-small" :disabled="exporting" @click="exportCsv">导出 CSV</button>
        <button type="button" class="btn btn-primary btn-small" @click="openCreate">新增题目</button>
        <input ref="fileInput" type="file" accept=".csv,text/csv" class="hidden" @change="onFileChange" />
      </div>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input v-model="searchInput" type="text" placeholder="题干关键词" @keydown.enter.prevent="doSearch" />
        <select v-model="fStatus">
          <option value="">全部状态</option>
          <option value="pending">待审核</option>
          <option value="approved">已通过</option>
          <option value="rejected">已拒绝</option>
          <option value="offline">已下架</option>
        </select>
        <select v-model="fDifficulty">
          <option value="">全部难度</option>
          <option value="basic">基础</option>
          <option value="mid">进阶</option>
          <option value="hard">困难</option>
        </select>
        <input v-model="fType" type="text" placeholder="类型，如 technical" style="width: 150px" @keydown.enter.prevent="doSearch" />
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">查询</button>
      </div>
      <div class="muted">共 {{ total }} 道题目</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>ID</th><th>题干</th><th>类型</th><th>难度</th><th>状态</th><th>来源</th><th>更新时间</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="8"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="8"><div class="empty-state"><p class="empty-text">暂无题目</p></div></td></tr>
          <tr v-else v-for="q in items" :key="q.id">
            <td class="muted">#{{ q.id }}</td>
            <td><span class="admin-cell-text" :title="q.text">{{ q.text }}</span></td>
            <td>{{ q.type || "—" }}</td>
            <td><span class="difficulty" :class="`difficulty-${q.difficulty}`">{{ difficultyLabel(q.difficulty) }}</span></td>
            <td>
              <span class="badge" :class="questionStatusInfo(q.status)[1]">{{ questionStatusInfo(q.status)[0] }}</span>
            </td>
            <td class="muted">{{ q.source || "—" }}</td>
            <td class="muted">{{ formatDate(q.updated_at) }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openEdit(q)">编辑</button>
              <button
                v-for="act in reviewActions(q)"
                :key="act.status"
                type="button"
                class="btn btn-secondary btn-small"
                @click="review(q, act.status)"
              >{{ act.label }}</button>
              <button type="button" class="btn btn-danger btn-small" @click="remove(q)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>

  <AdminModal v-model="modalOpen" :title="editing ? '编辑题目' : '新增题目'" width="760px">
    <form class="admin-modal-form" @submit.prevent="save">
      <div class="field">
        <label class="label">题干<span class="required-mark">*</span></label>
        <textarea v-model="form.text" rows="3"></textarea>
      </div>
      <div class="form-grid">
        <div class="field">
          <label class="label">类型</label>
          <select v-model="form.type">
            <option v-for="c in categoryOptions" :key="c" :value="c">{{ CATEGORY_NAMES[c] || c }}</option>
          </select>
          <div class="field-hint muted">抽题按计划里的类别取题，选错类别的题目不会被抽到</div>
        </div>
        <div class="field">
          <label class="label">难度</label>
          <select v-model="form.difficulty">
            <option value="basic">基础</option>
            <option value="mid">进阶</option>
            <option value="hard">困难</option>
          </select>
        </div>
        <div class="field">
          <label class="label">知识点 ID</label>
          <input v-model="form.knowledge_point_id" type="number" min="1" />
          <div class="field-hint muted">可选，关联知识点</div>
        </div>
        <div class="field">
          <label class="label">领域</label>
          <select v-model="form.domain">
            <option value="">按知识点推断</option>
            <option v-for="d in domainOptions" :key="d" :value="d">{{ DOMAIN_NAMES[d] || d }}</option>
          </select>
          <div class="field-hint muted">IT 类与水生医学类各用一套题库池</div>
        </div>
      </div>
      <div class="field">
        <label class="label">技能标签</label>
        <input v-model="form.skill_tags" type="text" />
        <div class="field-hint muted">多个标签用逗号分隔</div>
      </div>
      <div class="field">
        <label class="label">答题提示</label>
        <textarea v-model="form.hint" rows="2"></textarea>
      </div>
      <div class="field">
        <label class="label">参考答案</label>
        <textarea v-model="form.reference_answer" rows="3"></textarea>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" @click="save">{{ editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>

  <AdminModal v-model="importOpen" title="导入结果" width="560px">
    <p>成功导入 <strong>{{ importResult.imported }}</strong> 条，跳过 <strong>{{ importResult.skipped }}</strong> 条。</p>
    <p class="muted">
      以下行未导入{{ importResult.errors.length > 10 ? `（仅展示前 10 条，共 ${importResult.errors.length} 条）` : "" }}：
    </p>
    <ul>
      <li v-for="(e, i) in importResult.errors.slice(0, 10)" :key="i">第 {{ e.row }} 行：{{ e.message }}</li>
    </ul>
  </AdminModal>
</template>
