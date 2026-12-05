<script setup>
import { computed, reactive, ref, watch } from "vue";
import { grantConsents } from "@/api/index.js";
import {
  SERVER_TO_LOCAL_CONSENT,
  getConsent,
  saveConsent,
} from "@/api/token.js";
import { useConsentModalStore } from "@/stores/consentModal.js";

const modal = useConsentModalStore();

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

const checked = reactive({ privacy: true, av_capture: false, ai_eval: false });
const expanded = reactive({});
const busy = ref(false);
const message = ref("");

const optionalTypes = computed(() => OPTIONAL_CONSENT_TYPES);

const canAgree = computed(() =>
  CONSENT_ITEMS.filter(
    (item) => item.type !== "privacy" && !OPTIONAL_CONSENT_TYPES.includes(item.type),
  ).every((item) => checked[item.type])
);

// 弹窗每次打开都按服务端授权重新初始化勾选态。
watch(
  () => modal.visible,
  (visible) => {
    if (!visible) {
      return;
    }
    const granted = modal.granted || {};
    checked.privacy = true;
    // 创建面试时主动选了语音问答，则预勾选音视频采集（仍需用户点「同意并开始」）。
    checked.av_capture = Boolean(granted.av_capture) || Boolean(modal.preferMedia);
    checked.ai_eval = Boolean(granted.ai_eval);
    modal.preferMedia = false;
    Object.keys(expanded).forEach((key) => delete expanded[key]);
    busy.value = false;
    message.value = "";
  },
  { immediate: true },
);

function toggleDetail(type) {
  expanded[type] = !expanded[type];
}

function decline() {
  if (busy.value) {
    return;
  }
  modal.settle(false);
}

async function agree() {
  if (!canAgree.value || busy.value) {
    return;
  }
  busy.value = true;
  message.value = "";
  try {
    // 仅提交功能授权（av_capture / ai_eval）；隐私政策由 legal gate 管理，不重复提交。
    const selected = FEATURE_CONSENT_TYPES.filter((type) => checked[type]);
    if (selected.length) {
      await grantConsents(selected);
    }
    // 面试页按本机开关决定要不要请求摄像头，所以勾选项必须同步落到本机；
    // 未勾选只做「本机不采集」，不代替个人中心的撤回（撤回会删录像）。
    const local = getConsent();
    Object.entries(SERVER_TO_LOCAL_CONSENT).forEach(([serverKey, localKey]) => {
      if (FEATURE_CONSENT_TYPES.includes(serverKey)) {
        local[localKey] = Boolean(checked[serverKey]);
      }
    });
    saveConsent(local);
    modal.settle(true);
  } catch (error) {
    message.value = (error && error.message) || "授权提交失败，请稍后重试";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div
    v-if="modal.visible"
    class="admin-modal-overlay"
    role="dialog"
    aria-modal="true"
    aria-labelledby="consent-modal-title"
  >
    <div class="admin-modal">
      <div class="admin-modal-head">
        <h3 id="consent-modal-title" class="admin-modal-title">开始面试前的授权确认</h3>
      </div>
      <div class="admin-modal-body">
        <p class="muted">「必填」项勾选后才能开始面试；「可选」项不勾选同样可以开始，音视频采集未授权时全程纯文本作答。</p>
        <div class="consent-check-list">
          <div
            v-for="item in CONSENT_ITEMS"
            :key="item.type"
            class="consent-check-item"
            :data-consent-item="item.type"
          >
            <label class="consent-check-label">
              <input
                v-model="checked[item.type]"
                type="checkbox"
                :disabled="item.type === 'privacy'"
              />
              <span>
                <strong>
                  {{ item.title }}
                  <span
                    class="tag"
                    :class="optionalTypes.includes(item.type) ? 'tag-neutral' : 'tag-warning'"
                  >{{ optionalTypes.includes(item.type) ? "可选" : "必填" }}</span>
                </strong>
                <span class="consent-check-summary">{{ item.summary }}</span>
                <span v-if="item.type === 'privacy'" class="consent-check-legal-hint">
                  已在登录时同意 ·
                  <RouterLink to="/legal/privacy" target="_blank" rel="noopener">查看</RouterLink>
                </span>
              </span>
            </label>
            <button class="btn btn-ghost btn-small" type="button" :aria-expanded="expanded[item.type] ? 'true' : 'false'" @click="toggleDetail(item.type)">
              {{ expanded[item.type] ? "收起详情" : "查看详情" }}
            </button>
            <p v-show="expanded[item.type]" class="consent-check-detail">{{ item.detail }}</p>
          </div>
        </div>
        <div v-if="message" class="alert alert-error" role="alert">{{ message }}</div>
        <div class="admin-modal-actions">
          <button class="btn btn-secondary" type="button" :disabled="busy" @click="decline">暂不同意</button>
          <button class="btn btn-primary" type="button" :disabled="!canAgree || busy" @click="agree">
            {{ busy ? "提交中…" : "同意并开始" }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
