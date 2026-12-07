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

<style scoped>
/* 移动端：收敛留白，长路径可换行，主按钮全宽且高度不小于 44px */
@media (max-width: 640px) {
  .error-state {
    padding: 24px 16px;
  }

  .error-title {
    font-size: clamp(22px, 7vw, 28px);
  }

  .error-state p {
    overflow-wrap: anywhere;
  }

  .error-state .actions .btn {
    width: 100%;
    min-height: 44px;
  }
}
</style>
