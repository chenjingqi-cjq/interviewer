<script setup>
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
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
} from "@/api/index.js";
import { getConsent, saveConsent, setUser, SERVER_TO_LOCAL_CONSENT } from "@/api/token.js";
import { deleteAllRecordings } from "@/utils/recordings.js";
import { useAuthStore } from "@/stores/auth.js";
import { formatDate } from "@/utils/format.js";
import { useNotice } from "@/composables/ui.js";
import { localeState } from "@/i18n/index.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import LoadingBlock from "@/components/ui/LoadingBlock.vue";

const SESSION_LIST_LIMIT = 10;
const english = computed(() => localeState.locale === "en");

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

function initialOf(user) {
  const name = (user && (user.nickname || user.username)) || "用";
  return Array.from(name)[0] || "用";
}
function roleLabel(user) {
  if (!user) return "—";
  if (user.is_guest) return english.value ? "Guest" : "游客";
  if (english.value) return user.role === "admin" ? "Administrator" : "Standard user";
  return user.role === "admin" ? "管理员" : "普通用户";
}
function resumeJob(item) {
  return item.job_title || (item.parsed && item.parsed.job_title) || (english.value ? "Role not specified" : "未标注岗位");
}
/** 设备名由后端登录时写入，老数据里的「未知设备」在英文模式下也显示英文。 */
function deviceLabel(value) {
  const text = String(value || "").trim();
  if (!text) return english.value ? "Unknown device" : "未知设备";
  return english.value ? text.split("未知设备").join("Unknown device") : text;
}
function deleteDateText(value) {
  const date = new Date(value);
  if (!Number.isNaN(date.getTime())) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  }
  return String(value || "").replace("T", " ").slice(0, 10) || (english.value ? "Unknown date" : "未知日期");
}
function deleteRemainingDays(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const days = Math.max(0, Math.ceil((date.getTime() - Date.now()) / 86400000));
  return english.value ? ` (${days} days left)` : `（剩余 ${days} 天）`;
}

const router = useRouter();
const auth = useAuthStore();
const { notice, show, clear, showError } = useNotice();

// 与顶栏头像保持同一套哈希配色。
const avatarStyle = computed(() => {
  const key = String(auth.user?.username || auth.user?.nickname || auth.user?.id || "guest");
  let hash = 0;
  for (let i = 0; i < key.length; i += 1) {
    hash = (hash * 31 + key.charCodeAt(i)) % 360;
  }
  return {
    background: `linear-gradient(140deg, hsl(${hash} 74% 64%), hsl(${(hash + 84) % 360} 70% 54%))`,
  };
});

/* 同一时刻只放行一个慢操作，避免导出/清空/注销相互踩踏。 */
const running = ref(null);
const isBusy = computed(() => running.value !== null);
async function runAction(key, fn) {
  if (running.value) {
    show("上一步还没完成，稍等一下。", "warning");
    return;
  }
  running.value = key;
  try {
    await fn();
  } finally {
    running.value = null;
  }
}
function btnLabel(key, idle, busy) {
  return running.value === key ? busy : idle;
}

/* ---------------- 账号资料 ---------------- */
const authMeta = ref({});
const nicknameInput = ref((auth.user && auth.user.nickname) || "");
const profileRevision = ref(0);

const usageText = computed(() => {
  if (!auth.user || !auth.user.is_guest) return english.value ? "Full account" : "正式账号";
  const used = authMeta.value && authMeta.value.guest_used != null ? authMeta.value.guest_used : 0;
  const limit = authMeta.value && authMeta.value.guest_limit != null ? authMeta.value.guest_limit : 1;
  return english.value ? `Trial ${used} / ${limit} used` : `已体验 ${used} / ${limit} 次`;
});

async function saveNickname() {
  const nickname = nicknameInput.value.trim();
  if (!nickname) {
    show("昵称不能为空");
    return;
  }
  if (nickname.length > 30) {
    show("昵称不能超过 30 个字符");
    return;
  }
  await runAction("nickname", async () => {
    try {
      const data = await updateProfile({ nickname });
      const user = (data && data.user) || { ...(auth.user || {}), nickname };
      auth.user = user;
      setUser(user);
      profileRevision.value += 1;
      show("昵称已更新", "success");
    } catch (error) {
      showError(error);
    }
  });
}

/* ---------------- 简历管理 ---------------- */
const resumes = ref([]);
const resumesTotal = ref(0);
const resumesLoading = ref(true);
const resumesError = ref("");
const hiddenResumes = computed(() =>
  Number(resumesTotal.value) > resumes.value.length
    ? `本页仅列出最近 ${resumes.value.length} 份，共 ${Number(resumesTotal.value)} 份；查看全部请前往历史记录页。`
    : "",
);

async function loadResumes() {
  resumesLoading.value = true;
  resumesError.value = "";
  try {
    const data = await listResumes(1, 50);
    resumes.value = Array.isArray(data.items) ? data.items : [];
    resumesTotal.value = Number(data.total) || 0;
  } catch (error) {
    resumes.value = [];
    resumesError.value = error.message || "简历加载失败";
  } finally {
    resumesLoading.value = false;
  }
}

async function removeResume(id) {
  if (!window.confirm("确认删除该简历？对应的筛选报告与面试记录会一并删除。")) {
    return;
  }
  await runAction(`resume-${id}`, async () => {
    try {
      await deleteResume(id);
      show("简历已删除", "success");
      await loadResumes();
    } catch (error) {
      showError(error);
    }
  });
}

/* ---------------- 登录设备 ---------------- */
const sessions = ref([]);
const sessionsLoading = ref(true);
const sessionsError = ref("");

const visibleSessions = computed(() => {
  const current = sessions.value.filter((item) => item.current);
  const others = sessions.value.filter((item) => !item.current);
  return [...current, ...others.slice(0, Math.max(0, SESSION_LIST_LIMIT - current.length))];
});
const hiddenSessions = computed(() => sessions.value.length - visibleSessions.value.length);

async function loadSessions() {
  sessionsLoading.value = true;
  sessionsError.value = "";
  try {
    const data = await listSessions();
    sessions.value = Array.isArray(data.items) ? data.items : [];
  } catch (error) {
    sessions.value = [];
    sessionsError.value = error.message || "登录设备加载失败";
  } finally {
    sessionsLoading.value = false;
  }
}

async function revokeSessionItem(id) {
  if (!window.confirm("确认退出该设备的登录？该设备下次请求会要求重新登录。")) {
    return;
  }
  await runAction(`session-${id}`, async () => {
    try {
      await revokeSession(id);
      show("该设备已退出登录", "success");
      await loadSessions();
    } catch (error) {
      showError(error);
    }
  });
}

async function logoutAllDevices() {
  if (!window.confirm("确认退出全部设备？包括当前设备在内都需要重新登录。")) {
    return;
  }
  await runAction("logoutAll", async () => {
    try {
      await logoutAll();
      auth.clearLocalSession();
      router.push("/login");
    } catch (error) {
      showError(error);
    }
  });
}

/* ---------------- 授权管理 ---------------- */
const legal = ref(null);
const serverConsents = ref([]);
const consentsLoading = ref(true);
const consentsError = ref("");

function consentRecord(type) {
  return serverConsents.value.find((item) => item && item.consent_type === type) || null;
}
function consentState(type) {
  const record = consentRecord(type);
  const granted = Boolean(record && record.granted);
  const revoked = Boolean(record && record.revoked_at) && !granted;
  return { granted, revoked };
}
const legalAccepted = computed(() => Boolean(legal.value && legal.value.accepted));
const legalDocs = computed(() => (Array.isArray(legal.value && legal.value.documents) ? legal.value.documents : []));

function syncLocalConsent(serverType, granted) {
  const key = SERVER_TO_LOCAL_CONSENT[serverType];
  if (!key) return;
  saveConsent({ ...getConsent(), [key]: granted });
}

async function loadServerConsents() {
  consentsLoading.value = true;
  consentsError.value = "";
  try {
    const [me, data] = await Promise.all([getMe(), getConsents()]);
    legal.value = (me && me.legal) || null;
    serverConsents.value = Array.isArray(data) ? data : (data && data.items) || [];
  } catch (error) {
    consentsError.value = error.message || "授权记录加载失败，请稍后重试";
  } finally {
    consentsLoading.value = false;
  }
}

async function revokeConsentAction(type) {
  const copy = SERVER_CONSENT_COPY[type] || { title: type, off: "" };
  if (!window.confirm(`确认撤回「${copy.title}」授权？${copy.off}`)) {
    return;
  }
  await runAction(`revoke-${type}`, async () => {
    try {
      const result = await revokeConsent(type);
      syncLocalConsent(type, false);
      const deleted = Number(result && result.recordings_deleted) || 0;
      if (type === "av_capture") {
        await deleteAllRecordings();
      }
      show(
        deleted
          ? `已撤回「${copy.title}」授权，同时删除 ${deleted} 段作答录像`
          : `已撤回「${copy.title}」授权，对应功能将不可用`,
        "success",
      );
      await loadServerConsents();
    } catch (error) {
      showError(error);
    }
  });
}

async function grantConsentAction(type) {
  await runAction(`grant-${type}`, async () => {
    try {
      await grantConsents([type]);
      syncLocalConsent(type, true);
      show(`已重新授权「${SERVER_CONSENT_COPY[type].title}」`, "success");
      await loadServerConsents();
    } catch (error) {
      showError(error);
    }
  });
}

/* ---------------- 数据管理 ---------------- */
function downloadJson(payload) {
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, "");
  link.href = url;
  link.download = `teae-data-${stamp}.json`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function exportData() {
  await runAction("export", async () => {
    show("正在汇总本人数据，请稍候…", "info");
    try {
      const data = await exportMyData();
      downloadJson(data);
      const count = (data.interviews || []).length;
      show(`已导出全部个人数据，含 ${count} 场面试记录`, "success");
    } catch (error) {
      showError(error);
    }
  });
}

async function clearInterviewData() {
  if (!window.confirm("确定清空全部面试数据？简历与账号资料不受影响，该操作不可恢复。")) {
    return;
  }
  await runAction("clear", async () => {
    try {
      await clearInterviews();
      await deleteAllRecordings();
      show("全部面试数据已清空", "success");
    } catch (error) {
      showError(error);
    }
  });
}

/* ---------------- 意见反馈 ---------------- */
const feedback = ref({ category: "其他", contact: "", content: "" });
const feedbackCount = computed(() =>
  english.value
    ? `${feedback.value.content.length} / 2000 characters`
    : `${feedback.value.content.length} / 2000 字`,
);

async function submitFeedbackForm() {
  const content = feedback.value.content.trim();
  if (content.length < 5) {
    show("反馈内容至少需要 5 个字");
    return;
  }
  if (content.length > 2000) {
    show("反馈内容不能超过 2000 字");
    return;
  }
  if (feedback.value.contact.trim().length > 100) {
    show("联系方式不能超过 100 个字符");
    return;
  }
  await runAction("feedback", async () => {
    try {
      const payload = { category: feedback.value.category, content };
      const contact = feedback.value.contact.trim();
      if (contact) {
        payload.contact = contact;
      }
      await submitFeedback(payload);
      feedback.value = { category: "其他", contact: "", content: "" };
      show("反馈已提交，感谢你的建议", "success");
    } catch (error) {
      showError(error);
    }
  });
}

/* ---------------- 注销账号 ---------------- */
const pendingDelete = computed(() => Boolean(auth.user && (auth.user.delete_at || auth.user.pending_delete)));

async function requestDelete() {
  if (
    !window.confirm(
      "申请注销后账号将进入 7 天冷静期：\n· 冷静期内登录原账号可随时撤销；\n· 7 天后账号、简历与全部面试数据将被永久删除，无法恢复。\n\n确定申请注销吗？",
    )
  ) {
    return;
  }
  await runAction("deleteAccount", async () => {
    try {
      const data = await requestAccountDeletion();
      const deleteAt = deleteDateText(data && data.delete_at);
      await deleteAllRecordings();
      window.alert(`注销申请已提交，账号将于 ${deleteAt} 注销。7 天内使用原账号登录可撤销。`);
      auth.clearLocalSession();
      router.push("/login");
    } catch (error) {
      showError(error);
    }
  });
}

async function cancelDelete() {
  if (!window.confirm("确定撤销注销申请？账号将恢复正常使用。")) {
    return;
  }
  await runAction("cancelDelete", async () => {
    try {
      await cancelAccountDeletion();
      const user = { ...(auth.user || {}), delete_at: null, pending_delete: false };
      auth.user = user;
      setUser(user);
      show("已撤销注销，账号恢复正常", "success");
    } catch (error) {
      showError(error);
    }
  });
}

onMounted(async () => {
  // getMe 是发起那一刻的快照；期间保存了昵称的话，晚到的旧回包不能再盖回去。
  const revisionAtLoad = profileRevision.value;
  getMe()
    .then((data) => {
      if (!data || !data.user || revisionAtLoad !== profileRevision.value) {
        return;
      }
      auth.user = data.user;
      setUser(data.user);
      authMeta.value = data.auth || {};
      nicknameInput.value = (data.user && data.user.nickname) || "";
    })
    .catch(() => {
      // 网络异常时保留本地缓存展示。
    });

  await Promise.all([loadServerConsents(), loadResumes(), loadSessions()]);
});

function scrollToProfileSection(id) {
  const target = document.getElementById(id);
  if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
}
</script>

<template>
  <section class="page">
    <div class="page-head">
      <div>
        <h1>个人中心</h1>
        <p class="page-sub">账号、登录设备、授权和数据都在这儿。</p>
      </div>
      <div class="actions">
        <router-link class="btn btn-secondary" to="/classes">班级 / 训练营</router-link>
        <router-link class="btn btn-secondary" to="/home">返回首页</router-link>
      </div>
    </div>

    <AlertBox :tone="notice.tone" :message="notice.message" />

    <nav class="profile-jump" aria-label="个人中心分段">
      <button type="button" @click="scrollToProfileSection('profile-account')">账号</button>
      <button type="button" @click="scrollToProfileSection('profile-resumes')">简历</button>
      <button type="button" @click="scrollToProfileSection('profile-devices')">设备</button>
      <button type="button" @click="scrollToProfileSection('profile-consents')">授权</button>
      <button type="button" @click="scrollToProfileSection('profile-feedback')">反馈</button>
      <button type="button" @click="scrollToProfileSection('profile-data')">数据</button>
      <button type="button" @click="scrollToProfileSection('profile-danger')">注销</button>
    </nav>

    <!-- 账号资料 -->
    <div id="profile-account" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">账号资料</h2>
          <p class="muted">昵称随时能改。手机号和账号类型只作展示。</p>
        </div>
      </div>
      <div class="profile-identity">
        <span class="profile-avatar" :style="avatarStyle" aria-hidden="true">{{ initialOf(auth.user) }}</span>
        <div>
          <h2 class="profile-name">
            {{ (auth.user && (auth.user.nickname || auth.user.username)) || "未登录" }}
            <span v-if="auth.user && auth.user.is_guest" class="badge badge-ongoing profile-guest-badge">{{ english ? "Guest" : "游客" }}</span>
          </h2>
          <p class="muted">{{ (auth.user && auth.user.username) || "—" }} · {{ roleLabel(auth.user) }}</p>
        </div>
      </div>
      <div class="profile-fields">
        <div class="profile-field">
          <span class="profile-field-label">用户名</span>
          <strong>{{ (auth.user && auth.user.username) || "—" }}</strong>
        </div>
        <div class="profile-field">
          <span class="profile-field-label">手机号</span>
          <strong>{{ (auth.user && auth.user.phone_masked) || "未绑定" }}</strong>
        </div>
        <div class="profile-field">
          <span class="profile-field-label">注册时间</span>
          <strong>{{ formatDate(auth.user && auth.user.created_at) }}</strong>
        </div>
        <div class="profile-field">
          <span class="profile-field-label">账号类型</span>
          <strong>{{ usageText }}</strong>
        </div>
      </div>
      <div class="field profile-nickname-field">
        <label class="label" for="profile-nickname">修改昵称</label>
        <div class="nickname-form">
          <input id="profile-nickname" v-model="nicknameInput" type="text" maxlength="30" placeholder="输入新的昵称">
          <button type="button" class="btn btn-primary btn-small" :disabled="isBusy" @click="saveNickname">
            {{ btnLabel("nickname", "保存", "保存中…") }}
          </button>
        </div>
        <p class="field-hint">昵称会显示在顶栏和报告里，不影响登录。</p>
      </div>
    </div>

    <!-- 简历管理 -->
    <div id="profile-resumes" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">简历管理</h2>
          <p class="muted">删简历时，对应的筛选报告和面试记录也会删掉。</p>
        </div>
      </div>
      <LoadingBlock v-if="resumesLoading" text="加载中…" />
      <p v-else-if="resumesError" class="muted">{{ resumesError }}</p>
      <template v-else-if="resumes.length">
        <div class="list">
          <div v-for="item in resumes" :key="item.id" class="list-item">
            <div class="list-main">
              <div class="list-title">{{ item.filename || "未命名简历" }}</div>
              <div class="list-meta">
                <span class="badge badge-neutral">{{ String(item.file_type || "").toUpperCase() || "未知格式" }}</span>
                <span>{{ english ? "Role: " : "岗位：" }}{{ resumeJob(item) }}</span>
                <span>{{ formatDate(item.created_at) }}</span>
              </div>
            </div>
            <div class="item-actions">
              <router-link class="btn btn-secondary btn-small" :to="`/diagnosis/${item.id}`">简历诊断</router-link>
              <button type="button" class="btn btn-danger btn-small" :disabled="isBusy" @click="removeResume(item.id)">删除</button>
            </div>
          </div>
        </div>
        <p v-if="hiddenResumes" class="field-hint muted">{{ hiddenResumes }}</p>
      </template>
      <p v-else class="muted">暂无简历。上传简历后可在此管理，删除会一并移除对应筛选与面试记录。</p>
    </div>

    <!-- 登录设备 -->
    <div id="profile-devices" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">登录设备</h2>
          <p class="muted">可以远程退出其他设备。退出当前设备前先确认。</p>
        </div>
      </div>
      <LoadingBlock v-if="sessionsLoading" text="加载中…" />
      <p v-else-if="sessionsError" class="muted">{{ sessionsError }}</p>
      <template v-else-if="sessions.length">
        <div class="list">
          <div v-for="item in visibleSessions" :key="item.id" class="list-item">
            <div class="list-main">
              <div class="list-title">
                {{ deviceLabel(item.device_label) }}
                <span v-if="item.current" class="badge badge-ongoing">{{ english ? "This device" : "本设备" }}</span>
              </div>
              <div class="list-meta">
                <span>{{ english ? "Signed in: " : "登录：" }}{{ formatDate(item.created_at) }}</span>
                <span>{{ english ? "Last active: " : "最近活跃：" }}{{ formatDate(item.last_seen_at) }}</span>
                <span>{{ english ? "Session expires: " : "会话过期：" }}{{ formatDate(item.expires_at) }}</span>
              </div>
            </div>
            <div v-if="!item.current" class="item-actions">
              <button type="button" class="btn btn-danger btn-small" :disabled="isBusy" @click="revokeSessionItem(item.id)">退出该设备</button>
            </div>
          </div>
        </div>
        <p v-if="hiddenSessions" class="muted">
          {{ english ? `${hiddenSessions} more device(s) hidden, sorted by recent activity; use “Sign out all devices” to clear them at once.` : `另有 ${hiddenSessions} 台设备未显示，按最近活跃排序；可用「退出全部设备」一次清理。` }}
        </p>
      </template>
      <p v-else class="muted">暂无有效登录设备。</p>
      <div class="actions profile-session-actions">
        <button type="button" class="btn btn-danger" :disabled="isBusy" @click="logoutAllDevices">
          {{ btnLabel("logoutAll", "退出全部设备", "退出中…") }}
        </button>
      </div>
    </div>

    <!-- 授权管理 -->
    <div id="profile-consents" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">授权管理</h2>
          <p class="muted">
            {{ english
              ? "Legal agreements are a prerequisite for using the product and cannot be withdrawn separately. Audio/video capture and AI assessment can be withdrawn or re-authorized at any time. Withdrawing audio/video capture also deletes saved answer recordings and switches interviews to text answers."
              : "法律协议为使用产品的前提，不可单独撤回；音视频采集与 AI 评估可随时撤回或重新授权。撤回音视频采集会同时删除已保存的作答录像，面试改为纯文本作答。" }}
          </p>
        </div>
      </div>
      <LoadingBlock v-if="consentsLoading" text="加载中…" />
      <div v-else-if="consentsError" class="alert alert-error" role="alert">{{ consentsError }}</div>
      <template v-else>
        <!-- 法律协议 -->
        <div class="consent-item">
          <div class="consent-main">
            <strong>法律协议</strong>
            <p class="field-hint consent-desc">
              {{ english ? "Using this product requires accepting " : "使用本产品需同意" }}
              <template v-if="legalDocs.length">
                <router-link v-for="(d, idx) in legalDocs" :key="d.key" :to="`/legal/${d.key}`" target="_blank" rel="noopener">《{{ d.title }}》</router-link>
              </template>
              <span v-else>{{ english ? "the related agreements" : "相关协议" }}</span>
              <span>{{ english ? " " : "；" }}{{ legalAccepted
                ? (english ? "You have accepted the current version; see below." : "你已同意当前版本，可在下方查看。")
                : (english ? "Please accept the agreements before using related features." : "请先同意后再使用相关功能。") }}</span>
            </p>
            <p class="field-hint muted">
              {{ english ? "Version " : "版本 " }}{{ (legal && legal.terms_version) || "" }}{{ legal && legal.updated_at ? (english ? ` · Updated ${legal.updated_at}` : ` · 更新于 ${legal.updated_at}`) : "" }}{{ english ? " · Accepted: " : " · 同意时间：" }}{{ legal && legal.accepted_at ? formatDate(legal.accepted_at) : "—" }}
            </p>
          </div>
          <div class="item-actions consent-actions">
            <span class="badge" :class="legalAccepted ? 'badge-ongoing' : 'badge-expired'">{{ legalAccepted ? "已同意" : "待同意" }}</span>
            <router-link class="btn btn-secondary btn-small" to="/legal/terms" target="_blank" rel="noopener">查看</router-link>
          </div>
        </div>
        <!-- 功能授权 -->
        <div v-for="(copy, type) in SERVER_CONSENT_COPY" :key="type" class="consent-item">
          <div class="consent-main">
            <strong>{{ copy.title }}</strong>
            <p class="field-hint consent-desc">{{ consentState(type).granted ? copy.desc : copy.off }}</p>
            <p class="field-hint muted">{{ english ? "Granted: " : "授权时间：" }}{{ consentRecord(type) && consentRecord(type).granted_at ? formatDate(consentRecord(type).granted_at) : "—" }}</p>
          </div>
          <div class="item-actions consent-actions">
            <span class="badge" :class="consentState(type).granted ? 'badge-ongoing' : consentState(type).revoked ? 'badge-expired' : 'badge-neutral'">
              {{ consentState(type).granted ? "已授权" : consentState(type).revoked ? "已撤回" : "未授权" }}
            </span>
            <button
              v-if="consentState(type).granted"
              type="button"
              class="btn btn-danger btn-small"
              :disabled="isBusy"
              @click="revokeConsentAction(type)"
            >{{ btnLabel(`revoke-${type}`, "撤回", "撤回中…") }}</button>
            <button
              v-else
              type="button"
              class="btn btn-secondary btn-small"
              :disabled="isBusy"
              @click="grantConsentAction(type)"
            >{{ btnLabel(`grant-${type}`, "重新授权", "授权中…") }}</button>
          </div>
        </div>
      </template>
    </div>

    <!-- 意见反馈 -->
    <div id="profile-feedback" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">意见反馈</h2>
          <p class="muted">说说哪里不好用，或者你想要什么功能。</p>
        </div>
      </div>
      <form class="feedback-form" novalidate @submit.prevent="submitFeedbackForm">
        <div class="form-grid">
          <div class="field">
            <label class="label" for="profile-feedback-category">反馈分类</label>
            <select id="profile-feedback-category" v-model="feedback.category">
              <option value="功能建议">功能建议</option>
              <option value="使用问题">使用问题</option>
              <option value="内容问题">内容问题</option>
              <option value="其他">其他</option>
            </select>
          </div>
          <div class="field">
            <label class="label" for="profile-feedback-contact">联系方式（选填）</label>
            <input id="profile-feedback-contact" v-model="feedback.contact" type="text" maxlength="100" placeholder="手机号或邮箱，便于回访">
          </div>
        </div>
        <div class="field">
          <label class="label" for="profile-feedback-content">反馈内容<span class="required-mark" aria-hidden="true">*</span></label>
          <textarea id="profile-feedback-content" v-model="feedback.content" rows="4" maxlength="2000" placeholder="请描述你遇到的问题或建议（5–2000 字）"></textarea>
          <p class="field-hint">{{ feedbackCount }}</p>
        </div>
        <div class="actions">
          <button type="submit" class="btn btn-primary" :disabled="isBusy">{{ btnLabel("feedback", "提交反馈", "提交中…") }}</button>
        </div>
      </form>
    </div>

    <!-- 数据管理 -->
    <div id="profile-data" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">数据管理</h2>
          <p class="muted">导出本人全部数据（账号、简历、面试、报告、训练计划、反馈与授权记录）为 JSON；清空面试数据不影响简历与账号。注销入口见下方。</p>
        </div>
      </div>
      <div class="actions">
        <button type="button" class="btn btn-secondary" :disabled="isBusy" @click="exportData">
          {{ btnLabel("export", "导出我的数据", "导出中…") }}
        </button>
        <button type="button" class="btn btn-danger" :disabled="isBusy" @click="clearInterviewData">
          {{ btnLabel("clear", "清空全部面试数据", "清空中…") }}
        </button>
      </div>
    </div>

    <!-- 注销账号 -->
    <div id="profile-danger" class="card danger-zone">
      <div class="card-head">
        <div>
          <h2 class="card-title">注销账号</h2>
          <p class="muted">注销改为 7 天冷静期申请制，到期后永久删除账号与全部数据。</p>
        </div>
      </div>
      <template v-if="pendingDelete">
        <div class="alert alert-warning pending-delete-note" role="alert">
          <template v-if="english">Your account will be deleted on {{ deleteDateText(auth.user && auth.user.delete_at) }}{{ deleteRemainingDays(auth.user && auth.user.delete_at) }}. You can cancel anytime by signing in during the cooling-off period.</template>
          <template v-else>账号将于 {{ deleteDateText(auth.user && auth.user.delete_at) }} 注销{{ deleteRemainingDays(auth.user && auth.user.delete_at) }}，冷静期内登录后可随时撤销。</template>
        </div>
        <div class="actions">
          <button type="button" class="btn btn-primary" :disabled="isBusy" @click="cancelDelete">
            {{ btnLabel("cancelDelete", "撤销注销", "撤销中…") }}
          </button>
        </div>
      </template>
      <template v-else>
        <p class="muted">申请后进入 7 天冷静期，期间可登录撤销；到期后账号、简历与全部面试数据会被永久删除。</p>
        <div class="actions">
          <button type="button" class="btn btn-danger" :disabled="isBusy" @click="requestDelete">
            {{ btnLabel("deleteAccount", "申请注销（7 天后生效）", "提交中…") }}
          </button>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.profile-jump {
  display: none;
}

#profile-account,
#profile-resumes,
#profile-devices,
#profile-consents,
#profile-feedback,
#profile-data,
#profile-danger {
  scroll-margin-top: 120px;
}

@media (max-width: 640px) {
  .profile-jump {
    position: sticky;
    top: 60px;
    z-index: 20;
    display: flex;
    gap: 8px;
    padding: 8px 0;
    overflow-x: auto;
    background: var(--bg);
    background: color-mix(in srgb, var(--bg) 92%, transparent);
    backdrop-filter: blur(8px);
  }

  .profile-jump button {
    min-height: 36px;
    padding: 0 14px;
    border: 1px solid var(--line);
    border-radius: 999px;
    background: var(--surface);
    color: var(--ink-2);
    font-size: 12px;
    white-space: nowrap;
  }
}

/* 移动端：资料字段上下排列、表单全宽、触控目标不小于 44px */
@media (max-width: 640px) {
  .profile-identity {
    align-items: flex-start;
    gap: 12px;
  }

  .profile-identity > div {
    min-width: 0;
  }

  .profile-name {
    font-size: 18px;
    overflow-wrap: anywhere;
  }

  .profile-field {
    padding: 10px 12px;
  }

  .profile-fields,
  .form-grid {
    grid-template-columns: 1fr;
  }

  .nickname-form {
    flex-direction: column;
    align-items: stretch;
  }

  .nickname-form input {
    max-width: none;
  }

  .nickname-form .btn {
    width: 100%;
  }

  /* iOS 聚焦时字号小于 16px 会触发自动缩放 */
  .page input[type="text"],
  .page select,
  .page textarea {
    font-size: 16px;
  }

  .page .btn {
    min-height: 44px;
  }

  .consent-desc {
    overflow-wrap: anywhere;
  }

  .consent-actions {
    align-items: center;
  }
}
</style>

<style scoped>
/* ==== STUDIO GRID：个人中心最终视觉层 ==== */
.page-head h1 {
  font-family: var(--sans);
  font-weight: 800;
  letter-spacing: -0.04em;
}

.profile-jump {
  gap: 8px;
}

.profile-jump button {
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--text-soft);
  font-family: var(--mono);
  font-size: 10px;
  letter-spacing: 0.08em;
}

.profile-jump button:hover {
  border-color: var(--accent);
  color: var(--text);
}

.profile-avatar {
  background: var(--accent);
  color: var(--on-accent);
}

.page .card {
  background: var(--surface);
  border-color: var(--border);
}
</style>
