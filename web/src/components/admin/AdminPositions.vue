<script setup>
import { computed, reactive, ref } from "vue";
import {
  createAdminPosition,
  deleteAdminPosition,
  importAdminPositions,
  listAdminPositions,
  listPositionSyncRuns,
  syncAdminPositions,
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
const SOURCE_LABELS = {
  gov_mohrss: "人社部招聘",
  dataset: "公开数据集",
  enterprise: "企业数据",
  api: "第三方 API",
  manual: "人工录入",
  generated: "示例数据",
};

function sourceLabel(source) {
  return SOURCE_LABELS[source] || source || "—";
}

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
const saving = ref(false);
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
  if (saving.value) return;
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
  saving.value = true;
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
  } finally {
    saving.value = false;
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

/* ---- 真实岗位同步 ---- */
const syncOpen = ref(false);
const syncSource = ref("gov_mohrss");
const syncBusy = ref(false);
const syncResult = ref(null);
const syncRuns = ref([]);
const syncFile = ref(null);
const syncForm = reactive({
  keyword: "",
  pages: 5,
  area: "",
  replace_generated: false,
  url: "",
  api_key: "",
  items_path: "items",
  limit: 100,
  field_map: "{}",
});

async function loadSyncRuns() {
  try {
    const data = await listPositionSyncRuns(5);
    syncRuns.value = Array.isArray(data.items) ? data.items : [];
  } catch (_error) {
    syncRuns.value = [];
  }
}

function openSync() {
  syncResult.value = null;
  syncFile.value = null;
  syncOpen.value = true;
  loadSyncRuns();
}

function onSyncFileChange(event) {
  syncFile.value = (event.target.files && event.target.files[0]) || null;
}

function syncSummary(result) {
  if (!result) return "";
  return `本次抓取 ${result.fetched || 0} 条，新增 ${result.inserted || 0} 条，更新 ${result.updated || 0} 条，跳过 ${result.skipped || 0} 条，下线示例岗位 ${result.replaced || 0} 条。`;
}

async function runSync() {
  syncBusy.value = true;
  syncResult.value = null;
  try {
    let result;
    if (syncSource.value === "gov_mohrss") {
      result = await syncAdminPositions({
        source: "gov_mohrss",
        keyword: syncForm.keyword.trim(),
        pages: Number(syncForm.pages) || 1,
        area: syncForm.area.trim(),
        replace_generated: syncForm.replace_generated,
      });
    } else if (syncSource.value === "api") {
      let fieldMap = {};
      try {
        fieldMap = JSON.parse(syncForm.field_map || "{}");
      } catch (_error) {
        throw new Error("字段映射不是合法 JSON");
      }
      result = await syncAdminPositions({
        source: "api",
        url: syncForm.url.trim(),
        api_key: syncForm.api_key.trim(),
        items_path: syncForm.items_path.trim() || "items",
        limit: Number(syncForm.limit) || 100,
        field_map: fieldMap,
        replace_generated: syncForm.replace_generated,
      });
    } else {
      if (!syncFile.value) throw new Error("请选择要导入的文件");
      result = await importAdminPositions({
        file: syncFile.value,
        source: syncSource.value,
        replaceGenerated: syncForm.replace_generated,
      });
    }
    syncResult.value = result;
    show(syncSummary(result), "success");
    reload();
    loadSyncRuns();
  } catch (error) {
    showError(error);
  } finally {
    syncBusy.value = false;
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
      <div class="actions">
        <button type="button" class="btn btn-secondary btn-small" @click="openSync">同步真实岗位</button>
        <button type="button" class="btn btn-primary btn-small" @click="openCreate">新增岗位</button>
      </div>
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
            <th>岗位</th><th>公司</th><th>城市</th><th>经验 / 学历</th><th>技能</th><th>来源</th><th>状态</th><th>创建时间</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="9"><div class="loading">加载中…</div></td></tr>
          <tr v-else-if="!items.length"><td colspan="9"><div class="empty-state"><p class="empty-text">暂无岗位</p></div></td></tr>
          <tr v-else v-for="p in items" :key="p.id">
            <td>{{ p.title }}</td>
            <td>{{ p.company || "—" }}</td>
            <td>{{ p.city || "—" }}</td>
            <td class="muted">{{ [p.experience, p.education].filter(Boolean).join(" / ") || "—" }}</td>
            <td><TagList :items="(p.skills || []).slice(0, 4)" empty-text="—" /></td>
            <td class="muted">{{ sourceLabel(p.source) }}</td>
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
      <button type="button" class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? "提交中…" : editing ? "保存" : "创建" }}</button>
    </template>
  </AdminModal>

  <AdminModal v-model="syncOpen" title="同步真实岗位" width="700px">
    <div class="admin-modal-form">
      <div class="field">
        <label class="label">数据来源</label>
        <select v-model="syncSource">
          <option value="gov_mohrss">人社部公共招聘网（公开岗位）</option>
          <option value="dataset">公开数据集文件（CSV / JSON / XLSX）</option>
          <option value="enterprise">企业自有数据文件（CSV / JSON / XLSX）</option>
          <option value="api">第三方招聘 API</option>
        </select>
      </div>

      <template v-if="syncSource === 'gov_mohrss'">
        <div class="form-grid">
          <div class="field">
            <label class="label">关键词（可选）</label>
            <input v-model="syncForm.keyword" type="text" placeholder="如 Java、会计" />
          </div>
          <div class="field">
            <label class="label">抓取页数</label>
            <input v-model="syncForm.pages" type="number" min="1" max="100" />
          </div>
          <div class="field">
            <label class="label">地区编码（可选）</label>
            <input v-model="syncForm.area" type="text" placeholder="如 110000（北京）" />
          </div>
        </div>
        <p class="field-hint muted">按公开页面限速抓取，单次页数越多耗时越长。</p>
      </template>

      <template v-else-if="syncSource === 'api'">
        <div class="field">
          <label class="label">API 地址</label>
          <input v-model="syncForm.url" type="text" placeholder="https://..." />
        </div>
        <div class="form-grid">
          <div class="field">
            <label class="label">API Key</label>
            <input v-model="syncForm.api_key" type="text" />
          </div>
          <div class="field">
            <label class="label">岗位数组路径</label>
            <input v-model="syncForm.items_path" type="text" placeholder="items / data.items" />
          </div>
          <div class="field">
            <label class="label">条数上限</label>
            <input v-model="syncForm.limit" type="number" min="1" max="1000" />
          </div>
        </div>
        <div class="field">
          <label class="label">字段映射（JSON）</label>
          <textarea
            v-model="syncForm.field_map"
            rows="3"
            placeholder='{"title":"jobName","company":"companyName","city":"cityName"}'
          ></textarea>
          <div class="field-hint muted">
            键为本系统字段：title / company / city / education / experience / jd_text / salary / source_url
          </div>
        </div>
      </template>

      <template v-else>
        <div class="field">
          <label class="label">导入文件</label>
          <input type="file" accept=".csv,.tsv,.json,.xlsx" @change="onSyncFileChange" />
          <div class="field-hint muted">支持常见中英文表头，如 岗位名称 / 公司 / 城市 / 学历 / 经验 / 薪资</div>
        </div>
      </template>

      <div class="field">
        <label class="label">
          <input v-model="syncForm.replace_generated" type="checkbox" />
          同步成功后下线旧示例岗位
        </label>
        <div class="field-hint muted">默认保留示例岗位；仅在需要只展示真实数据时勾选。</div>
      </div>

      <p v-if="syncResult" class="muted">{{ syncSummary(syncResult) }}</p>

      <div v-if="syncRuns.length" class="field">
        <label class="label">最近同步记录</label>
        <ul class="plain-list">
          <li v-for="run in syncRuns" :key="run.id">
            {{ run.source }} · {{ run.status }} · 新增 {{ run.inserted }} / 更新 {{ run.updated }} · {{ run.started_at }}
          </li>
        </ul>
      </div>
    </div>
    <template #footer>
      <button type="button" class="btn btn-secondary" @click="syncOpen = false">关闭</button>
      <button type="button" class="btn btn-primary" :disabled="syncBusy" @click="runSync">
        {{ syncBusy ? "同步中…" : "开始同步" }}
      </button>
    </template>
  </AdminModal>
</template>
