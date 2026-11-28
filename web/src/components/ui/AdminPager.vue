<script setup>
import { computed } from "vue";

const props = defineProps({
  page: { type: Number, default: 1 },
  totalPages: { type: Number, default: 1 },
  busy: { type: Boolean, default: false },
});
const emit = defineEmits(["update:page"]);

const pages = computed(() => Math.max(1, props.totalPages));

function go(target) {
  if (props.busy || target < 1 || target > pages.value || target === props.page) {
    return;
  }
  emit("update:page", target);
}
</script>

<template>
  <div class="admin-pagination">
    <button
      class="btn btn-secondary btn-small"
      type="button"
      :disabled="busy || page <= 1"
      @click="go(page - 1)"
    >上一页</button>
    <span class="muted">第 {{ page }} / {{ pages }} 页</span>
    <button
      class="btn btn-secondary btn-small"
      type="button"
      :disabled="busy || page >= pages"
      @click="go(page + 1)"
    >下一页</button>
  </div>
</template>
