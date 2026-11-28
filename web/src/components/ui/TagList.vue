<script setup>
import { computed } from "vue";

const props = defineProps({
  items: { type: Array, default: () => [] },
  tone: { type: String, default: "neutral" },
  emptyText: { type: String, default: "暂无" },
});

const list = computed(() =>
  (Array.isArray(props.items) ? props.items : []).filter(Boolean).map((item) => {
    if (item && typeof item === "object") {
      return { text: String(item.text ?? item.label ?? ""), tone: item.tone || props.tone };
    }
    return { text: String(item), tone: props.tone };
  })
);
</script>

<template>
  <span class="tag-list">
    <template v-if="list.length">
      <span v-for="(item, index) in list" :key="`${item.text}-${index}`" class="tag" :class="`tag-${item.tone}`">
        {{ item.text }}
      </span>
    </template>
    <span v-else class="muted">{{ emptyText }}</span>
  </span>
</template>
