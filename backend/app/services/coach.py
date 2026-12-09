"""报告增强：岗位匹配、知识点掌握、参考答案与 STAR 示例、面试对比。

全部基于规则与题库信息生成，不依赖外部模型，保证离线可用、结果稳定。
"""

from __future__ import annotations

import re

from ..services.resume_parser import match_skills

CATEGORY_LABELS = {
    "self_intro": "自我介绍",
    "project": "项目经历",
    "technical": "技术基础",
    "design": "场景设计",
    "collab": "协作沟通",
    "problem_solving": "问题解决",
    "motivation": "动机与规划",
}

EN_CATEGORY_LABELS = {
    "self_intro": "Introduction",
    "project": "Project experience",
    "technical": "Technical fundamentals",
    "design": "Scenario design",
    "collab": "Collaboration",
    "problem_solving": "Problem solving",
    "motivation": "Motivation & planning",
}

# 英文面试的通用参考答案：不绑定具体行业，保证报告整段为英文。
_EN_REFERENCE_POINTS = {
    "self_intro": [
        "Open with a one-line positioning statement, e.g. “3 years in backend development, focused on high-concurrency read/write paths.”",
        "Pick the most relevant experience and state your scope and measurable results.",
        "Explain why this role matters to you and connect your goals to its responsibilities.",
    ],
    "project": [
        "Tell the project as background—goal—approach—result, and lead with the outcome.",
        "Make your personal actions explicit; distinguish your contribution from the team's.",
        "Add quantified metrics (latency, QPS, cost, defect rate) and what you learned.",
    ],
    "technical": [
        "Define the concept and when it applies, then explain the core principle and key parameters.",
        "Add a real example with your selection rationale and boundary conditions.",
        "Describe pitfalls and optimizations to show depth rather than memorization.",
    ],
    "design": [
        "Confirm scope first: data volume, concurrency, consistency requirements and cost constraints.",
        "Present a layered design (access, service, storage, cache) and explain the trade-offs.",
        "Add capacity estimates, degradation fallbacks and monitoring.",
    ],
    "collab": [
        "Use STAR to describe a real disagreement: facts and the goal first, then your communication actions.",
        "Explain how you aligned priorities and risks without blaming others.",
        "End with the agreed outcome and verifiable results.",
    ],
    "problem_solving": [
        "Structure the answer as symptom—hypothesis—validation—fix—retrospective.",
        "Explain how you narrowed the scope and ruled out hypotheses using metrics or logs.",
        "Add mitigation steps and the mechanism you improved afterward.",
    ],
    "motivation": [
        "Focus on the role and team rather than salary or complaints about a previous employer.",
        "Give 2–3 concrete reasons for fit and a verifiable preparation action.",
        "Describe your three-year growth path and how it aligns with the role.",
    ],
}

_EN_STAR_TEMPLATES = {
    "situation": "In a project related to “{topic}”, the team was in a {scene} phase and had to deliver under time pressure.",
    "task": "I owned {task}, with the goal of keeping {metric} within an acceptable range while maintaining stability.",
    "action": "I located the bottleneck first, compared {option_a} and {option_b}, chose a solution that could be validated gradually, added monitoring and rollback plans, and rolled it out in phases.",
    "result": "Ultimately {metric} improved from {baseline} to {target}, and the approach became a team standard after the retrospective.",
}

# 行业族：把各 domain 收敛到 6 个族，参考答案按族复用（未知 domain 回退 it）。
_DOMAIN_FAMILY = {
    # IT / 互联网
    "it": "it",
    "internet": "it",
    "software": "it",
    "technology": "it",
    "computer": "it",
    "web": "it",
    "ai": "it",
    # 水产 / 水生医学
    "aquatic": "aquatic",
    "aquaculture": "aquatic",
    "fishery": "aquatic",
    # 制造与工程
    "engineering": "engineering",
    "manufacturing": "engineering",
    "industrial": "engineering",
    "semiconductor": "engineering",
    "new_energy": "engineering",
    "energy_chem": "engineering",
    "petrochemical": "engineering",
    "aerospace": "engineering",
    "automotive": "engineering",
    "maritime": "engineering",
    "textile": "engineering",
    "home_decoration": "engineering",
    "consumer_electronics": "engineering",
    "telecom": "engineering",
    # 生命健康与民生
    "medical": "medical",
    "healthcare": "medical",
    "mom_baby": "medical",
    "food_beverage": "medical",
    "agriculture": "medical",
    "sports_fitness": "medical",
    # 专业服务
    "legal": "legal",
    "law": "legal",
    "consulting": "legal",
    "finance": "legal",
    # 服务业
    "service": "service",
    "retail": "service",
    "logistics": "service",
    "hospitality": "service",
    "education": "service",
    "gaming": "service",
    "media": "service",
    "real_estate": "service",
}

# 参考答案要点：按岗位方向与题目类别给出可复用的作答骨架。
_REFERENCE_POINTS = {
    "it": {
        "self_intro": [
            "先用一句话给出定位，例如「3 年后端开发经验，主攻高并发读写链路」。",
            "挑 1 段与岗位最相关的经历，说明职责边界与量化结果。",
            "最后说明选择该岗位的原因，并把个人目标与岗位职责对齐。",
        ],
        "project": [
            "按「背景—目标—方案—结果」四段讲清项目，先给结论再展开。",
            "明确你的个人动作，用「我负责 / 我主导」区分团队成果。",
            "补充量化指标（QPS、耗时、成本、缺陷率）与复盘结论。",
        ],
        "technical": [
            "先给定义与适用场景，再说明核心原理与关键参数。",
            "补充一个你真实落地的例子，说明选型理由与边界条件。",
            "最后说明踩坑与优化过程，体现深度而非背诵。",
        ],
        "design": [
            "先确认需求边界：数据量、并发量、一致性要求与成本约束。",
            "给出分层设计（接入、服务、存储、缓存）并说明取舍。",
            "补充容量评估、降级兜底与监控方案。",
        ],
        "collab": [
            "用 STAR 描述一次真实分歧，先说事实与目标，再说你的沟通动作。",
            "明确你如何对齐优先级与风险，避免评价他人。",
            "给出最终共识与可验证的结果。",
        ],
        "problem_solving": [
            "按「现象—假设—验证—修复—复盘」组织回答，体现排查顺序。",
            "说明你如何缩小范围与排除假设，引用具体指标或日志。",
            "补充止损动作与后续机制改进。",
        ],
        "motivation": [
            "说明动机时聚焦岗位与团队，避免只谈薪资或前公司问题。",
            "用 2–3 个具体理由说明匹配度，并给出可验证的准备动作。",
            "补充 3 年内的能力路径，与岗位成长空间对齐。",
        ],
    },
    "aquatic": {
        "self_intro": [
            "先给专业定位，例如「水产养殖学背景，主攻水生动物疾病诊断」。",
            "挑 1 段最相关的一线经历，说明你独立完成的诊断或防控动作。",
            "用成活率、发病率下降等指标说明结果，再说明求职动机。",
        ],
        "project": [
            "按「养殖背景—问题—处置—结果」讲清过程，说明你的角色。",
            "明确采样、检测、用药或管理动作的先后顺序。",
            "补充量化结果（成活率、发病率、药残合格率）与复盘。",
        ],
        "technical": [
            "先给结论与判定依据，避免只描述现象。",
            "按操作流程展开：采样、检测、判读、质量控制。",
            "补充易错点与生物安全注意事项。",
        ],
        "design": [
            "先明确养殖品种、规模与目标，再给分区和流程设计。",
            "覆盖人流、物流、水流与种苗四条线的控制点。",
            "补充监测指标、预警阈值与应急处置。",
        ],
        "collab": [
            "用 STAR 描述一次与养殖户或监管部门的分歧，说明事实与风险。",
            "强调你如何用检测证据沟通，并守住合规底线。",
            "给出最终共识与后续跟进结果。",
        ],
        "problem_solving": [
            "按「现场观察—水质检测—病原送检—用药史」顺序排查。",
            "说明你如何区分原发病原与继发感染。",
            "补充止损措施与避免复发的机制。",
        ],
        "motivation": [
            "说明选择水生动物医学方向的真实原因与实践经历。",
            "结合岗位职责说明你的能力对应点与差距认知。",
            "补充长期规划，体现对一线工作的接受度。",
        ],
    },
    "engineering": {
        "self_intro": [
            "先给出专业定位，例如「5 年工艺整合经验，主攻良率提升与量产导入」。",
            "挑 1 段与岗位最相关的项目，说明你负责的工序、设备与验收口径。",
            "用良率、产能、准交率等指标说明结果，再说明选择该方向的动机。",
        ],
        "project": [
            "按「背景—目标—方案—验收」讲清项目，先给结论再展开工艺细节。",
            "明确你主导的工序或模块（如晶圆流片、面料打样与大货排产），区分个人与团队贡献。",
            "补充量化结果（良率、缺陷率、产能、交付周期）与复盘，并说明如何稳定到量产。",
        ],
        "technical": [
            "先讲原理与适用工况，再落到工艺参数、设备能力与材料特性，例如储能的 SOC / SOH 窗口与热管理。",
            "用一个真实案例说明关键控制点，例如船舶核对焊接工艺与轴系对中，半导体用 SPC、DOE 与 PDK 版本验证。",
            "补充失效模式与边界条件，体现对工艺窗口和验收标准的理解。",
        ],
        "design": [
            "先确认需求边界：设计产能、工况条件、规范约束（如船级社规范、管系与压载要求、并网与光伏接入标准）与成本。",
            "给出分模块方案（工艺路线、设备选型、检测与工装、热管理），并说明取舍理由。",
            "补充风险冗余、验收标准与试制 / 试航验证计划。",
        ],
        "collab": [
            "用 STAR 描述一次与设备、供应商或船东 / 业主的分歧，先讲事实与数据。",
            "说明你如何用试验结果、图纸或规范对齐目标，避免评价他人。",
            "给出最终共识、变更记录与可验证的落地结果。",
        ],
        "problem_solving": [
            "按「现象—假设—验证—纠偏—固化」组织回答，体现排查顺序。",
            "说明你如何用缺陷分布、工艺参数与批次对比缩小范围，例如船舶查轴系与螺旋桨对中，半导体查刻蚀与薄膜工序。",
            "补充止损动作与防再发机制，如加严检验或更新作业规范。",
        ],
        "motivation": [
            "说明动机时聚焦工艺 / 产品与产线，避免只谈薪资或前公司问题。",
            "用 2–3 个具体理由说明匹配度，并给出可验证的准备动作。",
            "补充 3 年内的专业成长路径，与岗位的技术纵深对齐。",
        ],
    },
    "medical": {
        "self_intro": [
            "先给出专业定位，例如「临床医学背景，主攻慢病管理与随访体系」。",
            "挑 1 段最相关的服务或研发经历，说明你的职责与协作对象。",
            "用诊疗质量、依从性、合格率等指标说明结果，再说明求职动机。",
        ],
        "project": [
            "按「人群 / 场景—问题—干预—评估」讲清过程，先给结论再展开依据。",
            "明确你负责的评估、干预或质量控制环节，区分个人与团队贡献。",
            "补充量化结果（有效率、依从性、合格率、复购率）与随访复盘。",
        ],
        "technical": [
            "先给结论与判断依据，再说明适用人群、禁忌与操作规范。",
            "按「评估—干预—观察—调整」展开，说明关键指标与判读标准。",
            "补充风险防范、安全标准与伦理合规注意事项。",
        ],
        "design": [
            "先明确服务对象、场景与目标（如门诊、母婴、食品产线或田间）。",
            "给出分层方案（评估、干预、随访与质量控点），并说明取舍。",
            "补充监测指标、预警阈值与应急处置。",
        ],
        "collab": [
            "用 STAR 描述一次与医生、家长、农户或供应商的分歧，先讲事实与风险。",
            "说明你如何用评估数据与规范沟通，守住安全与合规底线。",
            "给出最终共识与后续跟进结果。",
        ],
        "problem_solving": [
            "按「现象—评估—归因—干预—随访」组织回答，体现处置顺序。",
            "说明你如何用检测、问诊或田间数据区分主因与伴随因素。",
            "补充止损措施与防复发机制，形成可执行的随访计划。",
        ],
        "motivation": [
            "说明选择该方向的真实原因与实践经历，避免只谈稳定或薪资。",
            "结合岗位职责说明能力对应点与差距认知。",
            "补充长期规划，体现对一线服务与安全底线的认同。",
        ],
    },
    "legal": {
        "self_intro": [
            "先给出专业定位，例如「6 年商事诉讼与企业合规经验，主攻合同争议与风险控制」。",
            "挑 1 个最相关的案例，说明你的角色、服务对象与交付成果。",
            "用办案结果、风险收敛或降本幅度等指标说明价值，再说明求职动机。",
        ],
        "project": [
            "按「背景—争议焦点 / 客户诉求—方案—结果」讲清项目，先给结论再展开依据。",
            "明确你主导的环节（法律检索、证据梳理、尽调、组织诊断或估值建模），区分个人与团队贡献。",
            "补充量化结果（胜诉率、追回金额、风险敞口、降本比例与财务分析结论）与复盘。",
        ],
        "technical": [
            "先给结论与适用规则，再说明商业模式、构成要件与例外情形。",
            "按「事实—依据—推理—结论」展开，引用法条、判例或行业基准。",
            "补充风险提示与合规边界，体现对尺度与责任边界的把握。",
        ],
        "design": [
            "先确认目标与约束：客户诉求、时间窗口、监管要求与成本上限。",
            "给出结构化方案（如 MECE 框架、风控框架、转型路线图或诉讼策略），并说明关键取舍。",
            "补充风险清单、备选路径与落地里程碑。",
        ],
        "collab": [
            "用 STAR 描述一次与业务、客户或监管方的分歧，先讲事实与依据。",
            "说明你如何用数据、条款或判例对齐认知，避免评价他人。",
            "给出最终共识、书面记录与可验证的落地结果。",
        ],
        "problem_solving": [
            "按「事实梳理—争点归纳—依据检索—方案验证」组织回答。",
            "说明你如何补强证据链或验证假设，区分事实、推断与意见。",
            "补充止损安排、合规整改与防再发机制。",
        ],
        "motivation": [
            "说明动机时聚焦专业方向与客户价值，避免只谈薪资或前公司问题。",
            "用 2–3 个具体理由说明匹配度，并给出可验证的准备动作。",
            "补充 3 年内的专业成长路径，与团队的业务纵深对齐。",
        ],
    },
    "service": {
        "self_intro": [
            "先给出一句话定位，例如「7 年门店运营经验，主攻客流转化与复购提升」。",
            "挑 1 段最相关的经营或服务经历，说明你的职责边界与团队规模。",
            "用 GMV、转化率、复购或履约时效等指标说明结果，再说明求职动机。",
        ],
        "project": [
            "按「业务背景—目标—动作—结果」讲清项目，先给结论再展开过程。",
            "明确你主导的环节（选品陈列、分拣拣货、教案与错题设计、活动策划），区分个人与团队贡献。",
            "补充量化结果（销售额、客单价、毛利、库存周转、履约时效、续报率）与复盘。",
        ],
        "technical": [
            "先给结论与适用场景，再说明关键指标口径与影响因素。",
            "用一个真实案例说明你如何拆解指标，例如零售看 GMV=UV×转化率×客单价，教育看学情与知识点，游戏看付费率与伤害公式。",
            "补充异常识别与调整动作，体现对业务本质的理解。",
        ],
        "design": [
            "先确认目标客群、服务场景与约束（预算、人力、时效）。",
            "给出客户旅程或运营链路的分层设计（引流、促销、转化、履约、复购），并说明取舍。",
            "补充指标看板（入住率、平均房价、ADR、OCC）、预警阈值与超订应急预案。",
        ],
        "collab": [
            "用 STAR 描述一次与采购、供应链或渠道方的分歧，先讲事实与数据。",
            "说明你如何用经营数据对齐目标与优先级，避免评价他人。",
            "给出最终共识与可验证的结果。",
        ],
        "problem_solving": [
            "按「现象—拆指标—定位环节—调整—复盘」组织回答。",
            "说明你如何用漏斗、埋点、测评与分渠道数据缩小范围。",
            "补充止损动作与机制沉淀，如 SOP、客房排班、客诉处理或渠道话术更新。",
        ],
        "motivation": [
            "说明动机时聚焦业务与用户价值，避免只谈薪资或前公司问题。",
            "用 2–3 个具体理由说明匹配度，并给出可验证的准备动作。",
            "补充 3 年内的成长路径，与岗位的业务纵深对齐。",
        ],
    },
}

_STAR_TEMPLATES = {
    "it": {
        "situation": "在「{topic}」相关项目中，业务正处于{scene}阶段，团队需要在有限时间内交付。",
        "task": "我负责{task}，目标是把{metric}控制在可接受范围内，并保证线上稳定。",
        "action": "我先定位瓶颈，再对比{option_a}与{option_b}，选择可灰度验证的方案，"
        "补齐监控与回滚预案后分阶段上线。",
        "result": "最终{metric}从{baseline}改善到{target}，并在复盘中将该方案沉淀为团队规范。",
    },
    "aquatic": {
        "situation": "在「{topic}」相关工作中，养殖场出现{scene}，需要尽快控制损失。",
        "task": "我负责{task}，目标是查清病因并把死亡率和传播风险降下来。",
        "action": "我先做现场观察与水质快检，再采样送检，结合{option_a}与{option_b}给出处置方案，"
        "同步落实隔离、消毒与用药规范。",
        "result": "最终{metric}得到控制，{baseline}改善到{target}，并把处置流程固化为场区制度。",
    },
    "engineering": {
        "situation": "在「{topic}」相关工作中，产线正处于{scene}阶段，需要在有限周期内达成质量与交付目标。",
        "task": "我负责{task}，目标是把{metric}控制在验收标准内，并保证过程稳定可复制。",
        "action": "我先复核图纸与工艺参数，再对比{option_a}与{option_b}，小批试制验证后固化作业规范，"
        "同步做设备点检与风险预案。",
        "result": "最终{metric}从{baseline}改善到{target}，并把该方案沉淀为工艺文件与验收标准。",
    },
    "medical": {
        "situation": "在「{topic}」相关工作中，服务对象出现{scene}，需要尽快评估并控制风险。",
        "task": "我负责{task}，目标是明确问题成因并把安全与效果指标稳住。",
        "action": "我先做评估与信息核对，再结合{option_a}与{option_b}制定干预方案，"
        "同步落实告知、随访与质量控制。",
        "result": "最终{metric}从{baseline}改善到{target}，并把干预流程固化为随访与质量记录。",
    },
    "legal": {
        "situation": "在「{topic}」相关项目中，客户正处于{scene}阶段，需要在有限时间内给出可执行方案。",
        "task": "我负责{task}，目标是厘清事实与风险边界，并保证方案可落地。",
        "action": "我先做事实梳理与法律检索，再对比{option_a}与{option_b}，输出风险提示与备选路径，"
        "并与相关方书面确认。",
        "result": "最终{metric}从{baseline}改善到{target}，并把该方案沉淀为模板与合规指引。",
    },
    "service": {
        "situation": "在「{topic}」相关业务中，团队正处于{scene}阶段，需要在有限资源内达成经营目标。",
        "task": "我负责{task}，目标是把{metric}提升到目标区间，并保证客户体验稳定。",
        "action": "我先拆解指标与客户旅程，再对比{option_a}与{option_b}，选择小范围验证后推广，"
        "并配套排班与应急预案。",
        "result": "最终{metric}从{baseline}改善到{target}，并把该做法沉淀为 SOP 与复盘模板。",
    },
}

_SCENES = {
    "it": ["需求快速迭代", "线上流量增长", "系统重构", "故障排查"],
    "aquatic": ["病害暴发", "水质异常", "苗种进场", "极端天气"],
    "engineering": ["新产线导入", "工艺异常", "量产爬坡", "客户验收"],
    "medical": ["门诊量增长", "质量检查", "季节性疾病高发", "用户投诉"],
    "legal": ["监管检查", "重大交易", "争议升级", "制度落地"],
    "service": ["大促活动", "旺季客流", "门店调改", "口碑波动"],
}
_METRICS = {
    "it": ["接口 P99 耗时", "系统可用性", "缺陷率", "部署耗时"],
    "aquatic": ["死亡率", "发病率", "成活率", "药残合格率"],
    "engineering": ["良率", "产能达成率", "验收合格率", "交付周期"],
    "medical": ["有效率", "依从性", "合格率", "随访完成率"],
    "legal": ["胜诉率", "风险敞口", "降本比例", "交付准时率"],
    "service": ["GMV", "转化率", "履约时效", "复购率"],
}


def _is_en(language: str | None) -> bool:
    return str(language or "zh").lower() in {"en", "en-us", "bilingual", "en_zh"}


def score_level(score: int, language: str = "zh") -> str:
    if _is_en(language):
        if score >= 85:
            return "Proficient"
        if score >= 70:
            return "Solid"
        if score >= 60:
            return "Basic"
        return "Needs work"
    if score >= 85:
        return "熟练"
    if score >= 70:
        return "掌握"
    if score >= 60:
        return "基本掌握"
    return "待加强"


# 成长五级阶梯：等级分 = 最近 3 场加权平均，越近权重越高。
GROWTH_LEVELS = [
    {"code": "L1", "name": "起步", "min": 0},
    {"code": "L2", "name": "基础", "min": 60},
    {"code": "L3", "name": "进阶", "min": 70},
    {"code": "L4", "name": "熟练", "min": 80},
    {"code": "L5", "name": "精通", "min": 90},
]
GROWTH_WEIGHTS = (0.5, 0.3, 0.2)
GROWTH_GATE_THRESHOLD = 60


def _growth_level_of(score: int) -> dict:
    current = GROWTH_LEVELS[0]
    for item in GROWTH_LEVELS:
        if score >= item["min"]:
            current = item
        else:
            break
    return current


def compute_growth_level(
    timeline: list[dict], dimension_labels: dict | None = None
) -> dict | None:
    """按最近最多 3 场总分计算五级成长梯度，不写库、不改表。

    timeline 按时间正序传入；返回当前等级、晋级进度、逐场等级历史与维度短板。
    """
    if not timeline:
        return None

    recent = list(reversed(timeline[-3:]))  # 最新在前
    weights = GROWTH_WEIGHTS[: len(recent)]
    weight_total = sum(weights) or 1
    level_score = round(
        sum(float(item.get("total_score") or 0) * weight for item, weight in zip(recent, weights))
        / weight_total
    )
    level_score = max(0, min(100, int(level_score)))
    current = _growth_level_of(level_score)
    index = GROWTH_LEVELS.index(current)
    next_level = GROWTH_LEVELS[index + 1] if index + 1 < len(GROWTH_LEVELS) else None
    if next_level:
        span = max(1, next_level["min"] - current["min"])
        progress = round((level_score - current["min"]) / span * 100)
        progress = max(0, min(100, progress))
        next_payload = {
            "code": next_level["code"],
            "name": next_level["name"],
            "target": next_level["min"],
            "gap": max(0, next_level["min"] - level_score),
            "progress": progress,
        }
    else:
        next_payload = None

    history = []
    previous_code = None
    for item in timeline:
        score = int(item.get("total_score") or 0)
        level = _growth_level_of(score)
        history.append(
            {
                "interview_id": item.get("interview_id"),
                "created_at": item.get("created_at"),
                "total_score": score,
                "code": level["code"],
                "name": level["name"],
                "promoted": bool(previous_code and previous_code != level["code"]),
            }
        )
        previous_code = level["code"]

    labels = dimension_labels or {}
    latest_dimensions = (timeline[-1].get("dimension_scores") or {}) if timeline else {}
    gates = []
    for key, value in latest_dimensions.items():
        try:
            score = int(value)
        except (TypeError, ValueError):
            continue
        if score < GROWTH_GATE_THRESHOLD:
            gates.append(
                {
                    "key": key,
                    "label": labels.get(key, key),
                    "score": score,
                    "threshold": GROWTH_GATE_THRESHOLD,
                    "passed": False,
                }
            )
    gates.sort(key=lambda item: item["score"])

    return {
        "code": current["code"],
        "name": current["name"],
        "score": level_score,
        "provisional": len(timeline) < 3,
        "basis": "最近3场加权平均" if len(timeline) >= 3 else "场次不足，按已有场次加权",
        "next": next_payload,
        "history": history,
        "dimension_gates": gates,
    }


def build_job_match(
    parsed: dict,
    jd_text: str,
    dimension_scores: dict | None = None,
    language: str = "zh",
) -> dict:
    """岗位匹配度与能力差距：以 JD 技能覆盖为主，说明计算口径。"""
    english = _is_en(language)
    resume_skills = list(parsed.get("skills") or [])
    jd_skills = match_skills(jd_text or "")
    resume_set = {item.lower() for item in resume_skills}
    if jd_skills:
        matched = [item for item in jd_skills if item.lower() in resume_set]
        missing = [item for item in jd_skills if item.lower() not in resume_set]
        score = round(100 * len(matched) / len(jd_skills))
        basis = (
            "Calculated from the coverage of JD skills against resume skill tags"
            if english
            else "按 JD 中识别的技能项与简历技能标签的覆盖率计算"
        )
    else:
        matched = resume_skills[:6]
        missing = []
        score = 70 if resume_skills else 55
        basis = (
            "No JD skills found; estimated from resume skill completeness"
            if english
            else "未填写 JD 技能项，按简历技能完整度估算"
        )

    coverage = [
        {"skill": item, "status": "matched"} for item in matched
    ] + [{"skill": item, "status": "missing"} for item in missing]

    gaps = []
    for item in missing[:6]:
        gaps.append(
            {
                "skill": item,
                "suggestion": (
                    f"Add a project or focused practice covering “{item}”, starting with high-frequency fundamentals."
                    if english
                    else f"补充「{item}」相关的项目案例或专项练习，先覆盖高频基础题。"
                ),
            }
        )
    weak_dimensions = []
    for key, value in (dimension_scores or {}).items():
        if value < 65:
            weak_dimensions.append({"dimension": key, "score": value})
            gaps.append(
                {
                    "skill": None,
                    "dimension": key,
                    "suggestion": (
                        f"This dimension scored {value}; practice 2–3 similar questions in focused practice first."
                        if english
                        else f"该维度得分 {value}，建议先在专项练习中补齐 2–3 道同类题。"
                    ),
                }
            )

    return {
        "score": max(0, min(100, int(score))),
        "basis": basis,
        "jd_skills": jd_skills,
        "resume_skills": resume_skills,
        "matched": matched,
        "missing": missing,
        "coverage": coverage,
        "gaps": gaps,
        "weak_dimensions": weak_dimensions,
    }


def build_knowledge_points(questions: list[dict], language: str = "zh") -> list[dict]:
    """按题目技能标签聚合掌握度；无标签时回退到题目类别。"""
    english = _is_en(language)
    buckets: dict[str, list[int]] = {}
    for question in questions:
        if question.get("answer_score") is None:
            continue
        scores = [int(question["answer_score"])]
        if question.get("follow_up_score") is not None:
            scores.append(int(question["follow_up_score"]))
        if question.get("follow_up2_score") is not None:
            scores.append(int(question["follow_up2_score"]))
        tags = list(question.get("skill_tags") or [])
        if not tags:
            tags = [
                (EN_CATEGORY_LABELS if english else CATEGORY_LABELS).get(
                    question.get("category"), "Overall ability" if english else "综合能力"
                )
            ]
        for tag in tags:
            buckets.setdefault(tag, []).extend(scores)

    points = []
    for name, scores in buckets.items():
        average = round(sum(scores) / len(scores))
        points.append(
            {
                "name": name,
                "score": average,
                "count": len(scores),
                "level": score_level(average, language),
            }
        )
    points.sort(key=lambda item: (item["score"], -item["count"], item["name"]))
    return points


def resolve_family(domain: str) -> str:
    """把岗位 domain 收敛到 6 个行业族；未知方向回退 it。"""
    return _DOMAIN_FAMILY.get(str(domain or "").strip().lower(), "it")


def build_reference(question: dict, domain: str = "it", language: str = "zh") -> dict:
    """参考答案 + STAR 示例，明确标注 AI 生成仅供参考。"""
    family = resolve_family(domain)
    category = question.get("category") or "project"
    english = _is_en(language)
    tags = [str(item) for item in (question.get("skill_tags") or []) if str(item).strip()]
    if english:
        points = list(_EN_REFERENCE_POINTS.get(category, _EN_REFERENCE_POINTS["project"]))
        topic = ", ".join(tags[:4]) if tags else EN_CATEGORY_LABELS.get(category, "the role")
        if tags:
            points.append(
                f"Name the key concepts explicitly: {', '.join(tags)}, and connect them to the role and your experience."
            )
        star = {
            key: template.format(
                topic=topic,
                scene="rapid iteration",
                task=f"the key part of “{topic}”",
                metric="quality and delivery efficiency",
                baseline="the current baseline",
                target="the target",
                option_a="option A",
                option_b="option B",
            )
            for key, template in _EN_STAR_TEMPLATES.items()
        }
        star["topic"] = topic
        return {
            "points": points,
            "star": star,
            "disclaimer": "AI generated for practice only; rewrite with your real experience.",
        }

    points = list(_REFERENCE_POINTS[family].get(
        category, _REFERENCE_POINTS[family]["project"]
    ))
    topic = "、".join(tags[:4]) if tags else CATEGORY_LABELS.get(category, "岗位能力")
    if tags:
        # 参考答案必须回扣题目考察的技能，而不是只给通用 STAR 骨架。
        points.append(
            f"回答时主动点出关键概念：{'、'.join(tags)}，并说明它们与岗位职责、你做过的事情之间的关系。"
        )
    options = _SCENES[family]
    metrics = _METRICS[family]
    star = {
        key: template.format(
            topic=topic,
            scene=options[index % len(options)],
            task=f"「{topic}」的关键环节",
            metric=metrics[index % len(metrics)],
            baseline="当前基线",
            target="目标值",
            option_a="方案 A",
            option_b="方案 B",
        )
        for index, (key, template) in enumerate(_STAR_TEMPLATES[family].items())
    }
    star["topic"] = topic
    return {
        "points": list(points),
        "star": star,
        "disclaimer": "AI 生成，仅供参考，请结合真实经历改写。",
    }


def build_extra(
    parsed: dict,
    jd_text: str,
    questions: list[dict],
    dimension_scores: dict | None = None,
    language: str = "zh",
) -> dict:
    job_match = build_job_match(parsed, jd_text, dimension_scores, language)
    knowledge = build_knowledge_points(questions, language)
    return {"job_match": job_match, "knowledge_points": knowledge}


_QUANT_CLAIM_RE = re.compile(r"(提升|优化|降低|减少|完成|负责|主导|实现|增长|改善|解决|节省|压缩)")
_DIGIT_RE = re.compile(r"[\d％%百千万亿]")
_STRUCTURE_WORDS = ("首先", "其次", "最后", "第一", "第二", "第三")
_EVIDENCE_LIMIT = 80


def _answer_sentences(answer: str) -> list[str]:
    """按句读切分作答原文，保留换行语义，过滤空白片段。"""
    parts = re.split(r"(?<=[。！？!?；;])|\n+", answer or "")
    return [part.strip() for part in parts if part and part.strip()]


def _clip_evidence(text: str, limit: int = _EVIDENCE_LIMIT) -> str:
    """截取证据片段：超限省略号收尾，保证 ≤80 字。"""
    snippet = re.sub(r"\s+", " ", (text or "").strip())
    if len(snippet) <= limit:
        return snippet
    return snippet[: limit - 1].rstrip() + "…"


def _locate_improvement_evidence(improvement: str, answer: str) -> str | None:
    """按触发规则在作答原文中定位佐证片段；无法定位时返回 None。"""
    text = (answer or "").strip()
    if not text or not improvement:
        return None
    sentences = _answer_sentences(text)
    if not sentences:
        return None

    if "篇幅偏短" in improvement:
        # 篇幅问题以完整作答为证。
        return _clip_evidence(text)
    if "量化" in improvement or "数据" in improvement or "明确角色" in improvement:
        # 找到一处无量词支撑的成效/职责表述作为佐证。
        for sentence in sentences:
            if _QUANT_CLAIM_RE.search(sentence) and not _DIGIT_RE.search(sentence):
                return _clip_evidence(sentence)
        if not any(_DIGIT_RE.search(sentence) for sentence in sentences):
            return _clip_evidence(max(sentences, key=len))
        return None
    if "条理" in improvement or "首先" in improvement:
        # 找最长且缺少结构词的句子，体现层次不清。
        flat = [
            sentence
            for sentence in sentences
            if len(sentence) >= 30
            and not any(word in sentence for word in _STRUCTURE_WORDS)
        ]
        if flat:
            return _clip_evidence(max(flat, key=len))
        return None
    if "关联不足" in improvement or "回应问题核心" in improvement:
        # 首句体现作答切入点，作为偏题佐证。
        return _clip_evidence(sentences[0])
    if "展开不足" in improvement or "补充实现细节" in improvement:
        # 取全文最充实的一句，仍显单薄时作为佐证。
        return _clip_evidence(max(sentences, key=len))
    if "补充一个完整案例" in improvement:
        return _clip_evidence(text)
    return None


def attach_improvement_evidence(
    improvements: list[str], answer: str, duration_ms: int | None = None
) -> list[dict]:
    """为每条改进建议生成证据片段对象：{"text", "evidence", "time_ms"}。

    仅引用作答原文中的真实句子；time_ms 按原话在全文中的位置与录像时长估算，
    用于报告里“跳到视频时间点”，不宣称逐字级对齐。
    """
    items = []
    text_answer = answer or ""
    for tip in improvements or []:
        text = str(tip).strip()
        if not text:
            continue
        evidence = _locate_improvement_evidence(text, text_answer)
        time_ms = None
        if evidence and duration_ms and text_answer:
            index = text_answer.find(evidence)
            if index >= 0:
                time_ms = max(
                    0,
                    min(int(duration_ms), int(duration_ms * index / len(text_answer))),
                )
        items.append({"text": text, "evidence": evidence, "time_ms": time_ms})
    return items


def compare_snapshots(left: dict, right: dict) -> dict:
    """对比两次面试：总分、六维与薄弱知识点差异。"""
    left_dims = left.get("dimension_scores") or {}
    right_dims = right.get("dimension_scores") or {}
    keys = sorted(set(left_dims) | set(right_dims))
    dimension_rows = []
    for key in keys:
        left_value = int(left_dims.get(key) or 0)
        right_value = int(right_dims.get(key) or 0)
        dimension_rows.append(
            {
                "key": key,
                "name": left.get("dimension_labels", {}).get(key)
                or right.get("dimension_labels", {}).get(key)
                or key,
                "left": left_value,
                "right": right_value,
                "delta": right_value - left_value,
            }
        )
    dimension_rows.sort(key=lambda item: -abs(item["delta"]))

    left_points = {
        item["name"]: int(item.get("score") or 0)
        for item in (left.get("knowledge_points") or [])
    }
    right_points = {
        item["name"]: int(item.get("score") or 0)
        for item in (right.get("knowledge_points") or [])
    }
    knowledge_rows = []
    for name in sorted(set(left_points) | set(right_points)):
        left_value = left_points.get(name)
        right_value = right_points.get(name)
        knowledge_rows.append(
            {
                "name": name,
                "left": left_value,
                "right": right_value,
                "delta": (right_value or 0) - (left_value or 0),
            }
        )
    knowledge_rows.sort(key=lambda item: item["delta"])

    return {
        "dimensions": dimension_rows,
        "knowledge": knowledge_rows,
        "total_delta": int(right.get("total_score") or 0) - int(left.get("total_score") or 0),
    }
