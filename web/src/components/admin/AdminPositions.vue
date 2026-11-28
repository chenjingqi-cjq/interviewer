<script setup>
import { computed, reactive, ref } from "vue";
import {
  createAdminPosition,
  deleteAdminPosition,
  listAdminPositions,
  updateAdminPosition,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";
import { useAdminList } from "@/composables/useAdminList.js";
import { formatDate } from "@/utils/format.js";
import AdminModal from "@/components/admin/AdminModal.vue";
import AdminPager from "@/components/ui/AdminPager.vue";
import TagList from "@/components/ui/TagList.vue";

const PAGE_SIZE = 20;
const { show, showError } = useNotice();

const DOMAIN_NAMES = { it: "IT 类", aquatic: "水生医学类" };

const { items, total, page, loading, errorText, filters, totalPages, reload, setPage, resetAndReload } =
  useAdminList((p) => listAdminPositions({ q: p.q || "", status: p.status || "", page: p.page, page_size: p.page_size }), { pageSize: PAGE_SIZE });
filters.q = "";
filters.status = "";

const searchInput = ref("");
const statusSelect = ref("");
function doSearch() {
  filters.q = searchInput.value.trim();
  filters.status = statusSelect.value;
  resetAndReload();
}
reload();

function positionStatusLabel(status) {
  return status === "active" ? "已上架" : "已下架";
}

/* ---- 新增 / 编辑弹窗 ---- */
const modalOpen = ref(false);
const editing = ref(null);
const form = reactive({
  title: "",
  company: "",
  industry: "",
  city: "",
  education: "",
  experience: "",
  domain: "it",
  skills: "",
  jd_text: "",
});
const domainOptions = computed(() => {
  const values = Object.keys(DOMAIN_NAMES);
  if (form.domain && !values.includes(form.domain)) values.push(form.domain);
  return values;
});
function openCreate() {
  editing.value = null;
  Object.assign(form, { title: "", company: "", industry: "", city: "", education: "", experience: "", domain: "it", skills: "", jd_text: "" });
  modalOpen.value = true;
}
function openEdit(p) {
  editing.value = p;
  Object.assign(form, {
    title: p.title || "",
    company: p.company || "",
    industry: p.industry || "",
    city: p.city || "",
    education: p.education || "",
    experience: p.experience || "",
    domain: p.domain || "it",
    skills: (p.skills || []).join(", "),
    jd_text: p.jd_text || "",
  });
  modalOpen.value = true;
}
async function save() {
  const title = form.title.trim();
  if (!title) {
    showError({ message: "请填写岗位名称" });
    return;
  }
  const payload = {
    title,
    company: form.company.trim(),
    industry: form.industry.trim(),
    city: form.city.trim(),
    education: form.education.trim(),
    experience: form.experience.trim(),
    domain: form.domain.trim() || "it",
    jd_text: form.jd_text,
    skills: form.skills.split(",").map((s) => s.trim()).filter(Boolean),
  };
  try {
    if (editing.value) {
      await updateAdminPosition(editing.value.id, payload);
      show("岗位已更新", "success");
    } else {
      await createAdminPosition(payload);
      show("岗位已创建", "success");
    }
    modalOpen.value = false;
    reload();
  } catch (error) {
    showError(error);
  }
}

async function toggle(p) {
  const nextStatus = p.status === "active" ? "offline" : "active";
  try {
    await updateAdminPosition(p.id, { status: nextStatus });
    show(nextStatus === "active" ? "岗位已上架" : "岗位已下架", "success");
    reload();
  } catch (error) {
    showError(error);
  }
}

async function remove(p) {
  if (!window.confirm("确认删除该岗位？若存在相关面试记录将转为下架。")) return;
  try {
    const result = await deleteAdminPosition(p.id);
    show(result && result.offlined ? "该岗位存在面试记录，已转为下架" : "岗位已删除", "success");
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
        <h2 class="card-title">岗位管理</h2>
        <p class="muted">维护招聘岗位，支持搜索、上架/下架与删除</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" @click="openCreate">新增岗位</button>
    </div>

    <div class="admin-users-toolbar">
      <div class="admin-filter-group">
        <input v-model="searchInput" type="text" placeholder="岗位关键词" @keydown.enter.prevent="doSearch" />
        <select v-model="statusSelect">
          <option value="">全部状态</option>
          <option value="active">已上架</option>
          <option value="offline">已下架</option>
        </select>
        <button type="button" class="btn btn-secondary btn-small" @click="doSearch">查询</button>
      </div>
      <div class="muted">共 {{ total }} 个岗位</div>
    </div>

    <div v-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>

    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>岗位</th><th>公司</th><th>城市</th><th>经验 / 学历</th><th>技能</th><th>状态</th><th>创建时间</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="8"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="8"><div class="empty-state"><p class="empty-text">暂无岗位</p></div></td></tr>
          <tr v-else v-for="p in items" :key="p.id">
            <td>{{ p.title }}</td>
            <td>{{ p.company || "—" }}</td>
            <td>{{ p.city || "—" }}</td>
            <td class="muted">{{ [p.experience, p.education].filter(Boolean).join(" / ") || "—" }}</td>
            <td><TagList :items="(p.skills || []).slice(0, 4)" empty-text="—" /></td>
            <td>
              <span :class="p.status === 'active' ? 'badge status-active' : 'badge status-offline'">{{ positionStatusLabel(p.status) }}</span>
            </td>
            <td class="muted">{{ formatDate(p.created_at) }}</td>
            <td class="admin-actions">
              <button type="button" class="btn btn-secondary btn-small" @click="openEdit(p)">编辑</button>
              <button
                type="button"
                class="btn btn-small"
                :class="p.status === 'active' ? 'btn-danger' : 'btn-secondary'"
                @click="toggle(p)"
              >{{ p.status === "active" ? "下架" : "上架" }}</button>
              <button type="button" class="btn btn-danger btn-small" @click="remove(p)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <AdminPager :page="page" :total-pages="totalPages" :busy="loading" @update:page="setPage" />
  </div>

  <AdminModal v-model="modalOpen" :title="editing ? '编辑岗位' : '新增岗位'" width="720px">
    <form class="admin-modal-form" @submit.prevent="save">
      <div class="form-grid">
        <div class="field">
          <label class="label">岗位名称<span class="required-mark">*</span></label>
          <input v-model="form.title" type="text" maxlength="100" />
        </div>
        <div class="field">
          <label class="label">公司</label>
          <input v-model="form.company" type="text" />
        </div>
        <div class="field">
          <label class="label">行业</label>
          <input v-model="form.industry" type="text" />
        </div>
        <div class="field">
          <label class="label">城市</label>
          <input v-model="form.city" type="text" />
        </div>
        <div class="field">
          <label class="label">学历要求</label>
          <input v-model="form.education" type="text" placeholder="如：本科" />
        </div>
        <div class="field">
          <label class="label">经验要求</label>
          <input v-model="form.experience" type="text" placeholder="如：3-5 年" />
        </div>
        <div class="field">
          <label class="label">领域</label>
          <select v-model="form.domain">
            <option v-for="d in domainOptions" :key="d" :value="d">{{ DOMAIN_NAMES[d] || d }}</option>
          </select>
          <div class="field-hint muted">IT 类与水生医学类各用一套题库池</div>
        </div>
        <div class="field">
          <label class="label">技能标签</label>
          <input v-model="form.skills" type="text" />
          <div class="field-hint muted">多个技能用逗号分隔</div>
        </div>
      </div>
      <div class="field">
        <label class="label">岗位描述（JD）</label>
        <textarea v-model="form.jd_text" rows="4"></textarea>
      </div>
    </form>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="modalOpen = false">取消</button>
      <button type="button" class="btn btn-primary" @click="save">{{ editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>
</template>
