import {
  cancelAccountDeletion,
  clearInterviews,
  deleteResume,
  exportMyData,
  getConsents,
  getMe,
  grantConsents,
  listResumes,
  listSessions,
  logoutAll,
  requestAccountDeletion,
  revokeConsent,
  revokeSession,
  submitFeedback,
  updateProfile,
} from "../api.js";
import { deleteAllRecordings } from "../recordings.js";
import {
  clearSession,
  getConsent,
  getUser,
  saveConsent,
  setUser,
  SERVER_TO_LOCAL_CONSENT,
} from "../auth.js";
import { esc, formatDate, setBusy, setNotice } from "../utils.js";

function initialOf(user) {
  const name = (user && (user.nickname || user.username)) || "用";
  return Array.from(name)[0] || "用";
}

function roleLabel(user) {
  if (!user) {
    return "—";
  }
  if (user.is_guest) {
    return "游客";
  }
  return user.role === "admin" ? "管理员" : "普通用户";
}

function renderAccount(user, authMeta) {
  const name = (user && (user.nickname || user.username)) || "未登录";
  const usage =
    user && user.is_guest
      ? `已体验 ${esc(authMeta && authMeta.guest_used != null ? authMeta.guest_used : 0)} / ${esc(
          authMeta && authMeta.guest_limit != null ? authMeta.guest_limit : 1,
        )} 次`
      : "正式账号";
  return `
    <div class="profile-identity">
      <span class="profile-avatar" aria-hidden="true">${esc(initialOf(user))}</span>
      <div>
        <h2 class="profile-name">${esc(name)}${user && user.is_guest ? '<span class="badge badge-ongoing profile-guest-badge">游客</span>' : ""}</h2>
        <p class="muted">${esc((user && user.username) || "—")} · ${esc(roleLabel(user))}</p>
      </div>
    </div>
    <div class="profile-fields">
      <div class="profile-field">
        <span class="profile-field-label">用户名</span>
        <strong>${esc((user && user.username) || "—")}</strong>
      </div>
      <div class="profile-field">
        <span class="profile-field-label">手机号</span>
        <strong>${esc((user && user.phone_masked) || "未绑定")}</strong>
      </div>
      <div class="profile-field">
        <span class="profile-field-label">注册时间</span>
        <strong>${esc(formatDate(user && user.created_at))}</strong>
      </div>
      <div class="profile-field">
        <span class="profile-field-label">账号类型</span>
        <strong>${usage}</strong>
      </div>
    </div>
    <div class="field profile-nickname-field">
      <label class="label" for="profile-nickname">修改昵称</label>
      <div class="nickname-form">
        <input id="profile-nickname" type="text" maxlength="30" value="${esc(
          (user && user.nickname) || "",
        )}" placeholder="输入新的昵称">
        <button id="save-nickname" type="button" class="btn btn-primary btn-small">保存</button>
      </div>
      <p class="field-hint">昵称用于顶栏与报告展示，不会影响账号登录。</p>
    </div>
  `;
}

function deleteDateText(value) {
  const date = new Date(value);
  if (!Number.isNaN(date.getTime())) {
    const pad = (number) => String(number).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  }
  return String(value || "").replace("T", " ").slice(0, 10) || "未知日期";
}

function deleteRemainingDays(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const days = Math.max(0, Math.ceil((date.getTime() - Date.now()) / 86400000));
  return `（剩余 ${days} 天）`;
}

function renderDangerZone(user) {
  const pending = Boolean(user && (user.delete_at || user.pending_delete));
  if (pending) {
    return `
      <div class="alert alert-warning pending-delete-note" role="alert">
        账号将于 ${esc(deleteDateText(user.delete_at))} 注销${esc(deleteRemainingDays(user.delete_at))}，冷静期内登录后可随时撤销。
      </div>
      <div class="actions">
        <button id="profile-cancel-delete" type="button" class="btn btn-primary">撤销注销</button>
      </div>`;
  }
  return `
    <p class="muted">申请后进入 7 天冷静期，期间可登录撤销；到期后账号、简历与全部面试数据会被永久删除。</p>
    <div class="actions">
      <button id="profile-delete-account" type="button" class="btn btn-danger">申请注销（7 天后生效）</button>
    </div>`;
}

function resumeJob(item) {
  return item.job_title || (item.parsed && item.parsed.job_title) || "未标注岗位";
}

function renderResumes(items, total) {
  if (!items.length) {
    return `
      <p class="muted">暂无简历。上传简历后可在此管理，删除会一并移除对应筛选与面试记录。</p>`;
  }
  // 这里只取最近一页，超出部分必须说明去向，否则会被误读成简历丢了。
  const hiddenHint =
    Number(total) > items.length
      ? `<p class="field-hint muted">本页仅列出最近 ${items.length} 份，共 ${Number(total)} 份；查看全部请前往历史记录页。</p>`
      : "";
  return `<div class="list">${items
    .map(
      (item) => `
      <div class="list-item">
        <div class="list-main">
          <div class="list-title">${esc(item.filename || "未命名简历")}</div>
          <div class="list-meta">
            <span class="badge badge-neutral">${esc(String(item.file_type || "").toUpperCase() || "未知格式")}</span>
            <span>岗位：${esc(resumeJob(item))}</span>
            <span>${esc(formatDate(item.created_at))}</span>
          </div>
        </div>
        <div class="item-actions">
          <a class="btn btn-secondary btn-small" href="#/diagnosis/${esc(item.id)}">简历诊断</a>
          <button type="button" class="btn btn-danger btn-small" data-resume-delete="${esc(item.id)}">删除</button>
        </div>
      </div>`,
    )
    .join("")}</div>${hiddenHint}`;
}

// 每次登录就多一行，全列出来会淹掉真正要处理的异常设备：本设备 + 最近活跃的几台。
const SESSION_LIST_LIMIT = 10;

function renderSessions(items) {
  if (!items.length) {
    return '<p class="muted">暂无有效登录设备。</p>';
  }
  const current = items.filter((item) => item.current);
  const others = items.filter((item) => !item.current);
  const visible = [
    ...current,
    ...others.slice(0, Math.max(0, SESSION_LIST_LIMIT - current.length)),
  ];
  const hidden = items.length - visible.length;
  const note = hidden
    ? `<p class="muted">另有 ${hidden} 台设备未显示，按最近活跃排序；可用「退出全部设备」一次清理。</p>`
    : "";
  return `<div class="list">${visible
    .map(
      (item) => `
      <div class="list-item">
        <div class="list-main">
          <div class="list-title">
            ${esc(item.device_label || "未知设备")}
            ${item.current ? '<span class="badge badge-ongoing">本设备</span>' : ""}
          </div>
          <div class="list-meta">
            <span>登录：${esc(formatDate(item.created_at))}</span>
            <span>最近活跃：${esc(formatDate(item.last_seen_at))}</span>
            <span>会话过期：${esc(formatDate(item.expires_at))}</span>
          </div>
        </div>
        ${
          item.current
            ? ""
            : `<div class="item-actions">
                 <button type="button" class="btn btn-danger btn-small" data-session-revoke="${esc(item.id)}">退出该设备</button>
               </div>`
        }
      </div>`,
    )
    .join("")}</div>${note}`;
}

/* ---------------- 服务端授权管理（隐私政策 / 音视频采集 / AI 评估） ---------------- */

// 功能授权（可独立撤回）。隐私政策属法律协议，不在此列，由 renderLegalState 单独展示。
const SERVER_CONSENT_COPY = {
  av_capture: {
    title: "音视频采集",
    desc: "允许面试过程请求摄像头与麦克风，用于本地预览、试录与语音作答。",
    off: "撤回后面试将切换为纯文本作答，摄像头与麦克风相关功能不可用；已保存的作答录像会同时从服务器与本机删除。",
  },
  ai_eval: {
    title: "AI 评估",
    desc: "允许系统由规则引擎与 AI 模型生成评分、建议并播报题目。",
    off: "撤回后不再生成 AI 评分与建议，题目仅显示文字、不自动播报。",
  },
};

let profileToastTimer = null;
function toast(message) {
  let el = document.querySelector(".toast.profile-toast");
  if (!el) {
    el = document.createElement("div");
    el.className = "toast profile-toast";
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.classList.remove("hidden");
  if (profileToastTimer) {
    clearTimeout(profileToastTimer);
  }
  profileToastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
}

function renderLegalState(legal) {
  const accepted = Boolean(legal && legal.accepted);
  const version = esc((legal && legal.terms_version) || "");
  const updatedAt = legal && legal.updated_at ? esc(legal.updated_at) : "";
  const acceptedAt =
    legal && legal.accepted_at ? `同意时间：${formatDate(legal.accepted_at)}` : "同意时间：—";
  const docs = Array.isArray(legal && legal.documents) ? legal.documents : [];
  const docLinks = docs
    .map(
      (d) =>
        `<a href="#/legal/${esc(d.key)}" target="_blank" rel="noopener">《${esc(
          d.title,
        )}》</a>`,
    )
    .join("、");
  const badge = accepted
    ? '<span class="badge badge-ongoing">已同意</span>'
    : '<span class="badge badge-expired">待同意</span>';
  return `
    <div class="consent-item">
      <div class="consent-main">
        <strong>法律协议</strong>
        <p class="field-hint consent-desc">使用本产品需同意 ${docLinks || "相关协议"}；${
          accepted ? "你已同意当前版本，可在下方查看。" : "请先同意后再使用相关功能。"
        }</p>
        <p class="field-hint muted">版本 ${version}${updatedAt ? ` · 更新于 ${updatedAt}` : ""} · ${esc(acceptedAt)}</p>
      </div>
      <div class="item-actions consent-actions">
        ${badge}
        <a class="btn btn-secondary btn-small" href="#/legal/terms" target="_blank" rel="noopener">查看</a>
      </div>
    </div>`;
}

function renderServerConsents(items) {
  const byType = {};
  (Array.isArray(items) ? items : []).forEach((item) => {
    if (item && item.consent_type) {
      byType[item.consent_type] = item;
    }
  });
  return Object.entries(SERVER_CONSENT_COPY)
    .map(([type, copy]) => {
      const record = byType[type] || null;
      const granted = Boolean(record && record.granted);
      const revoked = Boolean(record && record.revoked_at) && !granted;
      const badge = granted
        ? '<span class="badge badge-ongoing">已授权</span>'
        : revoked
          ? '<span class="badge badge-expired">已撤回</span>'
          : '<span class="badge badge-neutral">未授权</span>';
      const grantedAt =
        record && record.granted_at ? `授权时间：${formatDate(record.granted_at)}` : "授权时间：—";
      const action = granted
        ? `<button type="button" class="btn btn-danger btn-small" data-consent-revoke="${esc(type)}">撤回</button>`
        : `<button type="button" class="btn btn-secondary btn-small" data-consent-grant="${esc(type)}">重新授权</button>`;
      return `
        <div class="consent-item">
          <div class="consent-main">
            <strong>${esc(copy.title)}</strong>
            <p class="field-hint consent-desc">${esc(granted ? copy.desc : copy.off)}</p>
            <p class="field-hint muted">${esc(grantedAt)}</p>
          </div>
          <div class="item-actions consent-actions">
            ${badge}
            ${action}
          </div>
        </div>`;
    })
    .join("");
}

function syncLocalConsent(serverType, granted) {
  const key = SERVER_TO_LOCAL_CONSENT[serverType];
  if (!key) {
    return;
  }
  saveConsent({ ...getConsent(), [key]: granted });
}

// 导出与清空都是「先扫全部数据再逐条删文件」的慢请求，账号注销还会把会话清掉；
// 同一时刻只放行一个，否则会出现「导出到的正是刚被清空的那批」「撤销后又被旧回包写回待注销」。
const PROFILE_SLOW_ACTIONS = [
  "#profile-export",
  "#profile-clear",
  "#profile-logout-all",
  "#profile-delete-account",
  "#profile-cancel-delete",
  "[data-resume-delete]",
  "[data-session-revoke]",
  "[data-consent-revoke]",
  "[data-consent-grant]",
].join(", ");

let profileActionBusy = false;

function beginProfileAction(container, notice) {
  if (profileActionBusy) {
    setNotice(notice, "上一个操作还在处理中，请等它完成后再操作。", "warning");
    return false;
  }
  profileActionBusy = true;
  container.querySelectorAll(PROFILE_SLOW_ACTIONS).forEach((el) => {
    if (el.disabled) {
      return;
    }
    el.disabled = true;
    el.dataset.profileLocked = "1";
  });
  return true;
}

function endProfileAction(container) {
  profileActionBusy = false;
  container.querySelectorAll("[data-profile-locked]").forEach((el) => {
    delete el.dataset.profileLocked;
    el.disabled = false;
  });
}

export async function render(container) {
  const cachedUser = getUser();

  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>个人中心</h1>
          <p class="page-sub">管理账号资料、登录设备、授权与数据。</p>
        </div>
        <div class="actions">
          <a class="btn btn-secondary" href="#/home">返回首页</a>
        </div>
      </div>

      <div id="profile-notice" class="alert hidden" role="alert"></div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">账号资料</h2>
            <p class="muted">昵称可随时修改；手机号与账号类型仅作展示。</p>
          </div>
        </div>
        <div id="profile-account">${renderAccount(cachedUser, {})}</div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">简历管理</h2>
            <p class="muted">删除简历会同时移除对应筛选与面试记录。</p>
          </div>
        </div>
        <div id="profile-resume-list"><p class="muted">加载中…</p></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">登录设备</h2>
            <p class="muted">可远程退出其他设备；退出当前设备前请确认。</p>
          </div>
        </div>
        <div id="profile-session-list"><p class="muted">加载中…</p></div>
        <div class="actions profile-session-actions">
          <button id="profile-logout-all" type="button" class="btn btn-danger">退出全部设备</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">授权管理</h2>
            <p class="muted">
              法律协议为使用产品的前提，不可单独撤回；音视频采集与 AI 评估可随时撤回或重新授权。
              撤回音视频采集会同时删除已保存的作答录像，面试改为纯文本作答。
            </p>
          </div>
        </div>
        <div id="profile-server-consent"><p class="muted">加载中…</p></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">意见反馈</h2>
            <p class="muted">提交功能建议或使用问题，我们会据此持续改进。</p>
          </div>
        </div>
        <form id="profile-feedback-form" class="feedback-form" novalidate>
          <div class="form-grid">
            <div class="field">
              <label class="label" for="profile-feedback-category">反馈分类</label>
              <select id="profile-feedback-category">
                <option value="功能建议">功能建议</option>
                <option value="使用问题">使用问题</option>
                <option value="内容问题">内容问题</option>
                <option value="其他" selected>其他</option>
              </select>
            </div>
            <div class="field">
              <label class="label" for="profile-feedback-contact">联系方式（选填）</label>
              <input id="profile-feedback-contact" type="text" maxlength="100" placeholder="手机号或邮箱，便于回访">
            </div>
          </div>
          <div class="field">
            <label class="label" for="profile-feedback-content">反馈内容<span class="required-mark" aria-hidden="true">*</span></label>
            <textarea id="profile-feedback-content" rows="4" maxlength="2000" placeholder="请描述你遇到的问题或建议（5–2000 字）"></textarea>
            <p class="field-hint" id="profile-feedback-count">0 / 2000 字</p>
          </div>
          <div class="actions">
            <button id="profile-feedback-submit" type="submit" class="btn btn-primary">提交反馈</button>
          </div>
        </form>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">数据管理</h2>
            <p class="muted">导出本人全部数据（账号、简历、面试、报告、训练计划、反馈与授权记录）为 JSON；清空面试数据不影响简历与账号。注销入口见下方。</p>
          </div>
        </div>
        <div class="actions">
          <button id="profile-export" type="button" class="btn btn-secondary">导出我的数据</button>
          <button id="profile-clear" type="button" class="btn btn-danger">清空全部面试数据</button>
        </div>
      </div>

      <div class="card danger-zone">
        <div class="card-head">
          <div>
            <h2 class="card-title">注销账号</h2>
            <p class="muted">注销改为 7 天冷静期申请制，到期后永久删除账号与全部数据。</p>
          </div>
        </div>
        <div id="profile-danger-body">${renderDangerZone(cachedUser)}</div>
      </div>
    </section>
  `;

  const notice = container.querySelector("#profile-notice");
  const accountBox = container.querySelector("#profile-account");
  const resumeBox = container.querySelector("#profile-resume-list");
  const sessionBox = container.querySelector("#profile-session-list");
  const dangerBox = container.querySelector("#profile-danger-body");
  let authMeta = {};
  let currentUser = cachedUser;

  /* ---------------- 账号资料 ---------------- */

  // /api/auth/me 拿到的是发起那一刻的快照；期间保存昵称的话，晚到的旧回包不能再把它盖回去。
  let profileRevision = 0;

  container.addEventListener("click", async (event) => {
    const saveButton = event.target.closest("#save-nickname");
    if (!saveButton) {
      return;
    }
    const input = container.querySelector("#profile-nickname");
    const nickname = input ? input.value.trim() : "";
    if (!nickname) {
      setNotice(notice, "昵称不能为空");
      input.focus();
      return;
    }
    if (nickname.length > 30) {
      setNotice(notice, "昵称不能超过 30 个字符");
      input.focus();
      return;
    }
    setBusy(saveButton, true, "保存中…");
    try {
      const data = await updateProfile({ nickname });
      const user = (data && data.user) || { ...(getUser() || {}), nickname };
      // 顶栏和别的页面都读 auth 缓存，不写回去就只有这张卡片换了名字。
      setUser(user);
      currentUser = user;
      profileRevision += 1;
      accountBox.innerHTML = renderAccount(user, authMeta);
      setNotice(notice, "昵称已更新", "success");
    } catch (error) {
      setNotice(notice, error.message || "昵称保存失败");
      setBusy(saveButton, false);
    }
  });

  const revisionAtLoad = profileRevision;
  // 不直接用 refreshMe：它会把回包无条件写进 auth 缓存，旧快照就能盖掉刚保存的昵称。
  getMe()
    .then((data) => {
      if (!data || !data.user || revisionAtLoad !== profileRevision) {
        return;
      }
      setUser(data.user);
      authMeta = data.auth || {};
      currentUser = data.user;
      accountBox.innerHTML = renderAccount(data.user, authMeta);
      dangerBox.innerHTML = renderDangerZone(currentUser);
    })
    .catch(() => {
      // 网络异常时保留本地缓存展示。
    });

  /* ---------------- 简历管理 ---------------- */

  const loadResumes = async () => {
    try {
      const data = await listResumes(1, 50);
      resumeBox.innerHTML = renderResumes(data.items || [], data.total);
    } catch (error) {
      resumeBox.innerHTML = `<p class="muted">${esc(error.message || "简历加载失败")}</p>`;
    }
  };

  resumeBox.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-resume-delete]");
    if (!button) {
      return;
    }
    const id = button.dataset.resumeDelete;
    if (!window.confirm("确认删除该简历？对应的筛选报告与面试记录会一并删除。")) {
      return;
    }
    if (!beginProfileAction(container, notice)) {
      return;
    }
    setBusy(button, true, "删除中…");
    try {
      await deleteResume(id);
      setNotice(notice, "简历已删除", "success");
      await loadResumes();
    } catch (error) {
      setNotice(notice, error.message || "删除失败");
      setBusy(button, false);
    } finally {
      endProfileAction(container);
    }
  });

  /* ---------------- 登录设备 ---------------- */

  const loadSessions = async () => {
    try {
      const data = await listSessions();
      sessionBox.innerHTML = renderSessions(data.items || []);
    } catch (error) {
      sessionBox.innerHTML = `<p class="muted">${esc(error.message || "登录设备加载失败")}</p>`;
    }
  };

  sessionBox.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-session-revoke]");
    if (!button) {
      return;
    }
    if (!window.confirm("确认退出该设备的登录？该设备下次请求会要求重新登录。")) {
      return;
    }
    if (!beginProfileAction(container, notice)) {
      return;
    }
    setBusy(button, true, "退出中…");
    try {
      await revokeSession(button.dataset.sessionRevoke);
      setNotice(notice, "该设备已退出登录", "success");
      await loadSessions();
    } catch (error) {
      setNotice(notice, error.message || "退出设备失败");
      setBusy(button, false);
    } finally {
      endProfileAction(container);
    }
  });

  container.querySelector("#profile-logout-all").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (!window.confirm("确认退出全部设备？包括当前设备在内都需要重新登录。")) {
      return;
    }
    if (!beginProfileAction(container, notice)) {
      return;
    }
    setBusy(button, true, "退出中…");
    try {
      await logoutAll();
      clearSession();
      window.location.hash = "#/login";
    } catch (error) {
      setNotice(notice, error.message || "退出全部设备失败");
      setBusy(button, false);
    } finally {
      endProfileAction(container);
    }
  });

  /* ---------------- 服务端授权管理 ---------------- */

  const serverConsentBox = container.querySelector("#profile-server-consent");

  const loadServerConsents = async () => {
    try {
      const [me, data] = await Promise.all([getMe(), getConsents()]);
      const legal = (me && me.legal) || null;
      const items = Array.isArray(data) ? data : (data && data.items) || [];
      serverConsentBox.innerHTML =
        renderLegalState(legal) + renderServerConsents(items);
    } catch (error) {
      serverConsentBox.innerHTML = `<div class="alert alert-error" role="alert">${esc(
        error.message || "授权记录加载失败，请稍后重试",
      )}</div>`;
    }
  };

  serverConsentBox.addEventListener("click", async (event) => {
    const revokeButton = event.target.closest("[data-consent-revoke]");
    const grantButton = event.target.closest("[data-consent-grant]");
    const button = revokeButton || grantButton;
    if (!button) {
      return;
    }
    const type = revokeButton ? button.dataset.consentRevoke : button.dataset.consentGrant;
    const copy = SERVER_CONSENT_COPY[type] || { title: type, off: "" };
    if (revokeButton && !window.confirm(`确认撤回「${copy.title}」授权？${copy.off}`)) {
      return;
    }
    if (!beginProfileAction(container, notice)) {
      return;
    }
    setBusy(button, true, revokeButton ? "撤回中…" : "授权中…");
    try {
      if (revokeButton) {
        const result = await revokeConsent(type);
        syncLocalConsent(type, false);
        const deleted = Number(result && result.recordings_deleted) || 0;
        if (type === "av_capture") {
          // 服务器删了录像，本机 IndexedDB 副本也得跟着删，否则撤回后仍能回放。
          await deleteAllRecordings();
        }
        toast(
          deleted
            ? `已撤回「${copy.title}」授权，同时删除 ${deleted} 段作答录像`
            : `已撤回「${copy.title}」授权，对应功能将不可用`,
        );
      } else {
        await grantConsents([type]);
        syncLocalConsent(type, true);
        setNotice(notice, `已重新授权「${copy.title}」`, "success");
      }
      await loadServerConsents();
    } catch (error) {
      setNotice(notice, error.message || "操作失败，请稍后重试");
      setBusy(button, false);
    } finally {
      endProfileAction(container);
    }
  });

  /* ---------------- 数据管理 ---------------- */

  const downloadJson = (payload) => {
    const blob = new Blob([JSON.stringify(payload, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, "");
    link.href = url;
    link.download = `teae-data-${stamp}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  container.querySelector("#profile-export").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (!beginProfileAction(container, notice)) {
      return;
    }
    setBusy(button, true, "导出中…");
    setNotice(notice, "正在汇总本人数据，请稍候…", "info");
    try {
      const data = await exportMyData();
      downloadJson(data);
      const count = (data.interviews || []).length;
      setNotice(notice, `已导出全部个人数据，含 ${count} 场面试记录`, "success");
    } catch (error) {
      setNotice(notice, error.message || "导出失败");
    } finally {
      setBusy(button, false);
      endProfileAction(container);
    }
  });

  container.querySelector("#profile-clear").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (!window.confirm("确定清空全部面试数据？简历与账号资料不受影响，该操作不可恢复。")) {
      return;
    }
    if (!beginProfileAction(container, notice)) {
      return;
    }
    setBusy(button, true, "清空中…");
    try {
      await clearInterviews();
      // 清空面试时一并清理浏览器里留存的作答录像。
      await deleteAllRecordings();
      setNotice(notice, "全部面试数据已清空", "success");
    } catch (error) {
      setNotice(notice, error.message || "清空失败");
    } finally {
      setBusy(button, false);
      endProfileAction(container);
    }
  });

  /* ---------------- 意见反馈 ---------------- */

  const feedbackForm = container.querySelector("#profile-feedback-form");
  const feedbackContent = container.querySelector("#profile-feedback-content");
  const feedbackCount = container.querySelector("#profile-feedback-count");
  const feedbackSubmit = container.querySelector("#profile-feedback-submit");

  const syncFeedbackCount = () => {
    if (feedbackCount && feedbackContent) {
      feedbackCount.textContent = `${feedbackContent.value.length} / 2000 字`;
    }
  };
  feedbackContent.addEventListener("input", syncFeedbackCount);
  syncFeedbackCount();

  feedbackForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const category = container.querySelector("#profile-feedback-category").value;
    const contact = container.querySelector("#profile-feedback-contact").value.trim();
    const content = feedbackContent.value.trim();
    if (content.length < 5) {
      setNotice(notice, "反馈内容至少需要 5 个字");
      feedbackContent.focus();
      return;
    }
    if (content.length > 2000) {
      setNotice(notice, "反馈内容不能超过 2000 字");
      feedbackContent.focus();
      return;
    }
    if (contact.length > 100) {
      setNotice(notice, "联系方式不能超过 100 个字符");
      return;
    }
    setNotice(notice, "");
    setBusy(feedbackSubmit, true, "提交中…");
    try {
      const payload = { category, content };
      if (contact) {
        payload.contact = contact;
      }
      await submitFeedback(payload);
      feedbackForm.reset();
      container.querySelector("#profile-feedback-category").value = "其他";
      syncFeedbackCount();
      setNotice(notice, "反馈已提交，感谢你的建议", "success");
    } catch (error) {
      setNotice(notice, error.message || "反馈提交失败");
    } finally {
      setBusy(feedbackSubmit, false);
    }
  });

  /* ---------------- 注销账号 ---------------- */

  dangerBox.addEventListener("click", async (event) => {
    const requestButton = event.target.closest("#profile-delete-account");
    if (requestButton) {
      if (
        !window.confirm(
          "申请注销后账号将进入 7 天冷静期：\n· 冷静期内登录原账号可随时撤销；\n· 7 天后账号、简历与全部面试数据将被永久删除，无法恢复。\n\n确定申请注销吗？",
        )
      ) {
        return;
      }
      if (!beginProfileAction(container, notice)) {
        return;
      }
      setBusy(requestButton, true, "提交中…");
      try {
        const data = await requestAccountDeletion();
        const deleteAt = deleteDateText(data && data.delete_at);
        // 注销申请即视为数据删除意愿，同步清空本机作答录像。
        await deleteAllRecordings();
        window.alert(
          `注销申请已提交，账号将于 ${deleteAt} 注销。7 天内使用原账号登录可撤销。`,
        );
        clearSession();
        window.location.hash = "#/login";
      } catch (error) {
        setNotice(notice, error.message || "注销申请失败");
        setBusy(requestButton, false);
      } finally {
        endProfileAction(container);
      }
      return;
    }

    const cancelButton = event.target.closest("#profile-cancel-delete");
    if (cancelButton) {
      if (!window.confirm("确定撤销注销申请？账号将恢复正常使用。")) {
        return;
      }
      if (!beginProfileAction(container, notice)) {
        return;
      }
      setBusy(cancelButton, true, "撤销中…");
      try {
        await cancelAccountDeletion();
        currentUser = { ...(getUser() || {}), delete_at: null, pending_delete: false };
        setUser(currentUser);
        dangerBox.innerHTML = renderDangerZone(currentUser);
        setNotice(notice, "已撤销注销，账号恢复正常", "success");
      } catch (error) {
        setNotice(notice, error.message || "撤销注销失败");
        setBusy(cancelButton, false);
      } finally {
        endProfileAction(container);
      }
    }
  });

  await Promise.all([loadServerConsents(), loadResumes(), loadSessions()]);
}
