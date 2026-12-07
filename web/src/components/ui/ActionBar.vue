<script setup>
/**
 * 移动端底部主操作条：流程页（开始/准备/答题/报告）用它固定主按钮，
 * 避免用户滚到页面底部才能继续。桌面端保持普通文档流。
 */
</script>

<template>
  <div class="action-bar">
    <div class="action-bar-inner">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.action-bar {
  position: fixed;
  right: 0;
  bottom: 0;
  left: 0;
  z-index: 55;
  padding: 10px 16px calc(10px + env(safe-area-inset-bottom, 0px));
  border-top: 1px solid var(--border, #e3ddd2);
  background: color-mix(in srgb, var(--bg, #f5f0e4) 94%, transparent);
  backdrop-filter: blur(14px);
}

.action-bar-inner {
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: var(--wrap, 1200px);
  margin: 0 auto;
}

.action-bar-inner :deep(.btn),
.action-bar-inner :deep(button),
.action-bar-inner :deep(a) {
  min-height: 46px;
}

.action-bar-inner :deep(.btn-primary),
.action-bar-inner :deep(.btn-signal) {
  flex: 1;
}

@media (min-width: 641px) {
  .action-bar {
    position: static;
    padding: 0;
    border: 0;
    background: none;
    backdrop-filter: none;
  }

  .action-bar-inner {
    justify-content: flex-start;
  }

  .action-bar-inner :deep(.btn-primary),
  .action-bar-inner :deep(.btn-signal) {
    flex: 0 0 auto;
  }
}
</style>
