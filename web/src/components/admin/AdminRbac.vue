<script setup>
import { reactive, ref, watch } from "vue";
import {
  assignAdminRbacUserRole,
  createAdminRbacRole,
  deleteAdminRbacRole,
  listAdminRbacAuditLogs,
  listAdminRbacPermissions,
  listAdminRbacRoles,
  listAdminRbacUsers,
  updateAdminRbacRole,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

/* ---- 角色 ---- */
const roles = useAdminList(
  async () => {
    const data = await listAdminRbacRoles();
    const list = Array.isArray(data) ? data : Array.isArray(data?.items) ? data.items : [];
    return { items: list, total: list.length };
  },
  { pageSize: 9999 },
);
function permTextOf(role) {
  const perms = Array.isArray(role.permissions) ? role.permissions : [];
  const text = perms.includes("*") ? "全部权限" : perms.join("、");
  return text.length > 30 ? text.slice(0, 30) + "…" : text;
}
async function removeRole(role) {
  if (!window.confirm("确认删除该角色？")) return;
  try {
    await deleteAdminRbacRole(role.id);
    show("角色已删除", "success");
    roles.reload();
  } catch (error) {
    showError(error);
  }
}
roles.reload();

/* ---- 用户角色分配 ---- */
const users = useAdminList(
  (p) => listAdminRbacUsers({ keyword: p.keyword || "", page: p.page, page_size: p.page_size }),
  { pageSize: PAGE_SIZE },
);
users.filters.keyword = "";
const keywordInput = ref("");
function doUserSearch() {
  users.filters.keyword = keywordInput.value.trim();
  users.resetAndReload();
}
const roleOptions = ref([]);
const roleSelections = reactive({});
async function refreshRoleOptions() {
  try {
    const data = await listAdminRbacRoles();
    roleOptions.value = Array.isArray(data) ? data : Array.isArray(data?.items) ? data.items : [];
  } catch (_error) {
    roleOptions.value = [];
  }
}
watch(
  () => users.items.value,
  (list) => {
    for (const k of Object.keys(roleSelections)) delete roleSelections[k];
    for (const u of list) roleSelections[u.id] = u.role_id != null ? String(u.role_id) : "";
  },
  { immediate: true },
);
const assigningId = ref(null);
async function saveUserRole(user) {
  const roleId = Number(roleSelections[user.id]);
  if (!roleId) {
    showError({ message: "请选择角色" });
    return;
  }
  assigningId.value = user.id;
  try {
    await assignAdminRbacUserRole(user.id, { role_id: roleId });
    show("角色已更新", "success");
    users.reload();
    roles.reload();
    refreshRoleOptions();
  } catch (error) {
    showError(error);
  } finally {
    assigningId.value = null;
  }
}
users.reload();
refreshRoleOptions();

/* ---- 越权审计 ---- */
const audit = useAdminList((p) => listAdminRbacAuditLogs({ page: p.page, page_size: p.page_size }), {
  pageSize: PAGE_SIZE,
});
function auditDetail(log) {
  const d =
    log.detail && typeof log.detail === "object" ? JSON.stringify(log.detail) : String(log.detail || "—");
  return d.length > 40 ? d.slice(0, 40) + "…" : d;
}
function auditTarget(log) {
  return `${log.target_type || "—"} #${log.target_id || "—"}`;
}
audit.reload();

/* ---- 角色编辑弹窗 ---- */
const modalOpen = ref(false);
const editing = ref(null);
const form = reactive({ code: "", name: "", description: "" });
const modules = ref([]);
const permChecked = reactive({});
function clearPermChecked() {
  for (const k of Object.keys(permChecked)) delete permChecked[k];
}
async function loadModules() {
  try {
    modules.value = await listAdminRbacPermissions();
  } catch (_error) {
    modules.value = [];
  }
}
async function openCreate() {
  editing.value = null;
  Object.assign(form, { code: "", name: "", description: "" });
  clearPermChecked();
  await loadModules();
  modalOpen.value = true;
}
async function openEdit(role) {
  editing.value = role;
  Object.assign(form, { code: role.code || "", name: role.name || "", description: role.description || "" });
  await loadModules();
  const perms = Array.isArray(role.permissions) ? role.permissions : [];
  const hasAll = perms.includes("*");
  for (const m of modules.value) permChecked[m.code] = hasAll || perms.includes(m.code);
  modalOpen.value = true;
}
async function saveRole() {
  const code = String(form.code || "").trim();
  const name = String(form.name || "").trim();
  if (!code || !name) {
    showError({ message: "请填写角色编码与名称" });
    return;
  }
  const permissions = modules.value.filter((m) => permChecked[m.code]).map((m) => m.code);
  try {
    if (editing.value) {
      await updateAdminRbacRole(editing.value.id, {
        name,
        description: String(form.description || ""),
        permissions,
      });
      show("角色已更新", "success");
    } else {
      await createAdminRbacRole({
        code,
        name,
        description: String(form.description || ""),
        permissions,
      });
      show("角色已创建", "success");
    }
    modalOpen.value = false;
    roles.reload();
    refreshRoleOptions();
  } catch (error) {
    showError(error);
  }
}
const codeDisabled = () => !!editing.value;
const permDisabled = () => !!(editing.value && editing.value.builtin);
</script>

<template>
  <!-- 角色权限 -->
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">角色权限</h2>
        <p class="muted">管理角色、分配用户角色、查看越权审计</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" @click="openCreate">新增角色</button>
    </div>

    <div v-if="roles.errorText.value" class="alert-box error">加载失败：{{ roles.errorText.value }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>编码</th><th>名称</th><th>权限</th><th>内置</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="roles.loading.value"><td colspan="5"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!roles.items.value.length"><td colspan="5"><div class="empty-state"><p class="empty-text">暂无角色</p></div></td></tr>
          <tr v-else v-for="role in roles.items.value" :key="role.id">
            <td>{{ role.code }}</td>
            <td>{{ role.name }}</td>
            <td><span class="admin-cell-text" :title="permTextOf(role)">{{ permTextOf(role) }}</span></td>
            <td><span v-if="role.builtin" class="badge badge-neutral">内置</span></td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openEdit(role)">编辑</button>
              <button v-if="!role.builtin" type="button" class="btn btn-danger btn-small" @click="removeRole(role)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>

  <!-- 用户角色分配 -->
  <div class="card" style="margin-top:16px">
    <div class="card-head">
      <div>
        <h2 class="card-title">用户角色分配</h2>
        <p class="muted">为用户绑定角色，控制运营后台可见范围</p>
      </div>
    </div>
    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input v-model="keywordInput" type="text" placeholder="用户名 / 昵称" @keydown.enter.prevent="doUserSearch" />
        <button type="button" class="btn btn-secondary btn-small" @click="doUserSearch">查询</button>
      </div>
    </div>

    <div v-if="users.errorText.value" class="alert-box error">加载失败：{{ users.errorText.value }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>ID</th><th>用户名</th><th>昵称</th><th>当前角色</th><th>新角色</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-if="users.loading.value"><td colspan="6"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!users.items.value.length"><td colspan="6"><div class="empty-state"><p class="empty-text">暂无用户</p></div></td></tr>
          <tr v-else v-for="user in users.items.value" :key="user.id">
            <td>{{ user.id }}</td>
            <td>{{ user.username }}</td>
            <td>{{ user.nickname || "—" }}</td>
            <td>{{ user.role_name || user.role || "—" }}</td>
            <td>
              <select v-model="roleSelections[user.id]" style="min-width:120px">
                <option value="">— 选择角色 —</option>
                <option v-for="r in roleOptions" :key="r.id" :value="String(r.id)">{{ r.name }}</option>
              </select>
            </td>
            <td>
              <button type="button" class="btn btn-primary btn-small" :disabled="assigningId === user.id" @click="saveUserRole(user)">保存</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <AdminPager :page="users.page.value" :total-pages="users.totalPages.value" :busy="users.loading.value" @update:page="users.setPage" />
  </div>

  <!-- 越权访问审计 -->
  <div class="card" style="margin-top:16px">
    <div class="card-head">
      <div>
        <h2 class="card-title">越权访问审计</h2>
        <p class="muted">记录权限不足的访问尝试</p>
      </div>
    </div>

    <div v-if="audit.errorText.value" class="alert-box error">加载失败：{{ audit.errorText.value }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr><th>时间</th><th>用户</th><th>动作</th><th>目标</th><th>详情</th></tr>
        </thead>
        <tbody>
          <tr v-if="audit.loading.value"><td colspan="5"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!audit.items.value.length"><td colspan="5"><div class="empty-state"><p class="empty-text">暂无审计记录</p></div></td></tr>
          <tr v-else v-for="log in audit.items.value" :key="log.id">
            <td class="muted">{{ formatDate(log.created_at) }}</td>
            <td>{{ log.user_id ?? "—" }}</td>
            <td>{{ log.action || "—" }}</td>
            <td>{{ auditTarget(log) }}</td>
            <td><span class="admin-cell-text" :title="auditDetail(log)">{{ auditDetail(log) }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <AdminPager :page="audit.page.value" :total-pages="audit.totalPages.value" :busy="audit.loading.value" @update:page="audit.setPage" />
  </div>

  <!-- 角色新增 / 编辑 -->
  <AdminModal v-model="modalOpen" :title="editing ? '编辑角色' : '新增角色'" width="720px">
    <form class="admin-modal-form" @submit.prevent="saveRole">
      <div class="form-grid">
        <div class="field">
          <label class="label">角色编码<span class="required-mark">*</span></label>
          <input v-model="form.code" type="text" maxlength="50" :disabled="codeDisabled()" />
        </div>
        <div class="field">
          <label class="label">角色名称<span class="required-mark">*</span></label>
          <input v-model="form.name" type="text" maxlength="100" />
        </div>
      </div>
      <div class="field">
        <label class="label">描述</label>
        <textarea v-model="form.description" rows="2"></textarea>
      </div>
      <div class="field">
        <label class="label">权限模块</label>
        <div class="permission-grid">
          <label v-for="m in modules" :key="m.code" class="checkbox-label" style="display:inline-flex;align-items:center;margin-right:12px;margin-bottom:8px;">
            <input type="checkbox" v-model="permChecked[m.code]" :disabled="permDisabled()" />
            <span>{{ m.name }}</span>
          </label>
        </div>
        <div class="field-hint muted">勾选可访问的模块；内置角色不可修改</div>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" @click="saveRole">{{ editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>
</template>
