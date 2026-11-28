<script setup>
const props = defineProps({
  message: { type: String, default: "" },
  title: { type: String, default: "页面加载失败" },
});
</script>

<template>
  <section class="page">
    <div class="alert alert-error" role="alert">{{ title }}：{{ message || "未知错误" }}</div>
    <div class="actions">
      <RouterLink class="btn btn-primary" to="/upload">返回上传页</RouterLink>
      <RouterLink class="btn btn-secondary" to="/history">返回历史记录</RouterLink>
      <slot />
    </div>
  </section>
</template>
