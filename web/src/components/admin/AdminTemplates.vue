<script setup>
import { computed, reactive, ref } from "vue";
import {
  createAdminTemplate,
  deleteAdminTemplate,
  listAdminTemplates,
  listAdminTemplateVersions,
  offlineAdminTemplate,
  previewAdminTemplate,
  publishAdminTemplate,
  rollbackAdminTemplate,
  updateAdminTemplate,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import { DIFFICULTY_LABELS } from "@/utils/labels.js";
import AdminModal from "@/components/admin/AdminModal.vue";

const { show, showError } = useNotice();

const DOMAIN_NAMES = { it: "IT 类", aquatic: "水生医学类" };
const TEMPLATE_STATUS_LABELS = {
  draft: ["草稿", "status-draft"],
  published: ["已发布", "status-published"],
  offline: ["已下架", "status-offline"],
};

function templateStatusBadge(status) {
  return TEMPLATE_STATUS_LABELS[status] || [status || "—", "badge-neutral"];
}

const { items, total, loading, errorText, filters, reload, resetAndReload } = useAdminList(
  async (p) => {
    const data = await listAdminTemplates(p.status ? { status: p.status } : {});
    const list = Array.isArray(data) ? data : Array.isArray(data?.items) ? data.items : [];
    return { items: list, total: list.length };
  },
  { pageSize: 9999 },
);
filters.status = "";

const statusSelect = ref("");
function onStatusChange() {
  filters.status = statusSelect.value;
  resetAndReload();
}
reload();

function parseJsonField(raw, label, { expectObject = false } = {}) {
  const text = String(raw || "").trim();
  if (!text) return { ok: true, value: undefined };
  try {
    const value = JSON.parse(text);
    if (expectObject && (typeof value !== "object" || value === null || Array.isArray(value))) {
      return { ok: false, message: `${label}需为 JSON 对象` };
    }
    return { ok: true, value };
  } catch (_error) {
    return { ok: false, message: `${label}不是合法 JSON` };
  }
}

/* ---- 新增 / 编辑弹窗 ---- */
const modalOpen = ref(false);
const saving = ref(false);
const editing = ref(null);
const form = reactive({
  name: "",
  domain: "it",
  question_count: 6,
  duration_minutes: 20,
  difficulty: "adaptive",
  followup_layers: 1,
  dimension_weights: "",
  opening_text: "",
  closing_text: "",
});
const domainOptions = computed(() => {
  const values = Object.keys(DOMAIN_NAMES);
  if (form.domain && !values.includes(form.domain)) values.push(form.domain);
  return values;
});
function openCreate() {
  editing.value = null;
  Object.assign(form, {
    name: "",
    domain: "it",
    question_count: 6,
    duration_minutes: 20,
    difficulty: "adaptive",
    followup_layers: 1,
    dimension_weights: "",
    opening_text: "",
    closing_text: "",
  });
  modalOpen.value = true;
}
function openEdit(t) {
  editing.value = t;
  const weightsText =
    t.dimension_weights && Object.keys(t.dimension_weights).length
      ? JSON.stringify(t.dimension_weights, null, 2)
      : "";
  Object.assign(form, {
    name: t.name || "",
    domain: t.domain || "it",
    question_count: t.question_count ?? 6,
    duration_minutes: t.duration_minutes ?? 20,
    difficulty: typeof t.difficulty === "string" && t.difficulty ? t.difficulty : "adaptive",
    followup_layers: t.followup_layers ?? 1,
    dimension_weights: weightsText,
    opening_text: t.opening_text || "",
    closing_text: t.closing_text || "",
  });
  modalOpen.value = true;
}
async function save() {
  if (saving.value) return;
  const name = String(form.name || "").trim();
  if (!name) {
    showError({ message: "请填写模板名称" });
    return;
  }
  const weights = parseJsonField(form.dimension_weights, "维度权重", { expectObject: true });
  if (!weights.ok) {
    showError({ message: weights.message });
    return;
  }
  const payload = {
    name,
    domain: String(form.domain || "").trim() || "it",
    question_count: Number(form.question_count) || 6,
    duration_minutes: Number(form.duration_minutes) || 20,
    difficulty: String(form.difficulty || "").trim() || "adaptive",
    followup_layers: Number(form.followup_layers) || 0,
    opening_text: String(form.opening_text || ""),
    closing_text: String(form.closing_text || ""),
  };
  if (weights.value !== undefined) {
    payload.dimension_weights = weights.value;
  }
  saving.value = true;
  try {
    if (editing.value) {
      await updateAdminTemplate(editing.value.id, payload);
      show("模板已更新", "success");
    } else {
      await createAdminTemplate(payload);
      show("模板已创建（草稿）", "success");
    }
    modalOpen.value = false;
    reload();
  } catch (error) {
    showError(error);
  } finally {
    saving.value = false;
  }
}

/* ---- 行操作 ---- */
async function publish(t) {
  if (!window.confirm("发布后将自动下架同领域其他已发布模板，确认发布？")) return;
  try {
    await publishAdminTemplate(t.id);
    show("模板已发布", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}
async function offline(t) {
  if (!window.confirm("确认下架该模板？")) return;
  try {
    await offlineAdminTemplate(t.id);
    show("模板已下架", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}
async function remove(t) {
  if (!window.confirm("确认删除该模板？")) return;
  try {
    await deleteAdminTemplate(t.id);
    show("模板已删除", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}

/* ---- 版本历史弹窗 ---- */
const versionsOpen = ref(false);
const versionsTarget = reactive({ id: null, name: "" });
const versions = ref([]);
const versionsLoading = ref(false);
const versionsError = ref("");
function openVersions(t) {
  versionsTarget.id = t.id;
  versionsTarget.name = t.name || "";
  versions.value = [];
  versionsError.value = "";
  versionsOpen.value = true;
  loadVersions();
}
async function loadVersions() {
  versionsLoading.value = true;
  versionsError.value = "";
  try {
    const rows = await listAdminTemplateVersions(versionsTarget.id);
    versions.value = Array.isArray(rows) ? rows : [];
  } catch (error) {
    versionsError.value = (error && error.message) || "加载失败";
  } finally {
    versionsLoading.value = false;
  }
}
async function rollback(row) {
  const version = Number(row.version);
  if (!window.confirm(`确认将「${versionsTarget.name}」回滚到 v${version}？`)) return;
  try {
    await rollbackAdminTemplate(versionsTarget.id, {
      version,
      change_note: `回滚至 v${version}`,
    });
    show(`已回滚至 v${version}`, "success");
    versionsOpen.value = false;
    reload();
  } catch (error) {
    showError(error);
  }
}

/* ---- 试跑预览弹窗 ---- */
const previewOpen = ref(false);
const previewTarget = reactive({ id: null, name: "" });
const previewData = ref(null);
const previewLoading = ref(false);
const previewError = ref("");
function openPreview(t) {
  previewTarget.id = t.id;
  previewTarget.name = t.name || "";
  previewData.value = null;
  previewError.value = "";
  previewOpen.value = true;
  loadPreview();
}
async function loadPreview() {
  previewLoading.value = true;
  previewError.value = "";
  try {
    previewData.value = await previewAdminTemplate(previewTarget.id);
  } catch (error) {
    previewError.value = (error && error.message) || "加载失败";
  } finally {
    previewLoading.value = false;
  }
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">面试模板</h2>
        <p class="muted">配置题量、时长、难度与追问策略；同一领域仅允许一条已发布模板</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" @click="openCreate">新增模板</button>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <label class="label" for="tpl-status">状态</label>
        <select id="tpl-status" v-model="statusSelect" @change="onStatusChange">
          <option value="">全部</option>
          <option value="draft">草稿</option>
          <option value="published">已发布</option>
          <option value="offline">已下架</option>
        </select>
      </div>
      <div class="muted">共 {{ total }} 个模板</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>名称</th><th>领域</th><th>题数</th><th>时长</th><th>难度</th><th>追问层数</th><th>状态</th><th>版本</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="9"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="9"><div class="empty-state"><p class="empty-text">暂无模板</p></div></td></tr>
          <tr v-else v-for="t in items" :key="t.id">
            <td>{{ t.name }}</td>
            <td>{{ t.domain || "it" }}</td>
            <td>{{ t.question_count ?? "—" }}</td>
            <td>{{ t.duration_minutes == null ? "—" : `${t.duration_minutes} 分钟` }}</td>
            <td>{{ DIFFICULTY_LABELS[t.difficulty] || t.difficulty || "—" }}</td>
            <td>{{ t.followup_layers ?? 0 }}</td>
            <td>
              <span :class="['badge', templateStatusBadge(t.status)[1]]">{{ templateStatusBadge(t.status)[0] }}</span>
            </td>
            <td class="muted">v{{ t.version ?? 1 }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openEdit(t)">编辑</button>
              <button v-if="t.status !== 'published'" type="button" class="btn btn-secondary btn-small" @click="publish(t)">发布</button>
              <button v-if="t.status === 'published'" type="button" class="btn btn-secondary btn-small" @click="offline(t)">下架</button>
              <button type="button" class="btn btn-secondary btn-small" @click="openVersions(t)">版本</button>
              <button type="button" class="btn btn-secondary btn-small" @click="openPreview(t)">试跑</button>
              <button v-if="t.status !== 'published'" type="button" class="btn btn-danger btn-small" @click="remove(t)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>

  <!-- 新增 / 编辑 -->
  <AdminModal v-model="modalOpen" :title="editing ? '编辑模板' : '新增模板'" width="720px">
    <form class="admin-modal-form" @submit.prevent="save">
      <div class="form-grid">
        <div class="field">
          <label class="label">模板名称<span class="required-mark">*</span></label>
          <input v-model="form.name" type="text" maxlength="100" />
        </div>
        <div class="field">
          <label class="label">领域</label>
          <select v-model="form.domain">
            <option v-for="d in domainOptions" :key="d" :value="d">{{ DOMAIN_NAMES[d] || d }}</option>
          </select>
        </div>
        <div class="field">
          <label class="label">题目数量</label>
          <input v-model.number="form.question_count" type="number" min="1" />
        </div>
        <div class="field">
          <label class="label">时长（分钟）</label>
          <input v-model.number="form.duration_minutes" type="number" min="1" />
        </div>
        <div class="field">
          <label class="label">难度</label>
          <input v-model="form.difficulty" type="text" />
          <div class="field-hint muted">adaptive / basic / mid / hard</div>
        </div>
        <div class="field">
          <label class="label">追问层数</label>
          <input v-model.number="form.followup_layers" type="number" min="0" />
        </div>
      </div>
      <div class="field">
        <label class="label">维度权重（JSON）</label>
        <textarea v-model="form.dimension_weights" rows="4" placeholder='{"professional":20,"logic":20}'></textarea>
        <div class="field-hint muted">可选，JSON 对象，键为维度、值为权重数值</div>
      </div>
      <div class="field">
        <label class="label">开场白</label>
        <textarea v-model="form.opening_text" rows="3"></textarea>
      </div>
      <div class="field">
        <label class="label">结束语</label>
        <textarea v-model="form.closing_text" rows="3"></textarea>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? "提交中…" : editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>

  <!-- 版本历史 -->
  <AdminModal v-model="versionsOpen" :title="`「${versionsTarget.name}」版本历史`" width="720px">
    <div v-if="versionsLoading" class="loading">加载中…</div>
    <div v-else-if="versionsError" class="alert-box error">加载失败：{{ versionsError }}</div>
    <div v-else-if="!versions.length"><p class="muted">暂无版本记录</p></div>
    <div v-else class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>版本</th><th>名称</th><th>状态</th><th>快照时间</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in versions" :key="row.version">
            <td>v{{ row.version }}</td>
            <td>{{ row.name }}</td>
            <td>
              <span :class="['badge', templateStatusBadge(row.status)[1]]">{{ templateStatusBadge(row.status)[0] }}</span>
            </td>
            <td class="muted">{{ formatDate(row.snapshot_at) }}</td>
            <td>
              <button type="button" class="btn btn-secondary btn-small" @click="rollback(row)">回滚到此版本</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </AdminModal>

  <!-- 试跑预览 -->
  <AdminModal v-model="previewOpen" :title="`「${previewTarget.name}」试跑预览（不落库）`" width="720px">
    <div v-if="previewLoading" class="loading">加载中…</div>
    <div v-else-if="previewError" class="alert-box error">加载失败：{{ previewError }}</div>
    <div v-else-if="previewData">
      <p class="muted">题量 {{ previewData.question_count }} · 时长 {{ previewData.duration_minutes ?? "—" }} 分钟 · 难度 {{ DIFFICULTY_LABELS[previewData.difficulty] || previewData.difficulty || "—" }} · 追问 {{ previewData.followup_layers ?? 0 }} 层</p>
      <p v-if="previewData.opening_text" class="muted">开场白：{{ previewData.opening_text }}</p>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr><th>#</th><th>题目</th><th>类型</th><th>难度</th><th>来源</th></tr>
          </thead>
          <tbody>
            <tr v-for="q in (previewData.questions || [])" :key="q.idx">
              <td>{{ q.idx }}</td>
              <td><span class="admin-cell-text" :title="q.text">{{ q.text }}</span></td>
              <td class="muted">{{ q.category || "—" }}</td>
              <td class="muted">{{ DIFFICULTY_LABELS[q.difficulty] || q.difficulty || "—" }}</td>
              <td>{{ q.source === "bank" ? "题库" : "AI 占位" }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="previewData.closing_text" class="muted">结束语：{{ previewData.closing_text }}</p>
    </div>
  </AdminModal>
</template>
