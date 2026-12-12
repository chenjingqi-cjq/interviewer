<script setup>
import { computed, defineAsyncComponent, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useAuthStore } from "@/stores/auth.js";

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();

// 每个模块对应一个 RBAC 权限码，用于按角色隐藏无权访问的菜单。
const NAV_GROUPS = [
  {
    title: "概览",
    items: [{ key: "dashboard", label: "数据看板", perm: "dashboard" }],
  },
  {
    title: "用户与内容",
    items: [
      { key: "users", label: "用户管理", perm: "users" },
      { key: "interviews", label: "面试记录", perm: "interviews" },
      { key: "resumes", label: "简历管理", perm: "resumes" },
      { key: "feedback", label: "用户反馈", perm: "feedback" },
      { key: "moderation", label: "内容审核", perm: "moderation" },
      { key: "announcements", label: "公告通知", perm: "announcements" },
    ],
  },
  {
    title: "题库与知识",
    items: [
      { key: "positions", label: "题库分类", perm: "positions" },
      { key: "questions", label: "面试题目", perm: "questions" },
      { key: "knowledge", label: "知识库", perm: "knowledge" },
      { key: "templates", label: "面试模板", perm: "templates" },
      { key: "scoring", label: "评分规则", perm: "scoring" },
      { key: "dimensions", label: "能力维度", perm: "dimensions" },
      { key: "capmodels", label: "能力模型", perm: "capmodels" },
    ],
  },
  {
    title: "数据分析",
    items: [{ key: "funnel", label: "转化漏斗", perm: "funnel" }],
  },
  {
    title: "系统与安全",
    items: [
      { key: "audit", label: "审计日志", perm: "audit" },
      { key: "ops", label: "系统运维", perm: "ops" },
      { key: "settings", label: "系统设置", perm: "settings" },
      { key: "dicts", label: "数据字典", perm: "dicts" },
      { key: "jobs", label: "定时任务", perm: "jobs" },
      { key: "ailogs", label: "AI 日志", perm: "ailogs" },
      { key: "rbac", label: "角色权限", perm: "rbac" },
    ],
  },
];

const ALL_TABS = NAV_GROUPS.flatMap((group) => group.items);
const TAB_KEYS = new Set(ALL_TABS.map((t) => t.key));

function canAccess(perm) {
  if (!auth.user) return false;
  if (auth.user.role === "admin") return true;
  const perms = Array.isArray(auth.user.permissions) ? auth.user.permissions : [];
  if (perms.includes("*")) return true;
  return (
    perms.includes(perm) ||
    perms.includes(`${perm}:view`) ||
    perms.includes(`${perm}:edit`) ||
    perms.includes(`${perm}:*`)
  );
}

// 过滤掉无权限的菜单，空分组不显示。
const visibleGroups = computed(() =>
  NAV_GROUPS.map((group) => ({
    title: group.title,
    items: group.items.filter((item) => canAccess(item.perm)),
  })).filter((group) => group.items.length),
);

const visibleTabs = computed(() => visibleGroups.value.flatMap((group) => group.items));

const activeTab = computed(() => {
  const tab = route.params.tab;
  if (TAB_KEYS.has(tab) && canAccess(ALL_TABS.find((t) => t.key === tab).perm)) {
    return tab;
  }
  return visibleTabs.value.length ? visibleTabs.value[0].key : "";
});

const SECTIONS = {
  dashboard: defineAsyncComponent(() => import("@/components/admin/AdminDashboard.vue")),
  users: defineAsyncComponent(() => import("@/components/admin/AdminUsers.vue")),
  interviews: defineAsyncComponent(() => import("@/components/admin/AdminInterviews.vue")),
  resumes: defineAsyncComponent(() => import("@/components/admin/AdminResumes.vue")),
  positions: defineAsyncComponent(() => import("@/components/admin/AdminPositions.vue")),
  questions: defineAsyncComponent(() => import("@/components/admin/AdminQuestions.vue")),
  knowledge: defineAsyncComponent(() => import("@/components/admin/AdminKnowledge.vue")),
  templates: defineAsyncComponent(() => import("@/components/admin/AdminTemplates.vue")),
  scoring: defineAsyncComponent(() => import("@/components/admin/AdminScoring.vue")),
  moderation: defineAsyncComponent(() => import("@/components/admin/AdminModeration.vue")),
  feedback: defineAsyncComponent(() => import("@/components/admin/AdminFeedback.vue")),
  announcements: defineAsyncComponent(() => import("@/components/admin/AdminAnnouncements.vue")),
  funnel: defineAsyncComponent(() => import("@/components/admin/AdminFunnel.vue")),
  audit: defineAsyncComponent(() => import("@/components/admin/AdminAudit.vue")),
  ops: defineAsyncComponent(() => import("@/components/admin/AdminOps.vue")),
  dimensions: defineAsyncComponent(() => import("@/components/admin/AdminDimensions.vue")),
  capmodels: defineAsyncComponent(() => import("@/components/admin/AdminCapModels.vue")),
  settings: defineAsyncComponent(() => import("@/components/admin/AdminSettings.vue")),
  dicts: defineAsyncComponent(() => import("@/components/admin/AdminDicts.vue")),
  jobs: defineAsyncComponent(() => import("@/components/admin/AdminJobs.vue")),
  ailogs: defineAsyncComponent(() => import("@/components/admin/AdminAiLogs.vue")),
  rbac: defineAsyncComponent(() => import("@/components/admin/AdminRbac.vue")),
};

// 竞争力增强卡片：数据看板追加健康度与质量评测，面试题目追加被标记题目聚合。
const AdminHealth = defineAsyncComponent(() => import("@/components/admin/AdminHealth.vue"));
const AdminQuality = defineAsyncComponent(() => import("@/components/admin/AdminQuality.vue"));
const AdminQuestionFeedback = defineAsyncComponent(() => import("@/components/admin/AdminQuestionFeedback.vue"));

function selectTab(key) {
  if (!key || key === activeTab.value) return;
  router.replace({ name: "admin", params: { tab: key } });
}

// 无权访问的 tab（含手输 URL）重定向到首个可见模块。
watch(
  activeTab,
  (tab) => {
    if (tab && route.params.tab !== tab) {
      router.replace({ name: "admin", params: { tab } });
    }
  },
  { immediate: true },
);

function onMobileChange(event) {
  selectTab(event.target.value);
}
</script>

<template>
  <div class="page admin-page">
    <header class="page-head">
      <h1 class="page-title">运营后台</h1>
      <p class="page-desc">用户与内容管理、题库运营、数据分析与系统安全。</p>
    </header>

    <template v-if="auth.hasAdminAccess">
      <div v-if="!visibleTabs.length" class="card">
        <h2 style="margin: 0 0 8px">暂无可用模块</h2>
        <p class="muted" style="margin: 0 0 16px">当前账号未被分配任何运营后台模块权限。</p>
        <button type="button" class="btn btn-primary" @click="router.push('/')">返回首页</button>
      </div>

      <div v-else class="admin-shell">
        <aside class="admin-side">
          <nav class="admin-side-nav" aria-label="运营后台导航">
            <div v-for="group in visibleGroups" :key="group.title" class="admin-nav-group">
              <p class="admin-nav-title">{{ group.title }}</p>
              <button
                v-for="item in group.items"
                :key="item.key"
                type="button"
                class="admin-nav-btn"
                :class="{ active: activeTab === item.key }"
                @click="selectTab(item.key)"
              >
                {{ item.label }}
              </button>
            </div>
          </nav>

          <label class="admin-mobile-nav">
            <span class="muted">当前模块</span>
            <select :value="activeTab" @change="onMobileChange">
              <optgroup v-for="group in visibleGroups" :key="group.title" :label="group.title">
                <option v-for="item in group.items" :key="item.key" :value="item.key">
                  {{ item.label }}
                </option>
              </optgroup>
            </select>
          </label>
        </aside>

        <div class="admin-tab-panel admin-content">
          <component :is="SECTIONS[activeTab]" :key="activeTab" />

          <template v-if="activeTab === 'dashboard'">
            <AdminHealth />
            <AdminQuality />
          </template>
          <AdminQuestionFeedback v-if="activeTab === 'questions'" />
        </div>
      </div>
    </template>

    <div v-else class="card">
      <h2 style="margin: 0 0 8px">无权限访问运营后台</h2>
      <p class="muted" style="margin: 0 0 16px">
        当前账号没有运营后台权限，请联系管理员开通。
      </p>
      <button type="button" class="btn btn-primary" @click="router.push('/')">返回首页</button>
    </div>
  </div>
</template>

<style scoped>
.admin-shell {
  display: grid;
  grid-template-columns: 208px minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}

.admin-side {
  position: sticky;
  top: 84px;
}

.admin-side-nav {
  display: flex;
  flex-direction: column;
  gap: 14px;
  /* 目录独立滚动：内容再长也不会把侧栏顶出视口。 */
  max-height: calc(100vh / var(--ui-zoom, 1) - 100px);
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
}

.admin-nav-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.admin-nav-title {
  margin: 4px 0 2px;
  padding-left: 10px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--text-soft);
}

.admin-nav-btn {
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: var(--text-soft);
  font-size: 14px;
  font-weight: 600;
  text-align: left;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}

.admin-nav-btn:hover {
  background: var(--surface-soft);
}

/* 选中态用主色实底，和全站「主色只出现在主操作与选中项」的规则一致 */
.admin-nav-btn.active {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--on-accent);
}

.admin-content {
  min-width: 0;
}

.admin-mobile-nav {
  display: none;
  flex-direction: column;
  gap: 6px;
}

.admin-mobile-nav select {
  width: 100%;
}

@media (max-width: 900px) {
  .admin-shell {
    grid-template-columns: minmax(0, 1fr);
  }

  .admin-side {
    position: static;
  }

  .admin-side-nav {
    display: none;
  }

  .admin-mobile-nav {
    display: flex;
  }
}

@media (prefers-reduced-motion: reduce) {
  .admin-nav-btn {
    transition: none;
  }
}
</style>
