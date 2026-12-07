<script setup>
/**
 * 移动端底部弹层：用于「看文字」「筛选」「本题反馈」等二级内容。
 * 只负责呈现与关闭，不承载业务状态。
 */
import { nextTick, onBeforeUnmount, ref, watch } from "vue";

const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: "" },
  closeOnOverlay: { type: Boolean, default: true },
});
const emit = defineEmits(["close"]);

const panelRef = ref(null);
let previousOverflow = "";

function close() {
  emit("close");
}

function onOverlay() {
  if (props.closeOnOverlay) close();
}

function onKeydown(event) {
  if (event.key === "Escape" && props.open) {
    event.stopPropagation();
    close();
  }
}

watch(
  () => props.open,
  async (value) => {
    if (typeof document === "undefined") return;
    if (value) {
      previousOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
      document.addEventListener("keydown", onKeydown);
      await nextTick();
      panelRef.value?.focus?.();
    } else {
      document.body.style.overflow = previousOverflow || "";
      document.removeEventListener("keydown", onKeydown);
    }
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  if (typeof document !== "undefined") {
    document.body.style.overflow = previousOverflow || "";
    document.removeEventListener("keydown", onKeydown);
  }
});
</script>

<template>
  <Teleport to="body">
    <Transition name="sheet">
      <div v-if="open" class="sheet-layer" role="presentation" @click.self="onOverlay">
        <section
          ref="panelRef"
          class="sheet-panel"
          role="dialog"
          aria-modal="true"
          :aria-label="title || '更多内容'"
          tabindex="-1"
        >
          <header class="sheet-head">
            <h2 class="sheet-title">{{ title }}</h2>
            <button type="button" class="sheet-close" aria-label="关闭" @click="close">关闭</button>
          </header>
          <div class="sheet-body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="sheet-foot">
            <slot name="footer" />
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.sheet-layer {
  position: fixed;
  inset: 0;
  z-index: 90;
  display: flex;
  align-items: flex-end;
  background: rgba(12, 18, 21, 0.42);
  backdrop-filter: blur(2px);
}

.sheet-panel {
  width: 100%;
  max-height: 82vh;
  display: flex;
  flex-direction: column;
  padding: 0 18px calc(14px + env(safe-area-inset-bottom, 0px));
  border-radius: 22px 22px 0 0;
  background: var(--surface, #fbf7ee);
  color: var(--text, #1d1d1f);
  box-shadow: 0 -18px 50px rgba(12, 18, 21, 0.18);
  outline: none;
}

.sheet-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 0 10px;
  border-bottom: 1px solid var(--border, #e3ddd2);
}

.sheet-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.sheet-close {
  min-height: 36px;
  padding: 0 10px;
  border: 0;
  border-radius: 999px;
  background: var(--primary-soft, rgba(17, 19, 22, 0.06));
  color: var(--text-soft, #4a463f);
  font-size: 12px;
  cursor: pointer;
}

.sheet-body {
  flex: 1;
  overflow-y: auto;
  padding: 14px 0;
  -webkit-overflow-scrolling: touch;
}

.sheet-foot {
  padding-top: 12px;
  border-top: 1px solid var(--border, #e3ddd2);
}

.sheet-enter-active,
.sheet-leave-active {
  transition: opacity 0.2s ease;
}

.sheet-enter-active .sheet-panel,
.sheet-leave-active .sheet-panel {
  transition: transform 0.24s cubic-bezier(0.22, 0.61, 0.36, 1);
}

.sheet-enter-from,
.sheet-leave-to {
  opacity: 0;
}

.sheet-enter-from .sheet-panel,
.sheet-leave-to .sheet-panel {
  transform: translateY(24px);
}

@media (min-width: 1025px) {
  .sheet-layer {
    align-items: center;
    justify-content: center;
    padding: 24px;
  }

  .sheet-panel {
    max-width: 520px;
    max-height: 78vh;
    border-radius: 20px;
    padding-bottom: 18px;
  }
}
</style>
