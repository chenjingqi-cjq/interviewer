<script setup>
import { reactive, ref } from "vue";
import {
  createAdminDimension,
  deleteAdminDimension,
  listAdminDimensions,
  updateAdminDimension,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

function statusBadge(status) {
  const active = status !== "disabled";
  return { label: active ? "正常" : "已封禁", cls: active ? "status-active" : "status-disabled" };
}

const { items, total, page, loading, errorText, filters, totalPages, reload, setPage, resetAndReload } =
  useAdminList((p) => listAdminDimensions({ status: p.status || "", page: p.page, page_size: p.page_size }), {
    pageSize: PAGE_SIZE,
  });
filters.status = "";
const statusSelect = ref("");
function onStatusChange() {
  filters.status = statusSelect.value;
  resetAndReload();
}
reload();

function rangeOf(d) {
  return d.weight_min != null && d.weight_max != null ? `${d.weight_min} ~ ${d.weight_max}` : "—";
}

/* ---- 新增 / 编辑弹窗 ---- */
const modalOpen = ref(false);
const saving = ref(false);
const editing = ref(null);
const form = reactive({
  name: "",
  description: "",
  scoring_standard: "",
  weight_min: 0,
  weight_max: 100,
});
function openCreate() {
  editing.value = null;
  Object.assign(form, { name: "", description: "", scoring_standard: "", weight_min: 0, weight_max: 100 });
  modalOpen.value = true;
}
function openEdit(d) {
  editing.value = d;
  Object.assign(form, {
    name: d.name || "",
    description: d.description || "",
    scoring_standard: d.scoring_standard || "",
    weight_min: d.weight_min ?? 0,
    weight_max: d.weight_max ?? 100,
  });
  modalOpen.value = true;
}
async function save() {
  if (saving.value) return;
  const name = String(form.name || "").trim();
  if (!name) {
    showError({ message: "请填写维度名称" });
    return;
  }
  const weightMin = Number(form.weight_min);
  const weightMax = Number(form.weight_max);
  if (Number.isNaN(weightMin) || Number.isNaN(weightMax)) {
    showError({ message: "请填写有效的权重范围" });
    return;
  }
  if (weightMin > weightMax) {
    showError({ message: "权重下限不能大于上限" });
    return;
  }
  const payload = {
    name,
    description: String(form.description || "").trim(),
    scoring_standard: String(form.scoring_standard || "").trim(),
    weight_min: weightMin,
    weight_max: weightMax,
  };
  saving.value = true;
  try {
    if (editing.value) {
      await updateAdminDimension(editing.value.id, payload);
      show("维度已更新", "success");
    } else {
      await createAdminDimension(payload);
      show("维度已创建", "success");
    }
    modalOpen.value = false;
    reload();
  } catch (error) {
    showError(error);
  } finally {
    saving.value = false;
  }
}

async function remove(d) {
  if (!window.confirm("确认删除该维度？")) return;
  try {
    await deleteAdminDimension(d.id);
    show("维度已删除", "success");
    reload();
  } catch (error) {
    if (error.status === 409 || error.code === "DIMENSION_IN_USE") {
      showError({ message: "该维度已被能力模型或评分规则引用，无法删除" });
    } else {
      showError(error);
    }
  }
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">能力维度</h2>
        <p class="muted">维护评估维度，供能力模型与评分规则引用</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" @click="openCreate">新增维度</button>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <label class="label" for="dim-status">状态</label>
        <select id="dim-status" v-model="statusSelect" @change="onStatusChange">
          <option value="">全部</option>
          <option value="active">正常</option>
          <option value="disabled">已禁用</option>
        </select>
      </div>
      <div class="muted">共 {{ total }} 个维度</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>名称</th><th>说明</th><th>评分标准</th><th>权重范围</th><th>状态</th><th>创建时间</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="7"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="7"><div class="empty-state"><p class="empty-text">暂无维度</p></div></td></tr>
          <tr v-else v-for="d in items" :key="d.id">
            <td>{{ d.name }}</td>
            <td><span class="admin-cell-text" :title="d.description || '—'">{{ d.description || "—" }}</span></td>
            <td><span class="admin-cell-text" :title="d.scoring_standard || '—'">{{ d.scoring_standard || "—" }}</span></td>
            <td class="muted">{{ rangeOf(d) }}</td>
            <td><span :class="['badge', statusBadge(d.status).cls]">{{ statusBadge(d.status).label }}</span></td>
            <td class="muted">{{ formatDate(d.created_at) }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openEdit(d)">编辑</button>
              <button type="button" class="btn btn-danger btn-small" @click="remove(d)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>

  <AdminModal v-model="modalOpen" :title="editing ? '编辑维度' : '新增维度'" width="640px">
    <form class="admin-modal-form" @submit.prevent="save">
      <div class="field">
        <label class="label">维度名称<span class="required-mark">*</span></label>
        <input v-model="form.name" type="text" maxlength="50" />
      </div>
      <div class="field">
        <label class="label">说明</label>
        <textarea v-model="form.description" rows="2"></textarea>
      </div>
      <div class="field">
        <label class="label">评分标准</label>
        <textarea v-model="form.scoring_standard" rows="3"></textarea>
      </div>
      <div class="form-grid">
        <div class="field">
          <label class="label">权重下限<span class="required-mark">*</span></label>
          <input v-model.number="form.weight_min" type="number" min="0" max="100" step="0.5" />
        </div>
        <div class="field">
          <label class="label">权重上限<span class="required-mark">*</span></label>
          <input v-model.number="form.weight_max" type="number" min="0" max="100" step="0.5" />
        </div>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? "提交中…" : editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>
</template>
