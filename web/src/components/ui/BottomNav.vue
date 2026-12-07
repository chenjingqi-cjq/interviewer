<script setup>
/**
 * 移动端底部主导航：只放四个一级入口，流程页（答题/报告/准备）不显示。
 * 桌面端由 AppHeader 承担导航，这里在 ≥1025px 隐藏。
 */
import { computed } from "vue";
import { useRoute } from "vue-router";

const route = useRoute();

const ITEMS = [
  { key: "home", label: "首页", to: "/home", match: ["/home"] },
  { key: "jobs", label: "岗位", to: "/jobs", match: ["/jobs"] },
  { key: "growth", label: "成长", to: "/growth", match: ["/growth"] },
  { key: "profile", label: "我的", to: "/profile", match: ["/profile"] },
];

const activeKey = computed(() => {
  const path = route.path || "";
  const hit = ITEMS.find((item) =>
    item.match.some((prefix) => path === prefix || path.startsWith(`${prefix}/`)),
  );
  return hit ? hit.key : "";
});
</script>

<template>
  <nav class="bottom-nav" aria-label="底部导航">
    <RouterLink
      v-for="item in ITEMS"
      :key="item.key"
      class="bottom-nav-item"
      :class="{ active: activeKey === item.key }"
      :to="item.to"
      :aria-current="activeKey === item.key ? 'page' : undefined"
    >
      <svg
        v-if="item.key === 'home'"
        viewBox="0 0 24 24"
        width="20"
        height="20"
        fill="none"
        stroke="currentColor"
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <path d="M4 10.5 12 4l8 6.5" />
        <path d="M6.5 9.5V20h11V9.5" />
        <path d="M10 20v-5h4v5" />
      </svg>
      <svg
        v-else-if="item.key === 'jobs'"
        viewBox="0 0 24 24"
        width="20"
        height="20"
        fill="none"
        stroke="currentColor"
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <rect x="3.5" y="7" width="17" height="13" rx="2.5" />
        <path d="M9 7V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V7" />
        <path d="M3.5 12h17" />
      </svg>
      <svg
        v-else-if="item.key === 'growth'"
        viewBox="0 0 24 24"
        width="20"
        height="20"
        fill="none"
        stroke="currentColor"
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <path d="M4 20V4" />
        <path d="M4 20h16" />
        <path d="m7 15 3.5-4 3 2.5L19 7" />
      </svg>
      <svg
        v-else
        viewBox="0 0 24 24"
        width="20"
        height="20"
        fill="none"
        stroke="currentColor"
        stroke-width="1.6"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <circle cx="12" cy="8" r="3.5" />
        <path d="M5 20c.8-3.6 3.4-5.5 7-5.5s6.2 1.9 7 5.5" />
      </svg>
      <span>{{ item.label }}</span>
    </RouterLink>
  </nav>
</template>

<style scoped>
.bottom-nav {
  position: fixed;
  right: 0;
  bottom: 0;
  left: 0;
  z-index: 60;
  display: none;
  height: calc(64px + env(safe-area-inset-bottom, 0px));
  padding: 6px 8px calc(6px + env(safe-area-inset-bottom, 0px));
  border-top: 1px solid var(--border, rgba(227, 221, 210, 0.9));
  background: color-mix(in srgb, var(--bg, #f5f0e4) 92%, transparent);
  backdrop-filter: blur(14px);
  box-sizing: border-box;
}

.bottom-nav-item {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  min-width: 44px;
  min-height: 44px;
  border-radius: 12px;
  color: var(--text-muted, #7a7368);
  font-size: 11px;
  line-height: 1;
  text-decoration: none;
  transition: color 0.15s ease, background 0.15s ease;
}

.bottom-nav-item:hover {
  text-decoration: none;
}

.bottom-nav-item.active {
  color: var(--text, #1d1d1f);
  background: var(--primary-soft, rgba(17, 19, 22, 0.05));
}

.bottom-nav-item.active svg {
  stroke: var(--accent, #a4342a);
}

@media (max-width: 1024px) {
  .bottom-nav {
    display: flex;
  }
}
</style>
