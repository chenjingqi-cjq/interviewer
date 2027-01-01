<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  exchangeWechatTicket,
  getWechatConfig,
  getWechatOpenUrl,
  loginAsGuest,
  phoneLogin,
  requestPhoneCode,
} from "@/api/index.js";
import { toSvg } from "@/vendor/qrcode.js";
import { useAuthStore } from "@/stores/auth.js";
import { useBusyFlag, useNotice } from "@/composables/ui.js";
import { readJson, removeKey, writeJson } from "@/utils/storage.js";
import { t } from "@/i18n/index.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import ProductLogo from "@/components/ProductLogo.vue";

const ERROR_MESSAGES = {
  USERNAME_TAKEN: "该用户名已被占用",
  INVALID_CREDENTIALS: "用户名或密码不正确",
  USERNAME_INVALID: "用户名需为 3–20 个字符",
  PASSWORD_INVALID: "密码需为 6–32 个字符",
  NICKNAME_INVALID: "昵称长度不符合要求",
  PHONE_INVALID: "请输入正确的手机号",
  INVALID_PHONE: "请输入正确的手机号",
  CODE_INVALID: "验证码不正确或已失效",
  CODE_EXPIRED: "验证码已过期，请重新获取",
  CODE_RATE_LIMITED: "获取过于频繁，请稍后再试",
  GUEST_LIMIT_REACHED: "游客体验次数已用完，请登录后继续",
  GUEST_REGISTER_REQUIRED: "游客体验次数已用完，注册后可继续并保留记录",
  GUEST_IP_LIMIT_REACHED: "本网络今日游客体验次数已达上限，请登录账号继续练习",
  TERMS_REQUIRED: "请先阅读并勾选同意《用户协议》与《隐私政策》",
  UNAUTHORIZED: "登录已失效，请重新登录",
};

function messageOf(error, fallback = "操作失败，请重试") {
  if (!error) return fallback;
  return ERROR_MESSAGES[error.code] || error.message || fallback;
}

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const { notice, show, clear, showError } = useNotice();

const accountBusy = useBusyFlag();
const phoneBusy = useBusyFlag();
const sendBusy = useBusyFlag();
const guestBusy = useBusyFlag();

const tab = ref("account");
const mode = ref("login"); // login | register
const username = ref("");
const password = ref("");
const nickname = ref("");
const phone = ref("");
const code = ref("");
const legalAgree = ref(false);

// 记住账号：仅用户登录端使用，只存用户名，不存密码。
const REMEMBER_ACCOUNT_KEY = "ai-interviewer:remembered-account";
const rememberAccount = ref(false);
const showPassword = ref(false);

function persistRememberedAccount(value) {
  if (rememberAccount.value) {
    writeJson(localStorage, REMEMBER_ACCOUNT_KEY, value);
  } else {
    removeKey(localStorage, REMEMBER_ACCOUNT_KEY);
  }
}

// 取消勾选时立即清掉，避免下次仍然回填。
function onRememberChange() {
  if (!rememberAccount.value) {
    removeKey(localStorage, REMEMBER_ACCOUNT_KEY);
  }
}

const registering = computed(() => mode.value === "register");
const accountSubmitLabel = computed(() => {
  if (accountBusy.busy.value) {
    return registering.value ? "注册中…" : "登录中…";
  }
  return registering.value ? "注册" : "登录";
});
const accountToggleLabel = computed(() =>
  registering.value ? "已有账号？登录" : "还没有账号？注册",
);

// 手机验证码倒计时
const countdown = ref(0);
let countdownTimer = null;
const sendCodeLabel = computed(() =>
  countdown.value > 0 ? `重新获取（${countdown.value}s）` : "获取验证码",
);
const sendDisabled = computed(
  () => sendBusy.busy.value || countdown.value > 0,
);
const phoneCodeHint = ref({ show: false, content: "", cls: "field-hint" });

// 微信扫码
const wechatButtons = ref([]); // {id, label, primary}
const showWechatFallback = ref(false);
const qrOpen = ref(false);
const qrBody = ref(""); // SVG 字符串（第三方生成，允许 v-html）
const qrBodyText = ref("");
const qrExpired = ref(false);
const qrLink = ref("");
const qrRequestId = ref(0);
let qrTimer = null;

function isWechatBrowser() {
  return /micromessenger/i.test(navigator.userAgent || "");
}
function isMiniProgramEnv() {
  const ua = navigator.userAgent || "";
  if (/miniprogram/i.test(ua)) return true;
  return String(window.__wxjs_environment || "").toLowerCase() === "miniprogram";
}

/** 读取 hash 与 location.search 中的参数，hash 优先（兼容微信回跳带 search 的情况）。 */
function readQuery() {
  const params = new URLSearchParams();
  const hash = window.location.hash || "";
  const index = hash.indexOf("?");
  if (index !== -1) {
    new URLSearchParams(hash.slice(index + 1)).forEach((value, key) => {
      params.set(key, value);
    });
  }
  if (window.location.search) {
    new URLSearchParams(window.location.search.slice(1)).forEach((value, key) => {
      if (!params.has(key)) params.set(key, value);
    });
  }
  return params;
}
function readNextHash() {
  // route.query 来自 hash；若缺失再回退读原始 URL（微信回跳可能落在 search）
  const fromRoute = route.query.next;
  let next = typeof fromRoute === "string" ? fromRoute : "";
  if (!next) next = readQuery().get("next") || "";
  if (next.startsWith("#/")) next = next.slice(1);
  if (next.startsWith("/") && !next.startsWith("/login")) return next;
  return "";
}
function cleanAuthQuery() {
  try {
    window.history.replaceState(null, "", `${window.location.pathname}#/login`);
  } catch (_error) {
    window.location.hash = "#/login";
  }
}
function goAfterLogin(nextPath) {
  router.push(nextPath || readNextHash() || "/home");
}

function phoneValid(value) {
  return /^1\d{10}$/.test(value);
}
function usernameValid(value) {
  return value.length >= 3 && value.length <= 20;
}
function passwordValid(value) {
  return value.length >= 6 && value.length <= 32;
}

function stopCountdown() {
  if (countdownTimer) {
    clearInterval(countdownTimer);
    countdownTimer = null;
  }
}
function stopQrTimer() {
  if (qrTimer) {
    clearTimeout(qrTimer);
    qrTimer = null;
  }
}
function closeQrPanel() {
  stopQrTimer();
  qrOpen.value = false;
}
function markQrExpired() {
  qrExpired.value = true;
}

async function loadQrCode() {
  stopQrTimer();
  qrExpired.value = false;
  qrBody.value = "";
  qrBodyText.value = "二维码生成中…";
  const requestId = ++qrRequestId.value;
  try {
    const base = `${window.location.origin}${window.location.pathname}`;
    const data = await getWechatOpenUrl(base);
    if (requestId !== qrRequestId.value) return;
    const authUrl = data && data.auth_url;
    if (!authUrl) throw new Error("缺少微信授权地址");
    qrBody.value = toSvg(authUrl, 200);
    qrLink.value = authUrl;
    const expiresIn = Math.max(1, Number(data.expires_in) || 300);
    qrTimer = setTimeout(markQrExpired, expiresIn * 1000);
  } catch (_error) {
    if (requestId !== qrRequestId.value) return;
    qrBodyText.value = "二维码获取失败，请稍后重试";
    qrExpired.value = true;
  }
}

function renderWechatEntry(config) {
  if (isMiniProgramEnv()) {
    wechatButtons.value = [];
    showWechatFallback.value = false;
    return;
  }
  const openEnabled = Boolean(config && config.open_platform && config.open_platform.enabled);
  const mpEnabled = Boolean(config && config.mp && config.mp.enabled) && isWechatBrowser();
  const buttons = [];
  if (openEnabled) buttons.push({ id: "qr", label: "微信扫码登录", primary: false });
  if (mpEnabled) buttons.push({ id: "mp", label: "微信授权登录", primary: true });
  wechatButtons.value = buttons;
  showWechatFallback.value = buttons.length === 0;
}

function onWechatButton(id) {
  if (id === "qr") {
    qrOpen.value = true;
    loadQrCode();
  } else if (id === "mp") {
    const base = `${window.location.origin}${window.location.pathname}`;
    const next = readNextHash();
    const redirect = encodeURIComponent(next ? `${base}#/login?next=${encodeURIComponent(next)}` : base);
    window.location.href = `/api/auth/wechat/mp/authorize?redirect=${redirect}`;
  }
}

function switchTab(next) {
  tab.value = next;
  clear();
}
function toggleMode() {
  mode.value = mode.value === "login" ? "register" : "login";
  clear();
}

async function submitAccount() {
  clear();
  const u = username.value.trim();
  const p = password.value;
  const nick = nickname.value.trim();
  if (!usernameValid(u)) {
    show("用户名需为 3–20 个字符");
    return;
  }
  if (!passwordValid(p)) {
    show("密码需为 6–32 个字符");
    return;
  }
  if (nick.length > 30) {
    show("昵称不能超过 30 个字符");
    return;
  }
  if (!legalAgree.value) {
    show("请先阅读并勾选同意《用户协议》与《隐私政策》");
    return;
  }
  const nextPath = readNextHash();
  await accountBusy.run(async () => {
    try {
      const payload = registering.value
        ? { username: u, password: p, agree_terms: true, ...(nick ? { nickname: nick } : {}) }
        : { username: u, password: p, agree_terms: true };
      const data = registering.value ? await auth.register(payload) : await auth.login(payload);
      if (!data || !data.token) throw new Error("登录响应缺少令牌，请稍后重试");
      // 管理员走独立入口：用户端登录页不再承接后台账号。
      if (auth.hasAdminAccess) {
        await auth.logout().catch(() => {});
        show("管理员账号请从后台入口（#/admin/login）登录");
        return;
      }
      if (!registering.value) {
        persistRememberedAccount(u);
      }
      goAfterLogin(nextPath);
    } catch (error) {
      show(messageOf(error, "登录失败，请稍后重试"));
    }
  });
}

async function sendCode() {
  clear();
  const p = phone.value.trim();
  if (!phoneValid(p)) {
    show("请输入正确的 11 位手机号");
    return;
  }
  await sendBusy.run(async () => {
    try {
      const data = await requestPhoneCode({ phone: p });
      const retryAfter = Math.max(1, Number(data && data.retry_after) || 60);
      if (data && data.dev_code) {
        phoneCodeHint.value = { show: true, content: `开发验证码：<strong>${data.dev_code}</strong>（仅本地体验）`, cls: "field-hint login-dev-code" };
      } else if (data && data.sms_delivered === false) {
        phoneCodeHint.value = { show: true, content: "当前部署未接入短信通道，收不到验证码；请改用账号密码登录，或由管理员配置 SMS_PROVIDER。", cls: "field-hint login-dev-code" };
      } else {
        phoneCodeHint.value = { show: true, content: "验证码已发送，请留意手机短信。", cls: "field-hint" };
      }
      countdown.value = retryAfter;
      stopCountdown();
      countdownTimer = setInterval(() => {
        countdown.value -= 1;
        if (countdown.value <= 0) {
          stopCountdown();
          countdown.value = 0;
        }
      }, 1000);
    } catch (error) {
      show(messageOf(error, "验证码发送失败，请稍后重试"));
    }
  });
}

async function submitPhone() {
  clear();
  const p = phone.value.trim();
  const c = code.value.trim();
  if (!phoneValid(p)) {
    show("请输入正确的 11 位手机号");
    return;
  }
  if (!/^\d{6}$/.test(c)) {
    show("请输入 6 位数字验证码");
    return;
  }
  if (!legalAgree.value) {
    show("请先阅读并勾选同意《用户协议》与《隐私政策》");
    return;
  }
  const nextPath = readNextHash();
  await phoneBusy.run(async () => {
    try {
      const data = await phoneLogin({ phone: p, code: c, agree_terms: true });
      if (!data || !data.token) throw new Error("登录响应缺少令牌，请稍后重试");
      auth.setSession(data.token, data.user || null);
      await auth.claimGuestRecords();
      goAfterLogin(nextPath);
    } catch (error) {
      show(messageOf(error, "登录失败，请稍后重试"));
    }
  });
}

async function guestLogin() {
  clear();
  if (!legalAgree.value) {
    show("请先阅读并勾选同意《用户协议》与《隐私政策》");
    return;
  }
  const nextPath = readNextHash();
  await guestBusy.run(async () => {
    try {
      const data = await loginAsGuest({ agree_terms: true });
      if (!data || !data.token) throw new Error("游客登录响应缺少令牌");
      auth.setSession(data.token, data.user || null);
      goAfterLogin(nextPath);
    } catch (error) {
      show(messageOf(error, "游客体验启动失败，请稍后重试"));
    }
  });
}

onMounted(async () => {
  // 回填上次记住的用户名；勾选状态同步恢复。
  const remembered = readJson(localStorage, REMEMBER_ACCOUNT_KEY, "");
  if (typeof remembered === "string" && remembered) {
    username.value = remembered;
    rememberAccount.value = true;
  }

  const query = readQuery();
  const ticket = query.get("wx_ticket");
  const wxError = query.get("wx_error");

  getWechatConfig().then(renderWechatEntry).catch(() => renderWechatEntry(null));

  if (ticket) {
    cleanAuthQuery();
    show("正在完成微信登录…", "info");
    try {
      const data = await exchangeWechatTicket(ticket);
      if (!data || !data.token) throw new Error("登录响应缺少令牌");
      auth.setSession(data.token, data.user || null);
      await auth.claimGuestRecords();
      goAfterLogin(readNextHash());
    } catch (_error) {
      show("微信登录失败，请重试");
    }
  } else if (wxError) {
    cleanAuthQuery();
    show(wxError === "WECHAT_AUTH_FAILED" ? "微信授权失败，请重试" : "微信登录失败，请重试");
  }
});

onBeforeUnmount(() => {
  stopCountdown();
  stopQrTimer();
});
</script>

<template>
  <section class="page login-page">
    <div class="login-shell">
      <aside class="login-aside">
        <div class="login-orbs" aria-hidden="true">
          <span class="orb orb-1"></span>
          <span class="orb orb-2"></span>
          <span class="orb orb-3"></span>
        </div>

        <div class="login-brand">
          <ProductLogo :size="52" />
          <span class="login-brand-text">
            <strong>AI 求职面试官</strong>
            <small>语音模拟面试</small>
          </span>
        </div>

        <h1 class="login-headline">
          面试前，<br /><span class="login-hl">彩排一遍</span>
        </h1>
        <p class="login-lede">
          语音模拟真实面试，答完给评分和逐题改法。练到不慌，再上场。
        </p>
        <ul class="login-points">
          <li><span class="dot dot-jade"></span>会追问，像真实面试官</li>
          <li><span class="dot dot-signal"></span>六维评分，逐题复盘</li>
          <li><span class="dot dot-amber"></span>主流岗位都有题库</li>
        </ul>
      </aside>

      <div class="card login-card">
        <div class="login-card-head">
          <h2>登录 / 注册</h2>
          <p>账号数据多端同步，游客可先体验 2 次</p>
        </div>
        <AlertBox :tone="notice.tone" :message="notice.message" />

      <div class="tabs login-tabs" role="tablist" aria-label="登录方式">
        <button type="button" class="tab-btn" :class="{ active: tab === 'account' }" role="tab" :aria-selected="tab === 'account' ? 'true' : 'false'" @click="switchTab('account')">账号密码</button>
        <button type="button" class="tab-btn" :class="{ active: tab === 'phone' }" role="tab" :aria-selected="tab === 'phone' ? 'true' : 'false'" @click="switchTab('phone')">手机号验证码</button>
      </div>

      <div v-show="tab === 'account'">
        <form class="login-form" novalidate @submit.prevent="submitAccount">
          <div class="field">
            <label class="label" for="login-username">用户名</label>
            <input id="login-username" v-model.trim="username" type="text" autocomplete="username" maxlength="20" placeholder="3–20 个字符">
          </div>
          <div class="field">
            <label class="label" for="login-password">密码</label>
            <div class="password-wrap">
              <input id="login-password" v-model="password" :type="showPassword ? 'text' : 'password'" :autocomplete="registering ? 'new-password' : 'current-password'" maxlength="32" placeholder="6–32 个字符">
              <button
                class="password-toggle"
                type="button"
                :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                :aria-pressed="showPassword ? 'true' : 'false'"
                :title="showPassword ? '隐藏密码' : '显示密码'"
                @click="showPassword = !showPassword"
              >
                <svg v-if="showPassword" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
                  <path d="M3 3l18 18" />
                  <path d="M10.6 6.2A9.7 9.7 0 0 1 12 6c5 0 8.5 4 9.5 6-.4.8-1.1 1.9-2.1 2.9" />
                  <path d="M6.2 7.4C4.3 8.8 3 10.6 2.5 12c1 2 4.5 6 9.5 6 1.3 0 2.5-.3 3.6-.7" />
                  <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
                </svg>
                <svg v-else viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
                  <path d="M2.5 12c1-2 4.5-6 9.5-6s8.5 4 9.5 6c-1 2-4.5 6-9.5 6s-8.5-4-9.5-6z" />
                  <circle cx="12" cy="12" r="3" />
                </svg>
              </button>
            </div>
          </div>
          <label v-if="!registering" class="remember-account">
            <input v-model="rememberAccount" type="checkbox" @change="onRememberChange" />
            <span>记住账号</span>
          </label>
          <div v-show="registering" class="field">
            <label class="label" for="login-nickname">昵称（选填）</label>
            <input id="login-nickname" v-model.trim="nickname" type="text" autocomplete="nickname" maxlength="30" placeholder="用于顶栏与报告展示">
          </div>
          <div class="actions login-actions">
            <button class="btn btn-primary" type="submit" :disabled="accountBusy.busy.value">{{ accountSubmitLabel }}</button>
          </div>
          <p class="field-hint field-hint-center">
            <button class="link-btn" type="button" @click="toggleMode">{{ accountToggleLabel }}</button>
          </p>
        </form>
      </div>

      <div v-show="tab === 'phone'">
        <form class="login-form" novalidate @submit.prevent="submitPhone">
          <div class="field">
            <label class="label" for="login-phone-input">手机号</label>
            <div class="phone-row">
              <input id="login-phone-input" v-model.trim="phone" type="tel" inputmode="numeric" autocomplete="tel" maxlength="11" placeholder="11 位手机号">
              <button class="btn btn-secondary" type="button" :disabled="sendDisabled" @click="sendCode">{{ sendBusy.busy.value ? '发送中…' : sendCodeLabel }}</button>
            </div>
            <p v-if="phoneCodeHint.show" class="field-hint" :class="phoneCodeHint.cls" v-html="phoneCodeHint.content"></p>
          </div>
          <div class="field">
            <label class="label" for="login-code-input">验证码</label>
            <input id="login-code-input" v-model.trim="code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6 位数字验证码">
          </div>
          <div class="actions login-actions">
            <button class="btn btn-primary" type="submit" :disabled="phoneBusy.busy.value">{{ phoneBusy.busy.value ? '登录中…' : '登录' }}</button>
          </div>
          <p class="field-hint">未注册手机号验证通过后会自动创建账号。</p>
        </form>
      </div>

      <label class="legal-agree" for="legal-agree-checkbox">
        <input id="legal-agree-checkbox" v-model="legalAgree" type="checkbox" />
        <span>
          {{ t("我已阅读并同意", "I have read and agree to") }}
          <a href="#/legal/terms" target="_blank" rel="noopener">{{ t("《用户协议》", "Terms of Service") }}</a>
          {{ t(" 与 ", " and ") }}
          <a href="#/legal/privacy" target="_blank" rel="noopener">{{ t("《隐私政策》", "Privacy Policy") }}</a>
          {{ t(" 与 ", " and ") }}
          <a href="#/legal/compliance" target="_blank" rel="noopener">{{ t("《合规与合法性声明》", "Compliance & Legality Statement") }}</a>
        </span>
      </label>

      <div class="login-divider"><span>或</span></div>
      <div class="actions login-alt-actions">
        <button class="btn btn-secondary" type="button" :disabled="guestBusy.busy.value" @click="guestLogin">{{ guestBusy.busy.value ? '正在创建游客会话…' : '游客体验（限 2 次）' }}</button>
      </div>
      <p class="field-hint field-hint-center">
        <a class="link-btn" href="#/report/sample">先看一份示例报告（无需登录）</a>
      </p>
      <div v-if="wechatButtons.length" class="actions login-wechat">
        <button
          v-for="btn in wechatButtons"
          :key="btn.id"
          type="button"
          class="btn"
          :class="btn.primary ? 'btn-primary' : 'btn-secondary'"
          @click="onWechatButton(btn.id)"
        >{{ btn.label }}</button>
      </div>
      <p v-if="showWechatFallback" class="field-hint field-hint-center">
        当前环境未开通微信登录，请使用账号或手机号登录
      </p>
      </div>
    </div>

    <div v-if="qrOpen" class="wx-qr-overlay" role="dialog" aria-modal="true" aria-label="微信扫码登录" @click.self="closeQrPanel">
      <div class="wx-qr-card">
        <div class="wx-qr-head">
          <strong>微信扫码登录</strong>
          <button class="wx-qr-close" type="button" aria-label="关闭" @click="closeQrPanel">×</button>
        </div>
        <div class="wx-qr-body" :class="{ 'wx-qr-expired': qrExpired }">
          <template v-if="qrBody"><div v-html="qrBody"></div></template>
          <template v-else>{{ qrBodyText }}</template>
        </div>
        <p class="field-hint field-hint-center">请使用微信扫一扫</p>
        <a v-if="qrLink && !qrExpired" class="btn btn-secondary btn-small wx-qr-link" :href="qrLink" target="_blank" rel="noopener">在微信中打开</a>
        <button v-if="qrExpired" class="link-btn" type="button" @click="loadQrCode">已过期，点击刷新</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.login-admin-link {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--line);
}
</style>

<style scoped>
.login-page {
  align-items: stretch;
  padding-top: clamp(8px, 4vh, 40px);
}

.login-shell {
  display: grid;
  grid-template-columns: minmax(0, 1.04fr) minmax(0, 0.96fr);
  gap: 56px;
  align-items: center;
  width: 100%;
  max-width: 1040px;
  margin: 0 auto;
}

/* 左侧品牌叙事 */
.login-aside {
  position: relative;
  isolation: isolate;
  padding: 24px 8px;
  min-width: 0;
}

.login-orbs {
  position: absolute;
  inset: -20px -10px;
  z-index: -1;
  overflow: hidden;
  border-radius: 24px;
  pointer-events: none;
}

.orb {
  position: absolute;
  border-radius: 50%;
  filter: blur(48px);
  opacity: 0.6;
}

.orb-1 {
  width: 320px;
  height: 320px;
  top: -90px;
  left: -70px;
  background: radial-gradient(circle, rgba(20, 121, 90, 0.12), transparent 70%);
}

.orb-2 {
  width: 300px;
  height: 300px;
  right: -70px;
  bottom: -90px;
  background: radial-gradient(circle, rgba(30, 107, 87, 0.14), transparent 70%);
}

.orb-3 {
  width: 220px;
  height: 220px;
  left: 42%;
  bottom: -60px;
  background: radial-gradient(circle, rgba(244, 81, 44, 0.1), transparent 70%);
}

.login-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 28px;
}

.login-mark {
  width: 52px;
  height: 52px;
  border-radius: 15px;
  font-size: 26px;
  letter-spacing: 0;
}

.login-brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.22;
}

.login-brand-text strong {
  font-family: var(--serif);
  font-size: 20px;
  letter-spacing: -0.01em;
}

.login-brand-text small {
  color: var(--text-muted);
  font-size: 12px;
  letter-spacing: 0.06em;
}

.login-headline {
  margin: 0 0 14px;
  font-family: var(--serif);
  font-size: clamp(32px, 3.4vw, 46px);
  font-weight: 700;
  line-height: 1.16;
  letter-spacing: -0.035em;
}

.login-hl {
  position: relative;
  display: inline-block;
  isolation: isolate;
  color: var(--signal);
}

.login-hl::after {
  content: "";
  position: absolute;
  left: -2%;
  right: -2%;
  bottom: 4px;
  z-index: -1;
  height: 2px;
  border-radius: 0;
  background: var(--cue-red);
  opacity: 1;
}

.login-lede {
  max-width: 30em;
  margin: 0 0 22px;
  color: var(--text-soft);
  font-size: 15px;
  line-height: 1.8;
}

.login-points {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
  color: var(--text-soft);
  font-size: 14px;
}

.login-points li {
  display: flex;
  align-items: center;
  gap: 10px;
}

.dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.dot-jade {
  background: var(--jade);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--jade) 18%, transparent);
}

.dot-signal {
  background: var(--signal);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--signal) 14%, transparent);
}

.dot-amber {
  background: var(--amber);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--amber) 20%, transparent);
}

/* 右侧表单卡：暖白纸面 + 1px 细边框 */
.login-card {
  width: 100%;
  max-width: none;
  padding: 30px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--cream);
  box-shadow: var(--shadow-sm);
}

.login-card-head {
  margin-bottom: 18px;
}

.login-card-head h2 {
  font-family: var(--serif);
  font-size: 22px;
  letter-spacing: -0.02em;
}

.login-card-head p {
  margin-top: 4px;
  color: var(--text-muted);
  font-size: 13px;
}

/* 账号/手机切换：墨色下划线，不用蓝紫胶囊 */
.login-tabs {
  justify-content: flex-start;
  gap: 24px;
  padding-bottom: 0;
  border-bottom: 1px solid var(--line);
}

.login-tabs .tab-btn {
  margin: 0;
  padding: 9px 2px;
  border: 0;
  border-bottom: 2px solid transparent;
  border-radius: 0;
  background: transparent;
  color: var(--text-muted);
  font-size: 14px;
}

.login-tabs .tab-btn:hover {
  background: transparent;
  color: var(--text);
}

.login-tabs .tab-btn.active {
  background: transparent;
  border: 0;
  border-bottom: 2px solid var(--ink);
  border-radius: 0;
  color: var(--ink);
  font-weight: 600;
}

.login-actions {
  margin-top: 4px;
}

/* 主按钮：珊瑚色 */
.login-actions .btn-primary {
  width: 100%;
  background: var(--signal);
  border-color: var(--signal);
  color: var(--cream);
}

.login-actions .btn-primary:hover:not(:disabled) {
  background: var(--signal-deep);
  border-color: var(--signal-deep);
}

/* 密码显隐 */
.password-wrap {
  position: relative;
}

.login-form .password-wrap input {
  padding-right: 44px;
}

.password-toggle {
  position: absolute;
  top: 50%;
  right: 6px;
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  transform: translateY(-50%);
  transition: color 0.15s ease, background 0.15s ease;
}

.password-toggle:hover {
  background: var(--surface-strong);
  color: var(--text);
}

.remember-account {
  display: flex;
  gap: 7px;
  align-items: center;
  align-self: flex-start;
  color: var(--text-soft);
  font-size: 13px;
  cursor: pointer;
  user-select: none;
}

.remember-account input {
  width: 15px;
  height: 15px;
  margin: 0;
  accent-color: var(--signal);
  cursor: pointer;
}

@media (max-width: 860px) {
  .login-shell {
    grid-template-columns: minmax(0, 1fr);
    gap: 26px;
  }

  .login-aside {
    padding: 6px 2px 0;
  }

  .login-brand {
    margin-bottom: 16px;
  }

  .login-headline {
    font-size: clamp(27px, 7.4vw, 36px);
  }

  .login-lede {
    margin-bottom: 0;
  }

  .login-points {
    display: none;
  }

  .login-card {
    padding: 22px;
  }
}
</style>

<style scoped>
/* Candidate login: paper form, no orb decoration. */
.login-page {
  background: var(--cue-chalk);
}

.login-page .login-shell {
  max-width: 1160px;
  margin: 0 auto;
}

.login-page .login-aside {
  padding-top: 20px;
}

.login-page .login-orbs {
  display: none;
}

.login-page .login-headline {
  margin: 28px 0 18px;
  color: var(--cue-ink);
  font-family: var(--sans);
  font-size: clamp(38px, 4.6vw, 64px);
  font-weight: 900;
  letter-spacing: -0.075em;
  line-height: 1.02;
}

.login-page .login-hl {
  color: var(--cue-red-deep);
}

.login-page .login-lede {
  max-width: 430px;
  color: var(--cue-muted);
  font-size: 14px;
  line-height: 1.8;
}

.login-page .login-points {
  gap: 12px;
  color: var(--cue-muted);
  font-size: 11px;
}

.login-page .login-card {
  border: 1px solid var(--cue-line-strong);
  border-radius: 2px;
  background: var(--cue-paper);
  box-shadow: none;
}

.login-page .login-tabs {
  border-bottom: 1px solid var(--cue-line);
}

.login-page .login-tabs .tab-btn {
  color: var(--cue-muted);
}

.login-page .login-tabs .tab-btn.active {
  color: var(--cue-ink);
  border-bottom: 2px solid var(--cue-red);
}

.login-page .login-card .btn-primary {
  border-radius: 2px;
  background: var(--cue-ink);
  color: var(--cue-paper);
}

.login-page .login-card input,
.login-page .login-card select {
  border-radius: 2px;
  border-color: var(--cue-line);
  background: var(--cue-chalk);
}

@media (max-width: 900px) {
  .login-page .login-headline {
    font-size: clamp(34px, 8vw, 48px);
  }
}
</style>

<style scoped>
/* 移动端：表单全宽、16px 字号避免 iOS 缩放、主操作不小于 44px */
@media (max-width: 640px) {
  .login-shell {
    gap: 20px;
  }

  .login-aside {
    padding: 0 2px;
  }

  .login-card {
    padding: 18px;
  }

  .login-form input[type="text"],
  .login-form input[type="password"],
  .login-form input[type="tel"],
  .login-form input[type="number"] {
    min-height: 44px;
    font-size: 16px;
  }

  .login-tabs {
    gap: 0;
  }

  .login-tabs .tab-btn {
    flex: 1 1 0;
    min-height: 44px;
    padding: 10px 4px;
  }

  .login-actions .btn-primary {
    min-height: 48px;
    font-size: 16px;
  }

  .login-alt-actions .btn,
  .login-wechat .btn {
    min-height: 44px;
  }

  .password-toggle {
    width: 40px;
    height: 40px;
  }

  .remember-account {
    min-height: 44px;
  }

  .legal-agree {
    line-height: 1.7;
  }

  .login-card .link-btn {
    min-height: 44px;
  }

  .wx-qr-card {
    padding: 16px;
  }
}

@media (max-width: 480px) {
  .phone-row {
    flex-direction: column;
    align-items: stretch;
  }

  .phone-row .btn {
    width: 100%;
    min-height: 44px;
  }
}
</style>

<style scoped>
/* ==== STUDIO GRID：登录页最终视觉层 ==== */
.login-page {
  background: var(--bg);
  color: var(--text);
}

.login-page .login-shell {
  max-width: 1160px;
}

.login-page .login-headline {
  font-family: var(--sans);
  font-weight: 800;
  letter-spacing: -0.05em;
  color: var(--text);
}

.login-page .login-hl {
  color: var(--accent);
}

.login-page .login-hl::after {
  display: none;
}

.login-page .login-lede {
  color: var(--text-soft);
}

.login-page .login-points {
  color: var(--text-muted);
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.login-page .login-card {
  border: 1px solid var(--border);
  border-radius: var(--r-lg);
  background: var(--surface);
  box-shadow: none;
}

.login-page .login-card-head h2 {
  font-family: var(--sans);
  font-weight: 800;
  color: var(--text);
}

.login-page .login-tabs {
  border-bottom-color: var(--border);
}

.login-page .login-tabs .tab-btn {
  color: var(--text-muted);
}

.login-page .login-tabs .tab-btn.active {
  color: var(--text);
  border-bottom-color: var(--accent);
}

.login-page .login-card .btn-primary {
  border-radius: var(--r-sm);
  border-color: var(--accent);
  background: var(--accent);
  color: var(--on-accent);
}

.login-page .login-card input,
.login-page .login-card select {
  border-radius: var(--r-sm);
  border-color: var(--border);
  background: var(--surface-soft);
}

.login-page .login-orbs {
  display: none;
}

.login-page .dot-jade,
.login-page .dot-signal,
.login-page .dot-amber {
  background: var(--accent);
  box-shadow: 0 0 0 4px var(--accent-soft);
}

/* ==== V3 桌面：左品牌自适应 + 右表单固定 440，视线更集中 ==== */
@media (min-width: 861px) {
  .login-page .login-shell {
    grid-template-columns: minmax(0, 1fr) 440px;
    gap: 64px;
    max-width: 1120px;
  }

  .login-page .login-aside {
    max-width: 560px;
  }
}

/* ==== M2 移动端：压缩品牌区，把「游客体验」提到首屏 ====
   只调排版与字号，不动结构、不动任何入口。 */
@media (max-width: 768px) {
  /* 手机与竖屏平板都以表单为主，品牌说明让位，标题收成一行 */
  .login-page .login-lede {
    display: none;
  }

  .login-page .login-headline {
    margin: 4px 0 10px;
    font-size: 26px;
    line-height: 1.2;
  }

  .login-page .login-headline br {
    display: none;
  }
}

@media (max-width: 640px) {
  .login-page .login-aside {
    padding: 2px 2px 0;
  }

  .login-page .login-brand {
    margin-bottom: 10px;
  }

  .login-page .login-brand-text strong {
    font-size: 17px;
  }

  /* 标题收到一行，去掉模板里的换行 */
  .login-page .login-headline {
    margin: 0 0 8px;
    font-size: 24px;
    line-height: 1.2;
    letter-spacing: -0.04em;
  }

  .login-page .login-headline br {
    display: none;
  }

  .login-page .login-lede {
    margin: 0;
    font-size: 13px;
    line-height: 1.65;
  }

  .login-page .login-card {
    padding: 16px 14px;
    /* 键盘弹起时让聚焦字段仍有下沿空间 */
    scroll-margin-bottom: calc(24px + var(--kb-inset, 0px));
  }

  .login-page .login-card-head h2 {
    font-size: 19px;
  }

  .login-page .login-card-head p {
    font-size: 12px;
  }

  .login-page .login-alt-actions {
    margin-top: 4px;
  }

  /* 游客入口：整宽次按钮，视觉权重仅次于登录。
     .actions 在小屏变成纵向后，全局的 flex-basis:160px 会变成高度，这里复位。 */
  .login-page .login-alt-actions .btn,
  .login-page .login-wechat .btn {
    flex: 0 0 auto;
    width: 100%;
    min-height: 48px;
    font-size: 15px;
    font-weight: 600;
  }

  .login-page .login-wechat .btn {
    font-size: 14px;
  }
}

@media (max-width: 430px) {
  .login-page .login-headline {
    margin-bottom: 10px;
  }

  .login-page .login-card {
    padding: 14px 12px;
  }

  .login-page .login-card-head {
    margin-bottom: 12px;
  }

  .login-page .login-divider {
    margin: 8px 0;
  }

  .login-page .legal-agree {
    font-size: 12px;
    line-height: 1.55;
  }

  .login-page .login-actions {
    margin-top: 2px;
  }
}

@media (max-width: 360px) {
  .login-page .login-headline {
    font-size: 21px;
  }
}
</style>
