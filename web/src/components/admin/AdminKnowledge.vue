<script setup>
import { computed, reactive, ref } from "vue";
import {
  createAdminKnowledge,
  deleteAdminKnowledge,
  listAdminKnowledge,
  updateAdminKnowledge,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";
import TagList from "@/components/ui/TagList.vue";

const { show, showError } = useNotice();
const DOMAIN_NAMES = { it: "IT 类", aquatic: "水生医学类" };

const loading = ref(true);
const errorText = ref("");
const flat = ref([]);
const PAGE_SIZE = 50;
const page = ref(1);
const domainInput = ref("");
const domainFilter = ref("");

function flatten(nodes, depth = 0, out = []) {
  nodes.forEach((node) => {
    out.push({ node, depth });
    flatten(node.children || [], depth + 1, out);
  });
  return out;
}

async function load() {
  loading.value = true;
  errorText.value = "";
  try {
    const roots = await listAdminKnowledge(domainFilter.value ? { domain: domainFilter.value } : {});
    flat.value = flatten(Array.isArray(roots) ? roots : []);
    page.value = Math.min(page.value, Math.max(1, Math.ceil(flat.value.length / PAGE_SIZE)));
  } catch (error) {
    errorText.value = (error && error.message) || "加载失败";
    flat.value = [];
  } finally {
    loading.value = false;
  }
}
function doSearch() {
  domainFilter.value = domainInput.value.trim();
  page.value = 1;
  load();
}
load();

const total = computed(() => flat.value.length);
const pages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)));
const pagedFlat = computed(() =>
  flat.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE),
);

/* ---- 新增 / 编辑 ---- */
const modalOpen = ref(false);
const saving = ref(false);
const editing = ref(null);
const parentNode = ref(null);
const form = reactive({ name: "", domain: "it", tags: "", description: "" });
const domainOptions = computed(() => {
  const values = Object.keys(DOMAIN_NAMES);
  if (form.domain && !values.includes(form.domain)) values.push(form.domain);
  return values;
});
const parentLabel = computed(() => {
  if (editing.value) return editing.value.parent_id ? `#${editing.value.parent_id}` : "根节点";
  return parentNode.value ? parentNode.value.name : "根节点";
});
function openCreateRoot() {
  editing.value = null;
  parentNode.value = null;
  Object.assign(form, { name: "", domain: "it", tags: "", description: "" });
  modalOpen.value = true;
}
function openAddChild(node) {
  editing.value = null;
  parentNode.value = node;
  Object.assign(form, { name: "", domain: node.domain || "it", tags: "", description: "" });
  modalOpen.value = true;
}
function openEdit(node) {
  editing.value = node;
  parentNode.value = null;
  Object.assign(form, {
    name: node.name || "",
    domain: node.domain || "it",
    tags: (node.tags || []).join(", "),
    description: node.description || "",
  });
  modalOpen.value = true;
}
async function save() {
  if (saving.value) return;
  const name = form.name.trim();
  if (!name) {
    showError({ message: "请填写知识点名称" });
    return;
  }
  const payload = {
    name,
    domain: form.domain.trim() || "it",
    description: form.description,
    tags: form.tags.split(",").map((s) => s.trim()).filter(Boolean),
  };
  saving.value = true;
  try {
    if (editing.value) {
      await updateAdminKnowledge(editing.value.id, payload);
      show("知识点已更新", "success");
    } else {
      payload.parent_id = parentNode.value ? parentNode.value.id : null;
      await createAdminKnowledge(payload);
      show("知识点已创建", "success");
    }
    modalOpen.value = false;
    load();
  } catch (error) {
    showError(error);
  } finally {
    saving.value = false;
  }
}

async function remove(node) {
  if (!window.confirm(`确认删除知识点「${node.name}」？`)) return;
  try {
    await deleteAdminKnowledge(node.id);
    show("知识点已删除", "success");
    load();
  } catch (error) {
    if (error.code === "KNOWLEDGE_IN_USE" || error.status === 409) {
      showError({ message: "该知识点存在子节点或被题目引用，无法删除" });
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
        <h2 class="card-title">知识点管理</h2>
        <p class="muted">树状层级展示，支持新增子节点、编辑与删除</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" @click="openCreateRoot">新增根节点</button>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <label class="label" for="kn-domain">领域</label>
        <input id="kn-domain" v-model="domainInput" type="text" placeholder="如：it" style="width: 140px" @keydown.enter.prevent="doSearch" />
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">查询</button>
      </div>
      <div class="muted">共 {{ total }} 个节点</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>
    <div v-else-if="loading" class="loading">加载中…</div>
    <div v-else-if="!flat.length" class="empty-state"><p class="empty-text">暂无知识点</p></div>
    <div v-else id="kn-tree">
      <div
        v-for="(item, i) in pagedFlat"
        :key="item.node.id + '-' + i"
        class="admin-tree-row"
        :style="{ paddingLeft: item.depth * 24 + 8 + 'px' }"
      >
        <span class="admin-tree-name">{{ item.node.name }}</span>
        <span class="muted">#{{ item.node.id }}</span>
        <span class="badge badge-neutral">{{ item.node.domain || "it" }}</span>
        <TagList :items="item.node.tags || []" empty-text="" />
        <span class="admin-tree-actions admin-actions">
          <button type="button" class="btn btn-secondary btn-small" @click="openAddChild(item.node)">新增子节点</button>
          <button type="button" class="btn btn-secondary btn-small" @click="openEdit(item.node)">编辑</button>
          <button type="button" class="btn btn-danger btn-small" @click="remove(item.node)">删除</button>
        </span>
      </div>
      <AdminPager
        v-if="pages > 1"
        :page="page"
        :total-pages="pages"
        @update:page="page = $event"
      />
    </div>
  </div>

  <AdminModal v-model="modalOpen" :title="editing ? '编辑知识点' : '新增知识点'" width="640px">
    <form class="admin-modal-form" @submit.prevent="save">
      <div class="field">
        <label class="label">父节点</label>
        <input :value="parentLabel" type="text" disabled />
      </div>
      <div class="form-grid">
        <div class="field">
          <label class="label">名称<span class="required-mark">*</span></label>
          <input v-model="form.name" type="text" maxlength="100" />
        </div>
        <div class="field">
          <label class="label">领域</label>
          <select v-model="form.domain">
            <option v-for="d in domainOptions" :key="d" :value="d">{{ DOMAIN_NAMES[d] || d }}</option>
          </select>
          <div class="field-hint muted">IT 类与水生医学类各用一套题库池</div>
        </div>
      </div>
      <div class="field">
        <label class="label">标签</label>
        <input v-model="form.tags" type="text" />
        <div class="field-hint muted">多个标签用逗号分隔</div>
      </div>
      <div class="field">
        <label class="label">描述</label>
        <textarea v-model="form.description" rows="3"></textarea>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? "提交中…" : editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>
</template>
