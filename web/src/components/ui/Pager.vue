<script setup>
import { computed } from "vue";

const props = defineProps({
  page: { type: Number, default: 1 },
  total: { type: Number, default: 0 },
  totalPages: { type: Number, default: 1 },
});
const emit = defineEmits(["update:page"]);

const pages = computed(() => Math.max(1, props.totalPages));

function go(target) {
  if (target < 1 || target > pages.value || target === props.page) {
    return;
  }
  emit("update:page", target);
}
</script>

<template>
  <div class="pager">
    <span class="pager-info">第 {{ page }} / {{ pages }} 页 · 共 {{ total }} 条</span>
    <div class="actions">
      <button class="btn btn-secondary btn-small" type="button" :disabled="page <= 1" @click="go(page - 1)">
        上一页
      </button>
      <button
        class="btn btn-secondary btn-small"
        type="button"
        :disabled="page >= pages"
        @click="go(page + 1)"
      >
        下一页
      </button>
    </div>
  </div>
</template>
