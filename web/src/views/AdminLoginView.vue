<script setup>
import { computed, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useAuthStore } from "@/stores/auth.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import ProductLogo from "@/components/ProductLogo.vue";

// 后台独立入口：与用户端登录页完全分开，避免两端共用同一表单与地址。
const ERROR_MESSAGES = {
  INVALID_CREDENTIALS: "账号或密码不正确",
  UNAUTHORIZED: "登录已失效，请重新登录",
  TERMS_REQUIRED: "请先在用户端完成协议确认",
};

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();

const username = ref("");
const password = ref("");
const showPassword = ref(false);
const busy = ref(false);
const notice = ref({ tone: "info", message: "" });

const submitLabel = computed(() => (busy.value ? "登录中…" : "进入运营后台"));

function show(tone, message) {
  notice.value = { tone, message };
}

function messageOf(error, fallback = "登录失败，请稍后重试") {
  if (!error) return fallback;
  return ERROR_MESSAGES[error.code] || error.message || fallback;
}

async function submit() {
  if (busy.value) return;
  const account = username.value.trim();
  if (!account || !password.value) {
    show("error", "请输入管理员账号与密码");
    return;
  }
  busy.value = true;
  notice.value = { tone: "info", message: "" };
  try {
    const data = await auth.login({ username: account, password: password.value, agree_terms: true });
    if (!data || !data.token) throw new Error("登录响应缺少令牌，请稍后重试");
    if (!auth.hasAdminAccess) {
      await auth.logout().catch(() => {});
      show("error", "该账号没有后台权限，请使用管理员账号登录");
      return;
    }
    const next = typeof route.query.next === "string" && route.query.next.startsWith("/admin")
      ? route.query.next
      : "/admin";
    router.replace(next);
  } catch (error) {
    show("error", messageOf(error));
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div class="admin-login-page">
    <div class="admin-login-card">
      <div class="admin-login-brand">
        <ProductLogo :size="44" />
        <div>
          <strong>AI 求职面试官</strong>
          <small>运营后台</small>
        </div>
      </div>

      <h1 class="admin-login-title">后台登录</h1>
      <p class="admin-login-desc">仅限运营人员使用，账号需具备后台权限。</p>

      <AlertBox :tone="notice.tone" :message="notice.message" />

      <form class="admin-login-form" novalidate @submit.prevent="submit">
        <div class="field">
          <label class="label" for="admin-username">管理员账号</label>
          <input
            id="admin-username"
            v-model.trim="username"
            type="text"
            autocomplete="username"
            maxlength="20"
            placeholder="请输入管理员账号"
          >
        </div>
        <div class="field">
          <label class="label" for="admin-password">密码</label>
          <div class="password-wrap">
            <input
              id="admin-password"
              v-model="password"
              :type="showPassword ? 'text' : 'password'"
              autocomplete="current-password"
              maxlength="32"
              placeholder="请输入密码"
            >
            <button
              class="password-toggle"
              type="button"
              :aria-label="showPassword ? '隐藏密码' : '显示密码'"
              :aria-pressed="showPassword ? 'true' : 'false'"
              @click="showPassword = !showPassword"
            >
              {{ showPassword ? "隐藏" : "显示" }}
            </button>
          </div>
        </div>
        <button class="btn btn-primary admin-login-submit" type="submit" :disabled="busy">
          {{ submitLabel }}
        </button>
      </form>

      <div class="admin-login-foot">
        <a class="link-btn" href="#/home">返回用户端首页</a>
        <span class="admin-login-tip">用户账号请从用户端登录</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.admin-login-page {
  position: fixed;
  inset: 0;
  z-index: 60;
  overflow-y: auto;
  display: grid;
  place-items: center;
  padding: 24px 16px;
  background: radial-gradient(circle at 18% 12%, #1b2a4a 0%, #0d1526 46%, #070b14 100%);
  color: #e8eefc;
}

.admin-login-card {
  width: min(420px, 100%);
  padding: 28px 26px 22px;
  border-radius: 18px;
  border: 1px solid rgba(130, 170, 255, 0.22);
  background: rgba(13, 22, 40, 0.92);
  box-shadow: 0 24px 60px rgba(3, 8, 20, 0.55);
}

.admin-login-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
}

.admin-login-brand strong {
  display: block;
  font-size: 16px;
  letter-spacing: 0.4px;
}

.admin-login-brand small {
  display: inline-block;
  margin-top: 2px;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid rgba(130, 170, 255, 0.35);
  color: #9db8e8;
  font-size: 12px;
}

.admin-login-title {
  margin: 0 0 6px;
  font-size: 24px;
  line-height: 1.25;
}

.admin-login-desc {
  margin: 0 0 16px;
  color: #93a4c4;
  font-size: 13px;
}

.admin-login-form {
  display: grid;
  gap: 14px;
}

.admin-login-form .label {
  display: block;
  margin-bottom: 6px;
  color: #a8b8d8;
  font-size: 12px;
  letter-spacing: 0.02em;
}

.admin-login-form input {
  width: 100%;
  height: 40px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid rgba(150, 178, 235, 0.35);
  background: #ffffff;
  color: #1d2433;
  font-size: 14px;
}

.admin-login-form input:focus {
  outline: 2px solid rgba(150, 178, 235, 0.55);
  outline-offset: 1px;
}

.admin-login-form .password-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
}

.admin-login-form .password-wrap input {
  flex: 1 1 auto;
  min-width: 0;
}

.admin-login-form .password-toggle {
  flex: 0 0 auto;
  height: 40px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid rgba(150, 178, 235, 0.35);
  background: transparent;
  color: #a8b8d8;
  font-size: 12px;
  cursor: pointer;
}

.admin-login-form .password-toggle:hover {
  border-color: rgba(180, 205, 255, 0.6);
  color: #d7e3fa;
}

.admin-login-submit {
  width: 100%;
  margin-top: 4px;
}

.admin-login-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid rgba(130, 170, 255, 0.16);
  font-size: 12px;
}

.admin-login-tip {
  color: #7f90b0;
}

.admin-login-foot .link-btn {
  padding: 0;
  color: #9db8e8;
  background: none;
  border: 0;
  font-size: 12px;
  cursor: pointer;
}

.admin-login-foot .link-btn:hover {
  color: #d7e3fa;
  text-decoration: underline;
}
</style>
