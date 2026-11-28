import {
  exchangeWechatTicket,
  getWechatConfig,
  getWechatOpenUrl,
  login as loginRequest,
  loginAsGuest,
  phoneLogin,
  register,
  requestPhoneCode,
} from "../api.js";
import { toSvg } from "../qrcode.js";
import {
  claimGuest,
  isLoggedIn,
  setGuestToken,
  setToken,
  setUser,
} from "../auth.js";
import { esc, setBusy, setNotice } from "../utils.js";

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
  TERMS_REQUIRED: "请先阅读并勾选同意《用户协议》与《隐私政策》",
  UNAUTHORIZED: "登录已失效，请重新登录",
};

function messageOf(error, fallback = "操作失败，请重试") {
  if (!error) {
    return fallback;
  }
  return ERROR_MESSAGES[error.code] || error.message || fallback;
}

/** 读取 hash（#/login?wx_ticket=…）与 location.search 中的参数，hash 优先。 */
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
      if (!params.has(key)) {
        params.set(key, value);
      }
    });
  }
  return params;
}

function readNextHash(params) {
  const query = params || readQuery();
  const next = query.get("next") || "";
  if (next.startsWith("#/") && !next.startsWith("#/login")) {
    return next;
  }
  return "";
}

/** 清除登录页 URL 上的微信回调参数，避免刷新后重复提交。 */
function cleanAuthQuery() {
  try {
    window.history.replaceState(null, "", `${window.location.pathname}#/login`);
  } catch (_error) {
    window.location.hash = "#/login";
  }
}

function isWechatBrowser() {
  return /micromessenger/i.test(navigator.userAgent || "");
}

function isMiniProgramEnv() {
  const ua = navigator.userAgent || "";
  if (/miniprogram/i.test(ua)) {
    return true;
  }
  return String(window.__wxjs_environment || "").toLowerCase() === "miniprogram";
}

function goAfterLogin(nextHash) {
  window.location.hash = nextHash || readNextHash() || "#/home";
}

async function completeLogin(data, nextHash) {
  if (!data || !data.token) {
    throw new Error("登录响应缺少令牌，请稍后重试");
  }
  setToken(data.token);
  setUser(data.user || null);
  if (data.user && data.user.is_guest) {
    setGuestToken(data.token);
  }
  await claimGuest();
  goAfterLogin(nextHash);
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

function pageMarkup() {
  return `
    <section class="page login-page">
      <div class="login-hero">
        <span class="login-mark" aria-hidden="true">AI</span>
        <h1>登录 AI 面试官</h1>
        <p class="page-sub">账号数据多端同步；游客可先体验 1 次面试。</p>
      </div>

      <div class="card login-card">
        <div id="login-notice" class="alert hidden" role="alert"></div>

        <div class="tabs login-tabs" role="tablist" aria-label="登录方式">
          <button type="button" class="tab-btn active" data-tab="account" role="tab" aria-selected="true">账号密码</button>
          <button type="button" class="tab-btn" data-tab="phone" role="tab" aria-selected="false">手机号验证码</button>
        </div>

        <div id="login-panel-account">
          <form id="account-form" class="login-form" novalidate>
            <div class="field">
              <label class="label" for="login-username">用户名</label>
              <input id="login-username" type="text" autocomplete="username" maxlength="20" placeholder="3–20 个字符">
            </div>
            <div class="field">
              <label class="label" for="login-password">密码</label>
              <input id="login-password" type="password" autocomplete="current-password" maxlength="32" placeholder="6–32 个字符">
            </div>
            <div id="nickname-field" class="field hidden">
              <label class="label" for="login-nickname">昵称（选填）</label>
              <input id="login-nickname" type="text" autocomplete="nickname" maxlength="30" placeholder="用于顶栏与报告展示">
            </div>
            <div class="actions login-actions">
              <button id="account-submit" class="btn btn-primary" type="submit">登录</button>
            </div>
            <p class="field-hint field-hint-center">
              <button id="account-mode-toggle" class="link-btn" type="button">还没有账号？注册</button>
            </p>
          </form>
        </div>

        <div id="login-panel-phone" class="hidden">
          <form id="phone-form" class="login-form" novalidate>
            <div class="field">
              <label class="label" for="login-phone-input">手机号</label>
              <div class="phone-row">
                <input id="login-phone-input" type="tel" inputmode="numeric" autocomplete="tel" maxlength="11" placeholder="11 位手机号">
                <button id="send-code-btn" class="btn btn-secondary" type="button">获取验证码</button>
              </div>
              <p id="phone-code-hint" class="field-hint hidden"></p>
            </div>
            <div class="field">
              <label class="label" for="login-code-input">验证码</label>
              <input id="login-code-input" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6 位数字验证码">
            </div>
            <div class="actions login-actions">
              <button id="phone-submit" class="btn btn-primary" type="submit">登录</button>
            </div>
            <p class="field-hint">未注册手机号验证通过后会自动创建账号。</p>
          </form>
        </div>

        <label class="legal-agree" for="legal-agree-checkbox">
          <input type="checkbox" id="legal-agree-checkbox" />
          <span>
            我已阅读并同意
            <a href="#/legal/terms" target="_blank" rel="noopener">《用户协议》</a>
            <a href="#/legal/privacy" target="_blank" rel="noopener">《隐私政策》</a>
            与
            <a href="#/legal/compliance" target="_blank" rel="noopener">《合规与合法性声明》</a>
          </span>
        </label>

        <div class="login-divider"><span>或</span></div>
        <div class="actions login-alt-actions">
          <button id="guest-btn" class="btn btn-secondary" type="button">游客体验（限 1 次）</button>
        </div>
        <div id="wechat-actions" class="actions login-wechat hidden"></div>
        <p id="wechat-fallback" class="field-hint field-hint-center hidden">
          当前环境未开通微信登录，请使用账号或手机号登录
        </p>
      </div>

      <div id="wechat-qr-overlay" class="wx-qr-overlay hidden" role="dialog" aria-modal="true" aria-label="微信扫码登录">
        <div class="wx-qr-card">
          <div class="wx-qr-head">
            <strong>微信扫码登录</strong>
            <button id="wechat-qr-close" class="wx-qr-close" type="button" aria-label="关闭">×</button>
          </div>
          <div id="wechat-qr-body" class="wx-qr-body"></div>
          <p class="field-hint field-hint-center">请使用微信扫一扫</p>
          <a id="wechat-qr-link" class="btn btn-secondary btn-small wx-qr-link hidden" href="#" target="_blank" rel="noopener">在微信中打开</a>
          <button id="wechat-qr-refresh" class="link-btn hidden" type="button">已过期，点击刷新</button>
        </div>
      </div>
    </section>
  `;
}

export async function render(container) {
  if (isLoggedIn()) {
    window.location.hash = "#/home";
    return;
  }

  const query = readQuery();
  const initialNext = readNextHash(query);
  const ticket = query.get("wx_ticket");
  const wxError = query.get("wx_error");

  container.innerHTML = pageMarkup();

  const notice = container.querySelector("#login-notice");
  const accountPanel = container.querySelector("#login-panel-account");
  const phonePanel = container.querySelector("#login-panel-phone");
  const accountForm = container.querySelector("#account-form");
  const phoneForm = container.querySelector("#phone-form");
  const usernameInput = container.querySelector("#login-username");
  const passwordInput = container.querySelector("#login-password");
  const nicknameField = container.querySelector("#nickname-field");
  const nicknameInput = container.querySelector("#login-nickname");
  const accountSubmit = container.querySelector("#account-submit");
  const accountModeToggle = container.querySelector("#account-mode-toggle");
  const phoneInput = container.querySelector("#login-phone-input");
  const codeInput = container.querySelector("#login-code-input");
  const sendCodeBtn = container.querySelector("#send-code-btn");
  const phoneSubmit = container.querySelector("#phone-submit");
  const phoneCodeHint = container.querySelector("#phone-code-hint");
  const guestBtn = container.querySelector("#guest-btn");
  const legalAgree = container.querySelector("#legal-agree-checkbox");
  const wechatActions = container.querySelector("#wechat-actions");
  const wechatFallback = container.querySelector("#wechat-fallback");
  const qrOverlay = container.querySelector("#wechat-qr-overlay");
  const qrBody = container.querySelector("#wechat-qr-body");
  const qrLink = container.querySelector("#wechat-qr-link");
  const qrRefresh = container.querySelector("#wechat-qr-refresh");
  const qrClose = container.querySelector("#wechat-qr-close");

  let mode = "login";
  let countdownTimer = null;
  let qrTimer = null;
  let qrRequestId = 0;

  const stopCountdown = () => {
    if (countdownTimer) {
      clearInterval(countdownTimer);
      countdownTimer = null;
    }
  };

  /* ---------------- 微信登录入口与扫码面板 ---------------- */

  const loginRedirect = (withNext) => {
    const base = `${window.location.origin}${window.location.pathname}`;
    if (withNext && initialNext) {
      return `${base}#/login?next=${encodeURIComponent(initialNext)}`;
    }
    return base;
  };

  const stopQrTimer = () => {
    if (qrTimer) {
      clearTimeout(qrTimer);
      qrTimer = null;
    }
  };

  const closeQrPanel = () => {
    stopQrTimer();
    qrOverlay.classList.add("hidden");
  };

  const markQrExpired = () => {
    qrBody.classList.add("wx-qr-expired");
    qrLink.classList.add("hidden");
    qrRefresh.classList.remove("hidden");
  };

  const loadQrCode = async () => {
    stopQrTimer();
    qrBody.classList.remove("wx-qr-expired");
    qrBody.textContent = "二维码生成中…";
    qrRefresh.classList.add("hidden");
    qrLink.classList.add("hidden");
    const requestId = ++qrRequestId;
    try {
      const data = await getWechatOpenUrl(loginRedirect(false));
      if (requestId !== qrRequestId) {
        return;
      }
      const authUrl = data && data.auth_url;
      if (!authUrl) {
        throw new Error("缺少微信授权地址");
      }
      qrBody.innerHTML = toSvg(authUrl, 200);
      qrLink.href = authUrl;
      qrLink.classList.remove("hidden");
      const expiresIn = Math.max(1, Number(data.expires_in) || 300);
      qrTimer = setTimeout(markQrExpired, expiresIn * 1000);
    } catch (_error) {
      if (requestId !== qrRequestId) {
        return;
      }
      qrBody.textContent = "二维码获取失败，请稍后重试";
      qrRefresh.classList.remove("hidden");
    }
  };

  qrClose.addEventListener("click", closeQrPanel);
  qrRefresh.addEventListener("click", loadQrCode);
  qrOverlay.addEventListener("click", (event) => {
    if (event.target === qrOverlay) {
      closeQrPanel();
    }
  });

  const renderWechatEntry = (config) => {
    if (isMiniProgramEnv()) {
      wechatActions.classList.add("hidden");
      wechatFallback.classList.add("hidden");
      return;
    }

    const openEnabled = Boolean(
      config && config.open_platform && config.open_platform.enabled,
    );
    const mpEnabled =
      Boolean(config && config.mp && config.mp.enabled) && isWechatBrowser();

    const buttons = [];
    if (openEnabled) {
      buttons.push(
        '<button id="wechat-qr-btn" class="btn btn-secondary" type="button">微信扫码登录</button>',
      );
    }
    if (mpEnabled) {
      buttons.push(
        '<button id="wechat-mp-btn" class="btn btn-primary" type="button">微信授权登录</button>',
      );
    }
    wechatActions.innerHTML = buttons.join("");
    wechatActions.classList.toggle("hidden", buttons.length === 0);
    wechatFallback.classList.toggle("hidden", buttons.length > 0);

    const qrBtn = wechatActions.querySelector("#wechat-qr-btn");
    if (qrBtn) {
      qrBtn.addEventListener("click", () => {
        qrOverlay.classList.remove("hidden");
        loadQrCode();
      });
    }
    const mpBtn = wechatActions.querySelector("#wechat-mp-btn");
    if (mpBtn) {
      mpBtn.addEventListener("click", () => {
        const redirect = encodeURIComponent(loginRedirect(true));
        window.location.href = `/api/auth/wechat/mp/authorize?redirect=${redirect}`;
      });
    }
  };

  getWechatConfig()
    .then(renderWechatEntry)
    .catch(() => renderWechatEntry(null));

  window.addEventListener(
    "hashchange",
    () => {
      stopCountdown();
      closeQrPanel();
    },
    { once: true },
  );

  const switchTab = (tab) => {
    container.querySelectorAll(".tab-btn").forEach((button) => {
      const active = button.dataset.tab === tab;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
    });
    accountPanel.classList.toggle("hidden", tab !== "account");
    phonePanel.classList.toggle("hidden", tab !== "phone");
    setNotice(notice, "");
  };

  container.querySelectorAll(".tab-btn").forEach((button) => {
    button.addEventListener("click", () => switchTab(button.dataset.tab));
  });

  const setMode = (next) => {
    mode = next;
    const registering = mode === "register";
    nicknameField.classList.toggle("hidden", !registering);
    accountSubmit.textContent = registering ? "注册" : "登录";
    accountModeToggle.textContent = registering ? "已有账号？登录" : "还没有账号？注册";
    passwordInput.setAttribute(
      "autocomplete",
      registering ? "new-password" : "current-password",
    );
    setNotice(notice, "");
  };

  accountModeToggle.addEventListener("click", () => {
    setMode(mode === "login" ? "register" : "login");
  });

  accountForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setNotice(notice, "");
    const username = usernameInput.value.trim();
    const password = passwordInput.value;
    const nickname = nicknameInput.value.trim();

    if (!usernameValid(username)) {
      setNotice(notice, "用户名需为 3–20 个字符");
      usernameInput.focus();
      return;
    }
    if (!passwordValid(password)) {
      setNotice(notice, "密码需为 6–32 个字符");
      passwordInput.focus();
      return;
    }
    if (nickname.length > 30) {
      setNotice(notice, "昵称不能超过 30 个字符");
      nicknameInput.focus();
      return;
    }
    if (!legalAgree.checked) {
      setNotice(notice, "请先阅读并勾选同意《用户协议》与《隐私政策》");
      legalAgree.focus();
      return;
    }

    setBusy(accountSubmit, true, mode === "register" ? "注册中…" : "登录中…");
    try {
      const payload =
        mode === "register"
          ? { username, password, agree_terms: true, ...(nickname ? { nickname } : {}) }
          : { username, password, agree_terms: true };
      const data = mode === "register"
        ? await register(payload)
        : await loginRequest(payload);
      await completeLogin(data, initialNext);
    } catch (error) {
      setNotice(notice, messageOf(error, "登录失败，请稍后重试"));
      setBusy(accountSubmit, false);
    }
  });

  sendCodeBtn.addEventListener("click", async () => {
    setNotice(notice, "");
    const phone = phoneInput.value.trim();
    if (!phoneValid(phone)) {
      setNotice(notice, "请输入正确的 11 位手机号");
      phoneInput.focus();
      return;
    }

    setBusy(sendCodeBtn, true, "发送中…");
    try {
      const data = await requestPhoneCode({ phone });
      const retryAfter = Math.max(1, Number(data && data.retry_after) || 60);
      if (data && data.dev_code) {
        phoneCodeHint.className = "field-hint login-dev-code";
        phoneCodeHint.innerHTML = `开发验证码：<strong>${esc(data.dev_code)}</strong>（仅本地体验）`;
      } else if (data && data.sms_delivered === false) {
        // 没接入短信通道时代码只是写进了库，用户永远收不到，不能说「请留意手机短信」。
        phoneCodeHint.className = "field-hint login-dev-code";
        phoneCodeHint.textContent =
          "当前部署未接入短信通道，收不到验证码；请改用账号密码登录，或由管理员配置 SMS_PROVIDER。";
      } else {
        phoneCodeHint.className = "field-hint";
        phoneCodeHint.textContent = "验证码已发送，请留意手机短信。";
      }
      setBusy(sendCodeBtn, false);
      sendCodeBtn.disabled = true;
      let remaining = retryAfter;
      const renderCountdown = () => {
        sendCodeBtn.textContent = `重新获取（${remaining}s）`;
      };
      renderCountdown();
      stopCountdown();
      countdownTimer = setInterval(() => {
        remaining -= 1;
        if (remaining <= 0) {
          stopCountdown();
          sendCodeBtn.disabled = false;
          sendCodeBtn.textContent = "获取验证码";
          return;
        }
        renderCountdown();
      }, 1000);
      codeInput.focus();
    } catch (error) {
      setNotice(notice, messageOf(error, "验证码发送失败，请稍后重试"));
      setBusy(sendCodeBtn, false);
    }
  });

  phoneForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setNotice(notice, "");
    const phone = phoneInput.value.trim();
    const code = codeInput.value.trim();
    if (!phoneValid(phone)) {
      setNotice(notice, "请输入正确的 11 位手机号");
      phoneInput.focus();
      return;
    }
    if (!/^\d{6}$/.test(code)) {
      setNotice(notice, "请输入 6 位数字验证码");
      codeInput.focus();
      return;
    }
    if (!legalAgree.checked) {
      setNotice(notice, "请先阅读并勾选同意《用户协议》与《隐私政策》");
      legalAgree.focus();
      return;
    }

    setBusy(phoneSubmit, true, "登录中…");
    try {
      const data = await phoneLogin({ phone, code, agree_terms: true });
      await completeLogin(data, initialNext);
    } catch (error) {
      setNotice(notice, messageOf(error, "登录失败，请稍后重试"));
      setBusy(phoneSubmit, false);
    }
  });

  guestBtn.addEventListener("click", async () => {
    setNotice(notice, "");
    if (!legalAgree.checked) {
      setNotice(notice, "请先阅读并勾选同意《用户协议》与《隐私政策》");
      legalAgree.focus();
      return;
    }
    setBusy(guestBtn, true, "正在创建游客会话…");
    try {
      const data = await loginAsGuest({ agree_terms: true });
      if (!data || !data.token) {
        throw new Error("游客登录响应缺少令牌");
      }
      setToken(data.token);
      setUser(data.user || null);
      setGuestToken(data.token);
      goAfterLogin(initialNext);
    } catch (error) {
      setNotice(notice, messageOf(error, "游客体验启动失败，请稍后重试"));
      setBusy(guestBtn, false);
    }
  });

  /* ---------------- 微信回调（#/login?wx_ticket=… / ?wx_error=…） ---------------- */

  if (ticket) {
    cleanAuthQuery();
    setNotice(notice, "正在完成微信登录…", "info");
    try {
      const data = await exchangeWechatTicket(ticket);
      await completeLogin(data, initialNext);
      return;
    } catch (_error) {
      setNotice(notice, "微信登录失败，请重试");
    }
  } else if (wxError) {
    cleanAuthQuery();
    setNotice(
      notice,
      wxError === "WECHAT_AUTH_FAILED" ? "微信授权失败，请重试" : "微信登录失败，请重试",
    );
  }
}
