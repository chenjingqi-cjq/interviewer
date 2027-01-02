<script setup>
import { onBeforeUnmount, onMounted, ref } from "vue";

defineProps({
  aboveBottomNav: { type: Boolean, default: false },
});

/* 页面滚动超过一屏后浮现，一键平滑回到顶部。 */
const SHOW_AFTER = 480;

const visible = ref(false);
const reduceMotion = ref(false);
let media = null;

function onScroll() {
  visible.value = window.scrollY > SHOW_AFTER;
}

function onMotionChange(event) {
  reduceMotion.value = event.matches;
}

function backToTop() {
  window.scrollTo({ top: 0, behavior: reduceMotion.value ? "auto" : "smooth" });
}

onMounted(() => {
  media = window.matchMedia("(prefers-reduced-motion: reduce)");
  reduceMotion.value = media.matches;
  media.addEventListener("change", onMotionChange);
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
});

onBeforeUnmount(() => {
  window.removeEventListener("scroll", onScroll);
  if (media) {
    media.removeEventListener("change", onMotionChange);
  }
});
</script>

<template>
  <Transition name="to-top">
    <button
      v-if="visible"
      type="button"
      class="to-top"
      :class="{ 'to-top--above-nav': aboveBottomNav }"
      aria-label="返回顶部"
      title="返回顶部"
      @click="backToTop"
    >
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
        <path
          d="M12 19V6M12 6l-6 6M12 6l6 6"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </button>
  </Transition>
</template>

<style scoped>
.to-top {
  position: fixed;
  right: 24px;
  bottom: calc(28px + env(safe-area-inset-bottom, 0px));
  z-index: 45;
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  padding: 0;
  border: 1px solid var(--border-strong);
  border-radius: 50%;
  background: rgba(19, 36, 47, 0.78);
  color: var(--text);
  cursor: pointer;
  box-shadow: var(--shadow-md);
  -webkit-backdrop-filter: blur(10px);
  backdrop-filter: blur(10px);
  transition: transform 0.18s var(--ease), border-color 0.18s var(--ease),
    background 0.18s var(--ease), color 0.18s var(--ease);
}

:root[data-theme="light"] .to-top {
  background: rgba(251, 247, 238, 0.86);
}

.to-top:hover {
  transform: translateY(-2px);
  border-color: var(--text-muted);
  color: var(--signal);
}

.to-top:active {
  transform: translateY(0);
}

.to-top-enter-active,
.to-top-leave-active {
  transition: opacity 0.2s var(--ease), transform 0.2s var(--ease);
}

.to-top-enter-from,
.to-top-leave-to {
  opacity: 0;
  transform: translateY(8px) scale(0.9);
}

@media (max-width: 640px) {
  .to-top {
    right: 14px;
    bottom: calc(18px + env(safe-area-inset-bottom, 0px));
    width: 44px;
    height: 44px;
  }
}

/* 与 BottomNav 同屏时让到导航上方，避免被固定底栏盖住。 */
.to-top--above-nav {
  bottom: calc(78px + env(safe-area-inset-bottom, 0px));
}

@media (prefers-reduced-motion: reduce) {
  .to-top,
  .to-top-enter-active,
  .to-top-leave-active {
    transition: none;
  }
}
</style>
