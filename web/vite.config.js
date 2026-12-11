import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// base 用相对路径，构建产物既能挂在 /v2/（迁移期与原生页面并存），
// 也能在切换完成后直接挂在根路径 /，不需要改配置重新构建。
export default defineConfig({
  base: "./",
  plugins: [vue()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    chunkSizeWarningLimit: 1200,
    sourcemap: false,
    rollupOptions: {
      output: {
        // 框架依赖单独成包：业务代码改动不会让 vendor 缓存整体失效。
        manualChunks: {
          vendor: ["vue", "vue-router", "pinia", "axios"],
        },
      },
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      // ws: true 让 /api/voice/ws 的 WebSocket 升级请求也转发到后端。
      "/api": { target: "http://127.0.0.1:8010", changeOrigin: true, ws: true },
      "/uploads": { target: "http://127.0.0.1:8010", changeOrigin: true },
    },
  },
});
