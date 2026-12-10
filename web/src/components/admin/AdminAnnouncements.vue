<script setup>
import { reactive, ref } from "vue";
import {
  createAdminAnnouncement,
  deleteAdminAnnouncement,
  listAdminAnnouncements,
  updateAdminAnnouncement,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

const LEVEL_LABELS = { info: "通知", warning: "警示", success: "喜报" };
const LEVEL_CLASS = { info: "badge role-candidate", warning: "badge status-pending", success: "badge status-resolved" };

const {
  items,
  total,
  page,
  loading,
  errorText,
  filters,
  totalPages,
  reload,
  setPage,
  resetAndReload,
} = useAdminList(
  (p) =>
    listAdminAnnouncements({
      q: p.q || "",
      status: p.status || "",
      page: p.page,
      page_size: p.page_size,
    }),
  { pageSize: PAGE_SIZE },
);

filters.q = "";
filters.status = "";

const searchInput = ref("");
function doSearch() {
  filters.q = searchInput.value.trim();
  resetAndReload();
}
function onStatusChange() {
  resetAndReload();
}

reload();

function levelLabel(level) {
  return LEVEL_LABELS[level] || level || "通知";
}
function levelClass(level) {
  return LEVEL_CLASS[level] || "badge";
}
function toInputTime(value) {
  if (!value) return "";
  return String(value).replace(" ", "T").slice(0, 16);
}

/* ---- 新建 / 编辑 ---- */
const modalOpen = ref(false);
const saving = ref(false);
const editing = ref(null);
const form = reactive({
  title: "",
  content: "",
  level: "info",
  status: "draft",
  pinned: 0,
  starts_at: "",
  ends_at: "",
});

function openCreate() {
  editing.value = null;
  form.title = "";
  form.content = "";
  form.level = "info";
  form.status = "draft";
  form.pinned = 0;
  form.starts_at = "";
  form.ends_at = "";
  modalOpen.value = true;
}

function openEdit(item) {
  editing.value = item;
  form.title = item.title;
  form.content = item.content;
  form.level = item.level || "info";
  form.status = item.status || "draft";
  form.pinned = item.pinned ? 1 : 0;
  form.starts_at = toInputTime(item.starts_at);
  form.ends_at = toInputTime(item.ends_at);
  modalOpen.value = true;
}

async function submit() {
  if (saving.value) return;
  if (!form.title.trim() || !form.content.trim()) {
    showError({ message: "请填写公告标题与内容" });
    return;
  }
  const payload = {
    title: form.title.trim(),
    content: form.content.trim(),
    level: form.level,
    status: form.status,
    pinned: form.pinned ? 1 : 0,
    starts_at: form.starts_at,
    ends_at: form.ends_at,
  };
  saving.value = true;
  try {
    if (editing.value) {
      await updateAdminAnnouncement(editing.value.id, payload);
      show("公告已更新", "success");
    } else {
      await createAdminAnnouncement(payload);
      show("公告已发布", "success");
    }
    modalOpen.value = false;
    reload();
  } catch (error) {
    showError(error);
  } finally {
    saving.value = false;
  }
}

async function togglePublish(item) {
  const next = item.status === "published" ? "draft" : "published";
  try {
    await updateAdminAnnouncement(item.id, { status: next });
    show(next === "published" ? "已发布" : "已下线", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}

async function remove(item) {
  if (!window.confirm(`确认删除公告「${item.title}」？`)) return;
  try {
    await deleteAdminAnnouncement(item.id);
    show("已删除公告", "success");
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
        <h2 class="card-title">公告通知</h2>
        <p class="muted">发布站内公告，用户端首页会展示已发布且在有效期内的公告。</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" @click="openCreate">新建公告</button>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input
          v-model="searchInput"
          type="text"
          placeholder="搜索标题 / 内容"
          maxlength="50"
          @keydown.enter.prevent="doSearch"
        />
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">搜索</button>
      </div>
      <div class="admin-filter-group">
        <label class="label" for="anno-status-filter">状态</label>
        <select id="anno-status-filter" v-model="filters.status" @change="onStatusChange">
          <option value="">全部</option>
          <option value="published">已发布</option>
          <option value="draft">草稿</option>
        </select>
      </div>
      <div class="muted">共 {{ total }} 条公告</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>标题</th>
            <th>级别</th>
            <th>状态</th>
            <th>置顶</th>
            <th>展示开始</th>
            <th>展示结束</th>
            <th>更新时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="8"><div class="loading">加载中…</div></td>
          </tr>
          <tr v-else-if="!items.length">
            <td colspan="8"><div class="empty-state"><p class="empty-text">暂无公告</p></div></td>
          </tr>
          <tr v-else v-for="a in items" :key="a.id">
            <td><span class="admin-cell-text" :title="a.title">{{ a.title }}</span></td>
            <td><span :class="levelClass(a.level)">{{ levelLabel(a.level) }}</span></td>
            <td>
              <span v-if="a.status === 'published'" class="badge status-resolved">已发布</span>
              <span v-else class="badge status-pending">草稿</span>
            </td>
            <td>{{ a.pinned ? "是" : "—" }}</td>
            <td class="muted">{{ a.starts_at ? formatDate(a.starts_at) : "立即" }}</td>
            <td class="muted">{{ a.ends_at ? formatDate(a.ends_at) : "长期" }}</td>
            <td class="muted">{{ formatDate(a.updated_at) }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openEdit(a)">编辑</button>
              <button type="button" class="btn btn-secondary btn-small" @click="togglePublish(a)">
                {{ a.status === "published" ? "下线" : "发布" }}
              </button>
              <button type="button" class="btn btn-danger btn-small" @click="remove(a)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>

  <AdminModal v-model="modalOpen" :title="editing ? '编辑公告' : '新建公告'" width="720px">
    <form class="admin-modal-form" @submit.prevent="submit">
      <div class="field">
        <label class="label">标题<span class="required-mark">*</span></label>
        <input v-model="form.title" type="text" maxlength="200" placeholder="如：新版本上线通知" />
      </div>
      <div class="field">
        <label class="label">内容<span class="required-mark">*</span></label>
        <textarea v-model="form.content" rows="4" maxlength="5000" placeholder="公告正文，用户端首页展示"></textarea>
      </div>
      <div class="field">
        <label class="label">级别</label>
        <select v-model="form.level">
          <option value="info">通知</option>
          <option value="warning">警示</option>
          <option value="success">喜报</option>
        </select>
      </div>
      <div class="field">
        <label class="label">状态</label>
        <select v-model="form.status">
          <option value="draft">草稿</option>
          <option value="published">发布</option>
        </select>
      </div>
      <div class="field">
        <label class="label">展示时间（留空表示不限）</label>
        <div style="display: flex; gap: 8px; flex-wrap: wrap">
          <input v-model="form.starts_at" type="datetime-local" />
          <span class="muted">至</span>
          <input v-model="form.ends_at" type="datetime-local" />
        </div>
      </div>
      <div class="field">
        <label class="label">
          <input v-model="form.pinned" type="checkbox" :true-value="1" :false-value="0" />
          置顶展示
        </label>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="submit">{{ saving ? "提交中…" : editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>
</template>
