import {
  esc,
  applyDisplayPrefs,
  loadDisplayPrefs,
  saveDisplayPrefs,
  setVideoRetentionDays,
  getVideoRetentionDays,
  videoRetentionLabel,
  ONBOARDING_STORAGE_KEY,
} from "./utils.js";
import {
  AUTH_CHANGE_EVENT,
  getUser,
  isLoggedIn,
  logout,
  refreshMe,
  requireLogin,
} from "./auth.js";
import { acceptLegal, getMe, getUnreadCount, listPublicDicts } from "./api.js";
import { pruneRecordings } from "./recordings.js";

/* ---------------- 显示偏好与全屏（P2：字号、高对比、大屏） ---------------- */

const displayPrefs = loadDisplayPrefs();
applyDisplayPrefs(displayPrefs);

function bindDisplayTools() {
  const fontSelect = document.querySelector("#font-scale");
  const modeSelect = document.querySelector("#display-mode");
  const contrastBtn = document.querySelector("#contrast-toggle");
  const fullscreenBtn = document.querySelector("#fullscreen-btn");

  if (fontSelect) {
    fontSelect.value = displayPrefs.fontScale;
    fontSelect.addEventListener("change", () => {
      displayPrefs.fontScale = fontSelect.value;
      saveDisplayPrefs(displayPrefs);
    });
  }
  if (modeSelect) {
    modeSelect.value = displayPrefs.mode;
    modeSelect.addEventListener("change", () => {
      displayPrefs.mode = modeSelect.value === "large" ? "large" : "standard";
      saveDisplayPrefs(displayPrefs);
    });
  }
  if (contrastBtn) {
    contrastBtn.setAttribute("aria-pressed", displayPrefs.contrast ? "true" : "false");
    contrastBtn.addEventListener("click", () => {
      displayPrefs.contrast = !displayPrefs.contrast;
      saveDisplayPrefs(displayPrefs);
      contrastBtn.setAttribute(
        "aria-pressed",
        displayPrefs.contrast ? "true" : "false",
      );
    });
  }
  if (fullscreenBtn) {
    if (!document.documentElement.requestFullscreen) {
      fullscreenBtn.disabled = true;
      fullscreenBtn.title = "当前浏览器不支持全屏模式";
    } else {
      fullscreenBtn.addEventListener("click", async () => {
        try {
          if (document.fullscreenElement) {
            await document.exitFullscreen();
          } else {
            await document.documentElement.requestFullscreen();
          }
        } catch (_error) {
          fullscreenBtn.title = "全屏切换失败，请重试";
        }
      });
      document.addEventListener("fullscreenchange", () => {
        fullscreenBtn.textContent = document.fullscreenElement ? "退出全屏" : "全屏";
      });
    }
  }
}

/* ---------------- 三步新人引导（可跳过，只展示一次） ---------------- */

const ONBOARDING_STEPS = [
  {
    title: "第 1 步：上传简历，确认岗位",
    desc: "支持 PDF / Word / 文本格式。上传后选择岗位与 JD，系统会自动解析简历并给出量化筛选结论。",
  },
  {
    title: "第 2 步：配置模式，预览蓝图",
    desc: "选择模式、难度、音色与计时方式，勾选面试须知后查看蓝图。蓝图确认之后才会创建面试记录。",
  },
  {
    title: "第 3 步：完成面试，查看六维报告",
    desc: "面试支持字幕、音色、动态追问与严格计时。结束后可查看六维评分、岗位匹配、薄弱知识点与参考答案。",
  },
];

function setupOnboarding() {
  const overlay = document.querySelector("#onboarding");
  if (!overlay) {
    return;
  }
  const title = overlay.querySelector("#onboarding-title");
  const desc = overlay.querySelector("#onboarding-desc");
  const stepNum = overlay.querySelector("#onboarding-step-num");
  const dots = Array.from(overlay.querySelectorAll(".dot"));
  const prevBtn = overlay.querySelector("#onboarding-prev");
  const nextBtn = overlay.querySelector("#onboarding-next");
  const skipBtn = overlay.querySelector("#onboarding-skip");
  let step = 0;

  const close = () => {
    overlay.classList.add("hidden");
    try {
      localStorage.setItem(ONBOARDING_STORAGE_KEY, "1");
    } catch (_error) {
      // 忽略存储失败
    }
  };

  const renderStep = () => {
    const item = ONBOARDING_STEPS[step];
    title.textContent = item.title;
    desc.textContent = item.desc;
    stepNum.textContent = String(step + 1);
    dots.forEach((dot, index) => dot.classList.toggle("active", index === step));
    prevBtn.classList.toggle("hidden", step === 0);
    nextBtn.textContent = step === ONBOARDING_STEPS.length - 1 ? "开始使用" : "下一步";
  };

  prevBtn.addEventListener("click", () => {
    step = Math.max(0, step - 1);
    renderStep();
  });
  nextBtn.addEventListener("click", () => {
    if (step === ONBOARDING_STEPS.length - 1) {
      close();
      return;
    }
    step += 1;
    renderStep();
  });
  skipBtn.addEventListener("click", close);

  let seen = false;
  try {
    seen = localStorage.getItem(ONBOARDING_STORAGE_KEY) === "1";
  } catch (_error) {
    seen = true;
  }
  if (!seen) {
    renderStep();
    overlay.classList.remove("hidden");
  }
}

const ROUTES = {
  home: { load: () => import("./pages/home.js"), nav: "home" },
  login: { load: () => import("./pages/login.js"), nav: "" },
  jobs: { load: () => import("./pages/jobs.js"), nav: "jobs" },
  diagnosis: { load: () => import("./pages/diagnosis.js"), nav: "new" },
  notifications: { load: () => import("./pages/notifications.js"), nav: "" },
  profile: { load: () => import("./pages/profile.js"), nav: "profile" },
  upload: { load: () => import("./pages/upload.js"), nav: "new" },
  screening: { load: () => import("./pages/screening.js"), nav: "new" },
  prepare: { load: () => import("./pages/prepare.js"), nav: "new" },
  interview: { load: () => import("./pages/interview.js"), nav: "new" },
  report: { load: () => import("./pages/report.js"), nav: "new" },
  share: { load: () => import("./pages/share.js"), nav: "" },
  legal: { load: () => import("./pages/legal.js"), nav: "" },
  batches: { load: () => import("./pages/batches.js"), nav: "batch" },
  history: { load: () => import("./pages/history.js"), nav: "history" },
  admin: { load: () => import("./pages/admin.js"), nav: "admin" },
};

let renderToken = 0;

function parseRoute() {
  const raw = window.location.hash.replace(/^#/, "");
  if (!raw) {
    return null;
  }
  const queryIndex = raw.indexOf("?");
  const pathPart = queryIndex === -1 ? raw : raw.slice(0, queryIndex);
  const queryString = queryIndex === -1 ? "" : raw.slice(queryIndex + 1);
  const parts = pathPart.split("/").filter((part) => part.length > 0);
  if (!parts.length) {
    return null;
  }
  return {
    section: parts[0],
    id: parts[1] ? decodeURIComponent(parts[1]) : null,
    query: new URLSearchParams(queryString),
  };
}

function updateNav(navKey) {
  document.querySelectorAll("[data-nav]").forEach((link) => {
    link.classList.toggle("active", link.dataset.nav === navKey);
  });
}

/* ---------------- 顶栏用户区与消息铃铛 ---------------- */

const NOTIFICATIONS_CHANGE_EVENT = "teae:notifications-change";

let unreadCount = 0;

function updateBellBadge() {
  const badge = document.querySelector("#header-bell-badge");
  if (!badge) {
    return;
  }
  if (unreadCount > 0) {
    badge.textContent = unreadCount > 99 ? "99+" : String(unreadCount);
    badge.classList.remove("hidden");
  } else {
    badge.textContent = "";
    badge.classList.add("hidden");
  }
}

async function refreshUnreadCount() {
  if (!isLoggedIn()) {
    unreadCount = 0;
    updateBellBadge();
    return;
  }
  try {
    const data = await getUnreadCount();
    unreadCount = Number(data && data.unread_count) || 0;
  } catch (_error) {
    unreadCount = 0;
  }
  updateBellBadge();
}

// 是否拥有任一运营后台模块权限（RBAC）：admin 角色或 permissions 非空即可进入后台。
function hasAdminPermission(user) {
  const perms = (user && user.permissions) || [];
  return Array.isArray(perms) && perms.length > 0;
}

function renderUserArea() {
  const box = document.querySelector("#header-user");
  if (!box) {
    return;
  }
  if (!isLoggedIn()) {
    unreadCount = 0;
    box.innerHTML =
      '<a class="btn btn-secondary btn-small header-login-btn" href="#/login">登录</a>';
    return;
  }
  const user = getUser() || {};
  const name = user.nickname || user.username || "用户";
  const initial = Array.from(String(name))[0] || "用";
  const guestMark = user.is_guest ? " · 游客" : "";
  const adminEntry =
    user.role === "admin" || hasAdminPermission(user)
      ? '<a class="user-dropdown-item" role="menuitem" href="#/admin">运营后台</a>'
      : "";
  box.innerHTML = `
    <button type="button" class="header-bell" data-action="open-notifications" aria-label="消息中心" title="消息中心">
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
        <path d="M12 3a5 5 0 0 0-5 5v3.4L5.6 14h12.8L17 11.4V8a5 5 0 0 0-5-5z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>
        <path d="M9.7 17a2.3 2.3 0 0 0 4.6 0" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>
      </svg>
      <span id="header-bell-badge" class="header-bell-badge hidden"></span>
    </button>
    <div class="user-menu">
      <button type="button" class="user-trigger" aria-haspopup="menu" aria-expanded="false">
        <span class="user-avatar" aria-hidden="true">${esc(initial)}</span>
        <span class="user-name">${esc(name)}</span>
        <span class="user-caret" aria-hidden="true">▾</span>
      </button>
      <div class="user-dropdown hidden" role="menu">
        <div class="user-dropdown-head">
          <strong>${esc(name)}</strong>
          <span class="muted">${esc(user.username || "")}${guestMark}</span>
        </div>
        ${adminEntry}
        <a class="user-dropdown-item" role="menuitem" href="#/profile">个人中心</a>
        <button type="button" class="user-dropdown-item" role="menuitem" data-action="logout">退出登录</button>
      </div>
    </div>
  `;
  updateBellBadge();
  refreshUnreadCount();
}

async function handleLogout() {
  await logout();
  renderUserArea();
  if (!window.location.hash.startsWith("#/login")) {
    window.location.hash = "#/login";
  }
}

function bindUserArea() {
  const box = document.querySelector("#header-user");
  if (!box) {
    return;
  }
  box.addEventListener("click", async (event) => {
    const bell = event.target.closest('[data-action="open-notifications"]');
    if (bell) {
      window.location.hash = "#/notifications";
      return;
    }
    const trigger = event.target.closest(".user-trigger");
    if (trigger) {
      const dropdown = box.querySelector(".user-dropdown");
      if (dropdown) {
        const opening = dropdown.classList.contains("hidden");
        dropdown.classList.toggle("hidden", !opening);
        trigger.setAttribute("aria-expanded", opening ? "true" : "false");
      }
      return;
    }
    const logoutButton = event.target.closest('[data-action="logout"]');
    if (logoutButton) {
      await handleLogout();
    }
  });
  document.addEventListener("click", (event) => {
    if (event.target.closest("#header-user")) {
      return;
    }
    const dropdown = box.querySelector(".user-dropdown");
    const trigger = box.querySelector(".user-trigger");
    if (dropdown && !dropdown.classList.contains("hidden")) {
      dropdown.classList.add("hidden");
      if (trigger) {
        trigger.setAttribute("aria-expanded", "false");
      }
    }
  });
}

function errorMarkup(message, title = "页面加载失败") {
  return `
    <section class="page">
      <div class="alert alert-error" role="alert">${esc(title)}：${esc(message || "未知错误")}</div>
      <div class="actions">
        <a class="btn btn-primary" href="#/upload">返回上传页</a>
        <a class="btn btn-secondary" href="#/history">返回历史记录</a>
      </div>
    </section>
  `;
}

/* ---------------- 协议同意门禁 ---------------- */

// null 表示尚未从后端读取；登录/登出后重置，强制重新校验。
let legalState = null;

async function ensureLegalAccepted() {
  if (legalState === null) {
    try {
      const me = await getMe();
      legalState = (me && me.legal) || { accepted: true, terms_version: "" };
    } catch (_error) {
      // 读取失败时不阻断页面，业务接口仍有服务端 403 兜底校验。
      legalState = { accepted: true, terms_version: "" };
    }
  }
  return Boolean(legalState.accepted);
}

function renderLegalGate(main) {
  const version = esc((legalState && legalState.terms_version) || "");
  main.innerHTML = `
    <section class="page legal-gate">
      <div class="card legal-gate-card">
        <span class="badge badge-ongoing">使用前确认</span>
        <h1 class="legal-gate-title">请阅读并同意相关协议</h1>
        <p class="muted">依据《个人信息保护法》等法律法规要求，使用本产品前需取得你的明确同意。</p>
        <ul class="legal-gate-points">
          <li>仅收集完成模拟面试所必需的账号、简历、作答与评分数据；</li>
          <li>视频录制默认关闭；开启后作答录像保存在本服务器与浏览器本地，保留 <span data-video-retention>${esc(videoRetentionLabel())}</span>后自动清理；</li>
          <li>AI 评分与评语仅用于练习参考，不构成真实录用结论；</li>
          <li>你可随时导出、删除数据或申请注销账号。</li>
        </ul>
        <div class="legal-gate-docs">
          <a href="#/legal/terms" target="_blank" rel="noopener">《用户协议》</a>
          <a href="#/legal/privacy" target="_blank" rel="noopener">《隐私政策》</a>
          <a href="#/legal/compliance" target="_blank" rel="noopener">《合规与合法性声明》</a>
        </div>
        <label class="legal-gate-check">
          <input type="checkbox" id="legal-gate-checkbox" />
          <span>我已阅读并同意上述协议${version ? `（${esc(version)}）` : ""}</span>
        </label>
        <div class="alert alert-error hidden" id="legal-gate-error" role="alert"></div>
        <div class="actions">
          <button type="button" class="btn btn-primary" id="legal-gate-accept" disabled>同意并继续</button>
          <button type="button" class="btn btn-secondary" id="legal-gate-logout">退出登录</button>
        </div>
      </div>
    </section>
  `;

  const checkbox = main.querySelector("#legal-gate-checkbox");
  const acceptBtn = main.querySelector("#legal-gate-accept");
  const errorBox = main.querySelector("#legal-gate-error");
  const logoutBtn = main.querySelector("#legal-gate-logout");

  checkbox.addEventListener("change", () => {
    acceptBtn.disabled = !checkbox.checked;
  });

  acceptBtn.addEventListener("click", async () => {
    if (!checkbox.checked) {
      return;
    }
    acceptBtn.disabled = true;
    acceptBtn.textContent = "提交中…";
    errorBox.classList.add("hidden");
    try {
      const data = await acceptLegal((legalState && legalState.terms_version) || "");
      legalState = (data && data.legal) || { accepted: true };
      await handleRoute();
    } catch (error) {
      acceptBtn.disabled = false;
      acceptBtn.textContent = "同意并继续";
      errorBox.textContent =
        error && error.message ? error.message : "提交失败，请稍后重试";
      errorBox.classList.remove("hidden");
    }
  });

  logoutBtn.addEventListener("click", async () => {
    await logout();
    window.location.hash = "#/login";
  });
}

async function handleRoute() {
  const main = document.querySelector("#app-main");
  if (!main) {
    return;
  }

  const route = parseRoute();
  if (!route) {
    window.location.hash = "#/home";
    return;
  }

  // 公开页面：登录页、分享页、法律文件页无需登录。
  const publicSections = ["login", "share", "legal"];
  if (route.section === "login") {
    if (isLoggedIn()) {
      window.location.hash = "#/home";
      return;
    }
  } else if (!publicSections.includes(route.section)) {
    if (!requireLogin()) {
      return;
    }
    // 未同意《用户协议》《隐私政策》时，除法律文件页外一律拦在使用前。
    const accepted = await ensureLegalAccepted();
    if (!accepted) {
      updateNav("");
      main.innerHTML = "";
      renderLegalGate(main);
      return;
    }
  }

  // 运营后台：admin 或拥有任一后台模块权限的角色可访问，否则提示 403 并跳回首页。
  if (route.section === "admin") {
    const user = getUser();
    if (!user || (user.role !== "admin" && !hasAdminPermission(user))) {
      updateNav("");
      main.innerHTML = `
        <section class="page">
          <div class="alert alert-error" role="alert">403：您没有权限访问运营后台。</div>
          <div class="actions">
            <a class="btn btn-primary" href="#/home">返回首页</a>
          </div>
        </section>
      `;
      return;
    }
  }

  const page = ROUTES[route.section];
  const token = ++renderToken;

  if (!page) {
    updateNav("");
    main.innerHTML = errorMarkup(`没有找到路由 #/${route.section}`, "页面不存在");
    return;
  }

  updateNav(page.nav);
  main.innerHTML = '<div class="loading">加载中…</div>';

  try {
    const module = await page.load();
    if (token !== renderToken) {
      return;
    }
    main.innerHTML = "";
    const params = route.id ? { id: route.id } : {};
    await module.render(main, params);
  } catch (error) {
    if (token !== renderToken) {
      return;
    }
    main.innerHTML = errorMarkup(error && error.message ? error.message : String(error));
  }
}

bindDisplayTools();
bindUserArea();
renderUserArea();
setupOnboarding();
// 本地录像保留期跟随后台留存策略里的 video_days（服务端 retention 任务用的同一个值），
// 前端不再写死 30 天；管理员改了配置，本地副本也按同一周期清理。
async function pruneLocalRecordings() {
  let maxAgeDays = getVideoRetentionDays();
  try {
    const items = await listPublicDicts("retention");
    const item = (items || []).find((dict) => dict && dict.key === "video_days");
    const days = Number(item && item.value);
    if (Number.isFinite(days) && days > 0) {
      maxAgeDays = Math.floor(days);
    }
  } catch (_error) {
    // 字典不可用（后端未启动 / 老库没有该配置）时按默认保留期清理，不打扰用户。
  }
  // 同一个值既用于本地清理，也供面试须知、上传页与回放提示的文案引用。
  setVideoRetentionDays(maxAgeDays);
  pruneRecordings(maxAgeDays).catch(() => {});
}

pruneLocalRecordings();

window.addEventListener(AUTH_CHANGE_EVENT, () => {
  // 登录态变化后重新向后端确认协议同意状态。
  legalState = null;
  renderUserArea();
});

// 业务接口被后端以 TERMS_REQUIRED 拦截（legalState 缓存或 getMe 降级放行时兜底）：
// 重置协议状态并重新走路由，渲染 legal gate；已在 gate 页则不重复渲染。
window.addEventListener("legal-consent-required", async () => {
  const main = document.querySelector("#app-main");
  if (main && main.querySelector(".legal-gate")) {
    return;
  }
  legalState = null;
  await handleRoute();
});
window.addEventListener(NOTIFICATIONS_CHANGE_EVENT, refreshUnreadCount);
window.addEventListener("hashchange", handleRoute);

if (isLoggedIn()) {
  refreshMe().catch(() => {
    // 令牌失效时由请求层统一跳转登录页。
  });
}

if (!window.location.hash) {
  window.location.hash = "#/home";
} else {
  handleRoute();
}
