<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useAuthStore } from "@/stores/auth.js";
import { useUiStore } from "@/stores/ui.js";
import { localeState, toggleLocale } from "@/i18n/index.js";
import ProductLogo from "@/components/ProductLogo.vue";

defineProps({ compact: { type: Boolean, default: false } });

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const ui = useUiStore();
const isCandidate = computed(() => route.meta.candidate === true);

/* 主导航：用户端只保留练习入口；后台入口已独立到 /admin/login，不再出现在这里。 */
const NAV_ITEMS = computed(() => {
  if (isCandidate.value) {
    const items = [
      { key: "new", label: "怎么练", to: "/start" },
      { key: "jobs", label: "岗位库", to: "/jobs" },
    ];
    // 成长需要历史面试数据，游客不展示入口，避免点进去只剩登录页。
    if (auth.isLoggedIn && !auth.isGuest) {
      items.push({ key: "growth", label: "成长", to: "/growth" });
    }
    items.push({ key: "sample", label: "示例报告", to: "/report/sample" });
    return items;
  }
  const items = [{ key: "new", label: "新建面试", to: "/upload" }];
  if (auth.isLoggedIn) {
    items.push({ key: "history", label: "历史记录", to: "/history" });
    items.push({ key: "growth", label: "成长", to: "/growth" });
    items.push({ key: "wrong", label: "错题本", to: "/wrong-book" });
    items.push({ key: "weekly", label: "本周", to: "/weekly" });
  }
  items.push({ key: "jobs", label: "岗位库", to: "/jobs" });
  items.push({ key: "sample", label: "示例报告", to: "/report/sample" });
  return items;
});

function isNavActive(item) {
  if (item.key === "new") {
    // 上传、准备、答题、简历诊断都属于「新建面试」这条线。
    return ["/upload", "/prepare", "/interview", "/screening", "/diagnosis", "/start"].some(
      (path) => route.path === path || route.path.startsWith(`${path}/`),
    );
  }
  if (item.key === "history") {
    return route.path === "/history";
  }
  if (item.key === "growth") {
    return route.path === "/growth";
  }
  if (item.key === "wrong") {
    return route.path === "/wrong-book";
  }
  if (item.key === "weekly") {
    return route.path === "/weekly";
  }
  if (item.key === "jobs") {
    return route.path === "/jobs" || route.path.startsWith("/jobs/");
  }
  if (item.key === "sample") {
    return route.path === "/report/sample";
  }
  if (item.key === "admin") {
    return route.path === "/admin" || route.path.startsWith("/admin/");
  }
  return false;
}

const menuOpen = ref(false);
const fullscreenLabel = ref(document.fullscreenElement ? "退出全屏" : "全屏");

// 头像配色随用户标识稳定变化，避免所有账号都是同一个色块。
const avatarStyle = computed(() => {
  const key = String(auth.user?.username || auth.user?.nickname || auth.user?.id || "guest");
  let hash = 0;
  for (let i = 0; i < key.length; i += 1) {
    hash = (hash * 31 + key.charCodeAt(i)) % 360;
  }
  return {
    background: `linear-gradient(140deg, hsl(${hash} 74% 64%), hsl(${(hash + 84) % 360} 70% 54%))`,
  };
});

const bellBadge = computed(() => {
  const count = ui.unreadCount;
  if (count <= 0) {
    return "";
  }
  return count > 99 ? "99+" : String(count);
});

// 顶栏快捷深浅切换：auto 视为浅色，点一下就进入深色。
const darkActive = computed(() => ui.display.theme === "dark");

function toggleTheme() {
  ui.saveDisplay({ theme: darkActive.value ? "light" : "dark" });
}

function closeMenu() {
  menuOpen.value = false;
}

function onDocumentClick(event) {
  if (!menuOpen.value) {
    return;
  }
  if (!event.target.closest(".user-menu")) {
    closeMenu();
  }
}

function onFullscreenChange() {
  fullscreenLabel.value = document.fullscreenElement ? "退出全屏" : "全屏";
}

onMounted(() => {
  document.addEventListener("click", onDocumentClick);
  document.addEventListener("fullscreenchange", onFullscreenChange);
});

onBeforeUnmount(() => {
  document.removeEventListener("click", onDocumentClick);
  document.removeEventListener("fullscreenchange", onFullscreenChange);
});

// 路由变化后收起菜单，避免下拉浮层盖住新页面。
watch(() => route.fullPath, closeMenu);

async function handleLogout() {
  closeMenu();
  // 后台退出回后台登录页，用户端退出回用户登录页，两端入口互不串场。
  const wasAdmin = route.path.startsWith("/admin");
  await auth.logout();
  if (wasAdmin) {
    router.push("/admin/login");
    return;
  }
  if (!route.path.startsWith("/login")) {
    router.push("/login");
  }
}

function acceptFontScale(event) {
  ui.saveDisplay({ fontScale: event.target.value });
}

function acceptMode(event) {
  ui.saveDisplay({ mode: event.target.value === "large" ? "large" : "standard" });
}
</script>

<template>
  <header class="app-header">
    <div class="container header-inner">
      <RouterLink class="brand" to="/home">
        <ProductLogo :size="34" />
        <span class="brand-text">
          <strong>AI 求职面试官</strong>
          <small>语音模拟面试</small>
        </span>
      </RouterLink>

      <nav v-if="!compact" class="nav" aria-label="主导航">
        <RouterLink
          v-for="item in NAV_ITEMS"
          :key="item.key"
          class="nav-link"
          :class="{ active: isNavActive(item) }"
          :to="item.to"
        >{{ item.label }}</RouterLink>
      </nav>

      <div class="header-tools">
        <details v-if="!compact" class="tool-menu header-display">
          <summary class="tool-btn tool-menu-trigger" aria-label="显示设置" title="显示设置">
            <svg
              viewBox="0 0 24 24"
              width="16"
              height="16"
              fill="none"
              stroke="currentColor"
              stroke-width="1.5"
              stroke-linecap="round"
              aria-hidden="true"
              focusable="false"
            >
              <path d="M4 7h9M19 7h1M4 17h5M13 17h7" />
              <circle cx="16" cy="7" r="2" />
              <circle cx="10" cy="17" r="2" />
            </svg>
            <span>显示</span>
          </summary>
          <div class="tool-pop">
            <label class="tool-row">
              <span>字号</span>
              <select
                class="tool-select"
                aria-label="字号"
                :value="ui.display.fontScale"
                @change="acceptFontScale($event); $event.currentTarget.closest('details').open = false"
              >
                <option value="normal">标准字</option>
                <option value="large">大字号</option>
                <option value="xlarge">特大字</option>
              </select>
            </label>
            <label class="tool-row">
              <span>主题</span>
              <select
                class="tool-select"
                aria-label="主题"
                :value="ui.display.theme"
                @change="ui.saveDisplay({ theme: $event.target.value }); $event.currentTarget.closest('details').open = false"
              >
                <option value="auto">跟随系统</option>
                <option value="light">浅色</option>
                <option value="dark">深色</option>
              </select>
            </label>
            <label class="tool-row">
              <span>屏幕</span>
              <select
                class="tool-select"
                aria-label="显示模式"
                :value="ui.display.mode"
                @change="acceptMode($event); $event.currentTarget.closest('details').open = false"
              >
                <option value="standard">标准屏</option>
                <option value="large">大屏</option>
              </select>
            </label>
            <div class="tool-row tool-row-split">
              <button
                class="tool-btn"
                type="button"
                :aria-pressed="ui.display.contrast ? 'true' : 'false'"
                @click="ui.saveDisplay({ contrast: !ui.display.contrast })"
              >高对比</button>
              <button
                class="tool-btn"
                type="button"
                :disabled="!ui.canFullscreen"
                :title="ui.canFullscreen ? '' : '当前浏览器不支持全屏模式'"
                @click="ui.toggleFullscreen(); $event.currentTarget.closest('details').open = false"
              >{{ fullscreenLabel }}</button>
            </div>
          </div>
        </details>

        <div class="header-user">
          <button
            class="theme-toggle lang-toggle"
            type="button"
            data-no-i18n
            :aria-label="localeState.locale === 'en' ? '中文 · Switch to Chinese' : 'EN · Switch to English'"
            :title="localeState.locale === 'en' ? 'Switch to Chinese' : 'Switch to English'"
            @click="toggleLocale"
          >{{ localeState.locale === "en" ? "中文" : "EN" }}</button>
          <button
            class="theme-toggle"
            type="button"
            :aria-label="darkActive ? '切换到浅色模式' : '切换到深色模式'"
            :title="darkActive ? '切换到浅色模式' : '切换到深色模式'"
            @click="toggleTheme"
          >
            <svg
              v-if="darkActive"
              viewBox="0 0 24 24"
              width="16"
              height="16"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
              aria-hidden="true"
              focusable="false"
            >
              <circle cx="12" cy="12" r="4" />
              <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
            </svg>
            <svg
              v-else
              viewBox="0 0 24 24"
              width="16"
              height="16"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
              focusable="false"
            >
              <path d="M20.5 14.5A8.5 8.5 0 1 1 9.5 3.5a7 7 0 0 0 11 11z" />
            </svg>
          </button>
          <RouterLink v-if="!auth.isLoggedIn" class="header-login-link" to="/login">登录</RouterLink>
          <RouterLink v-if="!auth.isLoggedIn" class="btn btn-primary btn-header-cta" :to="isCandidate ? '/start' : '/prepare?quick=1'">
            免费练一场
          </RouterLink>
          <template v-else>
            <RouterLink
              v-if="!auth.hasAdminAccess"
              class="header-bell"
              to="/notifications"
              aria-label="消息中心"
              title="消息中心"
            >
              <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
                <path
                  d="M12 3a5 5 0 0 0-5 5v3.4L5.6 14h12.8L17 11.4V8a5 5 0 0 0-5-5z"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.5"
                  stroke-linejoin="round"
                />
                <path
                  d="M9.7 17a2.3 2.3 0 0 0 4.6 0"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.5"
                  stroke-linecap="round"
                />
              </svg>
              <span v-if="bellBadge" class="header-bell-badge">{{ bellBadge }}</span>
              <span v-else class="header-bell-badge hidden"></span>
            </RouterLink>
            <div class="user-menu">
              <button
                class="user-trigger"
                type="button"
                aria-haspopup="menu"
                :aria-expanded="menuOpen ? 'true' : 'false'"
                @click.stop="menuOpen = !menuOpen"
              >
                <span class="user-avatar" :style="avatarStyle" aria-hidden="true">{{ auth.initial }}</span>
                <span class="user-name">{{ auth.displayName }}</span>
                <span class="user-caret" aria-hidden="true">▾</span>
              </button>
              <div class="user-dropdown" :class="{ hidden: !menuOpen }" role="menu">
                <div class="user-dropdown-head">
                  <strong>{{ auth.displayName }}</strong>
                  <span class="muted">
                    {{ (auth.user && auth.user.username) || "" }}{{ auth.isGuest ? " · 游客" : "" }}
                  </span>
                </div>
                <RouterLink
                  v-if="!auth.hasAdminAccess"
                  class="user-dropdown-item"
                  role="menuitem"
                  to="/upload"
                >新建面试</RouterLink>
                <RouterLink
                  v-if="!auth.hasAdminAccess"
                  class="user-dropdown-item"
                  role="menuitem"
                  to="/batches"
                >批量筛选</RouterLink>
                <RouterLink
                  v-if="!auth.hasAdminAccess"
                  class="user-dropdown-item"
                  role="menuitem"
                  to="/history"
                >历史记录</RouterLink>
                <RouterLink
                  v-if="!auth.hasAdminAccess"
                  class="user-dropdown-item"
                  role="menuitem"
                  to="/growth"
                >成长</RouterLink>
                <RouterLink
                  v-if="!auth.hasAdminAccess"
                  class="user-dropdown-item"
                  role="menuitem"
                  to="/profile"
                >个人中心</RouterLink>
                <div class="user-dropdown-sep" role="separator"></div>
                <label class="user-dropdown-item user-dropdown-row">
                  <span>字号</span>
                  <select
                    class="user-dropdown-select"
                    aria-label="字号"
                    :value="ui.display.fontScale"
                    @change="acceptFontScale($event)"
                  >
                    <option value="normal">标准</option>
                    <option value="large">大</option>
                    <option value="xlarge">特大</option>
                  </select>
                </label>
                <button
                  class="user-dropdown-item"
                  role="menuitem"
                  type="button"
                  :disabled="!ui.canFullscreen"
                  @click="ui.toggleFullscreen(); closeMenu()"
                >{{ fullscreenLabel }}</button>
                <button class="user-dropdown-item" role="menuitem" type="button" @click="handleLogout">
                  退出登录
                </button>
              </div>
            </div>
          </template>
        </div>

        <details v-if="!compact" class="mobile-menu">
          <summary class="mobile-menu-btn" aria-label="打开菜单" title="菜单">
            <svg
              viewBox="0 0 24 24"
              width="18"
              height="18"
              fill="none"
              stroke="currentColor"
              stroke-width="1.5"
              stroke-linecap="round"
              aria-hidden="true"
              focusable="false"
            >
              <path d="M4 7h16M4 12h16M4 17h16" />
            </svg>
          </summary>
          <div class="mobile-menu-panel">
            <RouterLink
              v-for="item in NAV_ITEMS"
              :key="item.key"
              :to="item.to"
              @click="$event.currentTarget.closest('details').open = false"
            >{{ item.label }}</RouterLink>
            <RouterLink
              v-if="!auth.isLoggedIn"
              to="/login"
              @click="$event.currentTarget.closest('details').open = false"
            >登录</RouterLink>
          </div>
        </details>
      </div>
    </div>
  </header>
</template>
