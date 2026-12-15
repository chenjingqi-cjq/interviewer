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

// 顶栏面包屑用的当前模块名。
const activeLabel = computed(() => {
  const hit = ALL_TABS.find((item) => item.key === activeTab.value);
  return hit ? hit.label : "数据看板";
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
  <div class="admin-page admin-console">
    <template v-if="auth.hasAdminAccess">
      <div v-if="!visibleTabs.length" class="card admin-empty">
        <h2 style="margin: 0 0 8px">暂无可用模块</h2>
        <p class="muted" style="margin: 0 0 16px">当前账号未被分配任何运营后台模块权限。</p>
        <button type="button" class="btn btn-primary" @click="router.push('/')">返回首页</button>
      </div>

      <div v-else class="admin-shell">
        <aside class="admin-side">
          <div class="admin-brand">
            <span class="admin-brand-mark" aria-hidden="true">AI</span>
            <span class="admin-brand-text">
              <strong>运营后台</strong>
              <small>Console</small>
            </span>
          </div>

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

        <div class="admin-console-main">
          <header class="admin-topbar">
            <nav class="admin-crumbs" aria-label="位置">
              <span class="admin-crumb-root">运营后台</span>
              <span class="admin-crumb-sep" aria-hidden="true">/</span>
              <span class="admin-crumb-current">{{ activeLabel }}</span>
            </nav>
            <div class="admin-topbar-right">
              <a class="admin-topbar-link" href="#/home">返回用户端</a>
              <span class="admin-topbar-user">{{ auth.user?.nickname || "管理员" }}</span>
            </div>
          </header>

          <div class="admin-tab-panel admin-content">
            <component :is="SECTIONS[activeTab]" :key="activeTab" />

            <template v-if="activeTab === 'dashboard'">
              <AdminHealth />
              <AdminQuality />
            </template>
            <AdminQuestionFeedback v-if="activeTab === 'questions'" />
          </div>
        </div>
      </div>
    </template>

    <div v-else class="card admin-empty">
      <h2 style="margin: 0 0 8px">无权限访问运营后台</h2>
      <p class="muted" style="margin: 0 0 16px">
        当前账号没有运营后台权限，请联系管理员开通。
      </p>
      <button type="button" class="btn btn-primary" @click="router.push('/')">返回首页</button>
    </div>
  </div>
</template>

<style scoped>
/* ================================================================
   运营后台：独立控制台骨架（参考 Arco Pro / TDesign Starter）
   左 224 固定侧栏 + 右上 56 顶栏（面包屑）+ 内容区 24 留白。
   只改布局与控件规格，模块组件、菜单项与所有操作按钮一个不动。
   ================================================================ */

.admin-console {
  min-height: 100vh;
  background: var(--bg);
}

.admin-empty {
  margin: 32px;
}

.admin-shell {
  display: grid;
  grid-template-columns: 224px minmax(0, 1fr);
  min-height: 100vh;
}

/* ---- 侧栏 ---- */
.admin-side {
  position: sticky;
  top: 0;
  display: flex;
  flex-direction: column;
  height: 100vh;
  padding: 0 12px 16px;
  border-right: 1px solid var(--border);
  background: var(--surface);
  box-sizing: border-box;
}

.admin-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 56px;
  padding: 0 8px;
  border-bottom: 1px solid var(--border);
  flex: 0 0 auto;
}

.admin-brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: var(--accent);
  color: var(--on-accent);
  font-size: 12px;
  font-weight: 800;
  letter-spacing: -0.02em;
}

.admin-brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
}

.admin-brand-text strong {
  color: var(--text);
  font-size: 14px;
  font-weight: 700;
}

.admin-brand-text small {
  color: var(--text-muted);
  font-size: 10px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.admin-side-nav {
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: 1 1 auto;
  min-height: 0;
  margin-top: 8px;
  padding-right: 2px;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.admin-nav-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.admin-nav-title {
  margin: 8px 0 2px;
  padding-left: 10px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--text-muted);
}

.admin-nav-btn {
  display: flex;
  align-items: center;
  min-height: 38px;
  padding: 0 10px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--text-soft);
  font-size: 13.5px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}

.admin-nav-btn:hover {
  background: var(--surface-soft);
  color: var(--text);
}

/* 选中态：浅主色底 + 主色字，重量集中在文字而不是整块实底 */
.admin-nav-btn.active {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
  box-shadow: inset 2px 0 0 var(--accent);
}

/* ---- 右区：顶栏 + 内容 ---- */
.admin-console-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.admin-topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 56px;
  padding: 0 24px;
  border-bottom: 1px solid var(--border);
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  backdrop-filter: blur(10px);
}

.admin-crumbs {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 13px;
}

.admin-crumb-root {
  color: var(--text-muted);
}

.admin-crumb-sep {
  color: var(--border-strong);
}

.admin-crumb-current {
  color: var(--text);
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.admin-topbar-right {
  display: flex;
  align-items: center;
  gap: 14px;
  flex: 0 0 auto;
}

.admin-topbar-link {
  color: var(--text-soft);
  font-size: 13px;
  text-decoration: none;
}

.admin-topbar-link:hover {
  color: var(--accent);
}

.admin-topbar-user {
  display: inline-flex;
  align-items: center;
  height: 28px;
  padding: 0 10px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 12.5px;
  font-weight: 600;
}

.admin-content {
  min-width: 0;
  padding: 24px;
}

.admin-mobile-nav {
  display: none;
  flex-direction: column;
  gap: 6px;
}

.admin-mobile-nav select {
  width: 100%;
}

/* ---- 平板与手机：侧栏收成顶部下拉，内容满宽 ---- */
@media (max-width: 900px) {
  .admin-shell {
    grid-template-columns: minmax(0, 1fr);
  }

  .admin-side {
    position: static;
    height: auto;
    padding: 0 16px 12px;
    border-right: 0;
    border-bottom: 1px solid var(--border);
  }

  .admin-brand {
    height: 52px;
    border-bottom: 0;
    padding: 0;
  }

  .admin-side-nav {
    display: none;
  }

  .admin-mobile-nav {
    display: flex;
  }

  .admin-topbar {
    position: static;
    height: auto;
    padding: 10px 16px;
    flex-wrap: wrap;
    gap: 8px;
  }

  .admin-content {
    padding: 16px;
  }
}

/* 手机上：面包屑让位给下拉，统计卡保持两列而不是一张一行 */
@media (max-width: 640px) {
  .admin-crumbs {
    display: none;
  }

  .admin-topbar-right {
    width: 100%;
    justify-content: space-between;
  }

  .admin-content :deep(.admin-stats-grid) {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  .admin-content :deep(.admin-stat-card) {
    padding: 12px 14px;
  }

  .admin-content :deep(.admin-stat-value) {
    font-size: 20px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .admin-nav-btn {
    transition: none;
  }
}
</style>
