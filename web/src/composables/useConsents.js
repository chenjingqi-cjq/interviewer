/**
 * 开始面试前的授权确认：隐私政策与 AI 评估必须已授权；
 * 音视频采集可选，未勾选则全程纯文本作答。
 *
 * 弹窗本身是 ConsentModal.vue，这里保留原生版的判定顺序与本机/服务端双写规则。
 */
import { getMe } from "@/api/index.js";
import { CONSENT_KEY, saveConsent } from "@/api/token.js";
import { useConsentModalStore } from "@/stores/consentModal.js";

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
    // 不需要弹窗时清掉创建面试时暂存的语音偏好，避免影响后续无关的授权弹窗。
    useConsentModalStore().preferMedia = false;
    return true;
  }
  return useConsentModalStore().open(consents);
}
