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
