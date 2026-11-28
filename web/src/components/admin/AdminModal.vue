<script setup>
import { onBeforeUnmount, watch } from "vue";

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: "" },
  width: { type: String, default: "" },
});

const emit = defineEmits(["update:modelValue", "close"]);

function close() {
  emit("update:modelValue", false);
  emit("close");
}

function onOverlayClick(event) {
  if (event.target === event.currentTarget) close();
}

function onKeydown(event) {
  if (event.key === "Escape") close();
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      document.addEventListener("keydown", onKeydown);
      document.body.style.overflow = "hidden";
    } else {
      document.removeEventListener("keydown", onKeydown);
      document.body.style.overflow = "";
    }
  },
);

onBeforeUnmount(() => {
  document.removeEventListener("keydown", onKeydown);
  document.body.style.overflow = "";
});
</script>

<template>
  <div v-if="modelValue" class="admin-modal-overlay" @click="onOverlayClick">
    <div
      class="admin-modal"
      role="dialog"
      aria-modal="true"
      :style="width ? { width } : undefined"
      @click.stop
    >
      <div class="admin-modal-head">
        <h3 class="admin-modal-title">{{ title }}</h3>
        <button type="button" class="btn btn-text" aria-label="关闭" @click="close">×</button>
      </div>
      <div class="admin-modal-body">
        <slot />
      </div>
      <div v-if="$slots.footer" class="admin-modal-actions">
        <slot name="footer" />
      </div>
    </div>
  </div>
</template>
