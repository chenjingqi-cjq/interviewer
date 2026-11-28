/**
 * 通用展示与状态辅助函数。
 */

export const SCREENING_STORAGE_KEY = "ai-interviewer:last-screening";

export const CUSTOM_JOB = "__custom__";

export const JOB_GROUPS = [
  {
    label: "IT类",
    jobs: [
      "前端工程师",
      "后端工程师",
      "全栈工程师",
      "移动端工程师",
      "算法工程师",
      "测试工程师",
      "运维工程师",
      "数据分析师",
      "安全工程师",
    ],
  },
  {
    label: "水生医学类",
    jobs: [
      "水生动物医学",
      "水产养殖",
      "水产动物营养与饲料",
      "鱼病防治",
      "水生动物检疫检验",
      "水产品质量与安全",
      "渔业资源与环境",
      "海洋生物技术",
      "水族科学与技术",
      "水产技术推广",
      "水产药物研发",
      "水生生物研究",
    ],
  },
];

/** 生成岗位名称下拉选项（按分组 + 自定义项）。 */
export function jobTitleOptions() {
  const groups = JOB_GROUPS.map(
    (group) => `
      <optgroup label="${esc(group.label)}">
        ${group.jobs.map((job) => `<option value="${esc(job)}">${esc(job)}</option>`).join("")}
      </optgroup>`,
  ).join("");
  return `${groups}<option value="${CUSTOM_JOB}">其他（自定义岗位）</option>`;
}

export const CATEGORY_NAMES = {
  self_intro: "自我介绍",
  project: "项目经历",
  technical: "技术基础",
  design: "场景设计",
  collab: "协作沟通",
  problem_solving: "问题解决",
  motivation: "动机与规划",
};

/** 报告六维评分。 */
export const DIMENSION_NAMES = {
  professional: "专业能力",
  logic: "逻辑思维",
  expression: "表达沟通",
  job_match: "岗位匹配",
  adaptability: "应变追问",
  professionalism: "职业素养",
};

/** 题目仍按原五维存储，展示时映射到六维。 */
export const QUESTION_DIMENSION_NAMES = {
  motivation: "岗位匹配",
  project_depth: "专业能力",
  technical_depth: "专业能力",
  communication: "表达沟通",
  problem_solving: "逻辑思维",
};

export const VOICE_LABELS = {
  female_warm: "女声 · 温和",
  female_bright: "女声 · 明亮",
  male_calm: "男声 · 沉稳",
  male_energetic: "男声 · 有力",
};

export const DIFFICULTY_LABELS = {
  adaptive: "自适应",
  basic: "初级",
  mid: "中级",
  hard: "高级",
};

export const DISPLAY_STORAGE_KEY = "ai-interviewer:display-prefs";
export const ONBOARDING_STORAGE_KEY = "ai-interviewer:onboarding-done";
export const INTERVIEW_PRESET_KEY = "ai-interviewer:interview-preset";

/** 首页入口写入的面试预设（模式 / 是否聚焦 JD），上传页读取后一次性消费。 */
export function saveInterviewPreset(preset) {
  try {
    sessionStorage.setItem(INTERVIEW_PRESET_KEY, JSON.stringify(preset || {}));
  } catch (_error) {
    // 隐私模式下不可用时忽略，不影响正常流程。
  }
}

export function takeInterviewPreset() {
  try {
    const raw = sessionStorage.getItem(INTERVIEW_PRESET_KEY);
    if (!raw) {
      return {};
    }
    sessionStorage.removeItem(INTERVIEW_PRESET_KEY);
    return JSON.parse(raw) || {};
  } catch (_error) {
    return {};
  }
}

export function peekInterviewPreset() {
  try {
    const raw = sessionStorage.getItem(INTERVIEW_PRESET_KEY);
    return raw ? JSON.parse(raw) || {} : {};
  } catch (_error) {
    return {};
  }
}

const DEFAULT_DISPLAY = {
  fontScale: "normal",
  contrast: false,
  subtitles: true,
  mode: "standard",
};

export function loadDisplayPrefs() {
  try {
    const raw = localStorage.getItem(DISPLAY_STORAGE_KEY);
    if (!raw) {
      return { ...DEFAULT_DISPLAY };
    }
    const parsed = JSON.parse(raw);
    return {
      fontScale: ["normal", "large", "xlarge"].includes(parsed.fontScale)
        ? parsed.fontScale
        : "normal",
      contrast: Boolean(parsed.contrast),
      subtitles: parsed.subtitles === undefined ? true : Boolean(parsed.subtitles),
      mode: parsed.mode === "large" ? "large" : "standard",
    };
  } catch (_error) {
    return { ...DEFAULT_DISPLAY };
  }
}

export function applyDisplayPrefs(prefs) {
  const value = { ...DEFAULT_DISPLAY, ...prefs };
  document.body.classList.toggle("a11y-large-text", value.fontScale === "large");
  document.body.classList.toggle("a11y-xlarge-text", value.fontScale === "xlarge");
  document.body.classList.toggle("a11y-contrast", Boolean(value.contrast));
  document.documentElement.classList.toggle("display-large", value.mode === "large");
  return value;
}

export function saveDisplayPrefs(prefs) {
  const value = applyDisplayPrefs(prefs);
  try {
    localStorage.setItem(DISPLAY_STORAGE_KEY, JSON.stringify(value));
  } catch (_error) {
    // 隐私模式下 localStorage 不可用时仅本次生效。
  }
  return value;
}

// 录像保留期取自后台留存策略的 video_days，默认值只是拿不到配置时的兜底。
// 页面文案统一读这里，避免管理员改了保留期、界面还写着 30 天。
export const DEFAULT_VIDEO_RETENTION_DAYS = 30;

let retentionDays = DEFAULT_VIDEO_RETENTION_DAYS;

export function setVideoRetentionDays(days) {
  const value = Number(days);
  retentionDays =
    Number.isFinite(value) && value > 0 ? Math.floor(value) : DEFAULT_VIDEO_RETENTION_DAYS;
  refreshVideoRetentionLabels(document);
  return retentionDays;
}

export function getVideoRetentionDays() {
  return retentionDays;
}

export function videoRetentionLabel() {
  return `${retentionDays} 天`;
}

// 保留期是异步取回的：先按默认值渲染，取到配置后回填页面上已挂载的占位。
export function refreshVideoRetentionLabels(root) {
  (root || document).querySelectorAll("[data-video-retention]").forEach((node) => {
    node.textContent = videoRetentionLabel();
  });
}

export const DIFFICULTY_NAMES = {
  basic: "基础",
  mid: "进阶",
  hard: "困难",
};
export const SCREENING_VERDICTS = {
  pass: { label: "通过", tone: "pass" },
  hold: { label: "待定", tone: "hold" },
  reject: { label: "不通过", tone: "reject" },
};

export const HIRE_VERDICTS = {
  strong_hire: { label: "强烈推荐", tone: "pass" },
  hire: { label: "推荐", tone: "pass" },
  hold: { label: "待定", tone: "hold" },
  no_hire: { label: "不推荐", tone: "reject" },
};

export function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function formatDate(value) {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return String(value).replace("T", " ").slice(0, 16);
  }
  const pad = (number) => String(number).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function navigate(hash) {
  if (window.location.hash === hash) {
    return;
  }
  window.location.hash = hash;
}

export function clamp(value, min, max) {
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return min;
  }
  return Math.min(max, Math.max(min, number));
}

export function setNotice(element, message, tone = "error") {
  if (!element) {
    return;
  }
  if (!message) {
    element.className = "alert hidden";
    element.textContent = "";
    return;
  }
  element.className = `alert alert-${tone}`;
  element.textContent = message;
}

export function setBusy(button, busy, busyText = "处理中…") {
  if (!button) {
    return;
  }
  if (busy) {
    if (!button.dataset.originalText) {
      button.dataset.originalText = button.textContent;
    }
    button.disabled = true;
    button.textContent = busyText;
    return;
  }
  button.disabled = false;
  if (button.dataset.originalText) {
    button.textContent = button.dataset.originalText;
    delete button.dataset.originalText;
  }
}

export function renderTags(items, tone = "neutral", emptyText = "暂无") {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return `<span class="muted">${esc(emptyText)}</span>`;
  }
  return list
    .map((item) => `<span class="tag tag-${tone}">${esc(item)}</span>`)
    .join("");
}

export function saveScreening(result, resume) {
  try {
    sessionStorage.setItem(
      SCREENING_STORAGE_KEY,
      JSON.stringify({ result, resume, saved_at: new Date().toISOString() })
    );
  } catch (_error) {
    // sessionStorage 不可用时忽略，页面会提示重新生成。
  }
}

export function loadStoredScreening() {
  try {
    const raw = sessionStorage.getItem(SCREENING_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw);
    return parsed && parsed.result ? parsed : null;
  } catch (_error) {
    return null;
  }
}
