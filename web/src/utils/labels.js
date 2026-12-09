/**
 * 展示词表：与后端 CATEGORY_LABELS / 六维评分口径保持一致。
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

/** 下拉选项：分组岗位 + 自定义岗位。模板里用 v-for 渲染，不再拼 HTML 字符串。 */
export function jobTitleOptions() {
  return JOB_GROUPS.map((group) => ({
    label: group.label,
    jobs: group.jobs.map((job) => ({ value: job, label: job })),
  })).concat([
    { label: "其他", jobs: [{ value: CUSTOM_JOB, label: "其他（自定义岗位）" }] },
  ]);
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
  female_en: "女声 · 英文",
};

/** 成长页的六维与等级名由后端按中文返回，英文模式在前端映射。 */
export const DIMENSION_LABELS_EN = {
  "专业能力": "Professional skills",
  "逻辑思维": "Logical thinking",
  "表达沟通": "Communication",
  "岗位匹配": "Role fit",
  "应变追问": "Follow-ups",
  "职业素养": "Professionalism",
};

export const GROWTH_LEVEL_NAMES_EN = {
  L1: "Starting",
  L2: "Foundation",
  L3: "Advanced",
  L4: "Proficient",
  L5: "Expert",
};

/** 六维 key → 英文名，供按 key 渲染的页面使用。 */
export const DIMENSION_NAMES_EN = {
  professional: "Professional skills",
  logic: "Logical thinking",
  expression: "Communication",
  job_match: "Role fit",
  adaptability: "Follow-ups",
  professionalism: "Professionalism",
};

export const DIFFICULTY_LABELS = {
  adaptive: "自适应",
  basic: "初级",
  mid: "中级",
  hard: "高级",
};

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
