import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";
import router from "./router/index.js";
import { initI18n } from "./i18n/index.js";
import { listenSubscriptionRotation } from "./utils/push.js";
import { initKeyboardInset } from "./composables/keyboard.js";
import "./styles/global.css";
import "./styles/rehearsal.css";

const app = createApp(App);
// pinia 必须先装：路由守卫里要用 auth store。
app.use(createPinia());
app.use(router);
app.mount("#app");
// 挂载后再启动中文/英文 DOM 翻译，保证页面节点已存在。
initI18n();
// 监听推送订阅轮换，及时把新订阅同步给服务端。
listenSubscriptionRotation();
// 软键盘避让：把 visualViewport 被遮挡的高度写成 --kb-inset。
initKeyboardInset();

// 窗口最小化或被切走时暂停整页动画：省电，也让恢复窗口时少一次大范围重绘。
// 用 blur/focus 覆盖"切到别的应用"，用 visibilitychange 覆盖"最小化/切标签"。
let pageBlurred = false;
function syncPageHidden() {
  document.documentElement.classList.toggle(
    "is-page-hidden",
    document.hidden || pageBlurred,
  );
}
document.addEventListener("visibilitychange", syncPageHidden);
window.addEventListener("blur", () => {
  pageBlurred = true;
  syncPageHidden();
});
window.addEventListener("focus", () => {
  pageBlurred = false;
  syncPageHidden();
});
syncPageHidden();

