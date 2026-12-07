/**
 * 面试官人设：音色、语速、开场/转场/追问/结束话术绑定在一起。
 * 只改声音不改行为会显得“换皮”，因此人设同时影响播报语速与口语化脚本。
 */

export const PERSONAS = {
  warm_hr: {
    key: "warm_hr",
    label: "温和 HR",
    voice: "female_warm",
    rate: 0.98,
    description: "先肯定再追问，适合通用岗位与校招。",
    opening: "你好，我是今天的面试官。我们大概聊二十分钟，你放松一点，按真实经历回答就好。",
    transition: "好，我们看下一个问题。",
    followUp: "我想再确认一个细节。",
    closing: "今天的面试就到这里，感谢你的时间。",
  },
  tech_lead: {
    key: "tech_lead",
    label: "技术主管",
    voice: "male_calm",
    rate: 0.95,
    description: "直接问细节，重点追问个人负责的部分。",
    opening: "你好，我是技术负责人。接下来会重点聊你的项目细节和技术取舍。",
    transition: "好，下一个问题。",
    followUp: "这里我想再往下问一层。",
    closing: "今天先聊到这里，后续有结果会通知你。",
  },
  stress: {
    key: "stress",
    label: "压力面试官",
    voice: "male_energetic",
    rate: 1.08,
    description: "语速偏快、连续追问，适合压力模式练习。",
    opening: "我们时间有限，直接开始。请用一分钟说明你最能代表自己能力的一个项目。",
    transition: "下一个问题，请直接说结论。",
    followUp: "先别展开，直接回答我问的这一点。",
    closing: "时间到，先到这里。",
  },
  global: {
    key: "global",
    label: "外企面试官（英文）",
    voice: "female_en",
    rate: 1.0,
    description: "英文提问与追问，适合外企与留学场景。",
    opening: "Hi, I'm your interviewer today. We'll talk about your experience in English.",
    transition: "Let's move on to the next question.",
    followUp: "Let me dig into one detail.",
    closing: "That's all for today. Thank you.",
    lang: "en",
  },
};

export const PERSONA_OPTIONS = Object.values(PERSONAS).map((item) => ({
  value: item.key,
  label: item.label,
  description: item.description,
}));

export function personaOf(key) {
  return PERSONAS[key] || PERSONAS.warm_hr;
}
