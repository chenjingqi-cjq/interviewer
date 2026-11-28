<script setup>
import { computed, reactive, ref } from "vue";
import {
  createAdminCapabilityModel,
  deleteAdminCapabilityModel,
  listAdminCapabilityModels,
  listAdminDimensions,
  offlineAdminCapabilityModel,
  publishAdminCapabilityModel,
  updateAdminCapabilityModel,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

const CAP_STATUS = {
  draft: ["草稿", "badge-neutral"],
  published: ["已发布", "status-active"],
  offline: ["已下架", "status-offline"],
};
function capStatusBadge(status) {
  return CAP_STATUS[status] || [status || "—", "badge-neutral"];
}

const { items, total, page, loading, errorText, filters, totalPages, reload, setPage, resetAndReload } =
  useAdminList(
    (p) =>
      listAdminCapabilityModels({
        job_family: p.job_family || "",
        status: p.status || "",
        page: p.page,
        page_size: p.page_size,
      }),
    { pageSize: PAGE_SIZE },
  );
filters.job_family = "";
filters.status = "";
const jobFamilyInput = ref("");
const statusSelect = ref("");
function doSearch() {
  filters.job_family = jobFamilyInput.value.trim();
  filters.status = statusSelect.value;
  resetAndReload();
}
reload();

function itemCountOf(m) {
  return Array.isArray(m.items) ? m.items.length : 0;
}

/* ---- 行操作 ---- */
async function publish(m) {
  if (!window.confirm("确认发布该能力模型？发布后将对相关面试生效。")) return;
  try {
    await publishAdminCapabilityModel(m.id);
    show("能力模型已发布", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}
async function offline(m) {
  if (!window.confirm("确认下架该能力模型？")) return;
  try {
    await offlineAdminCapabilityModel(m.id);
    show("能力模型已下架", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}
async function remove(m) {
  if (!window.confirm("确认删除该能力模型？")) return;
  try {
    await deleteAdminCapabilityModel(m.id);
    show("能力模型已删除", "success");
    reload();
  } catch (error) {
    if (error.status === 409 || error.code === "MODEL_PUBLISHED") {
      showError({ message: "已发布的模型不可删除，请先下架" });
    } else {
      showError(error);
    }
  }
}

/* ---- 新增 / 编辑弹窗 ---- */
const modalOpen = ref(false);
const editing = ref(null);
const dimensions = ref([]);
const form = reactive({ name: "", job_family: "" });
const modelItems = ref([]);

const weightSum = computed(() => modelItems.value.reduce((acc, it) => acc + (Number(it.weight) || 0), 0));
const weightValid = computed(() => Math.abs(weightSum.value - 100) <= 0.5);

async function fetchDimensions() {
  try {
    const data = await listAdminDimensions({ status: "active", page_size: 100 });
    const dims = Array.isArray(data.items) ? data.items : [];
    if (!dims.length) {
      showError({ message: "暂无可用能力维度，请先在「能力维度」中创建" });
      return null;
    }
    return dims;
  } catch (error) {
    showError(error);
    return null;
  }
}
async function openCreate() {
  const dims = await fetchDimensions();
  if (!dims) return;
  dimensions.value = dims;
  editing.value = null;
  form.name = "";
  form.job_family = "";
  modelItems.value = [{ dimension_id: "", weight: "", target_level: "" }];
  modalOpen.value = true;
}
async function openEdit(m) {
  const dims = await fetchDimensions();
  if (!dims) return;
  dimensions.value = dims;
  editing.value = m;
  form.name = m.name || "";
  form.job_family = m.job_family || "";
  const mapped = (Array.isArray(m.items) ? m.items : []).map((it) => ({
    dimension_id: it.dimension_id != null ? String(it.dimension_id) : "",
    weight: it.weight ?? "",
    target_level: it.target_level || "",
  }));
  modelItems.value = mapped.length ? mapped : [{ dimension_id: "", weight: "", target_level: "" }];
  modalOpen.value = true;
}
function addItem() {
  modelItems.value.push({ dimension_id: "", weight: "", target_level: "" });
}
function removeItem(index) {
  modelItems.value.splice(index, 1);
}
function dimName(dimId) {
  const dim = dimensions.value.find((d) => String(d.id) === String(dimId));
  return dim ? dim.name : "";
}
async function save() {
  const name = String(form.name || "").trim();
  if (!name) {
    showError({ message: "请填写模型名称" });
    return;
  }
  const jobFamily = String(form.job_family || "").trim();
  if (!jobFamily) {
    showError({ message: "请填写岗位族" });
    return;
  }
  const rows = modelItems.value.filter((it) => it.dimension_id);
  if (!rows.length) {
    showError({ message: "请至少添加一个能力项" });
    return;
  }
  let sum = 0;
  const payloadItems = [];
  for (const it of rows) {
    const weight = Number(it.weight);
    if (Number.isNaN(weight) || weight <= 0) {
      showError({ message: "请为每个能力项填写有效权重" });
      return;
    }
    const dim = dimensions.value.find((d) => String(d.id) === String(it.dimension_id));
    sum += weight;
    payloadItems.push({
      dimension_id: dim ? dim.id : it.dimension_id,
      name: dim ? dim.name : "",
      weight,
      target_level: String(it.target_level || "").trim(),
    });
  }
  if (Math.abs(sum - 100) > 0.5) {
    showError({ message: `权重之和需为 100（当前为 ${sum}）` });
    return;
  }
  const payload = { name, job_family: jobFamily, items: payloadItems };
  try {
    if (editing.value) {
      await updateAdminCapabilityModel(editing.value.id, payload);
      show("能力模型已更新", "success");
    } else {
      await createAdminCapabilityModel(payload);
      show("能力模型已创建", "success");
    }
    modalOpen.value = false;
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
        <h2 class="card-title">能力模型</h2>
        <p class="muted">按岗位族组合能力维度与权重，权重之和需为 100</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" @click="openCreate">新增模型</button>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input v-model="jobFamilyInput" type="text" placeholder="岗位族，如 tech" @keydown.enter.prevent="doSearch" />
        <select v-model="statusSelect">
          <option value="">全部状态</option>
          <option value="draft">草稿</option>
          <option value="published">已发布</option>
          <option value="offline">已下架</option>
        </select>
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">查询</button>
      </div>
      <div class="muted">共 {{ total }} 个模型</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>名称</th><th>岗位族</th><th>能力项数</th><th>版本</th><th>状态</th><th>更新时间</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="7"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="7"><div class="empty-state"><p class="empty-text">暂无能力模型</p></div></td></tr>
          <tr v-else v-for="m in items" :key="m.id">
            <td>{{ m.name }}</td>
            <td class="muted">{{ m.job_family || "—" }}</td>
            <td class="muted">{{ itemCountOf(m) }} 项</td>
            <td class="muted">v{{ m.version ?? 1 }}</td>
            <td><span :class="['badge', capStatusBadge(m.status)[1]]">{{ capStatusBadge(m.status)[0] }}</span></td>
            <td class="muted">{{ formatDate(m.updated_at || m.created_at) }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openEdit(m)">编辑</button>
              <button v-if="m.status === 'draft'" type="button" class="btn btn-primary btn-small" @click="publish(m)">发布</button>
              <button v-if="m.status === 'published'" type="button" class="btn btn-secondary btn-small" @click="offline(m)">下架</button>
              <button v-if="m.status !== 'published'" type="button" class="btn btn-danger btn-small" @click="remove(m)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>

  <AdminModal v-model="modalOpen" :title="editing ? '编辑能力模型' : '新增能力模型'" width="760px">
    <form class="admin-modal-form" @submit.prevent="save">
      <div class="form-grid">
        <div class="field">
          <label class="label">模型名称<span class="required-mark">*</span></label>
          <input v-model="form.name" type="text" maxlength="100" />
        </div>
        <div class="field">
          <label class="label">岗位族<span class="required-mark">*</span></label>
          <input v-model="form.job_family" type="text" maxlength="50" placeholder="如：tech" />
        </div>
      </div>
      <div class="field">
        <label class="label">能力项<span class="required-mark">*</span></label>
        <div>
          <div v-for="(item, index) in modelItems" :key="index" class="admin-filter-group" style="margin-bottom:8px">
            <select v-model="item.dimension_id" style="flex:2">
              <option value="">选择维度</option>
              <option v-for="d in dimensions" :key="d.id" :value="String(d.id)">{{ d.name }}</option>
            </select>
            <input v-model.number="item.weight" type="number" min="0" max="100" step="0.5" placeholder="权重" style="flex:1" />
            <input v-model="item.target_level" type="text" maxlength="20" placeholder="目标等级" style="flex:1" />
            <button type="button" class="btn btn-ghost btn-small" title="移除" @click="removeItem(index)">×</button>
          </div>
          <button type="button" class="btn btn-secondary btn-small" @click="addItem">添加能力项</button>
          <div class="field-hint" :style="{ color: weightValid ? '' : 'var(--danger)' }">
            权重合计：{{ weightSum }}{{ weightValid ? "" : "（需为 100）" }}
          </div>
        </div>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" :disabled="!weightValid" @click="save">{{ editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>
</template>
