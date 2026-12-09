<script setup>
import pkg from "../../package.json";

const sourceCodeUrl = import.meta.env.VITE_SOURCE_CODE_URL || "";
const version = pkg.version || "";
</script>

<template>
  <footer class="app-footer">
    <div class="container footer-inner">
      <div class="footer-brand">
        <RouterLink class="footer-brand-name" to="/home">AI 求职面试官</RouterLink>
        <p class="footer-tagline">AI 求职面试官 · 把每一次面试，提前练一遍。</p>
      </div>

      <nav class="footer-nav" aria-label="产品">
        <p class="footer-nav-title">产品</p>
        <RouterLink to="/home">首页</RouterLink>
        <RouterLink to="/jobs">岗位库</RouterLink>
        <RouterLink to="/coverage">行业覆盖</RouterLink>
        <RouterLink to="/feedback-wall">反馈墙</RouterLink>
        <RouterLink to="/changelog">迭代日志</RouterLink>
      </nav>

      <nav class="footer-nav" aria-label="支持">
        <p class="footer-nav-title">支持</p>
        <RouterLink to="/home#faq">帮助</RouterLink>
        <RouterLink to="/legal/privacy">隐私</RouterLink>
        <RouterLink to="/legal/terms">条款</RouterLink>
        <a v-if="sourceCodeUrl" :href="sourceCodeUrl" target="_blank" rel="noopener">源码</a>
        <RouterLink to="/report/sample">示例报告</RouterLink>
      </nav>
    </div>

    <div class="container footer-bottom">
      <p>© 2026 AI 求职面试官<span v-if="version"> · v{{ version }}</span></p>
      <p>评分与结论仅用于面试练习参考，不构成真实录用判断。</p>
    </div>
  </footer>
</template>
