<script setup>
import { reactive, ref } from "vue";
import {
  activateAdminScoring,
  createAdminScoring,
  listAdminScoring,
  updateAdminScoring,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import { DIMENSION_NAMES } from "@/utils/labels.js";
import AdminModal from "@/components/admin/AdminModal.vue";

const { show, showError } = useNotice();

const DEFAULT_WEIGHTS = {
  professional: 20,
  logic: 20,
  expression: 20,
  job_match: 20,
  adaptability: 10,
  professionalism: 10,
};

function dimensionLabel(key) {
  return DIMENSION_NAMES[key] || key;
}
function weightsSummaryOf(weights) {
  const entries = Object.entries(weights || {});
  if (!entries.length) return { short: "—", full: "" };
  const parts = entries.map(([key, value]) => `${dimensionLabel(key)} ${value}`);
  const short = parts.slice(0, 3).join("、") + (parts.length > 3 ? ` 等 ${parts.length} 项` : "");
  return { short, full: parts.join("、") };
}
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

const { items, loading, errorText, reload } = useAdminList(
  async () => {
    const data = await listAdminScoring();
    const list = Array.isArray(data) ? data : Array.isArray(data?.items) ? data.items : [];
    return { items: list, total: list.length };
  },
  { pageSize: 9999 },
);
reload();

/* ---- 新增 / 编辑弹窗 ---- */
const modalOpen = ref(false);
const saving = ref(false);
const editing = ref(null);
const form = reactive({
  name: "",
  dimension_weights: "",
  grade_ranges: "",
  report_modules: "",
});
function openCreate() {
  editing.value = null;
  Object.assign(form, {
    name: "",
    dimension_weights: JSON.stringify(DEFAULT_WEIGHTS, null, 2),
    grade_ranges: "",
    report_modules: "",
  });
  modalOpen.value = true;
}
function openEdit(r) {
  editing.value = r;
  const weightsSource = r.dimension_weights && Object.keys(r.dimension_weights).length
    ? r.dimension_weights
    : DEFAULT_WEIGHTS;
  Object.assign(form, {
    name: r.name || "",
    dimension_weights: JSON.stringify(weightsSource, null, 2),
    grade_ranges: Array.isArray(r.grade_ranges) && r.grade_ranges.length
      ? JSON.stringify(r.grade_ranges, null, 2)
      : "",
    report_modules: r.report_modules && Object.keys(r.report_modules).length
      ? JSON.stringify(r.report_modules, null, 2)
      : "",
  });
  modalOpen.value = true;
}
async function save() {
  if (saving.value) return;
  const name = String(form.name || "").trim();
  if (!name) {
    showError({ message: "请填写规则名称" });
    return;
  }
  const weights = parseJsonField(form.dimension_weights, "维度权重", { expectObject: true });
  if (!weights.ok) {
    showError({ message: weights.message });
    return;
  }
  if (!weights.value || !Object.keys(weights.value).length) {
    showError({ message: "请填写维度权重" });
    return;
  }
  let total = 0;
  for (const value of Object.values(weights.value)) {
    if (typeof value !== "number" || Number.isNaN(value) || value < 0) {
      showError({ message: "权重必须为非负数值" });
      return;
    }
    total += value;
  }
  if (Math.abs(total - 100) > 0.5) {
    showError({ message: `权重之和需为 100（当前为 ${total}）` });
    return;
  }
  const gradeRanges = parseJsonField(form.grade_ranges, "分数段");
  if (!gradeRanges.ok) {
    showError({ message: gradeRanges.message });
    return;
  }
  const reportModules = parseJsonField(form.report_modules, "报告模块", { expectObject: true });
  if (!reportModules.ok) {
    showError({ message: reportModules.message });
    return;
  }
  const payload = { name, dimension_weights: weights.value };
  if (gradeRanges.value !== undefined) payload.grade_ranges = gradeRanges.value;
  if (reportModules.value !== undefined) payload.report_modules = reportModules.value;
  saving.value = true;
  try {
    if (editing.value) {
      await updateAdminScoring(editing.value.id, payload);
      show("评分规则已更新", "success");
    } else {
      await createAdminScoring(payload);
      show("评分规则已创建", "success");
    }
    modalOpen.value = false;
    reload();
  } catch (error) {
    showError(error);
  } finally {
    saving.value = false;
  }
}

async function activate(r) {
  if (!window.confirm("启用该规则后，其他规则将自动停用，确认启用？")) return;
  try {
    await activateAdminScoring(r.id);
    show("评分规则已启用", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">评分规则</h2>
        <p class="muted">六维权重之和需为 100；启用新规则后全站生效</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" @click="openCreate">新增规则</button>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>名称</th><th>维度权重</th><th>版本</th><th>状态</th><th>创建时间</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="6"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="6"><div class="empty-state"><p class="empty-text">暂无评分规则</p></div></td></tr>
          <tr v-else v-for="r in items" :key="r.id">
            <td>{{ r.name }}</td>
            <td>
              <span class="admin-cell-text" :title="weightsSummaryOf(r.dimension_weights).full">
                {{ weightsSummaryOf(r.dimension_weights).short }}
              </span>
            </td>
            <td class="muted">v{{ r.version ?? 1 }}</td>
            <td>
              <span v-if="r.is_active" class="badge status-active">当前启用</span>
              <span v-else class="badge badge-neutral">未启用</span>
            </td>
            <td class="muted">{{ formatDate(r.created_at) }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openEdit(r)">编辑</button>
              <button v-if="!r.is_active" type="button" class="btn btn-primary btn-small" @click="activate(r)">启用</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>

  <AdminModal v-model="modalOpen" :title="editing ? '编辑评分规则' : '新增评分规则'" width="720px">
    <form class="admin-modal-form" @submit.prevent="save">
      <div class="field">
        <label class="label">规则名称<span class="required-mark">*</span></label>
        <input v-model="form.name" type="text" maxlength="100" />
      </div>
      <div class="field">
        <label class="label">维度权重（JSON）<span class="required-mark">*</span></label>
        <textarea v-model="form.dimension_weights" rows="6"></textarea>
        <div class="field-hint muted">JSON 对象，键为维度、值为权重数值，总和需为 100（±0.5）</div>
      </div>
      <div class="field">
        <label class="label">分数段（JSON，可选）</label>
        <textarea v-model="form.grade_ranges" rows="3" placeholder='[{"min":90,"grade":"S"}]'></textarea>
      </div>
      <div class="field">
        <label class="label">报告模块（JSON，可选）</label>
        <textarea v-model="form.report_modules" rows="3" placeholder='{"summary":true}'></textarea>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? "提交中…" : editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>
</template>
