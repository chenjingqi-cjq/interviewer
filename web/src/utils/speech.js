/**
 * 浏览器语音播报统一工具。
 *
 * 目标：不再用 pitch 伪造音色，而是从系统可用音色中挑选真实中文神经音色；
 * 同时负责清洗 Markdown/符号、按标点分句，规避 Chrome 长文本播报被截断。
 */

export const speechSupported =
  typeof window !== "undefined" && "speechSynthesis" in window;

/** 四个存储用音色键与真实音色匹配规则；存储值保持不变，兼容历史面试数据。 */
export const VOICE_PROFILES = {
  female_warm: {
    gender: "female",
    rate: 0.98,
    patterns: [/xiaoxiao/i, /xiaoyi/i, /ting-?ting/i, /huihui/i, /yaoyao/i, /google.*(普通话|中文)/i],
  },
  female_bright: {
    gender: "female",
    rate: 1.02,
    patterns: [/xiaohan/i, /xiaomeng/i, /xiaorui/i, /xiaoshuang/i, /female/i],
  },
  male_calm: {
    gender: "male",
    rate: 0.95,
    patterns: [/yunxi/i, /yunyang/i, /kangkang/i, /male/i, /david/i],
  },
  male_energetic: {
    gender: "male",
    rate: 1.05,
    patterns: [/yunjian/i, /yunfeng/i, /yunze/i, /yunhao/i],
  },
  female_en: {
    gender: "female",
    rate: 1.0,
    patterns: [/jenny/i, /aria/i, /zira/i, /samantha/i, /female/i],
    lang: "en",
  },
};

const FEMALE_HINTS = /(xiaoxiao|xiaoyi|xiaohan|xiaomeng|xiaorui|xiaoshuang|ting-?ting|huihui|yaoyao|female|女)/i;
const MALE_HINTS = /(yunxi|yunyang|yunjian|yunfeng|yunze|yunhao|kangkang|male|男)/i;

let voicesCache = [];
let voicesPromise = null;
const resolvedCache = new Map();

function isChineseVoice(voice) {
  const lang = String((voice && voice.lang) || "").toLowerCase();
  return lang.startsWith("zh");
}

function readVoices() {
  if (!speechSupported) return [];
  try {
    return window.speechSynthesis.getVoices() || [];
  } catch (_error) {
    return [];
  }
}

/** Chrome 首次 getVoices 可能为空，必须等 voiceschanged；超时后用当前快照兜底。 */
export function loadVoices(timeoutMs = 1500) {
  if (!speechSupported) return Promise.resolve([]);
  if (voicesPromise) return voicesPromise;
  voicesPromise = new Promise((resolve) => {
    const finish = () => {
      voicesCache = readVoices();
      resolve(voicesCache);
    };
    const initial = readVoices();
    if (initial.length) {
      voicesCache = initial;
      resolve(initial);
      return;
    }
    let settled = false;
    const done = () => {
      if (settled) return;
      settled = true;
      try {
        window.speechSynthesis.removeEventListener("voiceschanged", done);
      } catch (_error) {
        // 忽略
      }
      finish();
    };
    try {
      window.speechSynthesis.addEventListener("voiceschanged", done);
    } catch (_error) {
      // 部分浏览器只支持 onvoiceschanged
      window.speechSynthesis.onvoiceschanged = done;
    }
    setTimeout(done, timeoutMs);
  });
  return voicesPromise;
}

export function listChineseVoices() {
  const voices = voicesCache.length ? voicesCache : readVoices();
  return voices.filter(isChineseVoice).map((voice) => ({
    id: voice.voiceURI || voice.name,
    name: voice.name,
    lang: voice.lang,
    local: Boolean(voice.localService),
  }));
}

function pickByPattern(voices, pattern, gender) {
  for (const voice of voices) {
    if (!pattern.test(voice.name || "")) continue;
    if (gender === "female" && MALE_HINTS.test(voice.name || "")) continue;
    if (gender === "male" && FEMALE_HINTS.test(voice.name || "")) continue;
    return voice;
  }
  return null;
}

/** 按存储音色键挑选真实 voice；找不到时返回 null，由调用方降级到系统默认。 */
export function resolveVoice(profileKey = "female_warm") {
  const voices = voicesCache.length ? voicesCache : readVoices();
  if (!voices.length) return null;
  const cacheKey = `${profileKey}:${voices.map((item) => item.name).join("|")}`;
  if (resolvedCache.has(cacheKey)) return resolvedCache.get(cacheKey);

  const profile = VOICE_PROFILES[profileKey] || VOICE_PROFILES.female_warm;
  const chinese = voices.filter(isChineseVoice);
  const english = voices.filter((voice) =>
    String((voice && voice.lang) || "").toLowerCase().startsWith("en")
  );
  const pool =
    profile.lang === "en"
      ? (english.length ? english : voices)
      : (chinese.length ? chinese : voices);
  // 优先在「自然/在线」音色里选，避开系统自带的机械老音色。
  const natural = pool.filter((voice) => /natural|online/i.test(voice.name || ""));
  const groups = natural.length ? [natural, pool] : [pool];
  let matched = null;
  for (const group of groups) {
    for (const pattern of profile.patterns) {
      matched = pickByPattern(group, pattern, profile.gender);
      if (matched) break;
    }
    if (matched) break;
  }
  if (!matched) {
    // 白名单未命中：优先在线/自然音色，再按性别提示挑，最后取第一个。
    matched = pool.find((voice) => /natural|online/i.test(voice.name || "")) || null;
    if (!matched) {
      matched = pool.find((voice) =>
        profile.gender === "female" ? FEMALE_HINTS.test(voice.name || "") : MALE_HINTS.test(voice.name || "")
      ) || null;
    }
    if (!matched) matched = pool[0] || null;
  }
  resolvedCache.set(cacheKey, matched);
  return matched;
}

export function profileRate(profileKey, override) {
  if (override !== undefined && override !== null && Number.isFinite(Number(override))) {
    return Number(override);
  }
  const profile = VOICE_PROFILES[profileKey] || VOICE_PROFILES.female_warm;
  return profile.rate;
}

/** 去掉 Markdown、emoji、URL，并把常见符号改写成适合朗读的口语。 */
export function cleanSpeechText(text) {
  let value = String(text || "");
  if (!value) return "";
  value = value.replace(/```[\s\S]*?```/g, " ");
  value = value.replace(/!\[[^\]]*\]\([^)]*\)/g, " ");
  value = value.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
  value = value.replace(/https?:\/\/\S+/gi, " ");
  value = value.replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/gu, " ");
  value = value.replace(/[*_`#>|]+/g, " ");
  value = value.replace(/[ \t\u3000]+/g, " ");
  value = value.replace(/\r\n?/g, "\n");
  // 符号口语化：保持语义，不做内容改写。
  value = value.replace(/(\d)\s*[-~—–至]\s*(\d)/g, "$1到$2");
  value = value.replace(/\s*[~～]\s*/g, "到");
  value = value.replace(/\s*→\s*/g, "到");
  value = value.replace(/\s*←\s*/g, "从");
  value = value.replace(/\s*&\s*/g, "和");
  // 百分号按中文语序读作「百分之二十」，而不是「20百分之」。
  value = value.replace(/(\d+(?:\.\d+)?)\s*%/g, "百分之$1");
  // 只把中文字符之间的斜杠读成「或」，避免破坏日期 2024/5/1 与代码符号。
  value = value.replace(/([\u4e00-\u9fa5])\s*\/\s*(?=[\u4e00-\u9fa5])/g, "$1或");
  // 去掉成对括号，避免 TTS 在括号处产生奇怪停顿。
  value = value.replace(/[（(【\[「『]/g, " ");
  value = value.replace(/[）)】\]」』]/g, " ");
  return value.replace(/\s+/g, " ").trim();
}

/**
 * 按标点分句后「装包」成不超过 maxChars 的朗读块。
 *
 * 逐句分别合成会让每句重新起调、句间出现接缝，听感很生硬；
 * 因此短句要尽量合并到同一块里一次合成，只有超长句才按逗号/字数硬切。
 */
export function splitSpeechText(text, maxChars = 60) {
  const limit = Math.max(20, Number(maxChars) || 60);
  const value = String(text || "").trim();
  if (!value) return [];
  const sentences = value
    .replace(/([.!?])\s+/g, "$1\n")
    .split(/(?<=[。！？!?；;])/)
    .flatMap((item) => item.split("\n"))
    .map((item) => item.trim())
    .filter((item) => item && /[\u4e00-\u9fa5A-Za-z0-9]/.test(item));

  const chunks = [];
  let buffer = "";
  const flush = () => {
    const chunk = buffer.trim();
    if (chunk) chunks.push(chunk);
    buffer = "";
  };

  // 英文句子拼接时补回空格，中文直接相连。
  const join = (head, tail) => {
    if (!head) return tail;
    const needsSpace = /[A-Za-z0-9.!?]$/.test(head) && /^[A-Za-z0-9]/.test(tail);
    return head + (needsSpace ? " " : "") + tail;
  };

  for (const sentence of sentences) {
    if (join(buffer, sentence).length <= limit) {
      buffer = join(buffer, sentence);
      continue;
    }
    flush();
    if (sentence.length <= limit) {
      buffer = sentence;
      continue;
    }
    // 超长句优先在逗号/顿号处断开，避免把词组拦腰截断。
    let rest = sentence;
    while (rest.length > limit) {
      const window = rest.slice(0, limit);
      const cut = Math.max(
        window.lastIndexOf("，"),
        window.lastIndexOf(","),
        window.lastIndexOf("、"),
        window.lastIndexOf("："),
      );
      const end = cut >= limit * 0.5 ? cut + 1 : limit;
      chunks.push(rest.slice(0, end).trim());
      rest = rest.slice(end).trim();
    }
    buffer = join("", rest);
  }
  flush();
  return chunks;
}

/**
 * 用浏览器音色播报文本。返回 { cancel } 句柄；cancel 后不再触发后续分句。
 * 调用方仍需负责 token/打断状态，这里只保证分句队列可停止。
 */
export function speakWithBrowser(text, options = {}) {
  const session = { cancelled: false };
  if (!speechSupported) {
    if (typeof options.onEnd === "function") options.onEnd();
    return session;
  }
  const chunks = splitSpeechText(cleanSpeechText(text), options.maxChars || 60);
  if (!chunks.length) {
    if (typeof options.onEnd === "function") options.onEnd();
    return session;
  }

  const voice = options.voice || resolveVoice(options.profileKey) || null;
  const rate = Math.min(2, Math.max(0.5, profileRate(options.profileKey, options.rate)));
  const profile = VOICE_PROFILES[options.profileKey] || VOICE_PROFILES.female_warm;
  const lang = options.lang || (profile.lang === "en" ? "en-US" : "zh-CN");
  const gapMs = Number.isFinite(options.gapMs) ? options.gapMs : 80;
  let index = 0;

  const next = () => {
    if (session.cancelled) return;
    if (index >= chunks.length) {
      if (typeof options.onEnd === "function") options.onEnd();
      return;
    }
    const utterance = new SpeechSynthesisUtterance(chunks[index]);
    index += 1;
    utterance.lang = lang;
    utterance.rate = rate;
    utterance.pitch = 1;
    if (voice) utterance.voice = voice;
    utterance.onend = () => setTimeout(next, gapMs);
    utterance.onerror = (event) => {
      if (event && (event.error === "interrupted" || event.error === "canceled")) return;
      if (typeof options.onError === "function") options.onError(event);
      setTimeout(next, gapMs);
    };
    try {
      window.speechSynthesis.speak(utterance);
    } catch (error) {
      if (typeof options.onError === "function") options.onError(error);
    }
  };
  next();

  return {
    cancel() {
      session.cancelled = true;
      try {
        if (speechSupported) window.speechSynthesis.cancel();
      } catch (_error) {
        // 忽略
      }
    },
  };
}

export function stopBrowserSpeech() {
  if (!speechSupported) return;
  try {
    window.speechSynthesis.cancel();
  } catch (_error) {
    // 忽略
  }
}
