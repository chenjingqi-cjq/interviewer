/**
 * 隐私授权弹窗：进入面试准备页前确认隐私政策、音视频采集与 AI 评估三项授权。
 * 法律协议与 AI 评估必须勾选；音视频采集是敏感个人信息，可以不勾，改走纯文本作答。
 */

import { getMe, grantConsents } from "../api.js";
import {
  CONSENT_KEY,
  getConsent,
  saveConsent,
  SERVER_TO_LOCAL_CONSENT,
} from "../auth.js";
import { esc } from "../utils.js";

// 面试功能授权（可独立撤回）。隐私政策属法律协议，由 legal gate 统一管理，
// 此处仅作告知展示，状态来自 me.legal.accepted，不参与提交。
const FEATURE_CONSENT_TYPES = ["av_capture", "ai_eval"];
// 不勾选也能开始面试：摄像头/麦克风属生物识别信息，强制勾选等于捆绑授权。
const OPTIONAL_CONSENT_TYPES = ["av_capture"];

const CONSENT_ITEMS = [
  {
    type: "privacy",
    title: "隐私政策",
    summary: "我们如何收集、使用与保护你的个人信息。",
    detail:
      "我们仅收集为提供模拟面试服务所必需的信息：账号资料（用户名、手机号）、你上传的简历与面试作答内容。" +
      "这些信息用于生成评分报告、历史记录与个性化训练建议，不会出售或共享给无关第三方。" +
      "你可以在「个人中心」导出或清空全部面试数据，也可以申请注销账号，注销后数据会被永久删除。",
  },
  {
    type: "av_capture",
    title: "音视频采集说明",
    summary: "面试过程中摄像头与麦克风的使用方式。",
    detail:
      "面试准备页与面试过程会请求你的摄像头与麦克风权限，用于本地设备检测、试录回放与语音作答。" +
      "准备阶段的画面与试录仅在本机处理与回放，不会上传服务器，也不会进入报告；" +
      "该项可自主选择：不勾选同样可以开始面试，届时全程以纯文本作答，不会请求摄像头与麦克风。" +
      "若撤回该授权，面试将切换为纯文本作答模式，可随时在「个人中心 → 授权管理」重新开启。",
  },
  {
    type: "ai_eval",
    title: "AI 评估告知",
    summary: "评分与建议由规则引擎与 AI 模型生成，仅供练习参考。",
    detail:
      "你的作答内容会由规则引擎与 AI 模型综合分析，生成六维评分、改进建议与追问题目。" +
      "评估结果仅用于练习参考，不构成任何录用结论或承诺；题目播报语音由系统合成。" +
      "若撤回该授权，面试中将不再自动播报题目语音，仅显示文字题目。",
  },
];

function readServerConsents(me) {
  if (!me) {
    return null;
  }
  const source = (me && me.consents) || (me.user && me.user.consents) || {};
  const legal = (me && me.legal) || {};
  return {
    // 隐私政策属法律协议，状态以 legal.accepted 为准；功能授权来自 consents。
    privacy: Boolean(legal.accepted),
    av_capture: Boolean(source.av_capture),
    ai_eval: Boolean(source.ai_eval),
  };
}

function hasLocalConsent() {
  try {
    return Boolean(localStorage.getItem(CONSENT_KEY));
  } catch (_error) {
    return true;
  }
}

function itemMarkup(item, granted) {
  // 隐私政策属法律协议：能进入面试前说明 legal gate 已通过，此处默认勾选且禁用，
  // 仅作告知；如需变更请通过 legal gate 或个人中心处理。
  const isLegal = item.type === "privacy";
  const optional = OPTIONAL_CONSENT_TYPES.includes(item.type);
  // 已授权过的项直接勾上，避免用户为了开始面试反复勾同样的东西。
  const checked = isLegal || Boolean(granted && granted[item.type]);
  const checkboxAttr = `${checked ? "checked" : ""}${isLegal ? " disabled" : ""}`;
  const legalHint = isLegal
    ? `<span class="consent-check-legal-hint">已在登录时同意 · <a href="#/legal/privacy" target="_blank" rel="noopener">查看</a></span>`
    : "";
  return `
    <div class="consent-check-item" data-consent-item="${esc(item.type)}">
      <label class="consent-check-label">
        <input type="checkbox" data-consent-check="${esc(item.type)}" ${checkboxAttr}>
        <span>
          <strong>${esc(item.title)} <span class="tag ${optional ? "tag-neutral" : "tag-warning"}">${optional ? "可选" : "必填"}</span></strong>
          <span class="consent-check-summary">${esc(item.summary)}</span>
          ${legalHint}
        </span>
      </label>
      <button type="button" class="btn btn-ghost btn-small" data-consent-detail="${esc(item.type)}" aria-expanded="false">查看详情</button>
      <p class="consent-check-detail hidden" data-consent-detail-text="${esc(item.type)}">${esc(item.detail)}</p>
    </div>`;
}

function openConsentModal(granted) {
  return new Promise((resolve) => {
    const overlay = document.createElement("div");
    overlay.className = "admin-modal-overlay";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.innerHTML = `
      <div class="admin-modal">
        <div class="admin-modal-head">
          <h3 class="admin-modal-title">开始面试前的授权确认</h3>
        </div>
        <div class="admin-modal-body">
          <p class="muted">「必填」项勾选后才能开始面试；「可选」项不勾选同样可以开始，音视频采集未授权时全程纯文本作答。</p>
          <div class="consent-check-list">
            ${CONSENT_ITEMS.map((item) => itemMarkup(item, granted)).join("")}
          </div>
          <div class="alert alert-error hidden" data-consent-error role="alert"></div>
          <div class="admin-modal-actions">
            <button type="button" class="btn btn-secondary" data-consent-decline>暂不同意</button>
            <button type="button" class="btn btn-primary" data-consent-agree disabled>同意并开始</button>
          </div>
        </div>
      </div>`;
    document.body.appendChild(overlay);

    const agreeButton = overlay.querySelector("[data-consent-agree]");
    const declineButton = overlay.querySelector("[data-consent-decline]");
    const errorBox = overlay.querySelector("[data-consent-error]");
    // 仅功能授权（av_capture / ai_eval）参与勾选校验；隐私政策为禁用态，不计入。
    const checkboxes = Array.from(overlay.querySelectorAll("[data-consent-check]"))
      .filter((input) => !input.disabled);
    const requiredBoxes = checkboxes.filter(
      (input) => !OPTIONAL_CONSENT_TYPES.includes(input.dataset.consentCheck),
    );

    const close = (result) => {
      overlay.remove();
      resolve(result);
    };

    const syncAgreeState = () => {
      agreeButton.disabled = !requiredBoxes.every((input) => input.checked);
    };

    checkboxes.forEach((input) => {
      input.addEventListener("change", syncAgreeState);
    });
    syncAgreeState();

    overlay.querySelectorAll("[data-consent-detail]").forEach((button) => {
      button.addEventListener("click", () => {
        const type = button.dataset.consentDetail;
        const detail = overlay.querySelector(`[data-consent-detail-text="${type}"]`);
        if (!detail) {
          return;
        }
        const expanded = detail.classList.toggle("hidden") === false;
        button.setAttribute("aria-expanded", expanded ? "true" : "false");
        button.textContent = expanded ? "收起详情" : "查看详情";
      });
    });

    declineButton.addEventListener("click", () => close(false));

    agreeButton.addEventListener("click", async () => {
      agreeButton.disabled = true;
      declineButton.disabled = true;
      agreeButton.textContent = "提交中…";
      errorBox.classList.add("hidden");
      try {
        // 仅提交功能授权（av_capture / ai_eval）；隐私政策由 legal gate 管理，不重复提交。
        const selected = checkboxes
          .filter((input) => input.checked)
          .map((input) => input.dataset.consentCheck)
          .filter((type) => FEATURE_CONSENT_TYPES.includes(type));
        if (selected.length) {
          await grantConsents(selected);
        }
        // 面试页按本机开关决定要不要请求摄像头，所以勾选项必须同步落到本机；
        // 未勾选只做「本机不采集」，不代替个人中心的撤回（撤回会删录像）。
        const local = getConsent();
        checkboxes.forEach((input) => {
          const key = SERVER_TO_LOCAL_CONSENT[input.dataset.consentCheck];
          if (key) {
            local[key] = input.checked;
          }
        });
        saveConsent(local);
        close(true);
      } catch (error) {
        errorBox.textContent = error.message || "授权提交失败，请稍后重试";
        errorBox.classList.remove("hidden");
        declineButton.disabled = false;
        agreeButton.textContent = "同意并开始";
        syncAgreeState();
      }
    });
  });
}

/**
 * 确认当前用户已完成开始面试所必需的授权。
 * 隐私政策与 AI 评估必须已授权；音视频采集可选，未勾选则全程纯文本作答。
 */
export async function ensureConsents() {
  let me = null;
  try {
    me = await getMe();
  } catch (_error) {
    me = null;
  }
  const consents = readServerConsents(me);
  if (consents && !hasLocalConsent()) {
    // 本机首次进入：用服务端授权当初始值，否则「服务端未授权 + 本机默认开」
    // 会让面试页在没授权的情况下请求摄像头。
    saveConsent({ media: consents.av_capture, ai_eval: consents.ai_eval });
  }
  if (consents && consents.privacy && consents.ai_eval) {
    return true;
  }
  return openConsentModal(consents);
}
