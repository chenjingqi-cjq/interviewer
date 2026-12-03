import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";
import router from "./router/index.js";
import "./styles/global.css";
import "./styles/rehearsal.css";

const app = createApp(App);
// pinia 必须先装：路由守卫里要用 auth store。
app.use(createPinia());
app.use(router);
app.mount("#app");
