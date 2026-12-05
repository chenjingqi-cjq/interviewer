<script setup>
defineProps({
  title: {
    type: String,
    default: "内容由 AI 或规则引擎生成，仅用于练习参考，不构成录用结论。",
  },
});
</script>

<template>
  <span class="aigc-badge" :title="title">AI 生成</span>
</template>

<style scoped>
.aigc-badge {
  display: inline-flex;
  align-items: center;
  margin-left: 8px;
  padding: 1px 7px;
  border: 1px solid var(--cue-line);
  border-radius: 999px;
  color: var(--cue-muted);
  font-family: var(--mono);
  font-size: 10px;
  font-weight: 400;
  letter-spacing: 0.04em;
  vertical-align: middle;
  white-space: nowrap;
}
</style>
