"""大规模扩充题库（岗位感知 + 多模板去重）。

依赖 supplement_all.py 中的行业上下文（DOMAIN_META / ctx_for / TEMPLATES）。

设计要点（避免同质化 / 避免重复膨胀，参考历史经验）：
  1. 题目按「真实岗位」轮换生成：从 positions 表读取每个行业下的真实岗位与技能，
     用岗位标题 / 岗位技能替换 {role}/{s1}..{s4}，同行业内题目天然差异化。
  2. 模板池 = supplement_all.TEMPLATES + TEMPLATES3，共 12 套/题型（self_intro 15 套），
     每套措辞、切入角度不同，再叠加岗位轮换，组合数远超目标题量。
  3. 生成 (template_idx, position_idx) 组合，lcm 远大于目标题量；插入前按
     (domain, text) 去重，命中已有题目则换岗位重试，仍重复才加后缀。
  4. 幂等：按当前已存在题量算差额补齐，重复运行不会翻倍；新题打 source='expand3'。

用法：
  python expand_question_bank.py --target 25                  # 全行业每题型补到 25 道
  python expand_question_bank.py --target 50 --domain it      # 只扩 it 行业到 50 道/题型
  python expand_question_bank.py --target 25 --dry-run        # 演练
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from json import loads

import pymysql

from supplement_all import DB_CONFIG, DOMAIN_META, TEMPLATES, TYPES, ctx_for, domain_skills

# 每个行业额外上下文：交付物、常见挑战、协作对象
DOMAIN_EXTRA = {
    "it": ("高并发在线服务", "需求频繁变更", "产品经理"),
    "industrial": ("产线自动化系统", "设备老化与停机", "生产主管"),
    "aquatic": ("养殖生产方案", "病害与水质波动", "养殖基地负责人"),
    "telecom": ("网络优化方案", "覆盖与容量矛盾", "网络规划师"),
    "consulting": ("战略咨询报告", "客户需求模糊", "行业专家"),
    "gaming": ("游戏版本玩法", "上线节点与质量冲突", "策划与美术"),
    "hospitality": ("旺季运营保障方案", "客流波动大", "前厅主管"),
    "media": ("整合传播方案", "效果难以归因", "品牌方"),
    "petrochemical": ("装置工艺优化方案", "安全与效率平衡", "装置班长"),
    "real_estate": ("项目开发运营方案", "政策与市场不确定性", "投资经理"),
    "aerospace": ("系统研制验证报告", "性能与适航约束", "试飞工程师"),
    "agriculture": ("农技推广方案", "农户接受度低", "合作社负责人"),
    "consumer_electronics": ("硬件新品上市方案", "上市周期紧", "结构工程师"),
    "education": ("课程产品方案", "学习效果难量化", "主讲教师"),
    "finance": ("产品与风控方案", "收益与风险平衡", "风控经理"),
    "food_beverage": ("新品研发方案", "口味标准化难", "生产主管"),
    "healthcare": ("医疗服务方案", "合规要求严格", "临床专家"),
    "home_decoration": ("家装交付方案", "现场不可控因素多", "施工队长"),
    "law": ("法律意见与方案", "事实不清证据不足", "业务负责人"),
    "logistics": ("仓配运营方案", "时效与成本冲突", "运输调度"),
    "maritime": ("建造与作业方案", "天气与工期约束", "船厂建造师"),
    "mom_baby": ("产品与内容方案", "安全标准高", "用户研究员"),
    "new_energy": ("系统集成方案", "并网与安全约束", "电网工程师"),
    "retail": ("经营运营方案", "线上线下融合难", "采购经理"),
    "semiconductor": ("芯片设计与验证方案", "良率与周期压力", "工艺工程师"),
    "sports_fitness": ("课程与场馆方案", "会员留存难", "教练主管"),
    "textile": ("产品开发方案", "潮流变化快", "供应商"),
    "automotive": ("整车开发方案", "验证周期长", "试验工程师"),
}

BATCH_SOURCE = "expand3"

# 9 套新增模板 × 7 题型：引入 {deliverable}/{challenge}/{peer}，措辞与已有不重复
TEMPLATES3 = {
    "technical": [
        ("你负责的{deliverable}在{scene}中出现性能问题，你会如何用{s1}定位并优化？",
         "先说定位手段，再给优化方向",
         "先用{tool}对{deliverable}做性能分析，判断瓶颈在{s1}还是{s2}环节；再针对性优化，以{metric}作为验收标准；优化后补充监控，防止问题复发。"),
        ("请说明{role}在交付{deliverable}时，如何兼顾{s1}的深度与{s2}的稳定性？",
         "讲清两者如何平衡",
         "{s1}决定{deliverable}的上限，{s2}决定它能否稳定运行；我会在方案阶段就把稳定性要求嵌入设计，用{tool}在关键环节设置检查点，避免后期返工。"),
        ("如果让你把一项新技术引入{scene}，你会如何验证它是否值得投入？",
         "用小成本验证大假设",
         "先明确新技术想解决的具体问题和对应指标；再选一个最小场景做 PoC，用{tool}量化收益与成本；只有当收益明显超过改造成本和{challenge}带来的风险时，才推动全面引入。"),
        ("请解释你在{scene}中是如何做技术选型的，主要考虑哪些因素？",
         "给出可复现的选型框架",
         "我会从是否满足{metric}、团队是否熟悉{s1}、生态与长期可维护性、以及应对{challenge}的能力四个维度评估；把候选方案打分对比，必要时做小范围试验再定。"),
        ("你会如何为{deliverable}建立一套可维护的技术规范？",
         "规范要可执行而非空文",
         "先梳理{deliverable}的关键链路，把{s1}、{s2}中的最佳实践固化为编码与评审规范；配套自动化检查与示例；定期复盘更新，让规范随{scene}演进而不是一成不变。"),
        ("在{challenge}的情况下，你如何保证{deliverable}的质量不下降？",
         "先保底线，再谈优化",
         "先明确质量底线指标和不可妥协项；在资源紧张时优先保障核心链路和{metric}，把非关键需求延期；同时与{stakeholder}对齐预期，避免用牺牲质量换短期进度。"),
        ("请说明{s1}和{s4}在{scene}中各自的边界，你如何避免越界设计？",
         "先划边界，再谈协作",
         "{s1}负责核心能力建设，{s4}负责保障与支撑；我会在方案里明确各自职责和接口，避免职责重叠导致推诿或重复建设，必要时通过{peer}评审确认边界。"),
        ("如果{peer}质疑你的技术方案，你会用什么方式回应？",
         "用事实和数据而非情绪",
         "我会先认真听对方的依据，判断是对{s1}的理解不同还是对风险的判断不同；然后用{tool}的数据和试点结果回应，必要时一起做验证，而不是各执一词。"),
        ("请描述你如何把一个复杂的{scene}技术问题拆解为可并行解决的子问题。",
         "拆解要可独立验证",
         "先按{s1}和{s2}的链路把问题分层，确保每个子问题有明确的输入输出和验证指标；再识别可并行的部分分配给不同人，自己负责集成与{metric}验收，避免只拆不合。"),
    ],
    "design": [
        ("请为{deliverable}设计一个评价模型，说明维度和权重如何确定。",
         "维度要对应目标，权重要可解释",
         "先把{metric}拆成结果、过程、体验三类维度；每类再细化到可量化指标；权重根据业务重要性和数据可得性确定，并通过{tool}在历史数据上回测校准，避免拍脑袋。"),
        ("如果出现{challenge}，你会如何调整{scene}的方案以保证{metric}？",
         "给预案，体现韧性",
         "我会在方案设计时就预设{challenge}这类极端情况，准备降级路径；一旦触发，优先保住核心{metric}，关停非关键功能，并同步{stakeholder}，确保整体可控。"),
        ("请设计{scene}的用户旅程，并指出关键体验断点。",
         "从用户视角走查",
         "我会按{stakeholder}从接触到完成的全流程画旅程图，标注每个触点的感受和可能卡点；重点识别导致{metric}流失的断点，逐个设计优化方案并用{tool}验证。"),
        ("你会如何为{deliverable}设计一套灰度上线与回滚机制？",
         "风险可控，可随时回退",
         "分阶段灰度：先内部、再小流量、再全量；每阶段用{metric}设置放行阈值；同时准备一键回滚方案和数据兜底，确保出现{challenge}时能在分钟级恢复。"),
        ("请给出{scene}方案的成本收益分析框架。",
         "成本与收益都要量化",
         "收益看{metric}的可量化提升和对{stakeholder}的价值；成本看人力、改造、运维和{challenge}带来的隐性成本；用投入产出比和回收期判断是否值得，并给出敏感性分析。"),
        ("如何设计{scene}的数据闭环，让每次迭代都有反馈？",
         "采集 → 分析 → 决策 → 验证",
         "先明确要跟踪的{metric}和过程指标；用{tool}埋点采集；定期分析形成假设；通过小试验验证后再推广；让每轮迭代都有数据反馈，而不是凭感觉。"),
        ("请设计一套{industry}场景下的权限与审计机制。",
         "最小权限 + 全程可追溯",
         "按角色和职责划分最小权限，关键操作留痕；定期审计权限与操作日志；对涉及{metric}和合规的高风险操作设置双人复核，满足{challenge}下的合规要求。"),
        ("如果{peer}和你对方案方向有不同判断，你如何做最终决策？",
         "先对齐目标，再用证据决策",
         "先确认双方是否在追求同一个{metric}；再把各自方案的依据和风险摆出来，用{tool}的小范围试验或历史数据做判断；若仍分歧，按决策机制升级，而不是拖延。"),
        ("请说明你如何把{metric}拆解成团队可执行的 OKR。",
         "拆解要可衡量、可归因",
         "先把{metric}拆成结果型目标，再往下拆到各角色能负责的关键结果；每个 KR 都要有明确口径和{tool}可验证；与{stakeholder}对齐后落地，并定期复盘进度。"),
    ],
    "problem_solving": [
        ("{deliverable}突然不可用，你的应急响应流程是什么？",
         "先恢复，再定位，再复盘",
         "先判断影响范围并启动应急预案，用兜底手段恢复{metric}；同时保留现场数据用{tool}定位根因；恢复后复盘并补监控与预案，避免再次发生。"),
        ("请说明你如何用{tool}复现一个难以复现的{scene}问题。",
         "缩小范围，控制变量",
         "先收集问题出现时的上下文，把可能的变量列出来；用{tool}逐步固定变量、改变单一条件，在受控环境中复现；一旦复现就加日志锁定根因，再修复验证。"),
        ("面对{challenge}，你如何判断是该修还是该重构？",
         "用成本与频率决策",
         "我会看问题出现的频率、对{metric}的影响、以及修复 vs 重构的成本和风险；偶发且影响小的修，高频且修不干净的重构；并给出过渡期方案，避免{stakeholder}等待。"),
        ("请描述一次你通过数据发现并解决了一个隐性问题的经历。",
         "突出数据驱动的洞察力",
         "当时{metric}表面正常，但我用{tool}看分群数据时发现某个环节有异常趋势；深入分析定位到{s2}配置问题；修复后{metric}进一步改善，也补上了监控盲区。"),
        ("{metric}达标但{stakeholder}仍不满意，你会如何深挖原因？",
         "回到用户真实体验",
         "我会先确认{metric}口径是否真的反映了{stakeholder}的诉求；再通过访谈和{tool}的行为数据分析真实体验断点；常见原因是指标只看了平均值，忽略了长尾用户的痛点。"),
        ("当多个系统同时报错时，你如何快速判断故障源头？",
         "先找公共依赖，再看时间相关性",
         "先看报错是否有公共依赖（如共享服务、网络、数据库）；再用{tool}对比各系统报错的时间先后和相关性，定位最早出问题的源头；优先修复源头，再处理连锁影响。"),
        ("请说明你如何建立{scene}的问题知识库，避免重复踩坑。",
         "结构化、可检索、可复用",
         "每个问题按现象、根因、解决方案、预防措施结构化记录，打上{s1}、{s2}标签；定期复盘归类共性问题，把解决方案沉淀为检查清单或自动化检查，让团队受益。"),
        ("如果修复一个问题会引入新的风险，你如何权衡？",
         "量化新旧风险再决策",
         "我会量化原问题的影响和修复后新风险的影响，分别评估概率与损失；若新风险可控且有预案则推进，否则寻找折中方案，并把风险如实同步{stakeholder}做决策。"),
        ("请讲一次你顶住压力、在截止前解决关键问题的经历。",
         "体现冷静和方法",
         "当时{scene}上线前出现影响{metric}的关键问题；我先稳住团队情绪，按影响排序逐一处理，用{tool}快速定位根因；最终在截止前修复并验证，事后也完善了测试覆盖。"),
    ],
    "collab": [
        ("你如何让{peer}从被动配合变成主动贡献？",
         "找到对方的利益相关点",
         "先理解{peer}关注的目标和痛点，把协作任务和对方的{metric}关联起来；给对方足够的信息和决策权，让其看到贡献的价值；及时认可反馈，逐步建立主动协作的习惯。"),
        ("在{challenge}的压力下，你如何保持团队协作不脱节？",
         "节奏与信息透明",
         "压力下更需要固定同步节奏，我会缩短同步周期、只同步关键信息；明确当前优先级，避免多头并进；用共享看板让信息透明，减少因信息差导致的协作断裂。"),
        ("请说明你如何做一次有效的跨部门同步会。",
         "目标明确，结论可执行",
         "会前明确议题和目标，只邀请相关人；会上聚焦{metric}进展和阻塞项，每个问题当场定负责人和截止时间；会后发纪要跟进，避免会议变成长而无效的汇报。"),
        ("当{stakeholder}的需求与一线执行现实冲突时，你如何调解？",
         "把冲突转化为选择题",
         "先分别理解双方的真实诉求和约束，找到共同目标；再把冲突转化为几个可选方案及各自代价，用{metric}和数据辅助判断；促成双方在共同目标下做取舍，而不是对立。"),
        ("你会如何向非技术背景的{stakeholder}解释{deliverable}的价值？",
         "用业务语言而非技术语言",
         "我会跳过{s1}的技术细节，直接讲{deliverable}对{metric}和{stakeholder}的具体价值，用对比和案例说明；必要时用{tool}的可视化数据让价值更直观，确保对方听懂。"),
        ("请描述一次你推动两个长期对立的团队达成合作的经历。",
         "先破冰，再找共同利益",
         "两个团队因历史原因对立；我先分别沟通找到各自顾虑，再组织一次只谈共同目标的对齐会，把合作拆解成低风险的小步试点；试点成功后信任建立，后续合作自然顺畅。"),
        ("在{scene}中，你如何让信息在团队内高效流转？",
         "统一渠道 + 结构化",
         "我会明确信息流转的固定渠道和格式，避免信息散落在多个群里；关键决策和{metric}数据用结构化方式同步；定期清理过时信息，降低团队的信息负担。"),
        ("如果合作方交付质量不达标，你会如何反馈而不激化矛盾？",
         "对事不对人，给改进路径",
         "我会先用{tool}的数据客观呈现问题，而不是指责；明确不达标的具体点和预期标准；和对方一起分析原因、给出改进建议和时间节点；关注解决问题，让对方感受到是协作而非批评。"),
        ("请说明你如何建立团队间的信任与默契。",
         "信任靠小事积累",
         "我会从按时交付、说到做到这些小事建立信用；主动分享信息和{metric}进展，不隐瞒问题；在{peer}遇到困难时主动支援；定期做非正式交流，让信任在日常中累积。"),
    ],
    "project": [
        ("请讲一个你同时推进多个{scene}项目的经历，如何分配精力？",
         "讲优先级与授权",
         "我按对{metric}的影响和紧急度给项目排序，把精力放在高价值且高风险的环节；对成熟项目授权给{peer}，自己只抓关键节点；用统一看板跟踪所有项目，避免顾此失彼。"),
        ("在{challenge}的约束下，你如何保证项目按期交付？",
         "范围裁剪 + 关键路径管理",
         "先识别关键路径上的任务，集中资源保障；对非关键需求做裁剪或分阶段交付；每日同步阻塞项及时化解；与{stakeholder}对齐范围预期，确保核心{metric}不受影响。"),
        ("请说明你如何做项目的成本与收益复盘。",
         "用数据量化投入产出",
         "复盘时把实际投入（人力、时间、资金）和预期对比，再看{metric}的实际收益；计算真实的投入产出比，找出超支或收益不及预期的环节，沉淀为下次估算的依据。"),
        ("如果项目中途关键成员离职，你如何保障交付不中断？",
         "知识沉淀 + 快速补位",
         "我平时就要求关键环节有文档和交接记录，降低单点依赖；成员离职时先做知识转移，再协调{peer}或重新分配任务；把风险同步{stakeholder}，必要时调整节点保障交付。"),
        ("请描述一次你把项目成果沉淀为团队资产的经历。",
         "从一次性交付到可复用",
         "项目交付后，我把{scene}中的方案、踩坑和{metric}数据整理成模板和案例库，在团队内分享培训；让后续类似项目能直接复用，减少重复摸索，提升整体效率。"),
        ("你会如何向{stakeholder}汇报项目进展，让对方放心？",
         "结果导向，风险前置",
         "汇报时先说{metric}进展和结论，再讲关键动作；主动暴露风险和应对方案，不等对方问；用{tool}的数据支撑判断，让{stakeholder}看到进展也看到你对风险的掌控。"),
        ("请说明你在{scene}项目中如何做风险量化与应对。",
         "风险要可衡量、有预案",
         "我会列出风险清单，按发生概率和对{metric}的影响打分排序；对高风险项制定预案并设置触发条件；定期更新风险状态，把风险管理融入日常而非只在评审时做。"),
        ("如果项目目标发生变化，你如何带领团队快速转向？",
         "先对齐，再行动",
         "我会先和团队对齐新目标的原因和预期，避免团队带着困惑执行；重新评估范围和资源，调整计划；把变化带来的影响如实同步{stakeholder}，并快速建立新的节奏。"),
        ("请讲一个你用最少资源达成最大效果的项目。",
         "体现取舍和杠杆",
         "资源有限时，我聚焦在影响{metric}最大的一个环节，把{s1}、{s2}集中投入；砍掉非关键需求，借助{tool}减少重复劳动；最终用较少资源取得了超预期的{metric}提升。"),
    ],
    "motivation": [
        ("你如何理解{role}岗位的长期价值，而非只是一份工作？",
         "讲清价值定位",
         "我认为{role}的长期价值在于用{s1}、{s2}持续为{deliverable}创造确定性，帮助{stakeholder}在{challenge}的环境下稳定达成{metric}；这种价值随经验积累而增值，不是简单重复劳动。"),
        ("在{challenge}普遍存在的行业里，你为什么仍然选择{industry}？",
         "看到挑战背后的机会",
         "{challenge}恰恰说明行业有未被解决的问题，也意味着有创造价值的空间；我愿意用{s1}、{s2}去解决这些问题，而不是回避；{industry}的长期趋势也让我看好这个方向。"),
        ("请说明你的职业价值观，以及它如何指导你做选择。",
         "价值观要落到行为",
         "我看重把事情做扎实、对结果负责、持续成长；遇到选择时，我会优先选能积累{s1}、{s2}能力并对{metric}有实际贡献的方向，而不是只看短期收益，这让我的职业路径更连贯。"),
        ("如果给你一次机会重新选择，你还会做{role}吗？为什么？",
         "体现笃定而非冲动",
         "我会，因为{role}能让我把{s1}、{s2}的优势发挥到{scene}中，看到对{metric}的实际影响；过程中虽然有{challenge}，但解决问题带来的成长和成就感是其他选择很难替代的。"),
        ("你如何在{deliverable}的日常工作中找到成就感？",
         "从具体影响中获得",
         "我的成就感来自看到{deliverable}稳定运行、{metric}改善，以及{stakeholder}的正向反馈；尤其是用{s1}、{s2}解决了{challenge}这类难题时，会觉得工作有实实在在的意义。"),
        ("请说明你对工作与生活平衡的看法，以及如何在{role}中实现。",
         "给出可持续的节奏",
         "我认为平衡不是平均分配时间，而是保持可持续的节奏；{role}在{challenge}时会有忙期，但我会通过优先级管理和{tool}提升效率，避免长期透支，保证长期产出稳定。"),
        ("你最希望从下一份{role}工作中获得什么？",
         "讲能力与平台诉求",
         "我希望获得更复杂的{scene}挑战和更有影响力的{metric}目标，让{s1}、{s2}能力上一个台阶；同时希望有专业度高的团队和{peer}，能在协作中互相促进成长。"),
        ("你如何看待{industry}行业的内卷现象，你的应对方式是什么？",
         "理性看待，主动突围",
         "内卷本质是同质化竞争；我的应对是在{s1}、{s2}上建立差异化深度，关注{metric}背后的真实问题而非表面忙碌，把精力放在创造增量价值上，而不是陷入无效内耗。"),
        ("请说明你理想中的团队氛围，以及你会如何营造它。",
         "讲清特征 + 个人行动",
         "我理想的团队是目标清晰、信息透明、互相补位；我会主动同步{metric}进展、分享信息，在{peer}需要时支援，对事不对人地讨论问题，用自己的行动带动氛围。"),
    ],
    "self_intro": [
        ("请用一个比喻形容你做{role}的工作风格，并解释。",
         "比喻要贴合，能落地",
         "如果用一个比喻，我像{scene}中的调校师：用{s1}把握方向，用{s2}精细打磨，在{challenge}的约束下把{deliverable}调到最优，最终让{metric}稳定达标。"),
        ("请介绍你的一个失败经历，以及它如何塑造了现在的你。",
         "坦诚，体现反思与成长",
         "我曾在{scene}中因前期对{challenge}估计不足，导致{metric}未达预期；那次让我养成了提前验证假设、做风险预案的习惯，之后的项目我都会用{tool}先小规模验证再推广，避免重蹈覆辙。"),
        ("如果让你写一份给三年后自己的信，你会写什么？",
         "体现目标与自我期待",
         "我会写：希望那时的你仍在{industry}深耕{s1}、{s2}，已经能独立主导复杂的{scene}，为{metric}创造更大价值；也希望你保持学习和好奇，没有变成只会重复的人。"),
        ("请介绍你最擅长解决的一类{scene}问题，并举一个例子。",
         "能力要具体，例子要真实",
         "我最擅长在{challenge}出现时快速定位并稳住局面；比如一次{deliverable}异常，我用{tool}迅速定位到{s2}环节，先恢复{metric}再根因修复，事后还补了监控，避免再发。"),
        ("你身边的同事通常会用哪三个词形容你？为什么？",
         "用事实佐证标签",
         "同事常形容我靠谱、爱琢磨、好沟通；靠谱是因为我对{metric}结果负责，答应的事一定跟进；爱琢磨是我喜欢用{s1}、{s2}把事情做精；好沟通是我习惯主动同步，和{peer}协作顺畅。"),
        ("请说明你在压力下的工作方式，并用一个例子佐证。",
         "讲方法而非空话",
         "压力下我会先稳住节奏：明确当前最重要的{metric}目标，把任务按优先级排序，逐项推进而非慌乱；比如{scene}上线前出问题时，我就是这样带领团队在截止前修复并交付的。"),
        ("请介绍一个你跨行业 / 跨领域迁移能力的经历。",
         "体现能力的可迁移性",
         "我曾把在{scene}中积累的{s1}方法迁移到一个相对陌生的{industry}子领域；我先快速补齐领域知识，再把可复用的方法论套用到新场景，最终用{tool}验证并达成{metric}。"),
        ("你如何持续学习{s1}，最近有什么新的收获？",
         "学习要可落地",
         "我坚持项目驱动学习：遇到{scene}中的新问题就深入研究{s1}的相关方法，用{tool}实践验证；最近在{challenge}场景下尝试了新的{s1}实践，让{metric}有了进一步提升。"),
        ("如果只能保留一项能力去做{role}，你会保留哪一项？为什么？",
         "选择要有说服力",
         "我会保留{s1}能力，因为它是{role}解决{scene}问题、达成{metric}的根基；其他如{s2}、沟通都可以在工作中逐步补强，但没有{s1}就无法独立交付{deliverable}的核心价值。"),
    ],
}

DIFFICULTY_CYCLE = ["mid", "basic", "mid", "hard", "mid", "basic", "mid", "hard", "mid", "hard"]


def build_template_pool() -> dict:
    """合并模板池（原始 TEMPLATES + 新增 TEMPLATES3）。

    每套模板措辞不同，再叠加「岗位轮换」让同行业题目天然差异化：
    12 套模板 × 16+ 个真实岗位 = 数百种组合，远超目标题量。
    """
    pool = {}
    for qtype in TYPES:
        pool[qtype] = list(TEMPLATES.get(qtype, [])) + list(TEMPLATES3.get(qtype, []))
    return pool


def ctx_for_position(domain: str, position: dict, skill_offset: int = 0) -> dict:
    """基于行业上下文 + 具体岗位生成替换变量。

    skill_offset 旋转技能槽（s1..s4 取 skills 的不同起点），让同一岗位在不同
    题目里用到不同技能，避免大量岗位首技能相同导致题干撞车。
    """
    base = ctx_for(domain)
    base["role"] = position["title"]
    skills = list(position.get("skills") or [])
    if not skills:
        skills = [base["s1"], base["s2"], base["s3"], base["s4"]]
    while len(skills) < 4:
        skills.append(skills[-1])
    if skill_offset:
        n = len(skills)
        skills = skills[skill_offset % n:] + skills[:skill_offset % n]
    base["s1"], base["s2"], base["s3"], base["s4"] = skills[0], skills[1], skills[2], skills[3]
    extra = DOMAIN_EXTRA.get(domain, (base["scene"], base["metric"], base["stakeholder"]))
    base["deliverable"], base["challenge"], base["peer"] = extra[0], extra[1], extra[2]
    return base


def load_positions(cur) -> dict:
    """读取每个行业的真实岗位列表。"""
    cur.execute(
        "SELECT domain, title, skills_json FROM positions WHERE status='active'"
    )
    positions = {}
    for row in cur.fetchall():
        domain = row["domain"]
        try:
            skills = loads(row["skills_json"]) if row["skills_json"] else []
        except (ValueError, TypeError):
            skills = []
        if not isinstance(skills, list):
            skills = []
        positions.setdefault(domain, []).append(
            {"title": row["title"], "skills": [str(s) for s in skills]}
        )
    # 兜底：没有岗位的行业用通用上下文
    for domain in DOMAIN_META:
        if domain not in positions or not positions[domain]:
            base = ctx_for(domain)
            positions[domain] = [
                {"title": base["role"], "skills": [base["s1"], base["s2"], base["s3"], base["s4"]]}
            ]
    return positions


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=int, default=25, help="每个行业每个题型的目标题量")
    parser.add_argument("--domain", type=str, default=None, help="只扩充指定行业，如 it；不指定则全行业")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    domains = [args.domain] if args.domain else list(DOMAIN_META)

    template_pool = build_template_pool()

    conn = pymysql.connect(**DB_CONFIG)
    conn.begin()
    try:
        with conn.cursor() as cur:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            sql = (
                "INSERT INTO question_bank_items "
                "(type, difficulty, text, hint, reference_answer, skill_tags_json, "
                "domain, status, source, version, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, 'approved', %s, 1, %s, %s)"
            )

            positions_by_domain = load_positions(cur)
            total = 0
            suffix_count = 0
            for domain in domains:
                positions = positions_by_domain.get(domain) or [
                    {"title": ctx_for(domain)["role"], "skills": [ctx_for(domain)["s1"], ctx_for(domain)["s2"], ctx_for(domain)["s3"], ctx_for(domain)["s4"]]}
                ]
                cur.execute(
                    "SELECT type, text FROM question_bank_items "
                    "WHERE domain=%s AND status='approved'",
                    (domain,),
                )
                rows = cur.fetchall()
                counts = {}
                texts = set()
                for row in rows:
                    counts[row["type"]] = counts.get(row["type"], 0) + 1
                    texts.add(row["text"])

                added = 0
                pos_count = len(positions)
                for qtype in TYPES:
                    need = args.target - counts.get(qtype, 0)
                    if need <= 0:
                        continue
                    templates = template_pool[qtype]
                    tpl_count = len(templates)
                    base_idx = counts.get(qtype, 0)
                    for i in range(need):
                        idx = base_idx + i
                        text_tpl, hint, answer_tpl = templates[idx % tpl_count]
                        # 模板若只用到行业常量（未引用岗位/技能），注入「作为{role}，」前缀，
                        # 否则同模板下所有岗位题干完全雷同，只能靠后缀区分
                        if not any(p in text_tpl for p in ("{role}", "{s1}", "{s2}", "{s3}", "{s4}")):
                            text_tpl = "作为{role}，" + text_tpl
                            answer_tpl = "作为{role}，" + answer_tpl
                        pos_idx = idx % pos_count
                        offset = idx
                        ctx = ctx_for_position(domain, positions[pos_idx], offset)
                        text = text_tpl.format(**ctx)
                        # 去重：命中已有题目则换岗位 + 旋转技能槽重试，最多 pos_count 次
                        tries = 0
                        while text in texts and tries < pos_count:
                            pos_idx = (pos_idx + 1) % pos_count
                            offset += 1
                            ctx = ctx_for_position(domain, positions[pos_idx], offset)
                            text = text_tpl.format(**ctx)
                            tries += 1
                        if text in texts:
                            # 仍撞车时用岗位视角做有意义区分，而非无意义数字
                            text = f"{text}（{ctx['role']}实战视角）"
                            suffix_count += 1
                        cur.execute(
                            sql,
                            (
                                qtype,
                                DIFFICULTY_CYCLE[idx % len(DIFFICULTY_CYCLE)],
                                text,
                                hint,
                                answer_tpl.format(**ctx),
                                json.dumps(domain_skills(domain), ensure_ascii=False),
                                domain,
                                BATCH_SOURCE,
                                now,
                                now,
                            ),
                        )
                        texts.add(text)
                        added += 1
                total += added
                print(f"  {domain:24s} +{added}  (岗位数 {pos_count})")

            print(f"\n共新增 {total} 道（其中靠后缀区分 {suffix_count} 道，目标为 0）")
            if args.dry_run:
                conn.rollback()
                print("[DRY-RUN] 已回滚")
            else:
                conn.commit()
                print("[OK] 已提交")

            cur.execute("SELECT COUNT(*) AS q FROM question_bank_items WHERE status='approved'")
            print(f"题库总数：{cur.fetchone()['q']}")
    except Exception as exc:
        conn.rollback()
        print(f"[ERROR] 已回滚: {exc}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
