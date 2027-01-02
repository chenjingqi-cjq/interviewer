<script setup>
import { computed, onBeforeUnmount, onMounted, watch } from "vue";
import { useRoute } from "vue-router";
import AppHeader from "@/components/AppHeader.vue";
import AppFooter from "@/components/AppFooter.vue";
import BackToTop from "@/components/BackToTop.vue";
import BottomNav from "@/components/ui/BottomNav.vue";
import ConsentModal from "@/components/ConsentModal.vue";
import LegalGate from "@/components/LegalGate.vue";
import { useAuthStore } from "@/stores/auth.js";
import { useUiStore } from "@/stores/ui.js";

const route = useRoute();
const auth = useAuthStore();
const ui = useUiStore();
const isExamMode = computed(() => route.meta.examMode === true);
const isCandidate = computed(() => route.meta.candidate === true);
// 后台是独立控制台：自带侧栏与顶栏，不再套用户端的头部与内容容器。
const isAdminConsole = computed(() => route.meta.admin === true);
// 登录页与后台独立登录页为独立版式，不展示顶部导航。
const showHeader = computed(
  () =>
    !isExamMode.value &&
    !isAdminConsole.value &&
    route.name !== "login" &&
    route.name !== "adminLogin",
);

// 协议门禁：与原生版一致，业务页在未同意时整页替换为确认卡片，
// 公开页（登录 / 分享 / 法律文件）不受影响。
const showLegalGate = computed(
  () =>
    auth.isLoggedIn &&
    route.meta.public !== true &&
    auth.legal !== null &&
    auth.legal.accepted === false,
);

// 一级页面用底部导航；答题/报告/准备等流程页不显示，避免与主操作条冲突。
const BOTTOM_NAV_NAMES = new Set(["home", "jobs", "jobDetail", "growth", "profile"]);
const showBottomNav = computed(
  () =>
    !isExamMode.value &&
    !showLegalGate.value &&
    !auth.hasAdminAccess &&
    BOTTOM_NAV_NAMES.has(String(route.name || "")),
);

async function bootstrap() {
  ui.initDisplay();
  if (auth.isLoggedIn) {
    auth.refreshMe().catch(() => {
      // 令牌失效时由请求层统一跳转登录页。
    });
  }
  await ui.syncRecordingsRetention();
}

function onLegalRequired() {
  // 业务接口被后端以 TERMS_REQUIRED 拦截（legal 缓存或服务端降级放行时兜底）：
  // 重置协议状态，路由守卫与门禁卡片会重新确认。
  auth.resetLegal();
  auth.ensureLegalAccepted().catch(() => {});
}

onMounted(() => {
  bootstrap();
  window.addEventListener("legal-consent-required", onLegalRequired);
});

onBeforeUnmount(() => {
  window.removeEventListener("legal-consent-required", onLegalRequired);
});

watch(
  () => [auth.isLoggedIn, route.fullPath],
  () => {
    ui.refreshUnreadCount(auth.isLoggedIn);
  },
  { immediate: true },
);
</script>

<template>
  <div
    class="app-shell"
    :class="{
      'exam-mode': isExamMode,
      'candidate-v2': isCandidate,
      'has-bottom-nav': showBottomNav,
      'admin-console-shell': isAdminConsole,
    }"
  >
    <AppHeader v-if="showHeader" :compact="showLegalGate" />

    <main
      id="app-main"
      class="app-main"
      :class="{ container: !isAdminConsole }"
      aria-live="polite"
    >
      <LegalGate v-if="showLegalGate" />
      <RouterView v-else />
    </main>

    <BottomNav v-if="showBottomNav" />
    <ConsentModal />
    <BackToTop
      v-if="!isExamMode && !isAdminConsole && route.name !== 'login' && route.name !== 'adminLogin'"
      :key="route.fullPath"
      :above-bottom-nav="showBottomNav"
    />
    <AppFooter v-if="!isExamMode && !auth.hasAdminAccess && !isCandidate" />
  </div>
</template>

<style scoped>
.app-shell.exam-mode #app-main {
  max-width: none;
}

/* 后台：内容区满宽，留白交给 AdminView 自己的控制台骨架 */
.app-shell.admin-console-shell #app-main {
  max-width: none;
  padding: 0;
}
</style>
