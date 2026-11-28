# 前端框架化迁移约定（web/）

原生版源码在 `frontend/`（17.9k 行手写 JS + innerHTML 拼接），框架版在 `web/`：
Vite + Vue 3 + Vue Router + Pinia + Axios。页面迁移已完成，Vue 已切为默认前端：

- Vue 默认入口：`http://127.0.0.1:8010/`
- Vue 兼容别名：`http://127.0.0.1:8010/v2/`
- 原生版不再托管到 `/`，`frontend/` 仅保留作行为对照与回滚基准。
- 在 `web/` 执行 `npm.cmd run build` 后，后端直接托管最新 `web/dist`。

`web/public/sw.js` 是迁移清理专用 Service Worker：激活时注销自身并删除 `teae-shell-*` 旧缓存，不缓存 Vue 或 `/api` 响应。`web/index.html` 会在页面加载后触发这次清理。

2026-11-25 验收结果：admin 18 个 tab、prepare/interview/report 全流程、根路径硬刷新均通过，控制台无新增应用错误；完整 API 冒烟脚本位于 `backend/tests/smoke_api.py`。

## 目录

```
web/src/
  main.js                 应用入口（pinia -> router -> mount）
  App.vue                 只渲染 AppShell
  layouts/AppShell.vue    壳：顶栏 / 主区 / 新人引导 / 授权弹窗 / 页脚 + legal gate
  router/index.js         hash 路由，路径与原生版 #/xxx 完全一致
  stores/auth.js          登录态、协议门禁、游客认领
  stores/ui.js            显示偏好、未读数、录像保留期
  stores/consentModal.js  授权弹窗的 Promise 挂起状态
  api/http.js             Axios 传输层：与原生 fetch 封装同签名同错误语义
  api/index.js            152 个接口封装（由 frontend/js/api.js 原样搬运）
  api/token.js            localStorage：token / user / guest_token / consent
  composables/ui.js       useNotice / useBusyFlag / useLatestOnly / useAlive
  composables/pagination.js  usePagination / useViewStorage
  composables/useConsents.js 开始面试前的授权确认
  components/…            AppHeader / AppFooter / LegalGate / OnboardingTour / ConsentModal
  components/ui/…         LoadingBlock / AlertBox / ErrorState / TagList / Pager / AdminPager
  utils/…                 labels / format / storage / recordings(IndexedDB)
  vendor/qrcode.js        二维码 SVG 生成（搬运自原生版）
  styles/global.css       搬运自 frontend/styles.css，类名不改
```

## 写页面时必须遵守

1. **不再拼 HTML 字符串**。用模板 + `v-for` / `v-if`；只有第三方 SVG 片段等才允许 `v-html`。
2. **文案逐字照抄原生版**。提示语、错误消息、隐私与合规文案都是产品与法务口径，不要顺手改写。
3. **接口只从 `@/api/index.js` 引入**，不要在页面里 `fetch`/`axios` 直接调路径。
   错误处理沿用 `error.message`（传输层已把 `{"error":{"code","message"}}` 摊平成中文提示）。
4. **存储键不改**：`teae.auth.*`、`ai-interviewer:*` 与原生版共用，切换前端不会掉登录态、
   丢草稿或丢本地录像索引（IndexedDB `teae-records` 同样是共享的）。
5. **样式类名不改**：`card / btn btn-primary / alert alert-error / badge-* / tag-* / table-*`
   等沿用 `global.css`。需要新样式写在组件 `<style scoped>` 里，别改 global.css。
6. 列表页统一用 `usePagination()` + `<Pager>`；后台表格用 `<AdminPager>`。
   翻页/筛选并发要防「旧回包覆盖新列表」：用 `useLatestOnly()`。
7. 慢动作（导出、重新生成报告、批量筛选等）用 `useBusyFlag()` 做互斥。
8. 异步回调写状态前判断组件是否还在：`useAlive()`；定时器在 `onBeforeUnmount` 清理。
9. 需要共享状态的页面（如准备页 -> 面试页）走 `sessionStorage`（与原生版同一个键），
   不要新增全局可变单例。
10. **不要改共享基础设施文件**（`api/`、`stores/`、`composables/`、`router/`、`layouts/`、
    `components/ui/`）。确实缺能力时，在自己的页面目录里加局部组件，并在交付说明里提出。

## 自检

只构建、不改配置：

```bash
cd D:/TRAE/teae/web && npm run build
```

并行作业时为避免产物互相覆盖，用独立输出目录：

```bash
cd D:/TRAE/teae/web && ./node_modules/.bin/vite build --outDir dist-check-<组名>
```

构建通过后删除自己的 `dist-check-<组名>`。
