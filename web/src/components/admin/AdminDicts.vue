<script setup>
import { reactive, ref } from "vue";
import {
  createAdminDict,
  deleteAdminDict,
  listAdminDicts,
  updateAdminDict,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

const DICT_TYPE_SUGGESTIONS = ["question_type", "difficulty", "job_family", "score_level", "system_switch"];

function statusBadge(status) {
  const active = status !== "disabled";
  return { label: active ? "正常" : "已封禁", cls: active ? "status-active" : "status-disabled" };
}

const { items, total, page, loading, errorText, filters, totalPages, reload, setPage, resetAndReload } =
  useAdminList((p) => listAdminDicts({ dict_type: p.dict_type || "", page: p.page, page_size: p.page_size }), {
    pageSize: PAGE_SIZE,
  });
filters.dict_type = "";
const typeInput = ref("");
function doSearch() {
  filters.dict_type = typeInput.value.trim();
  resetAndReload();
}
reload();

/* ---- 新增 / 编辑弹窗 ---- */
const modalOpen = ref(false);
const saving = ref(false);
const editing = ref(null);
const form = reactive({
  dict_type: "",
  dict_key: "",
  label: "",
  value: "",
  sort: 0,
  status: "active",
});
function openCreate() {
  editing.value = null;
  Object.assign(form, { dict_type: "", dict_key: "", label: "", value: "", sort: 0, status: "active" });
  modalOpen.value = true;
}
function openEdit(d) {
  editing.value = d;
  Object.assign(form, {
    dict_type: d.dict_type || "",
    dict_key: d.dict_key || "",
    label: d.label || "",
    value: d.value ?? "",
    sort: d.sort ?? 0,
    status: d.status === "disabled" ? "disabled" : "active",
  });
  modalOpen.value = true;
}
async function save() {
  if (saving.value) return;
  const dictKey = String(form.dict_key || "").trim();
  const label = String(form.label || "").trim();
  if (!dictKey || !label) {
    showError({ message: "请填写键与标签" });
    return;
  }
  const sortValue = Number(form.sort);
  const base = {
    dict_key: dictKey,
    label,
    value: String(form.value || "").trim(),
    sort: Number.isNaN(sortValue) ? 0 : sortValue,
  };
  saving.value = true;
  try {
    if (editing.value) {
      await updateAdminDict(editing.value.id, { ...base, status: String(form.status || "active") });
      show("字典项已更新", "success");
    } else {
      const dictType = String(form.dict_type || "").trim();
      if (!dictType) {
        showError({ message: "请填写字典类型" });
        return;
      }
      await createAdminDict({ dict_type: dictType, ...base });
      show("字典项已创建", "success");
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
  if (!window.confirm("确认删除该字典项？")) return;
  try {
    await deleteAdminDict(d.id);
    show("字典项已删除", "success");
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
        <h2 class="card-title">字典参数</h2>
        <p class="muted">维护题型、难度、岗位族等下拉选项与系统开关</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" @click="openCreate">新增字典项</button>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input v-model="typeInput" type="text" list="dict-type-list" placeholder="字典类型，如 question_type" @keydown.enter.prevent="doSearch" />
        <datalist id="dict-type-list">
          <option v-for="t in DICT_TYPE_SUGGESTIONS" :key="t" :value="t"></option>
        </datalist>
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">查询</button>
      </div>
      <div class="muted">共 {{ total }} 个字典项</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>类型</th><th>键</th><th>标签</th><th>值</th><th>排序</th><th>状态</th><th>创建时间</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="8"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="8"><div class="empty-state"><p class="empty-text">暂无字典项</p></div></td></tr>
          <tr v-else v-for="d in items" :key="d.id">
            <td><span class="badge badge-neutral">{{ d.dict_type }}</span></td>
            <td>{{ d.dict_key }}</td>
            <td>{{ d.label || "—" }}</td>
            <td class="muted">{{ d.value ?? "—" }}</td>
            <td class="muted">{{ d.sort ?? 0 }}</td>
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

  <AdminModal v-model="modalOpen" :title="editing ? '编辑字典项' : '新增字典项'" width="640px">
    <form class="admin-modal-form" @submit.prevent="save">
      <div class="form-grid">
        <div class="field">
          <label class="label">字典类型<span class="required-mark">*</span></label>
          <input v-model="form.dict_type" type="text" list="dict-modal-types" maxlength="50" :disabled="!!editing" />
          <datalist id="dict-modal-types">
            <option v-for="t in DICT_TYPE_SUGGESTIONS" :key="t" :value="t"></option>
          </datalist>
        </div>
        <div class="field">
          <label class="label">键（dict_key）<span class="required-mark">*</span></label>
          <input v-model="form.dict_key" type="text" maxlength="50" />
        </div>
        <div class="field">
          <label class="label">标签<span class="required-mark">*</span></label>
          <input v-model="form.label" type="text" maxlength="50" />
        </div>
        <div class="field">
          <label class="label">值</label>
          <input v-model="form.value" type="text" maxlength="100" />
        </div>
        <div class="field">
          <label class="label">排序</label>
          <input v-model.number="form.sort" type="number" step="1" />
        </div>
        <div v-if="editing" class="field">
          <label class="label">状态</label>
          <select v-model="form.status">
            <option value="active">正常</option>
            <option value="disabled">已禁用</option>
          </select>
        </div>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? "提交中…" : editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>
</template>
