<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  autocompletePositions,
  createInterview,
  createTemplate,
  deleteTemplate,
  listInterviewJobTitles,
  listInterviews,
  listCompanyPacks,
  listTemplates,
  previewInterview,
  screenResume,
  updateTemplate,
  uploadResume,
} from "@/api/index.js";
import { CUSTOM_JOB, jobTitleOptions, SCREENING_STORAGE_KEY, VOICE_LABELS } from "@/utils/labels.js";
import { fetchJdSuggestions, resolveJdItem } from "@/utils/positionSearch.js";
import { loadVoices, splitSpeechText, speakWithBrowser, cleanSpeechText } from "@/utils/speech.js";
import { applyPreferredSpeaker } from "@/utils/audioDevices.js";
import { loadTtsStatus, synthesizeSpeech } from "@/api/tts.js";
import { PERSONA_OPTIONS, personaOf } from "@/utils/personas.js";
import AutocompleteSelect from "@/components/ui/AutocompleteSelect.vue";
import { INTERVIEW_PRESET_KEY, useUiStore } from "@/stores/ui.js";
import { localeState } from "@/i18n/index.js";
import { useConsentModalStore } from "@/stores/consentModal.js";
import { formatDate } from "@/utils/format.js";
import { useBusyFlag, useNotice } from "@/composables/ui.js";
import AlertBox from "@/components/ui/AlertBox.vue";
import TagList from "@/components/ui/TagList.vue";

const ALLOWED_EXTENSIONS = [".txt", ".md", ".pdf", ".docx"];
const MAX_FILE_SIZE = 5 * 1024 * 1024;

const JOB_TITLE_OPTIONS = jobTitleOptions();
const ALL_JOB_VALUES = JOB_TITLE_OPTIONS.flatMap((group) => group.jobs.map((job) => job.value));
const VOICE_OPTIONS = Object.entries(VOICE_LABELS).map(([value, label]) => ({ value, label }));

const MODE_PRESETS = {
  quick: { count: 5, duration: 10, hint: "快速：5 道核心题，约 10 分钟。" },
  standard: { count: 8, duration: 20, hint: "标准：8 道题，问动机、项目、技术、协作和解决问题。" },
  deep: { count: 12, duration: 35, hint: "深度：12 道题，接近完整面试。" },
  practice: { count: 6, duration: 10, hint: "专项：自己选题量（5–12）和时长（10/20/35 分钟）。" },
  stress: { count: 8, duration: 20, hint: "压力面试：难题为主，答不好会连续追问。" },
};
const DIFFICULTY_LABELS = { adaptive: "自适应", basic: "初级", mid: "中级", hard: "高级" };
const DEFAULT_NOTICE_ITEMS = [
  "建议使用 Chrome / Edge，并允许麦克风与摄像头权限；未开启视频录制时，摄像头仅本地预览。",
  "简历与作答内容保存在部署本产品的服务器数据库中，不会上传或传输给第三方。",
  "同一道题可重录一次，重录以最后一次提交为准；跳过需二次确认。",
  "评分由规则引擎与 AI 综合生成，仅用于练习参考，不构成录用结论。",
];

function listOf(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}

/** 读取首页/历史页写入的预设并一次性消费（同原生 takeInterviewPreset）。 */
function takeInterviewPreset() {
  try {
    const raw = sessionStorage.getItem(INTERVIEW_PRESET_KEY);
    if (!raw) return {};
    sessionStorage.removeItem(INTERVIEW_PRESET_KEY);
    return JSON.parse(raw) || {};
  } catch (_error) {
    return {};
  }
}

/** 与 ScreeningView 的 loadStoredScreening 契约一致：{ result, resume, saved_at }。 */
function saveScreening(result, resume) {
  try {
    sessionStorage.setItem(SCREENING_STORAGE_KEY, JSON.stringify({ result, resume, saved_at: Date.now() }));
  } catch (_error) {
    // 忽略存储失败
  }
}

const router = useRouter();
const ui = useUiStore();
const { notice, show, clear, showError } = useNotice();

const uploadBusy = useBusyFlag();
const screenBusy = useBusyFlag();
const interviewBusy = useBusyFlag();
const templateBusy = useBusyFlag();

/* ---------------- 上传表单 ---------------- */
const fileInput = ref(null);
const selectedFile = ref(null);
const uploaded = ref(null);
const dragover = ref(false);
const form = ref({ jobTitle: "", jobTitleCustom: "", jdText: "" });
const companyPacks = ref([]);
const companyPack = ref("");
const jobTitleHistory = ref([]);
const selectedPosition = ref(null); // autocomplete 选中的完整岗位数据
const jdSearchText = ref(""); // 岗位 JD 搜索框文本
const focusKnowledge = ref("");

const hasResult = computed(() => Boolean(uploaded.value));
const isCustomJob = computed(() => form.value.jobTitle === CUSTOM_JOB);
const selectedFileLabel = computed(() =>
  selectedFile.value ? `${selectedFile.value.name} · ${(selectedFile.value.size / 1024).toFixed(1)} KB` : "",
);

function getJobTitle() {
  // 优先用 autocomplete 选中的岗位，其次用手动输入
  const picked = (form.value.jobTitle || "").trim();
  if (picked && picked !== CUSTOM_JOB) return picked;
  return (form.value.jobTitleCustom || "").trim();
}
function ensureJobTitle() {
  if (getJobTitle()) return true;
  show("请选择或输入岗位名称");
  return false;
}
function onJobTitleChange() {
  scheduleQuota();
  if (hasResult.value) schedulePreview();
}
function onCustomJobInput() {
  scheduleQuota();
  if (hasResult.value) schedulePreview();
}

/* 岗位 24h 剩余次数提示 */
const quotaText = ref("");
const quotaWarn = ref(false);
let quotaTimer = null;
function renderQuotaHint(used, interviewMode) {
  if (!getJobTitle()) {
    quotaText.value = "";
    return;
  }
  if (interviewMode === "practice") {
    quotaText.value = "专项练习不限次数";
    quotaWarn.value = false;
    return;
  }
  const remain = Math.max(0, 3 - used);
  if (remain <= 0) {
    quotaText.value = "今日次数已用完，明日再练或选择专项练习";
    quotaWarn.value = true;
  } else {
    quotaText.value = `该岗位 24h 内剩余 ${remain} 次（已用 ${used}/3）`;
    quotaWarn.value = false;
  }
}
async function refreshQuota() {
  const jobTitle = getJobTitle();
  if (!jobTitle) {
    quotaText.value = "";
    return;
  }
  try {
    const data = await listInterviews(1, 1, { jobTitle, days: 1 });
    renderQuotaHint(Number(data.total) || 0, mode.value);
  } catch (_error) {
    quotaText.value = "";
  }
}
function scheduleQuota() {
  if (quotaTimer) clearTimeout(quotaTimer);
  quotaTimer = setTimeout(refreshQuota, 300);
}

function pickFile(file) {
  if (!file) return;
  const name = String(file.name || "").toLowerCase();
  if (!ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext))) {
    show("仅支持 .txt、.md、.pdf 或 .docx 格式的简历");
    return;
  }
  if (file.size > MAX_FILE_SIZE) {
    show("文件大小不能超过 5MB");
    return;
  }
  selectedFile.value = file;
  clear();
}
function onDropzoneClick() {
  fileInput.value && fileInput.value.click();
}
function onDropzoneKeydown(event) {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    onDropzoneClick();
  }
}
function onDrop(event) {
  dragover.value = false;
  pickFile(event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0]);
}
function onFilesChange(event) {
  pickFile(event.target.files && event.target.files[0]);
}

async function onUpload() {
  if (!selectedFile.value) {
    show("请先选择一份简历文件");
    return;
  }
  if (!ensureJobTitle()) return;
  const formData = new FormData();
  formData.append("file", selectedFile.value);
  formData.append("job_title", getJobTitle());
  formData.append("jd_text", form.value.jdText.trim());
  await uploadBusy.run(async () => {
    clear();
    // 新文件开始解析即清掉上一份结果，避免失败后仍用旧简历发起面试。
    uploaded.value = null;
    previewReady.value = false;
    try {
      const data = await uploadResume(formData);
      uploaded.value = data;
      noticeItems.value = DEFAULT_NOTICE_ITEMS;
      previewReady.value = false;
      await loadBlueprint();
      scheduleQuota();
      show("简历已解析，请核对下方信息。", "success");
    } catch (error) {
      showError(error);
    }
  });
}

/* ---------------- 模板库 ---------------- */
const templates = ref([]);
const templatesError = ref("");
const editingTemplateId = ref(null);
const templateForm = ref({ title: "", jd: "" });
const templateDetailsOpen = ref(false);

async function loadTemplates() {
  try {
    const data = await listTemplates();
    templates.value = Array.isArray(data.items) ? data.items : [];
    templatesError.value = "";
  } catch (error) {
    templatesError.value = error.message || "模板加载失败";
  }
}
async function loadCompanyPacks() {
  try {
    const data = await listCompanyPacks();
    companyPacks.value = Array.isArray(data.items) ? data.items : [];
  } catch (_error) {
    companyPacks.value = [];
  }
}
async function loadJobTitleHistory() {
  try {
    const data = await listInterviewJobTitles();
    jobTitleHistory.value = (Array.isArray(data.items) ? data.items : [])
      .map((item) => String(item.job_title || "").trim())
      .filter(Boolean);
  } catch (_error) {
    jobTitleHistory.value = [];
  }
}
function applyTemplate(template) {
  form.value.jdText = template.jd_text || "";
  if (ALL_JOB_VALUES.includes(template.title)) {
    form.value.jobTitle = template.title;
    form.value.jobTitleCustom = "";
  } else {
    form.value.jobTitle = CUSTOM_JOB;
    form.value.jobTitleCustom = template.title;
  }
  scheduleQuota();
  if (hasResult.value) schedulePreview();
  show(`已按模板「${template.title}」填充岗位与 JD`, "success");
}
const fetchJdOptions = (q, limit) => fetchJdSuggestions(q, limit, templates.value);
async function onJdFillSelect(item) {
  try {
    const { jdText, title } = await resolveJdItem(item);
    form.value.jdText = jdText;
    if (!getJobTitle() && title) {
      form.value.jobTitle = title;
      form.value.jobTitleCustom = "";
      selectedPosition.value = item.template ? null : item;
    }
    scheduleQuota();
    if (hasResult.value) schedulePreview();
    show(`已填充「${title || item.title}」的岗位 JD`, "success");
  } catch (error) {
    showError(error);
  }
}
function resetTemplateForm() {
  editingTemplateId.value = null;
  templateForm.value = { title: "", jd: "" };
}
async function saveTemplate() {
  const title = templateForm.value.title.trim();
  const jd = templateForm.value.jd.trim();
  if (!title) {
    show("请填写模板名称");
    return;
  }
  await templateBusy.run(async () => {
    try {
      if (editingTemplateId.value) {
        await updateTemplate(editingTemplateId.value, { title, jd_text: jd });
      } else {
        await createTemplate({ title, jd_text: jd });
      }
      resetTemplateForm();
      templateDetailsOpen.value = false;
      await loadTemplates();
      show("模板已保存", "success");
    } catch (error) {
      showError(error);
    }
  });
}
function editTemplate(template) {
  editingTemplateId.value = template.id;
  templateForm.value = { title: template.title, jd: template.jd_text || "" };
  templateDetailsOpen.value = true;
}
async function removeTemplate(template) {
  if (!window.confirm(`确认删除模板「${template.title}」？`)) return;
  try {
    await deleteTemplate(template.id);
    await loadTemplates();
  } catch (error) {
    showError(error);
  }
}

/* ---------------- 面试配置 ---------------- */
const mode = ref("standard");
const difficulty = ref("adaptive");
// 单轮 / 三轮（HR → 业务 → 终面）。轮次标签固定，切换产品语言只影响显示。
const roundPlan = ref("single");
const ROUND_LABELS = ["HR 面", "业务面", "终面"];
const practiceCount = ref("6");
const practiceDuration = ref("10");
// 产品英文模式下默认直接开英文面试；用户手动改过语言后不再跟随。
const language = ref(localeState.locale === "en" ? "en" : "zh");
const languageTouched = ref(false);
const voice = ref(language.value === "en" ? "female_en" : "female_warm");
const rate = ref(language.value === "en" ? "1" : "0.98");
const persona = ref(language.value === "en" ? "global" : "warm_hr");
let voicePreviewHandle = null;
let previewAudio = null;
let previewAbort = null;
let previewSeq = 0;

const PERSONA_OPTIONS_FILTERED = computed(() =>
  PERSONA_OPTIONS.filter((item) =>
    language.value === "zh" ? item.value !== "global" : item.value === "global",
  ),
);
const VOICE_OPTIONS_FILTERED = computed(() =>
  VOICE_OPTIONS.filter((item) => (language.value === "zh" ? item.value !== "female_en" : item.value === "female_en")),
);

/** 语言与面试官脚本、音色保持一致，避免中文音色读英文题。 */
function syncPersonaForLanguage() {
  if (language.value !== "zh") {
    persona.value = "global";
    voice.value = "female_en";
    rate.value = "1";
  } else {
    persona.value = "warm_hr";
    voice.value = "female_warm";
    rate.value = "0.98";
  }
  schedulePreview();
  previewVoice();
}

/** 用户手动切换面试语言后，不再跟随顶栏的产品语言。 */
function onLanguageChange() {
  languageTouched.value = true;
  syncPersonaForLanguage();
}

// 顶栏切到英文模式时，若用户还没手动改过，默认面试语言跟随为英文。
watch(
  () => localeState.locale,
  (locale) => {
    if (languageTouched.value) return;
    const next = locale === "en" ? "en" : "zh";
    if (language.value !== next) {
      language.value = next;
      syncPersonaForLanguage();
    }
  },
);

/** 人设变更时同步音色与语速，避免只换标签不换听感。 */
function onPersonaChange() {
  const item = personaOf(persona.value);
  voice.value = item.voice;
  rate.value = String(item.rate);
  schedulePreview();
  previewVoice();
}

/** 停止当前试听：同时取消浏览器播报与服务端音频。 */
function stopVoicePreview() {
  previewSeq += 1;
  if (previewAbort) {
    try {
      previewAbort.abort();
    } catch (_error) {
      // 忽略
    }
    previewAbort = null;
  }
  if (previewAudio) {
    try {
      previewAudio.pause();
    } catch (_error) {
      // 忽略
    }
    previewAudio.src = "";
    previewAudio = null;
  }
  if (voicePreviewHandle) {
    try {
      voicePreviewHandle.cancel();
    } catch (_error) {
      // 忽略
    }
    voicePreviewHandle = null;
  }
}

function playPreviewBlob(blob, seq) {
  return new Promise((resolve) => {
    if (seq !== previewSeq) {
      resolve(false);
      return;
    }
    let url = "";
    try {
      url = URL.createObjectURL(blob);
    } catch (_error) {
      resolve(false);
      return;
    }
    const audio = new Audio(url);
    previewAudio = audio;
    let settled = false;
    const finish = (ok) => {
      if (settled) return;
      settled = true;
      audio.onended = null;
      audio.onerror = null;
      audio.onpause = null;
      try {
        URL.revokeObjectURL(url);
      } catch (_error) {
        // 忽略
      }
      if (previewAudio === audio) previewAudio = null;
      resolve(ok);
    };
    audio.onended = () => finish(true);
    audio.onerror = () => finish(false);
    // 试听被切换/停止打断时 pause 不会触发 ended，这里收尾避免 Promise 悬空。
    audio.onpause = () => {
      if (!audio.ended) finish(false);
    };
    applyPreferredSpeaker(audio).finally(() => {
      if (previewAudio !== audio) return;
      const played = audio.play();
      if (played && typeof played.catch === "function") played.catch(() => finish(false));
    });
  });
}

/** 配置页试听：优先服务端神经音色（与面试页一致），未配置或失败才回退浏览器播报。 */
async function previewVoice() {
  stopVoicePreview();
  const seq = previewSeq;
  loadVoices().catch(() => {});
  const sample =
    language.value === "zh"
      ? "你好，我是本次面试的面试官。接下来我们会围绕你的岗位经历聊几个问题，不用紧张，按你的真实想法回答就好。"
      : "Hi, I'm your interviewer today. We'll talk through your experience in English. Take your time and answer honestly.";

  const status = await loadTtsStatus().catch(() => null);
  if (seq !== previewSeq) return;
  if (status && status.configured) {
    const chunks = splitSpeechText(cleanSpeechText(sample), Math.max(60, status.maxChars || 300));
    const voiceId = (status.profiles && status.profiles[voice.value]) || voice.value;
    let played = false;
    for (const chunk of chunks) {
      if (seq !== previewSeq) return;
      const controller = new AbortController();
      previewAbort = controller;
      let blob = null;
      try {
        blob = await synthesizeSpeech(chunk, {
          voice: voiceId,
          rate: Number(rate.value) || 1,
          signal: controller.signal,
        });
      } catch (_error) {
        break;
      }
      previewAbort = null;
      if (seq !== previewSeq) return;
      played = await playPreviewBlob(blob, seq);
      if (!played) break;
    }
    previewAbort = null;
    if (played || seq !== previewSeq) return;
    // 服务端合成失败：回退浏览器播报，保证试听可用。
  }
  if (seq !== previewSeq) return;
  voicePreviewHandle = speakWithBrowser(sample, {
    profileKey: voice.value,
    rate: Number(rate.value) || 1,
  });
}
const prepSeconds = ref("30");
const answerSeconds = ref("180");
const followupSeconds = ref("90");
const subtitles = ref(true);
const dynamicFollowup = ref(true);
const videoRecording = ref(false);
const strictTiming = ref(true);
const speechInput = ref(true);
const dualAssessment = ref(false);
const panel = ref(false);
// 简历项目深挖：选一个项目，把项目名写进 focus_knowledge，让出题与追问围绕它展开。
const projectFocus = ref("");
const projectOptions = computed(() =>
  listOf(parsed.value.projects)
    .map((item) => {
      const text = typeof item === "string"
        ? item
        : (item && (item.name || item.title || item.summary || item.description)) || "";
      return { value: String(text).slice(0, 80), label: String(text).slice(0, 40) };
    })
    .filter((item) => item.value),
);
function onProjectFocus() {
  focusKnowledge.value = projectFocus.value;
  schedulePreview();
}
const noticeConfirm = ref(false);
const noticeItems = ref(DEFAULT_NOTICE_ITEMS);

const isPractice = computed(() => mode.value === "practice");
const currentModePreset = computed(() => MODE_PRESETS[mode.value] || MODE_PRESETS.standard);

function collectSettings() {
  return {
    persona: persona.value,
    voice: voice.value,
    rate: Number(rate.value),
    subtitles: subtitles.value,
    dynamic_followup: dynamicFollowup.value,
    video_recording: videoRecording.value,
    strict_timing: strictTiming.value,
    speech_input: speechInput.value,
    dual_assessment: dualAssessment.value,
    panel: panel.value,
    prep_seconds: Number(prepSeconds.value),
    answer_seconds: Number(answerSeconds.value),
    followup_seconds: Number(followupSeconds.value),
    company_pack: companyPack.value,
    language: language.value,
  };
}
function buildPayload(confirmNotice) {
  const preset = currentModePreset.value;
  const payload = {
    resume_id: uploaded.value.id,
    job_title: getJobTitle(),
    jd_text: form.value.jdText.trim(),
    mode: mode.value,
    difficulty: difficulty.value,
    question_count: isPractice.value ? Number(practiceCount.value) : preset.count,
    duration_minutes: isPractice.value ? Number(practiceDuration.value) : preset.duration,
    settings: collectSettings(),
    language: language.value,
    confirm_notice: confirmNotice,
  };
  if (focusKnowledge.value) {
    payload.focus_knowledge = focusKnowledge.value;
  }
  if (roundPlan.value === "three") {
    payload.round_plan = [...ROUND_LABELS];
  }
  return payload;
}
function onModeChange() {
  schedulePreview();
  scheduleQuota();
}

/* ---------------- 蓝图预览 ---------------- */
const previewReady = ref(false);
const previewLoading = ref(false);
const blueprint = ref(null);
const blueprintError = ref("");
let previewToken = 0;
let previewTimer = null;

const interviewEnabled = computed(() => previewReady.value && noticeConfirm.value);
const bp = computed(() => (blueprint.value && blueprint.value.blueprint) || {});
const bpSettings = computed(() => (bp.value && bp.value.settings) || {});
const bpQuestions = computed(() => (blueprint.value && Array.isArray(blueprint.value.questions) ? blueprint.value.questions : []));
const bpCategories = computed(() => listOf(bp.value.categories));
const bpDimensions = computed(() => listOf(bp.value.dimensions).filter((item) => item.count > 0));
const bpScoring = computed(() => listOf(bp.value.scoring_dimensions));

async function loadBlueprint() {
  if (!uploaded.value) return;
  const token = ++previewToken;
  previewReady.value = false;
  previewLoading.value = true;
  blueprintError.value = "";
  try {
    const data = await previewInterview(buildPayload(false));
    if (token !== previewToken) return;
    blueprint.value = data;
    if (data && Array.isArray(data.notice) && data.notice.length) {
      noticeItems.value = data.notice.map((item) => (item && item.text) || "");
    }
    previewReady.value = true;
  } catch (error) {
    if (token !== previewToken) return;
    blueprint.value = null;
    blueprintError.value = error.message || "面试蓝图生成失败";
    previewReady.value = false;
  } finally {
    if (token === previewToken) previewLoading.value = false;
  }
}
function schedulePreview() {
  if (previewTimer) clearTimeout(previewTimer);
  previewTimer = setTimeout(loadBlueprint, 300);
}
function clearFocus() {
  focusKnowledge.value = "";
  if (hasResult.value) schedulePreview();
}

/* ---------------- 解析结果 ---------------- */
const parsed = computed(() => (uploaded.value && uploaded.value.parsed) || {});
const educationCount = computed(() => listOf(parsed.value.education).length);
const workCount = computed(() => listOf(parsed.value.work).length);
const projectsCount = computed(() => listOf(parsed.value.projects).length);
const skills = computed(() => listOf(parsed.value.skills));

async function onScreen() {
  if (!uploaded.value) return;
  if (!ensureJobTitle()) return;
  await screenBusy.run(async () => {
    try {
      const result = await screenResume(uploaded.value.id, {
        job_title: getJobTitle(),
        jd_text: form.value.jdText.trim(),
      });
      saveScreening(result, { id: uploaded.value.id, filename: uploaded.value.filename });
      router.push("/screening");
    } catch (error) {
      showError(error);
    }
  });
}
async function onInterview() {
  if (!uploaded.value) return;
  if (!ensureJobTitle()) return;
  if (!noticeConfirm.value) {
    show("请先勾选「我已阅读并同意以上须知」");
    return;
  }
  if (!previewReady.value) await loadBlueprint();
  if (!previewReady.value) {
    show("面试蓝图尚未生成，请稍后再试");
    return;
  }
  await interviewBusy.run(async () => {
    try {
      const created = await createInterview(buildPayload(true));
      // 选了语音问答时，准备页的授权弹窗默认勾选音视频采集。
      useConsentModalStore().preferMedia = speechInput.value;
      router.push(`/prepare/${created.interview_id}`);
    } catch (error) {
      showError(error);
    }
  });
}

onMounted(() => {
  loadCompanyPacks();
  const preset = takeInterviewPreset();
  focusKnowledge.value = typeof preset.focusKnowledge === "string" ? preset.focusKnowledge.trim() : "";
  if (preset.focus === "jd") {
    nextTick(() => {
      const el = document.getElementById("jd-text");
      if (el) {
        el.focus();
        el.scrollIntoView({ block: "center", behavior: "smooth" });
      }
    });
  }
  const wanted = typeof preset.job_title === "string" ? preset.job_title.trim() : "";
  if (wanted) {
    if (ALL_JOB_VALUES.includes(wanted)) {
      form.value.jobTitle = wanted;
      form.value.jobTitleCustom = "";
    } else {
      form.value.jobTitle = CUSTOM_JOB;
      form.value.jobTitleCustom = wanted;
    }
  }
  if (typeof preset.jd_text === "string" && preset.jd_text.trim()) {
    form.value.jdText = preset.jd_text;
  }
  if (preset.mode && MODE_PRESETS[preset.mode]) {
    mode.value = preset.mode;
  }
  loadTemplates();
  loadJobTitleHistory();
  scheduleQuota();
});

onBeforeUnmount(() => {
  if (quotaTimer) clearTimeout(quotaTimer);
  if (previewTimer) clearTimeout(previewTimer);
  stopVoicePreview();
});
</script>

<template>
  <section class="page">
    <div class="page-head">
      <div>
        <h1>新建面试</h1>
        <p class="page-sub">上传简历、填岗位 JD，先看匹配结论，再进模拟面试。</p>
      </div>
    </div>

    <AlertBox :tone="notice.tone" :message="notice.message" />

    <div class="card">
      <form class="upload-form" novalidate @submit.prevent="onUpload">
        <p class="label">简历文件<span class="required-mark" aria-hidden="true">*</span></p>
        <div
          class="dropzone"
          :class="{ dragover }"
          tabindex="0"
          role="button"
          @click="onDropzoneClick"
          @keydown="onDropzoneKeydown"
          @dragover.prevent="dragover = true"
          @dragleave.prevent="dragover = false"
          @drop.prevent="onDrop"
        >
          <span class="dropzone-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="22" height="22" focusable="false">
              <path d="M12 16V4m0 0-4 4m4-4 4 4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
              <path d="M5 16.5v1A2.5 2.5 0 0 0 7.5 20h9a2.5 2.5 0 0 0 2.5-2.5v-1" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>
            </svg>
          </span>
          <p class="dropzone-title">点击选择文件，或将简历拖拽到此处</p>
          <p class="dropzone-hint">支持 .txt / .md / .pdf / .docx，单个文件不超过 5MB</p>
          <p v-if="selectedFileLabel" class="file-chip">{{ selectedFileLabel }}</p>
        </div>
        <input ref="fileInput" type="file" accept=".txt,.md,.pdf,.docx" hidden @change="onFilesChange">

        <div class="form-grid">
          <div class="field">
            <label class="label" for="job-title">岗位名称<span class="required-mark" aria-hidden="true">*</span></label>
            <AutocompleteSelect
              v-model="form.jobTitle"
              :fetchSuggestions="autocompletePositions"
              placeholder="输入关键词搜索岗位（如：后端、产品、算法）…"
              :selectedItem="selectedPosition"
              @select="(item) => { selectedPosition = item; onJobTitleChange(); }"
              @input="() => { selectedPosition = null; onJobTitleChange(); }"
            />
            <p class="field-hint" style="margin-top: 6px;">
              或手动输入岗位名称：
              <input
                v-model="form.jobTitleCustom"
                id="job-title-custom"
                type="text"
                maxlength="80"
                placeholder="自定义岗位（如：AI 产品经理）"
                autocomplete="off"
                list="job-title-history"
                @input="onCustomJobInput"
                style="margin-top: 4px;"
              >
              <datalist id="job-title-history">
                <option v-for="title in jobTitleHistory" :key="title" :value="title"></option>
              </datalist>
            </p>
            <p v-if="quotaText" class="field-hint quota-hint" :class="{ 'quota-warn': quotaWarn }">{{ quotaText }}</p>
            <p class="field-hint">题库按岗位方向分开：IT 和水生医学各用各的题。</p>
          </div>
        </div>

        <div class="field">
          <label class="label" for="company-pack">目标公司（可选）</label>
          <select id="company-pack" v-model="companyPack">
            <option value="">不指定公司，按岗位通用风格</option>
            <option v-for="pack in companyPacks" :key="pack.id" :value="pack.id">
              {{ pack.name }} · {{ pack.industry }}（{{ pack.style }}）
            </option>
          </select>
          <p class="field-hint">公司风格参考公开面经，不是官方标准，只用来调整出题和追问。</p>
        </div>

        <div v-if="focusKnowledge" class="focus-tag">
          <span class="focus-chip">
            专项聚焦：{{ focusKnowledge }}
            <button type="button" class="focus-clear" aria-label="清除专项聚焦" @click="clearFocus">✕</button>
          </span>
        </div>

        <div class="field">
          <label class="label" for="jd-text">岗位 JD</label>
          <div class="template-fill">
            <AutocompleteSelect
              v-model="jdSearchText"
              :fetchSuggestions="fetchJdOptions"
              label="岗位 JD"
              placeholder="搜索岗位或模板，选中后自动填充 JD…"
              @select="onJdFillSelect"
            />
          </div>
          <textarea id="jd-text" v-model="form.jdText" rows="8" placeholder="粘贴岗位描述，说明职责、必备技能与经验要求" @input="hasResult && schedulePreview()"></textarea>
          <p class="field-hint">筛选和出题都用这份 JD；不填也能开始。</p>
        </div>

        <div class="actions">
          <button type="submit" class="btn btn-primary" :disabled="uploadBusy.busy.value">{{ uploadBusy.busy.value ? "解析中…" : "上传并解析" }}</button>
        </div>
      </form>
    </div>

    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">岗位模板库</h2>
          <p class="muted">常用岗位可存为模板，上传时一键填充 JD。内置模板不可删除。</p>
        </div>
      </div>
      <p v-if="templatesError" class="muted">{{ templatesError }}</p>
      <div v-if="!templates.length" class="muted">暂无模板，可在下方新建。</div>
      <div v-else class="list">
        <div v-for="tpl in templates" :key="tpl.id" class="list-item">
          <div class="list-main">
            <div class="list-title">{{ tpl.title }}</div>
            <div class="list-meta">
              <span class="badge badge-neutral">{{ tpl.domain_label || "" }}</span>
              <span v-if="tpl.builtin" class="badge badge-neutral">内置</span>
            </div>
            <p class="list-desc">{{ (tpl.jd_text || "").slice(0, 80) }}{{ (tpl.jd_text || "").length > 80 ? "…" : "" }}</p>
          </div>
          <div class="item-actions">
            <button type="button" class="btn btn-secondary btn-small" @click="applyTemplate(tpl)">填充</button>
            <button type="button" class="btn btn-secondary btn-small" @click="editTemplate(tpl)">编辑</button>
            <button v-if="!tpl.builtin" type="button" class="btn btn-danger btn-small" @click="removeTemplate(tpl)">删除</button>
          </div>
        </div>
      </div>
      <details class="hint" :open="templateDetailsOpen" @toggle="templateDetailsOpen = $event.target.open">
        <summary>{{ editingTemplateId ? `编辑模板：${templates.find(t => t.id === editingTemplateId)?.title || ''}` : "新建模板" }}</summary>
        <div class="inline-form">
          <label class="label" for="template-title">模板名称</label>
          <input id="template-title" v-model="templateForm.title" type="text" maxlength="60" placeholder="例如：后端工程师">
          <label class="label" for="template-jd">模板 JD</label>
          <textarea id="template-jd" v-model="templateForm.jd" rows="5" placeholder="粘贴岗位职责与任职要求"></textarea>
          <div class="actions">
            <button type="button" class="btn btn-primary btn-small" :disabled="templateBusy.busy.value" @click="saveTemplate">
              {{ editingTemplateId ? (templateBusy.busy.value ? "保存中…" : "保存修改") : (templateBusy.busy.value ? "保存中…" : "保存模板") }}
            </button>
            <button v-if="editingTemplateId" type="button" class="btn btn-ghost btn-small" @click="resetTemplateForm(); templateDetailsOpen = false">取消编辑</button>
          </div>
        </div>
      </details>
    </div>

    <!-- 解析结果 -->
    <div v-if="hasResult" class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">解析结果</h2>
          <p class="muted">{{ uploaded.filename }} · {{ String(uploaded.file_type || "").toUpperCase() }} · {{ formatDate(uploaded.created_at) }}</p>
        </div>
        <span class="badge badge-neutral">已解析</span>
      </div>

      <dl class="info-grid">
        <div class="info-item"><dt class="info-label">姓名</dt><dd class="info-value">{{ parsed.name || "未识别" }}</dd></div>
        <div class="info-item"><dt class="info-label">邮箱</dt><dd class="info-value">{{ parsed.email || "未识别" }}</dd></div>
        <div class="info-item"><dt class="info-label">电话</dt><dd class="info-value">{{ parsed.phone || "未识别" }}</dd></div>
        <div class="info-item"><dt class="info-label">教育经历</dt><dd class="info-value">{{ educationCount }} 段</dd></div>
        <div class="info-item"><dt class="info-label">工作经历</dt><dd class="info-value">{{ workCount }} 段</dd></div>
        <div class="info-item"><dt class="info-label">项目经历</dt><dd class="info-value">{{ projectsCount }} 段</dd></div>
      </dl>

      <div class="section">
        <p class="section-title">技能标签</p>
        <TagList :items="skills" tone="neutral" empty-text="未识别到技能标签" />
      </div>

      <div class="section">
        <p class="section-title">简历原文摘要</p>
        <div class="preview-box">{{ uploaded.text_preview || "无可用文本" }}</div>
      </div>

      <div class="section">
        <p class="section-title">面试配置</p>
        <div class="form-grid">
          <div class="field">
            <label class="label" for="interview-mode">面试模式</label>
            <select id="interview-mode" v-model="mode" @change="onModeChange">
              <option value="quick">快速（5 题 / 约 10 分钟）</option>
              <option value="standard">标准（8 题 / 约 20 分钟）</option>
              <option value="deep">深度（12 题 / 约 35 分钟）</option>
              <option value="practice">专项练习（自定义题量与时长）</option>
              <option value="stress">压力面试（困难题 + 连续追问）</option>
            </select>
            <p class="field-hint">{{ currentModePreset.hint }}</p>
          </div>
          <div class="field">
            <label class="label" for="interview-rounds">面试轮次</label>
            <select id="interview-rounds" v-model="roundPlan" @change="schedulePreview">
              <option value="single">单轮面试</option>
              <option value="three">三轮：HR 面 → 业务面 → 终面</option>
            </select>
            <p class="field-hint">
              {{ roundPlan === "three"
                ? "按轮次拆分考察重点；每轮结束后可进入下一轮，报告按轮次汇总。"
                : "一场完成，适合快速练习。" }}
            </p>
          </div>
          <div class="field">
            <label class="label" for="interview-language">面试语言</label>
            <select id="interview-language" v-model="language" @change="onLanguageChange">
              <option value="zh">中文</option>
              <option value="en">English</option>
              <option value="bilingual">中英双语</option>
            </select>
            <p class="field-hint">
              {{ language === "zh" ? "中文出题与追问。" : language === "en" ? "英文出题、英文追问与英文报告反馈。" : "英文出题，题目提示保留中文参考。" }}
            </p>
          </div>
          <div class="field">
            <label class="label" for="interview-difficulty">难度</label>
            <select id="interview-difficulty" v-model="difficulty" @change="schedulePreview">
              <option value="adaptive">自适应（由浅入深）</option>
              <option value="basic">初级</option>
              <option value="mid">中级</option>
              <option value="hard">高级</option>
            </select>
          </div>
          <div v-if="isPractice" class="field">
            <label class="label" for="practice-count">专项题量</label>
            <select id="practice-count" v-model="practiceCount" @change="schedulePreview">
              <option v-for="n in 8" :key="n" :value="String(n + 4)">{{ n + 4 }} 题</option>
            </select>
          </div>
          <div v-if="projectOptions.length" class="field">
            <label class="label" for="project-focus">简历项目深挖</label>
            <select id="project-focus" v-model="projectFocus" @change="onProjectFocus">
              <option value="">不指定</option>
              <option v-for="item in projectOptions" :key="item.value" :value="item.value">{{ item.label }}</option>
            </select>
            <p class="field-hint">选中后，出题与追问会围绕这个项目展开背景、个人动作与结果验证。</p>
          </div>
          <div v-if="isPractice" class="field">
            <label class="label" for="practice-duration">专项时长</label>
            <select id="practice-duration" v-model="practiceDuration" @change="schedulePreview">
              <option value="10">10 分钟</option>
              <option value="20">20 分钟</option>
              <option value="35">35 分钟</option>
            </select>
          </div>
          <div class="field">
            <label class="label" for="interview-persona">面试官人设</label>
            <select id="interview-persona" v-model="persona" @change="onPersonaChange">
              <option v-for="item in PERSONA_OPTIONS_FILTERED" :key="item.value" :value="item.value">{{ item.label }}</option>
            </select>
            <p class="field-hint">{{ personaOf(persona).description }}</p>
          </div>
          <div class="field">
            <label class="label" for="interview-voice">面试官音色</label>
            <div class="voice-preview-row">
              <select id="interview-voice" v-model="voice" @change="schedulePreview">
                <option v-for="item in VOICE_OPTIONS_FILTERED" :key="item.value" :value="item.value">{{ item.label }}</option>
              </select>
              <button type="button" class="btn btn-ghost btn-small" @click="previewVoice">试听</button>
            </div>
          </div>
          <div class="field">
            <label class="label" for="interview-rate">语速</label>
            <select id="interview-rate" v-model="rate" @change="schedulePreview">
              <option value="0.85">稍慢（0.85x）</option>
              <option value="1">标准（1.0x）</option>
              <option value="1.15">稍快（1.15x）</option>
            </select>
          </div>
          <div class="field">
            <label class="label" for="prep-seconds">每题准备时间</label>
            <select id="prep-seconds" v-model="prepSeconds" @change="schedulePreview">
              <option value="15">15 秒</option>
              <option value="30">30 秒</option>
              <option value="45">45 秒</option>
            </select>
          </div>
          <div class="field">
            <label class="label" for="answer-seconds">单题作答时间</label>
            <select id="answer-seconds" v-model="answerSeconds" @change="schedulePreview">
              <option value="120">2 分钟</option>
              <option value="180">3 分钟</option>
              <option value="300">5 分钟</option>
            </select>
          </div>
          <div class="field">
            <label class="label" for="followup-seconds">追问作答时间</label>
            <select id="followup-seconds" v-model="followupSeconds" @change="schedulePreview">
              <option value="60">60 秒</option>
              <option value="90">90 秒</option>
              <option value="120">120 秒</option>
            </select>
          </div>
        </div>
        <div class="switch-grid">
          <label class="check-row"><input type="checkbox" v-model="subtitles" @change="schedulePreview"> <span>显示字幕</span></label>
          <label class="check-row"><input type="checkbox" v-model="dynamicFollowup" @change="schedulePreview"> <span>动态追问</span></label>
          <label class="check-row"><input type="checkbox" v-model="videoRecording" @change="schedulePreview"> <span>开启视频录制</span></label>
          <label class="check-row"><input type="checkbox" v-model="strictTiming" @change="schedulePreview"> <span>严格计时（超时自动提交）</span></label>
          <label class="check-row"><input type="checkbox" v-model="speechInput" @change="schedulePreview"> <span>语音问答（麦克风作答）</span></label>
          <label class="check-row"><input type="checkbox" v-model="dualAssessment" @change="schedulePreview"> <span>技术双考核（口述思路 + 代码文本）</span></label>
          <label class="check-row"><input type="checkbox" v-model="panel" @change="schedulePreview"> <span>双面试官（主问 + 交叉追问）</span></label>
        </div>
        <p class="field-hint">开启技术双考核后，技术题与场景设计题会额外要求提交代码文本；评分按思路 60% + 代码 40% 计算，代码只做结构与边界评估，不联网运行。开启视频录制后，作答录像会上传到本服务器保存并在本机留存副本，保留 <span>{{ ui.videoRetentionLabel }}</span>后自动清理；关闭严格计时后，超时只提醒、不自动提交。开启语音问答后，作答时可点麦克风说话，识别结果自动填入回答框，需要允许浏览器使用麦克风。</p>
      </div>

      <div class="section">
        <p class="section-title">面试须知</p>
        <ul class="notice-list">
          <li v-for="(item, idx) in noticeItems" :key="idx">{{ item }}</li>
        </ul>
        <label class="check-row check-required"><input type="checkbox" v-model="noticeConfirm"> <span>我已阅读并同意以上须知</span></label>
      </div>

      <div class="section">
        <div class="card-head">
          <p class="section-title">面试蓝图预览</p>
          <button type="button" class="btn btn-ghost btn-small" @click="loadBlueprint">刷新预览</button>
        </div>
        <div class="blueprint-body">
          <p v-if="previewLoading" class="muted">正在生成面试蓝图…</p>
          <div v-else-if="blueprintError" class="alert alert-error" role="alert">{{ blueprintError }}</div>
          <template v-else-if="blueprint">
            <div class="bp-summary">
              <span class="badge badge-neutral">{{ bp.mode_label || "" }}</span>
              <span v-if="bp.language && bp.language !== 'zh'" class="badge badge-ongoing">{{ bp.language_label || bp.language }}</span>
              <span class="badge badge-neutral">{{ DIFFICULTY_LABELS[bp.difficulty] || "" }}</span>
              <span class="badge badge-neutral">{{ bp.question_count || 0 }} 题</span>
              <span class="badge badge-neutral">约 {{ bp.duration_minutes }} 分钟</span>
              <span class="badge badge-neutral">{{ personaOf(bpSettings.persona).label }}</span>
              <span class="badge badge-neutral">{{ VOICE_LABELS[bpSettings.voice] || "" }}</span>
              <span v-if="bp.focus_knowledge" class="badge badge-ongoing">
                专项聚焦：{{ bp.focus_knowledge }}<template v-if="Number(bp.focus_matched) > 0"> · 聚焦命中 {{ bp.focus_matched }} 题</template>
              </span>
            </div>
            <div class="bp-timing">
              <span>准备 {{ bp.prep_seconds }} 秒</span>
              <span>作答 {{ Math.round((bp.answer_seconds || 0) / 60) }} 分钟</span>
              <span>追问 {{ bp.followup_seconds }} 秒</span>
              <span>{{ bpSettings.strict_timing ? "严格计时" : "宽松计时" }}</span>
              <span>{{ bpSettings.dynamic_followup ? "动态追问" : "固定题目" }}</span>
              <span>{{ bpSettings.subtitles ? "显示字幕" : "隐藏字幕" }}</span>
              <span>{{ bpSettings.video_recording ? "开启录制" : "不录制" }}</span>
              <span>{{ bpSettings.speech_input ? "语音问答" : "文字作答" }}</span>
              <span v-if="bpSettings.dual_assessment">技术双考核</span>
            </div>
            <div class="bp-columns">
              <div>
                <p class="label">题型分布</p>
                <template v-if="bpCategories.length">
                  <div v-for="(cat, idx) in bpCategories" :key="idx" class="bp-bar-row">
                    <span class="bp-bar-label">{{ cat.label }}</span>
                    <span class="bp-bar"><i :style="{ width: (bp.question_count ? Math.round((cat.count / bp.question_count) * 100) : 0) + '%' }"></i></span>
                    <span class="bp-bar-count">{{ cat.count }}</span>
                  </div>
                </template>
                <p v-else class="muted">暂无</p>
              </div>
              <div>
                <p class="label">六维覆盖</p>
                <div class="tag-list">
                  <span v-if="!bpDimensions.length" class="muted">暂无</span>
                  <span v-for="(dim, idx) in bpDimensions" :key="idx" class="tag tag-neutral">{{ dim.label }} × {{ dim.count }}</span>
                </div>
                <p class="label bp-label-gap">评分维度</p>
                <div class="tag-list">
                  <span v-for="(sc, idx) in bpScoring" :key="idx" class="tag tag-neutral">{{ sc.label }}</span>
                </div>
              </div>
            </div>
            <details v-if="bpQuestions.length" class="bp-questions">
              <summary>查看题目预览（{{ bpQuestions.length }} 题）</summary>
              <ol class="question-preview">
                <li v-for="(q, idx) in bpQuestions" :key="idx">
                  <span class="badge badge-neutral">{{ q.category_label || q.category }}</span>
                  <span class="muted">{{ q.dimension_label || "" }} · {{ q.difficulty || "" }}</span>
                  <p>{{ q.text }}</p>
                </li>
              </ol>
            </details>
          </template>
        </div>
        <p class="field-hint">预览和正式面试用同一套题；确认后才创建记录。</p>
      </div>

      <div class="actions" style="margin-top: 20px;">
        <button type="button" class="btn btn-primary" :disabled="screenBusy.busy.value" @click="onScreen">{{ screenBusy.busy.value ? "生成中…" : "生成筛选报告" }}</button>
        <button type="button" class="btn btn-secondary" :disabled="!interviewEnabled || interviewBusy.busy.value" @click="onInterview">{{ interviewBusy.busy.value ? "创建中…" : "确认并开始面试" }}</button>
      </div>
      <p class="field-hint" style="margin-top: 10px;">筛选和面试都用上面的岗位和 JD，提交前还能改。</p>
    </div>
  </section>
</template>

<style scoped>
/* 平板 / 窄屏：页头与信息块从三列收为单列或两列，避免挤压 */
@media (max-width: 760px) {
  .page-head {
    flex-direction: column;
    align-items: stretch;
    gap: 12px;
  }

  .card-head {
    flex-wrap: wrap;
    align-items: flex-start;
  }

  .card-head > div {
    min-width: 0;
  }

  .info-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .bp-columns {
    grid-template-columns: 1fr;
    gap: 14px;
  }

  .focus-chip {
    max-width: 100%;
    overflow-wrap: anywhere;
  }
}

/* 手机：单列、控件全宽且不小于 44px，按钮可点击 */
@media (max-width: 640px) {
  .page {
    overflow-wrap: anywhere;
  }

  .upload-form {
    gap: 16px;
  }

  .form-grid,
  .info-grid {
    grid-template-columns: 1fr;
  }

  .dropzone {
    padding: 24px 16px;
  }

  .field input[type="text"],
  .field select,
  .field textarea,
  select {
    width: 100%;
    min-height: 44px;
    font-size: 16px;
  }

  .field select,
  select {
    padding: 10px 12px;
    background: var(--surface);
  }

  .template-fill select {
    max-width: none;
  }

  :deep(.autocomplete-input) {
    min-height: 44px;
    font-size: 16px;
  }

  .actions .btn {
    min-height: 44px;
    height: auto;
  }

  .item-actions {
    width: 100%;
  }

  .item-actions .btn {
    min-height: 44px;
    height: auto;
  }

  .section-title {
    font-size: 15px;
  }
}

.voice-preview-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.voice-preview-row select {
  flex: 1;
  min-width: 0;
}

.voice-preview-row .btn {
  white-space: nowrap;
}
</style>
