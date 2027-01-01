/**
 * 产品级中英文切换。
 *
 * 历史页面文案都是中文硬编码，逐个改模板成本过高。这里用「字典 + 可逆 DOM
 * 翻译」覆盖静态文案：英文模式下把命中字典的中文文本节点/属性替换为英文，
 * 同时记住原文；切回中文时还原。动态新增节点由 MutationObserver 兜底。
 *
 * 需要显式控制文案的组件可以调用 t(zh, en) 或直接读 localeState。
 */
import { reactive } from "vue";
import { getToken } from "@/api/token.js";

// 词典较大（dict 约 40KB、extra 约 78KB），只在英文模式按需加载：
// 中文用户首屏不下载这两份文件，首次切英文时再动态 import。
// 基础页文案优先，补充表覆盖长说明与空状态；重复键以基础表为准。
let DICT = null;
let dictPromise = null;

function loadDict() {
  if (DICT) {
    return Promise.resolve();
  }
  if (!dictPromise) {
    dictPromise = Promise.all([import("./dict.js"), import("./extra.js")]).then(
      ([base, extra]) => {
        DICT = { ...extra.EXTRA_DICT, ...base.DICT };
      },
    );
  }
  return dictPromise;
}

export const LOCALE_STORAGE_KEY = "ai-interviewer:locale";
export const LOCALE_EVENT = "ai-interviewer:locale-change";
// 语言注册表：新增语言时在这里登记，并补对应字典与页面级文案。
// 目前完整交付中文与英文；日语等语言保留位，不做半成品切换。
export const SUPPORTED_LOCALES = ["zh", "en"];
export function isSupportedLocale(locale) {
  return SUPPORTED_LOCALES.includes(locale);
}

const HAS_CJK = /[\u3400-\u9fff]/;
const SKIP_TEXT_TAGS = new Set([
  "SCRIPT",
  "STYLE",
  "CODE",
  "PRE",
  "TEXTAREA",
  "INPUT",
  "KBD",
  "SAMP",
]);
const TRANSLATE_ATTRS = ["placeholder", "title", "aria-label", "alt"];
const SKIP_SELECTOR =
  "script,style,code,pre,textarea,input,kbd,samp,[contenteditable='true'],[data-no-i18n]";

/** 把中文知识点名嵌入英文任务模板前先翻译；已是英文的技术名原样保留。 */
function englishTerm(value) {
  const raw = String(value || "").trim();
  if (DICT && DICT[raw]) return DICT[raw];
  if (!raw || !HAS_CJK.test(raw)) return raw;
  return translateString(raw) || raw;
}

// 动态文案兜底：优先命中完整字典，命中不到时按这些规则翻译。
const PATTERNS = [
  [
    /^第 (\d+) 天：复习「(.+)」核心概念，用自己的话写 3 条要点$/,
    (_raw, day, kp) => `Day ${day}: Review the core concepts of “${englishTerm(kp)}” and write three key points in your own words`,
  ],
  [
    /^第 (\d+) 天：完成一道「(.+)」专项练习题，并记录易错点$/,
    (_raw, day, kp) => `Day ${day}: Complete one focused practice question on “${englishTerm(kp)}” and note common mistakes`,
  ],
  [
    /^第 (\d+) 天：整理「(.+)」常见面试追问与应对思路$/,
    (_raw, day, kp) => `Day ${day}: List common interview follow-ups on “${englishTerm(kp)}” and how you would answer them`,
  ],
  [
    /^第 (\d+) 天：模拟作答一道「(.+)」面试题并录音复盘$/,
    (_raw, day, kp) => `Day ${day}: Record a mock answer to a “${englishTerm(kp)}” question and review it`,
  ],
  [
    /^第 (\d+) 天：阅读「(.+)」相关资料，输出一份对比笔记$/,
    (_raw, day, kp) => `Day ${day}: Read reference material on “${englishTerm(kp)}” and write a comparison note`,
  ],
  [
    /^第 (\d+) 天：把「(.+)」知识点讲给他人听，检验表达是否清晰$/,
    (_raw, day, kp) => `Day ${day}: Explain “${englishTerm(kp)}” to someone else and check whether it sounds clear`,
  ],
  [
    /^第 (\d+) 天：复盘本周「(.+)」学习成果，制定下周巩固计划$/,
    (_raw, day, kp) => `Day ${day}: Review this week's progress on “${englishTerm(kp)}” and plan next week's reinforcement`,
  ],
  [
    /^同岗位参考带 ([\d.]+)–([\d.]+) 分（本人 (\d+) 场均分 ([\d.]+)，非行业标准）$/,
    (_raw, low, high, sessions, average) =>
      `Same-role reference range ${low}–${high} pts (your ${sessions} sessions average ${average}; not an industry benchmark)`,
  ],
  [/^上次重点 · (.+?) · (.+)$/, (_raw, job, date) => `Last focus · ${englishTerm(job)} · ${date}`],
  [
    /^The report for "(.+)" is ready\. Open it to see your score and suggestions\.$/,
    (_raw, job) => `The report for “${englishTerm(job)}” is ready. Open it to see your score and suggestions.`,
  ],
  [
    /^(\d+) appearances? · (.+)$/,
    (_raw, count, names) =>
      `${count} ${String(count) === "1" ? "appearance" : "appearances"} · ${names
        .split(" / ")
        .map(englishTerm)
        .join(" / ")}`,
  ],
  [/^证据验证-(\d+)$/, "Evidence test-$1"],
  [
    /^优先补「(.+)」（(\d+) 分）$/,
    (_raw, kp, score) => `Focus next on “${englishTerm(kp)}” (${score} pts)`,
  ],
  [/^本场会把「(.+)」作为出题重点。$/, (_raw, kp) => `This session will focus on “${englishTerm(kp)}”.`],
  [/^追问 (\d+) \/ (\d+)$/, "Follow-up $1 of $2"],
  [/^本题 (\d+) 分$/, "Question score: $1"],
  [/^已记录 (\d+) 字，再补充一点就可以提交。$/, "$1 characters recorded. Add a little more to submit."],
  [/^已完成 (\d+) \/ (\d+) 题$/, "$1 of $2 questions completed"],
  [/^(\d+) 分钟 \/ 题（含准备）$/, "$1 min per question (including prep)"],
  [/^CPU (\d+) 核 · 内存 (.+)$/, "CPU $1 cores · $2 memory"],
  [/^网络良好（约 (\d+)ms）$/, "Network good (~$1ms)"],
  [/^网络一般（约 (\d+)ms）$/, "Network fair (~$1ms)"],
  [/^网络较慢（约 (\d+)ms）$/, "Network slow (~$1ms)"],
  [/^(\d+) 道题$/, "$1 questions"],
  [/^(\d+) 题$/, "$1 questions"],
  [/^约 (\d+) 分钟$/, "about $1 minutes"],
  [/^(\d+) 分钟$/, "$1 minutes"],
  [/^(\d+) 个字符$/, "$1 characters"],
  [/^麦克风 (\d+)$/, "Microphone $1"],
  [/^扬声器 (\d+)$/, "Speaker $1"],
  [/^已用 (\d{2}:\d{2})$/, "Elapsed $1"],
  [/^(\d+) 场$/, "$1 sessions"],
  [/^第 (\d+) 题$/, "Question $1"],
  [/^第 (\d+) 天$/, "Day $1"],
  [/^(\d+(?:\.\d+)?) 分$/, "$1 pts"],
  [/^近 (\d+) 天$/, "Last $1 days"],
  [/^([+-]?\d+) 较上一场$/, "$1 vs last session"],
  [/^第 (\d+) \/ (\d+) 步$/, "Step $1 of $2"],
  [/^第 (\d+) 步$/, "Step $1"],
  [/^第 (\d+) \/ (\d+) 题$/, "Question $1 of $2"],
  [/^准备 (\d{2}:\d{2})$/, "Prep $1"],
  [/^作答 (\d{2}:\d{2})$/, "Answer $1"],
  [/^(\d+) 字$/, "$1 characters"],
  [/^AI 面试官 · (.+)$/, "AI Interviewer · $1"],
  [/^提示：(.+)$/, "Hint: $1"],
  [
    /^上一题已提交，已进入第 (\d+) \/ (\d+) 题。当前已完成 (\d+) 题。$/,
    "Previous answer submitted. Now on question $1 of $2. $3 completed.",
  ],
  [/^面试报告 · (.+)$/, "Interview report · $1"],
  [/^(.+) · 模拟面试$/, "$1 · Mock interview"],
  [/^结论：(.+)$/, "Verdict: $1"],
  [/^较上次 (.+)$/, "vs last time $1"],
  [/^完成 (\d+) \/ (\d+) 题$/, "Completed $1 of $2"],
  [/^用时 (\d+) 分 (\d+) 秒$/, "Time $1 min $2 sec"],
  [/^(\d+) 分 (\d+) 秒$/, "$1 min $2 sec"],
  [/^第 (\d+) 版$/, "Version $1"],
  [/^(\d+)分$/, "$1 pts"],
  [/^追问 2得分 (.+)$/, "Follow-up 2 score $1"],
  [/^追问得分 (.+)$/, "Follow-up score $1"],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒 · 快速体验$/, "$1 questions · $2 min $3 sec · Quick trial"],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒 · 快速面试$/, "$1 questions · $2 min $3 sec · Quick interview"],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒 · 标准面试$/, "$1 questions · $2 min $3 sec · Standard interview"],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒 · 深度面试$/, "$1 questions · $2 min $3 sec · In-depth interview"],
  [/^(.+) · 待补齐$/, "$1 · missing"],
  [/^引用你的原话：(.+)$/, "Your words: $1"],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒 · 专项练习$/, "$1 questions · $2 min $3 sec · Focused practice"],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒 · 压力面试$/, "$1 questions · $2 min $3 sec · Stress interview"],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒 · 标准$/, "$1 questions · $2 min $3 sec · Standard"],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒 · 深度$/, "$1 questions · $2 min $3 sec · In-depth"],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒$/, "$1 questions · $2 min $3 sec"],
  [/^今日任务 · 第 (\d+) 天$/, "Today's tasks · Day $1"],
  [/^(\d+) \/ (\d+) 已完成$/, "$1 / $2 completed"],
  [/^(\d+) \/ (\d+) 题$/, "$1 / $2 questions"],
  [/^掌握 (\d+) 分$/, "Solid · $1 pts"],
  [/^待加强 (\d+) 分$/, "Needs work $1 pts"],
  [/^基本掌握 (\d+) 分$/, "Basic $1 pts"],
  [/^熟练 (\d+) 分$/, "Proficient $1 pts"],
  [/^精通 (\d+) 分$/, "Expert $1 pts"],
  [/^作答 (\d+) 次 · 变化 ([+-]?\d+)$/, "Answered $1 times · Change $2"],
  [/^作答 (\d+) 次 · 变化$/, "Answered $1 times · Change"],
  [/^作答 (\d+) 次$/, "Answered $1 times"],
  [/^(\d+) 次$/, "$1 times"],
  [/^(\d+) 维能力雷达图$/, "$1-dimension skill radar"],
  [/^当前音色：(.+)$/, "Voice: $1"],
  [/^（(\d+) 场）$/, "($1 sessions)"],
  [/^（(\d+) 题）$/, "($1 questions)"],
  [/^(.+)（(\d+) 场）$/, "$1 ($2 sessions)"],
  [/^「(.+)」还没有已完成的面试$/, 'No completed interviews for "$1" yet'],
  [
    /^再完成 (\d+) 场「(.+)」面试，就能看到成长曲线。$/,
    'Complete $1 more session(s) for "$2" to see your growth curve.',
  ],
  [/^最近 (\d+) 场$/, "Last $1 sessions"],
  [/^共 (\d+) 个岗位，当前第 (\d+) 页$/, "$1 roles total, page $2"],
  [/^共 (\d+) 个岗位$/, "$1 roles"],
  [/^第 (\d+) \/ (\d+) 页 · 共 (\d+) 条$/, "Page $1 of $2 · $3 items"],
  [/^第 (\d+) \/ (\d+) 页$/, "Page $1 of $2"],
  [/^首场 (\d+) 分$/, "First session $1 pts"],
  [/^(\d+) 分 · 场次不足，按已有场次加权$/, "$1 pts · Not enough sessions; weighted by available sessions"],
  [/^距 (L\d+) (.+) 还差 (\d+) 分$/, "$3 pts to $1 $2"],
  // 错题本 / 本周训练 / 批量筛选 / 消息 / 分享 / 诊断等动态文案
  [/^上次 (.+?) 分$/, "Last $1 pts"],
  [/^错 (\d+) 次$/, "Wrong $1 times"],
  [/^待攻克 (\d+)$/, "To fix $1"],
  [/^已掌握 (\d+)$/, "Mastered $1"],
  [/^([+-]?\d+(?:\.\d+)?) vs 上周$/, "$1 vs last week"],
  [/^(\d+) \/ (\d+) 项$/, "$1 / $2 tasks"],
  [/^出现 (\d+) 次$/, "Appeared $1 times"],
  [/^把「(.+)」相关错题重练一遍。$/, 'Redo the wrong answers related to "$1".'],
  [/^完成训练计划里剩下的 (\d+) 项任务。$/, "Finish the remaining $1 tasks in your training plan."],
  [
    /^再练一场，重点看平均分是否高于本周 (\d+(?:\.\d+)?) 分。$/,
    "Practice once more and check whether your average beats this week's $1 pts.",
  ],
  [
    /^一次上传多份简历（最多 (\d+) 份），后台串行筛选并生成匹配度排行。$/,
    "Upload up to $1 resumes at once; screening runs in the background and produces a match ranking.",
  ],
  [/^支持 (.+)，单份不超过 5MB，最多 (\d+) 份$/, "Supports $1, up to 5MB each, $2 files max"],
  [/^筛选排行 · (.+)$/, "Screening ranking · $1"],
  [/^共 (\d+) 条消息，其中 (\d+) 条未读$/, "$1 messages, $2 unread"],
  [/^共 (\d+) 项需要留意$/, "$1 items to watch"],
  [/^命中 (\d+) 项 · 缺失 (\d+) 项$/, "$1 matched · $2 missing"],
  [/^全部（(\d+)）$/, "All ($1)"],
  [/^没有找到路由 (.+)$/, "No route found for $1"],
  [/^生成于 (.+)$/, "Generated $1"],
  [/^总分 \/ 100$/, "Overall / 100"],
  [/^总分 (\d+)$/, "Overall $1"],
  [/^(\d+) 星$/, "$1 stars"],
  [/^匹配分 \/ 100$/, "Match score / 100"],
  [/^(.+) · (.+) · 只读脱敏内容$/, "$1 · $2 · Read-only redacted"],
  [/^(\d+) 条关键改进$/, "$1 key improvements"],
  [/^围绕「(.+)」的知识点巩固任务。$/, 'Reinforcement tasks for "$1".'],
  [/^依据：(.+)$/, "Evidence: $1"],
  [/^协议版本 (.+) · 更新于 (.+) · 登录与使用本产品前请完整阅读$/, "Agreement version $1 · Updated $2 · Please read fully before signing in and using the product"],
  [/^版本 (.+) · 更新于 (.+)$/, "Version $1 · Updated $2"],
  [/^([\d.]+) 分 → ([\d.]+) 分$/, "$1 pts → $2 pts"],
  [/^([+-][\d.]+) 分$/, "$1 pts"],
  [/^筛选中 (\d+)\/(\d+)$/, "Screening $1/$2"],
  [/^(\d+) \/ (\d+) 份$/, "$1 / $2 resumes"],
  [/^通过 (\d+) · 待定 (\d+) · 不通过 (\d+)$/, "Pass $1 · Hold $2 · Reject $3"],
  [/^简历：(.+) · 生成时间：(.+)$/, "Resume: $1 · Generated: $2"],
  [/^引擎：(.+)$/, "Engine: $1"],
  [/^耗时：(.+)$/, "Latency: $1"],
  [/^服务端 TTS：未配置$/, "Server TTS: not configured"],
  [/^服务端 TTS：播报中$/, "Server TTS: speaking"],
  [/^服务端 TTS：已启用$/, "Server TTS: enabled"],
  [/^服务端 TTS：(.+)$/, "Server TTS: $1"],
  [/^本周训练（(\d+) 场）$/, "This week's practice ($1 sessions)"],
  [/^错题本（(\d+) 题）$/, "Wrong answers ($1 questions)"],
  [
    /^已完成 (\d+) 场 · 简历 (\d+) 份 · 24h 新建 (\d+)$/,
    "Completed $1 · Resumes $2 · New in 24h $3",
  ],
  [/^快速 · (.+)$/, "Quick · $1"],
  [/^标准 · (.+)$/, "Standard · $1"],
  [/^深度 · (.+)$/, "In-depth · $1"],
  [/^压力 · (.+)$/, "Stress · $1"],
  [/^专项练习 · (.+)$/, "Focused practice · $1"],
  [
    /^今日 (\d+) 项 · 累计待完成 (\d+) \/ (\d+) · 完成度 (\d+)%$/,
    "Today: $1 · Pending $2 / $3 · $4% complete",
  ],
  [/^(.+) · 第 (\d+) 天$/, (_raw, kp, day) => `${englishTerm(kp)} · Day ${day}`],
  [/^待加强 (\d+)$/, "Needs work $1"],
  [/^基本掌握 (\d+)$/, "Basic $1"],
  [/^熟练 (\d+)$/, "Proficient $1"],
  [/^(.+) (\d+) 分$/, (_raw, label, points) => `${englishTerm(label)} ${points} pts`],
  [/^(\d+) 题 · (\d+) 分 (\d+) 秒 · 快速$/, "$1 questions · $2 min $3 sec · Quick"],
  [/^第 (\d+)→(\d+) 题难度 (.+)→(.+)（得分 (\d+)）$/, "Question $1→$2 difficulty $3→$4 (score $5)"],
  [/^当时原话：(.+)$/, "Your words: $1"],
  [/^另有 (\d+) 道错题到期，先复习再练新题。$/, "$1 wrong answers are due. Review them before new practice."],
  [/^掌握 (\d+)$/, "Solid $1"],
  [/^（累计 (\d+) 次）$/, "($1 times in total)"],
  [/^(\d+) 天$/, "$1 days"],
  [/^最长 (\d+) 天$/, "Longest run: $1 days"],
  [/^所属行业：(.+) · 更新于 (.+)$/, "Industry: $1 · Updated $2"],
  [/^· 发布 (.+)$/, "· Posted $1"],
  [/^来源：(.+)$/, "Source: $1"],
  [
    /^本报告由(.+)于 (.+) 生成，版本第 (\d+) 版。AI 总评、改进建议、追问、参考答案与训练计划均由算法或 AI 生成，仅用于练习参考，不构成录用结论；请结合真实经历修改后再使用。$/,
    "This report was generated by $1 on $2, version $3. The AI summary, suggestions, follow-ups, reference answers and training plan are generated by algorithms or AI for practice only and are not a hiring decision; adapt them to your real experience before use.",
  ],
];

function readLocale() {
  try {
    const saved = localStorage.getItem(LOCALE_STORAGE_KEY);
    return isSupportedLocale(saved) ? saved : "zh";
  } catch (_error) {
    return "zh";
  }
}

export const localeState = reactive({ locale: readLocale() });

/** 组件内显式翻译：t("中文", "English")。 */
export function t(zh, en) {
  return localeState.locale === "en" ? en : zh;
}

export function isEnglish() {
  return localeState.locale === "en";
}

/* ---------------- DOM 翻译实现 ---------------- */

const textOriginals = new Map(); // Text -> 原始中文
const attrOriginals = new Map(); // Element -> { attr: 原始值 }
let observer = null;
let scheduled = false;
const autoTranslations = new Map();
const autoRequested = new Set();
let autoTimer = null;
let autoInFlight = false;

function translateString(value) {
  const raw = String(value || "").trim();
  if (!raw || !HAS_CJK.test(raw)) {
    return null;
  }
  if (!DICT) {
    return null;
  }
  const hit = DICT[raw];
  if (hit) {
    return hit;
  }
  for (const [pattern, replacement] of PATTERNS) {
    if (pattern.test(raw)) {
      return raw.replace(pattern, replacement);
    }
  }
  const auto = autoTranslations.get(raw);
  if (auto) {
    return auto;
  }
  return null;
}

function keepWhitespace(original, translated) {
  const leading = (original.match(/^\s*/) || [""])[0];
  const trailing = (original.match(/\s*$/) || [""])[0];
  return `${leading}${translated}${trailing}`;
}

function shouldSkip(element) {
  if (!element || SKIP_TEXT_TAGS.has(element.tagName)) {
    return true;
  }
  return Boolean(
    element.closest &&
      element.closest(
        `${SKIP_SELECTOR}, [data-no-i18n], [contenteditable="true"], code, pre`,
      ),
  );
}

function translateTextNode(node) {
  const parent = node.parentElement;
  if (!parent || shouldSkip(parent)) {
    return;
  }
  const current = node.nodeValue || "";
  const translated = translateString(current);
  if (!translated) {
    return;
  }
  const stored = textOriginals.get(node);
  // Vue 更新后节点文本会变成新的中文，这里同步刷新原文记录。
  if (stored === undefined || stored !== current) {
    textOriginals.set(node, current);
  }
  const next = keepWhitespace(current, translated);
  if (next !== current) {
    node.nodeValue = next;
  }
}

function translateElementAttributes(element) {
  if (!element || element.nodeType !== 1) {
    return;
  }
  if (element.closest && element.closest("[data-no-i18n]")) {
    return;
  }
  for (const attr of TRANSLATE_ATTRS) {
    if (!element.hasAttribute(attr)) {
      continue;
    }
    const value = element.getAttribute(attr);
    const translated = translateString(value);
    if (!translated) {
      continue;
    }
    let store = attrOriginals.get(element);
    if (!store) {
      store = {};
      attrOriginals.set(element, store);
    }
    // 属性值会随状态变化（如显示/隐藏密码）：中文态每次刷新原文，
    // 否则切回中文会恢复成第一次记录的旧文案。
    if (HAS_CJK.test(value)) {
      store[attr] = value;
    }
    if (value !== translated) {
      element.setAttribute(attr, translated);
    }
  }
}

function translateSubtree(root) {
  if (!root) {
    return;
  }
  if (root.nodeType === 3) {
    translateTextNode(root);
    return;
  }
  if (root.nodeType !== 1 && root.nodeType !== 9) {
    return;
  }
  if (root.nodeType === 1) {
    translateElementAttributes(root);
  }
  const doc = root.ownerDocument || root;
  const walker = doc.createTreeWalker(root, 4 /* NodeFilter.SHOW_TEXT */);
  let node = walker.nextNode();
  while (node) {
    translateTextNode(node);
    node = walker.nextNode();
  }
  if (root.querySelectorAll) {
    const elements = [root, ...root.querySelectorAll("[placeholder],[title],[aria-label],[alt]")];
    for (const element of elements) {
      translateElementAttributes(element);
    }
  }
}

function translateDocument() {
  if (!DICT) {
    return;
  }
  // 清理已卸载节点，避免英文模式长会话中 Map 持续增长。
  for (const node of textOriginals.keys()) {
    if (!node.isConnected) textOriginals.delete(node);
  }
  for (const element of attrOriginals.keys()) {
    if (!element.isConnected) attrOriginals.delete(element);
  }
  if (document.body) {
    translateSubtree(document.body);
    if (localeState.locale === "en") {
      scheduleAutoTranslation();
    }
  }
}

function collectAutoMissing() {
  const missing = new Set();
  const add = (value) => {
    const raw = String(value || "").trim();
    if (!raw || !HAS_CJK.test(raw) || autoTranslations.has(raw) || autoRequested.has(raw)) {
      return;
    }
    missing.add(raw);
  };
  if (!document.body) {
    return [];
  }
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node = walker.nextNode();
  while (node) {
    if (!shouldSkip(node.parentElement)) {
      add(node.nodeValue);
    }
    node = walker.nextNode();
  }
  for (const element of document.querySelectorAll("[placeholder],[title],[aria-label],[alt]")) {
    if (element.closest("[data-no-i18n]")) {
      continue;
    }
    for (const attr of TRANSLATE_ATTRS) {
      if (element.hasAttribute(attr)) {
        add(element.getAttribute(attr));
      }
    }
  }
  return [...missing];
}

function scheduleAutoTranslation() {
  if (localeState.locale !== "en" || !DICT || autoTimer || autoInFlight) {
    return;
  }
  autoTimer = setTimeout(async () => {
    autoTimer = null;
    await requestAutoTranslation();
  }, 80);
}

async function requestAutoTranslation() {
  if (localeState.locale !== "en" || autoInFlight) {
    return;
  }
  const missing = collectAutoMissing();
  if (!missing.length) {
    return;
  }
  autoInFlight = true;
  missing.forEach((text) => autoRequested.add(text));
  try {
    // 控制单次请求大小，长报告分多批翻译。
    for (let offset = 0; offset < missing.length; offset += 80) {
      const batch = missing.slice(offset, offset + 80);
      const response = await fetch("/api/i18n/translate", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${getToken() || ""}`,
        },
        body: JSON.stringify({ texts: batch }),
      });
      if (!response.ok) {
        throw new Error(`translate ${response.status}`);
      }
      const data = await response.json();
      const values = Array.isArray(data && data.translations) ? data.translations : [];
      if (values.length !== batch.length) {
        throw new Error("translate length mismatch");
      }
      batch.forEach((source, index) => {
        if (typeof values[index] === "string" && values[index].trim()) {
          autoTranslations.set(source, values[index].trim());
        }
      });
    }
  } catch (_error) {
    // 翻译服务不可用时保持原内容，等下次页面变化再尝试；不阻塞页面。
  } finally {
    autoInFlight = false;
    if (localeState.locale === "en") {
      translateDocument();
    }
  }
}

function restoreDocument() {
  for (const [node, original] of textOriginals) {
    if (node.isConnected && node.nodeValue !== original) {
      node.nodeValue = original;
    }
  }
  textOriginals.clear();
  for (const [element, store] of attrOriginals) {
    if (!element.isConnected) {
      continue;
    }
    for (const attr of Object.keys(store)) {
      if (element.getAttribute(attr) !== store[attr]) {
        element.setAttribute(attr, store[attr]);
      }
    }
  }
  attrOriginals.clear();
}

function applyDocumentLang() {
  const english = localeState.locale === "en";
  document.documentElement.lang = english ? "en" : "zh-CN";
  document.documentElement.dataset.locale = localeState.locale;
  document.title = english ? "AI Interview Coach" : "AI 求职面试官";
}

function scheduleTranslate() {
  if (scheduled || localeState.locale !== "en") {
    return;
  }
  scheduled = true;
  const run = () => {
    scheduled = false;
    if (localeState.locale === "en") {
      translateDocument();
    }
  };
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(run);
  } else {
    setTimeout(run, 16);
  }
}

export function setLocale(locale) {
  const next = isSupportedLocale(locale) ? locale : "zh";
  if (localeState.locale === next) {
    return localeState.locale;
  }
  localeState.locale = next;
  try {
    localStorage.setItem(LOCALE_STORAGE_KEY, next);
  } catch (_error) {
    // 存储不可用时只在当前会话生效
  }
  applyDocumentLang();
  if (next === "en") {
    // 词典按需加载：加载完成且仍停留在英文时再翻译。
    loadDict().then(() => {
      if (localeState.locale === "en") {
        translateDocument();
      }
    });
  } else {
    restoreDocument();
  }
  window.dispatchEvent(new CustomEvent(LOCALE_EVENT, { detail: { locale: next } }));
  return next;
}

export function toggleLocale() {
  return setLocale(localeState.locale === "en" ? "zh" : "en");
}

/**
 * 在应用挂载后调用：应用语言标记、安装 DOM 翻译与变更监听。
 * 重复调用是安全的（只保留一个 observer）。
 */
export function initI18n() {
  applyDocumentLang();
  if (localeState.locale === "en") {
    loadDict().then(() => {
      if (localeState.locale === "en") {
        translateDocument();
      }
    });
  }
  if (observer) {
    return;
  }
  observer = new MutationObserver(() => {
    if (localeState.locale === "en") {
      scheduleTranslate();
    }
  });
  observer.observe(document.body, {
    childList: true,
    subtree: true,
    characterData: true,
    attributes: true,
    attributeFilter: TRANSLATE_ATTRS,
  });
  window.addEventListener("storage", (event) => {
    if (event.key !== LOCALE_STORAGE_KEY) {
      return;
    }
    const next = isSupportedLocale(event.newValue) ? event.newValue : "zh";
    if (next !== localeState.locale) {
      localeState.locale = next;
      applyDocumentLang();
      if (next === "en") {
        loadDict().then(() => {
          if (localeState.locale === "en") {
            translateDocument();
          }
        });
      } else {
        restoreDocument();
      }
    }
  });
}
