<script setup>
import { computed } from "vue";
import { useRoute } from "vue-router";

const route = useRoute();
// 显示原始未匹配路径（hash 路由下 route.path 已是 /xxx 形式）
const missingPath = computed(() => {
  const p = route.path || "/";
  return p.startsWith("#") ? p : `#${p}`;
});
</script>

<template>
  <section class="page">
    <div class="card error-state">
      <h1 class="error-title">页面不存在</h1>
      <p class="muted">没有找到路由 {{ missingPath }}</p>
      <div class="actions">
        <router-link class="btn btn-primary" to="/home">返回首页</router-link>
      </div>
    </div>
  </section>
</template>
