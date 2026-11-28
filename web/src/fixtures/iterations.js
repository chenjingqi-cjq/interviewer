/**
 * 迭代日志固定数据：前端 fixtures，不发起任何网络请求。
 * 结构：{ date, title, changes[], metrics_before, metrics_after, source }
 * - title 为触发本次迭代的反馈摘要
 * - changes 为实际改动
 * - metrics_before / metrics_after 用于展示指标变化
 */
export const iterations = [
  {
    date: "2026-11-27",
    title: "用户反馈报告里的改进建议太笼统，看不到具体该改哪里",
    changes: [
      "改进建议新增「引用你的原话」证据块",
      "无可定位证据时改为弱化文案，不编造引文",
      "PDF 与分享页首屏固定雷达图 + 3 条关键建议 + 7 天训练计划",
    ],
    metrics_before: { completion_rate: 71.0, avg_score: 68.2, satisfaction: 4.1 },
    metrics_after: { completion_rate: 73.5, avg_score: 70.4, satisfaction: 4.4 },
    source: "用户反馈",
  },
  {
    date: "2026-11-20",
    title: "非 IT 行业的参考答案仍在串用 IT 术语，用户觉得不专业",
    changes: [
      "按 tech / engineering / business / service / creative / public 六个行业族提供参考答案",
      "it 与 aquatic 保留原有专属文案",
      "参考答案区标注「通用行业框架，非标准答案」",
    ],
    metrics_before: { position_relevance: 82.0, satisfaction: 3.9, duplicate_rate: 12.0 },
    metrics_after: { position_relevance: 93.5, satisfaction: 4.3, duplicate_rate: 8.5 },
    source: "用户反馈",
  },
  {
    date: "2026-11-14",
    title: "完整面试要 20 分钟，新用户经常看不到价值就流失",
    changes: [
      "首页主按钮改为「3 分钟体验」，使用 3 题 / 10 分钟 / 文字作答",
      "极速体验报告首屏只保留六维评分与最多 3 条改进建议",
      "补充「去完整面试」入口，承接转化",
    ],
    metrics_before: { completion_rate: 58.0, avg_score: 66.0, satisfaction: 4.0 },
    metrics_after: { completion_rate: 79.0, avg_score: 67.1, satisfaction: 4.2 },
    source: "运营观察",
  },
  {
    date: "2026-11-08",
    title: "题目质量参差，个别题目与本岗位无关且评分偏高",
    changes: [
      "新增题目级反馈：不相关 / 评分偏高 / 评分偏低",
      "后台按题目聚合标记，支持按标记数排序并一键下架",
      "建立固定题库与固定答案的质量基准集，支持一键生成评测报告",
    ],
    metrics_before: { position_relevance: 78.0, duplicate_rate: 15.0, report_p95_ms: 9200 },
    metrics_after: { position_relevance: 90.0, duplicate_rate: 9.0, report_p95_ms: 7600 },
    source: "质量评测",
  },
  {
    date: "2026-11-02",
    title: "报告里看不到行业覆盖与真实样例，用户对产品信任感不足",
    changes: [
      "新增行业覆盖公共页：4 个实时数字 + 行业 × 题型热力图",
      "新增免登录样例报告页，1 次点击即可看到完整报告形态",
      "新增反馈墙与迭代日志，公开反馈闭环",
    ],
    metrics_before: { retry_7d_rate: 18.0, satisfaction: 3.8, finish_rate: 64.0 },
    metrics_after: { retry_7d_rate: 26.0, satisfaction: 4.1, finish_rate: 70.0 },
    source: "用户反馈",
  },
];

export default iterations;
