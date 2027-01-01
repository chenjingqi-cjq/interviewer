"""静态面试题库与抽题策略（按岗位方向 domain 隔离题库）。"""

from __future__ import annotations

import random
import re

from ..db import db_session, loads
from ..services.resume_parser import match_skills

# 静态题库，覆盖 7 个类别；Phase 1 抽题只使用 basic / mid。
# domain = "it" 为 IT 类题库，domain = "aquatic" 为水生医学类题库。
QUESTIONS = [
    # self_intro
    {"id": 1, "category": "self_intro", "dimension": "motivation", "difficulty": "basic",
     "text": "请用 3 分钟介绍你自己，并说明你为什么适合这个岗位。",
     "hint": "建议覆盖：当前定位、相关经验、与岗位的匹配点", "skill_tags": [],
     "domain": "it"},
    {"id": 2, "category": "self_intro", "dimension": "motivation", "difficulty": "basic",
     "text": "请简要介绍你的职业经历，重点说明与本岗位最相关的一段经历。",
     "hint": "建议覆盖：时间线、核心职责、可迁移能力", "skill_tags": [],
     "domain": "it"},
    {"id": 3, "category": "self_intro", "dimension": "motivation", "difficulty": "mid",
     "text": "用一句话概括你的核心优势，并举一个具体例子证明。",
     "hint": "建议覆盖：优势结论、对应案例、结果与反馈", "skill_tags": [],
     "domain": "it"},
    {"id": 4, "category": "self_intro", "dimension": "motivation", "difficulty": "mid",
     "text": "你如何理解这个岗位的核心职责？你认为自己最匹配的点是什么？",
     "hint": "建议覆盖：岗位职责拆解、能力对应、差距认知", "skill_tags": [],
     "domain": "it"},

    # project
    {"id": 5, "category": "project", "dimension": "project_depth", "difficulty": "basic",
     "text": "请挑选你最有代表性的一个项目，说明项目背景、你的角色和最终成果。",
     "hint": "建议覆盖：业务背景、个人职责、量化结果", "skill_tags": [],
     "domain": "it"},
    {"id": 6, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "请说明你在{project}中负责的部分，以及遇到的最大技术难点和解决方式。",
     "hint": "建议覆盖：职责边界、难点定位、方案与结果", "skill_tags": ["微服务", "高并发"],
     "domain": "it"},
    {"id": 7, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "请描述一个你主导或深度参与的项目，说明你的具体贡献和可量化结果。",
     "hint": "建议覆盖：主导动作、协作方式、数据结果", "skill_tags": [],
     "domain": "it"},
    {"id": 8, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "你在项目中进行过哪些技术选型？为什么选择当前方案，放弃了哪些替代方案？",
     "hint": "建议覆盖：候选方案、取舍标准、验证结果", "skill_tags": [],
     "domain": "it"},
    {"id": 9, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "项目上线后出现过什么问题？你是如何定位和处理的？",
     "hint": "建议覆盖：故障现象、排查路径、修复与复盘", "skill_tags": [],
     "domain": "it"},
    {"id": 10, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "如果重新做一次你最有代表性的项目，你会在架构或流程上做哪些改进？",
     "hint": "建议覆盖：现状不足、改进方案、预期收益", "skill_tags": [],
     "domain": "it"},
    {"id": 11, "category": "project", "dimension": "project_depth", "difficulty": "basic",
     "text": "请说明你在项目中如何与产品、测试或其他团队协作，推进需求落地。",
     "hint": "建议覆盖：协作角色、沟通机制、落地结果", "skill_tags": ["团队协作"],
     "domain": "it"},
    {"id": 12, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "你负责的项目中，如何保证代码质量和交付稳定性？",
     "hint": "建议覆盖：评审、测试、监控、发布策略", "skill_tags": [],
     "domain": "it"},

    # technical
    {"id": 13, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请说明你最常用的一种编程语言，以及它在实际项目中的典型应用场景。",
     "hint": "建议覆盖：语言特性、使用场景、熟练程度", "skill_tags": [],
     "domain": "it"},
    {"id": 14, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "谈谈你对 RESTful API 设计规范的理解，并举例说明你会如何设计一个资源接口。",
     "hint": "建议覆盖：资源命名、状态码、版本与幂等", "skill_tags": ["RESTful"],
     "domain": "it"},
    {"id": 15, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "数据库索引的原理是什么？什么情况下索引会失效？",
     "hint": "建议覆盖：B+ 树、最左前缀、回表与失效场景",
     "skill_tags": ["MySQL", "PostgreSQL", "SQL"], "domain": "it"},
    {"id": 16, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请说明 Redis 的常用数据结构及各自适用场景。",
     "hint": "建议覆盖：String/Hash/List/Set/ZSet、持久化", "skill_tags": ["Redis"],
     "domain": "it"},
    {"id": 17, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "你如何理解消息队列的作用？使用 Kafka 时如何保证消息不丢失？",
     "hint": "建议覆盖：解耦削峰、分区副本、ack 与重试",
     "skill_tags": ["Kafka", "RabbitMQ", "RocketMQ"], "domain": "it"},
    {"id": 18, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请解释 HTTP 与 HTTPS 的区别，以及一次 HTTPS 请求的完整过程。",
     "hint": "建议覆盖：加密、证书、握手、完整性校验",
     "skill_tags": ["HTTP", "HTTPS", "TCP/IP"], "domain": "it"},
    {"id": 19, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "在高并发场景下，你会从哪些层面做性能优化？",
     "hint": "建议覆盖：缓存、异步、数据库、水平扩展、压测",
     "skill_tags": ["高并发", "分布式"], "domain": "it"},
    {"id": 20, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请说明你对容器化与 Kubernetes 的理解，以及一次完整部署的流程。",
     "hint": "建议覆盖：镜像、编排、发布、回滚与监控",
     "skill_tags": ["Docker", "Kubernetes"], "domain": "it"},

    # design
    {"id": 21, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "设计一个短链接服务，请说明核心表结构、生成算法和扩展性考虑。",
     "hint": "建议覆盖：发号/哈希、存储、缓存、防冲突",
     "skill_tags": ["Redis", "MySQL"], "domain": "it"},
    {"id": 22, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "如果让你设计一个高并发的秒杀系统，你会如何拆分和限流？",
     "hint": "建议覆盖：分层限流、库存一致性、异步下单",
     "skill_tags": ["高并发", "Redis", "Kafka"], "domain": "it"},
    {"id": 23, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "设计一个简单的任务调度系统，支持失败重试和任务优先级，请说明关键设计。",
     "hint": "建议覆盖：任务模型、调度策略、重试与幂等", "skill_tags": [],
     "domain": "it"},
    {"id": 24, "category": "design", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请设计一个用户注册登录系统，说明鉴权方案与安全风险防护。",
     "hint": "建议覆盖：会话/Token、密码存储、限流与防重放",
     "skill_tags": ["JWT", "OAuth"], "domain": "it"},
    {"id": 25, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "为一个日均百万请求的接口设计缓存方案，说明缓存穿透、击穿、雪崩的应对。",
     "hint": "建议覆盖：缓存粒度、空值/布隆、过期策略、降级",
     "skill_tags": ["Redis", "高并发"], "domain": "it"},
    {"id": 26, "category": "design", "dimension": "technical_depth", "difficulty": "hard",
     "text": "如果让你在三个月内将系统可用性从 99% 提升到 99.99%，你会怎么做？",
     "hint": "建议覆盖：SLO、单点消除、容量评估、演练",
     "skill_tags": ["分布式"], "domain": "it"},
    {"id": 27, "category": "design", "dimension": "technical_depth", "difficulty": "hard",
     "text": "请设计一个支持千万级用户的社交 feed 系统，说明存储、推送和缓存方案。",
     "hint": "建议覆盖：读写扩散、存储选型、热点与降级",
     "skill_tags": ["Redis", "Kafka", "分布式"], "domain": "it"},

    # collab
    {"id": 28, "category": "collab", "dimension": "communication", "difficulty": "basic",
     "text": "请举例说明你与同事产生意见分歧时的处理方式。",
     "hint": "建议覆盖：分歧背景、沟通方式、最终共识",
     "skill_tags": ["沟通协调", "团队协作"], "domain": "it"},
    {"id": 29, "category": "collab", "dimension": "communication", "difficulty": "mid",
     "text": "当项目排期紧张、资源不足时，你如何协调各方推进？",
     "hint": "建议覆盖：优先级、资源取舍、风险同步",
     "skill_tags": ["项目管理"], "domain": "it"},
    {"id": 30, "category": "collab", "dimension": "communication", "difficulty": "basic",
     "text": "你如何看待代码评审中的批评意见？请举一个具体例子。",
     "hint": "建议覆盖：开放心态、具体案例、改进结果",
     "skill_tags": ["团队协作"], "domain": "it"},
    {"id": 31, "category": "collab", "dimension": "communication", "difficulty": "basic",
     "text": "如果需要你向非技术人员解释一个复杂技术方案，你会怎么做？",
     "hint": "建议覆盖：类比、结论先行、确认理解",
     "skill_tags": ["沟通能力"], "domain": "it"},
    {"id": 32, "category": "collab", "dimension": "communication", "difficulty": "mid",
     "text": "团队中有人长期拖慢进度，你会如何处理？",
     "hint": "建议覆盖：事实沟通、原因分析、机制改进",
     "skill_tags": ["跨部门协作", "领导力"], "domain": "it"},

    # problem_solving
    {"id": 33, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "线上接口突然大量超时，你会按什么顺序排查？",
     "hint": "建议覆盖：监控指标、链路分段、日志与复现",
     "skill_tags": ["微服务"], "domain": "it"},
    {"id": 34, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "发现数据库 CPU 持续飙高，你会如何定位问题？",
     "hint": "建议覆盖：慢查询、连接数、锁等待、索引",
     "skill_tags": ["MySQL", "SQL"], "domain": "it"},
    {"id": 35, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "一个需求在测试环境正常、生产环境偶发失败，你会如何排查？",
     "hint": "建议覆盖：环境差异、数据差异、日志追踪、灰度验证", "skill_tags": [],
     "domain": "it"},
    {"id": 36, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "basic",
     "text": "请描述一次你解决过的最复杂的问题，说明你的排查思路和最终方案。",
     "hint": "建议覆盖：问题现象、假设验证、方案与复盘",
     "skill_tags": ["解决问题"], "domain": "it"},
    {"id": 37, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "如果线上出现数据不一致，你会如何修复并避免再次发生？",
     "hint": "建议覆盖：止损、对账、补偿、幂等与监控",
     "skill_tags": ["分布式"], "domain": "it"},

    # motivation
    {"id": 38, "category": "motivation", "dimension": "motivation", "difficulty": "basic",
     "text": "你为什么考虑离开上一份工作？选择新机会时最看重什么？",
     "hint": "建议覆盖：真实原因、职业诉求、正向表达", "skill_tags": [],
     "domain": "it"},
    {"id": 39, "category": "motivation", "dimension": "motivation", "difficulty": "basic",
     "text": "你未来 3–5 年的职业规划是什么？",
     "hint": "建议覆盖：短期目标、能力路径、与岗位的衔接", "skill_tags": [],
     "domain": "it"},
    {"id": 40, "category": "motivation", "dimension": "motivation", "difficulty": "basic",
     "text": "你如何保持技术学习？最近在学习什么？",
     "hint": "建议覆盖：学习方式、近期主题、实践产出",
     "skill_tags": ["学习能力"], "domain": "it"},
    {"id": 41, "category": "motivation", "dimension": "motivation", "difficulty": "mid",
     "text": "如果同时拿到多个 offer，你会如何做选择？",
     "hint": "建议覆盖：评估维度、长期价值、决策依据", "skill_tags": [],
     "domain": "it"},

    # ================= 水生医学类（domain = aquatic），id 从 101 起 =================
    # self_intro
    {"id": 101, "category": "self_intro", "dimension": "motivation", "difficulty": "basic",
     "text": "请用 3 分钟介绍你自己，并说明你为什么适合水生动物医学相关岗位。",
     "hint": "建议覆盖：专业背景、一线经验、与岗位的匹配点", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 102, "category": "self_intro", "dimension": "motivation", "difficulty": "basic",
     "text": "请简要介绍你的学习与从业经历，重点说明与水产养殖或水生动物疾病防控最相关的一段。",
     "hint": "建议覆盖：时间线、核心职责、可迁移经验", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 103, "category": "self_intro", "dimension": "motivation", "difficulty": "mid",
     "text": "用一句话概括你在水生动物疾病诊断方面的核心优势，并举一个具体病例说明。",
     "hint": "建议覆盖：优势结论、病例背景、处置结果", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 104, "category": "self_intro", "dimension": "motivation", "difficulty": "mid",
     "text": "你如何理解本岗位的核心职责？在养殖管理、疾病防控与检验检疫中，你最有把握的是哪一块？",
     "hint": "建议覆盖：职责拆解、能力对应、差距认知", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 105, "category": "self_intro", "dimension": "motivation", "difficulty": "basic",
     "text": "请介绍你熟悉的养殖品种，以及你在这些品种的日常管理中最常关注哪些指标。",
     "hint": "建议覆盖：品种特性、日常巡塘、关键水质指标", "skill_tags": [],
     "domain": "aquatic"},

    # project
    {"id": 106, "category": "project", "dimension": "project_depth", "difficulty": "basic",
     "text": "请挑选你最有代表性的一个养殖或病害防控项目，说明背景、你的角色和最终结果。",
     "hint": "建议覆盖：养殖背景、个人职责、成活率等结果", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 107, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "请说明你在{project}中负责的部分，以及遇到的最大困难（如病害暴发、水质恶化）和解决方式。",
     "hint": "建议覆盖：职责边界、问题定位、处置措施与结果", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 108, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "请描述一个你主导或深度参与的水产相关工作，说明你的具体贡献和可量化结果（如成活率、发病率下降比例）。",
     "hint": "建议覆盖：主导动作、协作方式、量化结果", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 109, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "你在项目中进行过哪些技术选择？例如检测方法、用药方案或养殖模式，为什么选择当前做法？",
     "hint": "建议覆盖：候选做法、取舍标准、验证结果", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 110, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "项目或养殖周期中出现过什么问题（如大批死亡、指标异常）？你是如何定位和处理的？",
     "hint": "建议覆盖：异常现象、排查路径、处置与复盘", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 111, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "如果重新做一次你最有代表性的项目，你会在流程或防控措施上做哪些改进？",
     "hint": "建议覆盖：现状不足、改进措施、预期收益", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 112, "category": "project", "dimension": "project_depth", "difficulty": "basic",
     "text": "请说明你在项目中如何与养殖场、实验室或监管部门配合，把工作真正落地。",
     "hint": "建议覆盖：协作对象、沟通机制、落地结果",
     "skill_tags": ["团队协作"], "domain": "aquatic"},

    # technical
    {"id": 113, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请说明常见的水生动物疫病有哪些，你在实际工作中如何做初步识别？",
     "hint": "建议覆盖：常见疫病、典型症状、现场判断依据", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 114, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请介绍一种你常用的病原检测方法（如 PCR、细菌分离），说明完整操作流程与注意事项。",
     "hint": "建议覆盖：样本采集、操作步骤、结果判读、防污染", "skill_tags": ["PCR"],
     "domain": "aquatic"},
    {"id": 115, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "水质检测中氨氮、亚硝酸盐氮、溶解氧和 pH 异常分别意味着什么问题？如何调控？",
     "hint": "建议覆盖：指标含义、异常原因、调控手段", "skill_tags": ["水质检测", "水质调控"],
     "domain": "aquatic"},
    {"id": 116, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请说明渔药使用的规范要求，以及休药期的意义和你在用药时如何执行。",
     "hint": "建议覆盖：合规用药、剂量疗程、休药期管理", "skill_tags": ["渔药"],
     "domain": "aquatic"},
    {"id": 117, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请说明水产饲料配方设计中需要重点考虑的营养指标，以及不同养殖阶段的差异。",
     "hint": "建议覆盖：蛋白能量、氨基酸、粒径与投喂阶段", "skill_tags": ["饲料配方"],
     "domain": "aquatic"},
    {"id": 118, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请介绍循环水养殖系统的组成，以及日常运行中需要重点监控的参数。",
     "hint": "建议覆盖：生物过滤、增氧、控温、水处理与监测", "skill_tags": ["循环水养殖"],
     "domain": "aquatic"},
    {"id": 119, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请说明药敏试验的基本流程，以及如何根据结果选择用药。",
     "hint": "建议覆盖：菌株分离、接种、判读、用药决策", "skill_tags": ["药敏试验"],
     "domain": "aquatic"},
    {"id": 120, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "水生动物检疫一般包括哪些内容？检疫不合格时应如何处理？",
     "hint": "建议覆盖：检疫项目、抽样要求、隔离与处置", "skill_tags": ["水生动物检疫"],
     "domain": "aquatic"},
    {"id": 121, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请说明鱼类疫苗的常见接种方式，以及接种前后需要注意的管理要点。",
     "hint": "建议覆盖：浸泡/注射接种、应激管理、免疫期", "skill_tags": ["疫苗"],
     "domain": "aquatic"},
    {"id": 122, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "养殖水体中藻类大量繁殖（水华）会带来哪些风险？你会如何监测与处置？",
     "hint": "建议覆盖：溶氧昼夜变化、毒素风险、监测与调控", "skill_tags": ["水质检测"],
     "domain": "aquatic"},

    # design
    {"id": 123, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请设计一个养殖场的生物安全防控方案，说明关键环节与执行要点。",
     "hint": "建议覆盖：分区管理、消毒、人员物资进出、监测", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 124, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请设计鱼病暴发后的应急处置流程，说明从发现到复盘的关键步骤。",
     "hint": "建议覆盖：隔离停料、采样送检、用药、复盘改进", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 125, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请设计一个养殖水体水质监测方案，说明监测指标、频次与预警阈值。",
     "hint": "建议覆盖：指标选择、采样频次、阈值与响应", "skill_tags": ["水质检测"],
     "domain": "aquatic"},
    {"id": 126, "category": "design", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请设计育苗期的管理方案，说明水温、投喂、密度与病害预防的要点。",
     "hint": "建议覆盖：水质与水温、开口投喂、放养密度、防病", "skill_tags": ["育苗"],
     "domain": "aquatic"},
    {"id": 127, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请设计一个水产品质量安全抽检方案，说明抽样、检测项目与不合格处置。",
     "hint": "建议覆盖：抽样方法、药残与微生物检测、处置流程", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 128, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请设计一个养殖场引入新苗种的检疫与隔离方案，说明风险控制点。",
     "hint": "建议覆盖：来源审核、检疫项目、隔离观察、放行标准", "skill_tags": [],
     "domain": "aquatic"},

    # collab
    {"id": 129, "category": "collab", "dimension": "communication", "difficulty": "basic",
     "text": "请举例说明你与养殖户在病害防控意见不一致时的处理方式。",
     "hint": "建议覆盖：分歧背景、沟通方式、最终共识",
     "skill_tags": ["沟通协调"], "domain": "aquatic"},
    {"id": 130, "category": "collab", "dimension": "communication", "difficulty": "mid",
     "text": "当养殖场出现突发疫情、检测资源紧张时，你如何协调各方推进处置？",
     "hint": "建议覆盖：优先级、资源协调、信息同步", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 131, "category": "collab", "dimension": "communication", "difficulty": "basic",
     "text": "如果需要向养殖户解释复杂的检测结果，你会怎么做？",
     "hint": "建议覆盖：通俗表达、结论先行、可执行建议",
     "skill_tags": ["沟通能力"], "domain": "aquatic"},
    {"id": 132, "category": "collab", "dimension": "communication", "difficulty": "basic",
     "text": "你如何看待实验室同事或上级对你诊断结论的质疑？请举一个具体例子。",
     "hint": "建议覆盖：开放心态、证据复核、改进结果",
     "skill_tags": ["团队协作"], "domain": "aquatic"},
    {"id": 133, "category": "collab", "dimension": "communication", "difficulty": "mid",
     "text": "团队中有人未按生物安全规范操作，你会如何处理？",
     "hint": "建议覆盖：事实沟通、风险说明、机制改进",
     "skill_tags": [], "domain": "aquatic"},

    # problem_solving
    {"id": 134, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "养殖塘口出现大批死亡，你会按什么顺序排查原因？",
     "hint": "建议覆盖：现场观察、水质检测、病原送检、用药史", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 135, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "水质检测发现氨氮持续偏高，你会如何定位来源并处理？",
     "hint": "建议覆盖：投喂与残饵、换水增氧、碳源与菌剂调控", "skill_tags": ["水质调控"],
     "domain": "aquatic"},
    {"id": 136, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "一批苗种进场后出现摄食下降和异常游动，你会如何排查？",
     "hint": "建议覆盖：运输应激、水质、病原采样、隔离观察", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 137, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "basic",
     "text": "请描述一次你解决过的最复杂的病害或养殖问题，说明你的排查思路和最终方案。",
     "hint": "建议覆盖：问题现象、假设验证、处置与复盘",
     "skill_tags": ["解决问题"], "domain": "aquatic"},
    {"id": 138, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "药敏试验结果与临床治疗效果不一致时，你会如何分析并调整方案？",
     "hint": "建议覆盖：采样与菌株、给药方式、环境与应激因素", "skill_tags": ["药敏试验"],
     "domain": "aquatic"},
    {"id": 139, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "养殖场反复发生同一种疾病，你会如何查找根因并避免再次发生？",
     "hint": "建议覆盖：流调、生物安全、苗种与水源、监测机制", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 140, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "检测报告与现场观察不一致时，你会如何复核并给出结论？",
     "hint": "建议覆盖：采样复检、现场复核、综合判断与告知", "skill_tags": [],
     "domain": "aquatic"},

    # motivation
    {"id": 141, "category": "motivation", "dimension": "motivation", "difficulty": "basic",
     "text": "你为什么选择水生动物医学方向？在求职时最看重什么？",
     "hint": "建议覆盖：专业兴趣、实践经历、职业诉求", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 142, "category": "motivation", "dimension": "motivation", "difficulty": "basic",
     "text": "你未来 3–5 年的职业规划是什么？",
     "hint": "建议覆盖：短期目标、能力路径、与岗位的衔接", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 143, "category": "motivation", "dimension": "motivation", "difficulty": "basic",
     "text": "你如何保持专业学习？最近在学习或关注什么内容？",
     "hint": "建议覆盖：学习方式、近期主题、实践产出",
     "skill_tags": ["学习能力"], "domain": "aquatic"},
    {"id": 144, "category": "motivation", "dimension": "motivation", "difficulty": "basic",
     "text": "你是否接受长期驻场或频繁出差到养殖一线的工作？为什么？",
     "hint": "建议覆盖：真实意愿、过往经历、适应方式", "skill_tags": [],
     "domain": "aquatic"},
    {"id": 145, "category": "motivation", "dimension": "motivation", "difficulty": "mid",
     "text": "如果同时拿到多个 offer，你会如何做选择？",
     "hint": "建议覆盖：评估维度、长期价值、决策依据", "skill_tags": [],
     "domain": "aquatic"},

    # ===== 水生动物医学专项：疾病诊断、检测与防控（id 146 起） =====
    # self_intro
    {"id": 146, "category": "self_intro", "dimension": "motivation", "difficulty": "basic",
     "text": "请结合你的专业学习，说明水生动物医学主要解决哪些实际问题。",
     "hint": "建议覆盖：疾病诊断、疫病防控、检疫、用药规范、质量安全",
     "skill_tags": ["水生动物医学"], "domain": "aquatic"},
    {"id": 147, "category": "self_intro", "dimension": "motivation", "difficulty": "mid",
     "text": "请举例说明你独立完成的一次水生动物疾病诊断过程，包括你的判断依据。",
     "hint": "建议覆盖：病例来源、临床检查、实验室检测、结论与处置",
     "skill_tags": ["鱼病学"], "domain": "aquatic"},

    # project
    {"id": 148, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "请描述一次你参与处置的水生动物疫情，说明从发现到控制的过程与结果。",
     "hint": "建议覆盖：发病情况、采样检测、隔离与用药、损失控制",
     "skill_tags": ["疫病防控"], "domain": "aquatic"},
    {"id": 149, "category": "project", "dimension": "project_depth", "difficulty": "mid",
     "text": "请介绍一项你参与过的水生动物医学研究或试验（如疫苗免疫效果、药敏监测），说明设计与结论。",
     "hint": "建议覆盖：试验设计、样本量、指标、统计与结论",
     "skill_tags": ["生物统计"], "domain": "aquatic"},
    {"id": 150, "category": "project", "dimension": "project_depth", "difficulty": "basic",
     "text": "在养殖或检测工作中，你如何记录和追踪病例数据？请举例说明。",
     "hint": "建议覆盖：记录字段、追踪方式、数据用途",
     "skill_tags": [], "domain": "aquatic"},

    # technical
    {"id": 151, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请说明草鱼出血病的典型症状，以及你会如何确诊。",
     "hint": "建议覆盖：体表与内脏症状、流行病学、实验室确诊",
     "skill_tags": ["鱼病学", "PCR"], "domain": "aquatic"},
    {"id": 152, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "对虾发生白斑综合征时有哪些典型表现？确诊后应如何处置？",
     "hint": "建议覆盖：临床表现、检测方法、隔离与无害化处理",
     "skill_tags": ["水生动物检疫", "PCR"], "domain": "aquatic"},
    {"id": 153, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "细菌性败血症（如嗜水气单胞菌感染）有哪些典型症状？实验室如何确诊？",
     "hint": "建议覆盖：临床症状、病原分离、生化鉴定、药敏",
     "skill_tags": ["细菌分离", "病原微生物"], "domain": "aquatic"},
    {"id": 154, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "小瓜虫、指环虫和锚头鳋分别如何识别？防治上有哪些差异？",
     "hint": "建议覆盖：寄生部位、镜检特征、防治手段差异",
     "skill_tags": ["鱼病学"], "domain": "aquatic"},
    {"id": 155, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "水霉病在什么条件下容易发生？如何治疗并做好预防？",
     "hint": "建议覆盖：诱因、创口与应激、用药、日常预防",
     "skill_tags": ["鱼病学", "渔药"], "domain": "aquatic"},
    {"id": 156, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请说明鱼类剖检的基本步骤与观察重点。",
     "hint": "建议覆盖：体表、鳃、内脏、取样与记录",
     "skill_tags": ["病理切片", "病原微生物"], "domain": "aquatic"},
    {"id": 157, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "病理切片在水生动物疾病诊断中有什么价值？取样与制片要注意什么？",
     "hint": "建议覆盖：组织病变判断、取样部位、固定与切片质量",
     "skill_tags": ["病理切片"], "domain": "aquatic"},
    {"id": 158, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "使用 PCR/RT-PCR 检测水生动物病原时，如何减少假阳性和假阴性？",
     "hint": "建议覆盖：采样与保存、核酸提取、对照设置、污染控制",
     "skill_tags": ["PCR", "病原微生物"], "domain": "aquatic"},
    {"id": 159, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请说明细菌分离培养与生化鉴定的基本流程。",
     "hint": "建议覆盖：培养基选择、接种、纯化、鉴定与结果判读",
     "skill_tags": ["细菌分离"], "domain": "aquatic"},
    {"id": 160, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "纸片扩散法与 MIC 测定有什么区别？生产中如何应用药敏结果？",
     "hint": "建议覆盖：方法差异、判读标准、给药方案结合",
     "skill_tags": ["药敏试验"], "domain": "aquatic"},
    {"id": 161, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "水生动物病毒病主要有哪些防控手段？疫苗在其中起什么作用？",
     "hint": "建议覆盖：生物安全、苗种源头、疫苗免疫、监测",
     "skill_tags": ["疫苗", "疫病防控"], "domain": "aquatic"},
    {"id": 162, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "亚硝酸盐氮升高对养殖鱼类有什么危害？你会如何处理？",
     "hint": "建议覆盖：中毒机理、指标判读、换水增氧与菌剂调控",
     "skill_tags": ["亚硝酸盐", "水质调控"], "domain": "aquatic"},
    {"id": 163, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "赤潮或藻毒素对养殖水生动物有哪些风险？如何监测与应对？",
     "hint": "建议覆盖：毒素富集、溶氧波动、监测预警、应急措施",
     "skill_tags": ["水质检测"], "domain": "aquatic"},
    {"id": 164, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "水产养殖中抗菌药物滥用会带来哪些问题？如何开展耐药性监测？",
     "hint": "建议覆盖：耐药与药残、生态影响、采样监测、用药规范",
     "skill_tags": ["兽药", "药敏试验"], "domain": "aquatic"},
    {"id": 165, "category": "technical", "dimension": "technical_depth", "difficulty": "basic",
     "text": "水生动物疫病流行病学调查通常需要收集哪些信息？",
     "hint": "建议覆盖：发病时间与范围、水质与环境、苗种来源、用药史",
     "skill_tags": ["疫病防控"], "domain": "aquatic"},
    {"id": 166, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "鱼类细胞培养在病毒分离鉴定中有什么作用？操作中如何防止污染？",
     "hint": "建议覆盖：细胞系选择、接种与观察、无菌操作、污染识别",
     "skill_tags": ["细胞培养", "病原微生物"], "domain": "aquatic"},
    {"id": 167, "category": "technical", "dimension": "technical_depth", "difficulty": "mid",
     "text": "含氯、碘、臭氧和紫外在水产养殖消毒中分别适合什么场景？如何轮换使用？",
     "hint": "建议覆盖：消毒谱、残留与刺激、场景差异、抗药性风险",
     "skill_tags": ["水产养殖"], "domain": "aquatic"},

    # design
    {"id": 168, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请设计一个水生动物疾病诊断实验室的检测流程，从收样到出具报告。",
     "hint": "建议覆盖：收样登记、检测项目、质量控制、报告与复核",
     "skill_tags": ["疫病防控", "病理切片"], "domain": "aquatic"},
    {"id": 169, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请设计一套苗种场的水生动物疫病监测与预警方案。",
     "hint": "建议覆盖：监测对象、抽样频次、预警阈值、处置联动",
     "skill_tags": ["水生动物检疫", "疫病防控"], "domain": "aquatic"},
    {"id": 170, "category": "design", "dimension": "technical_depth", "difficulty": "mid",
     "text": "请设计一套养殖场的疫苗接种程序，说明接种时机与效果评估方式。",
     "hint": "建议覆盖：疫苗选择、接种方式与时机、应激管理、效果评估",
     "skill_tags": ["疫苗"], "domain": "aquatic"},

    # collab
    {"id": 171, "category": "collab", "dimension": "communication", "difficulty": "basic",
     "text": "检测出重大疫病时，你会如何与养殖户和监管部门沟通处置方案？",
     "hint": "建议覆盖：事实说明、风险沟通、处置共识、后续跟进",
     "skill_tags": ["沟通协调"], "domain": "aquatic"},
    {"id": 172, "category": "collab", "dimension": "communication", "difficulty": "mid",
     "text": "你如何与饲料、渔药或疫苗供应商协作解决现场问题？",
     "hint": "建议覆盖：问题反馈、方案验证、责任边界、长期合作",
     "skill_tags": ["团队协作"], "domain": "aquatic"},

    # problem_solving
    {"id": 173, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "同一塘口先后出现不同症状的病鱼，你如何区分原发病原与继发感染？",
     "hint": "建议覆盖：病程与症状顺序、采样检测、混感判断",
     "skill_tags": ["病原微生物"], "domain": "aquatic"},
    {"id": 174, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "检测结果与现场用药效果不一致时，你会从哪些方面排查？",
     "hint": "建议覆盖：采样时机、给药方式与剂量、环境应激、耐药",
     "skill_tags": ["药敏试验"], "domain": "aquatic"},
    {"id": 175, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "mid",
     "text": "养殖动物大量死亡但水质指标正常，你会如何缩小排查范围？",
     "hint": "建议覆盖：病原送检、毒物与投喂、管理操作、群体差异",
     "skill_tags": ["疫病防控"], "domain": "aquatic"},
    {"id": 176, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "basic",
     "text": "请描述一次你处理过的水生动物疾病案例，说明诊断依据与最终结论。",
     "hint": "建议覆盖：发病表现、检测过程、诊断结论、处置结果",
     "skill_tags": ["鱼病学"], "domain": "aquatic"},

    # motivation
    {"id": 177, "category": "motivation", "dimension": "motivation", "difficulty": "basic",
     "text": "你是否愿意长期从事水生动物疾病诊断与防控工作？为什么？",
     "hint": "建议覆盖：真实意愿、专业认同、长期规划",
     "skill_tags": [], "domain": "aquatic"},
    {"id": 178, "category": "motivation", "dimension": "motivation", "difficulty": "mid",
     "text": "你认为水生动物医学从业者最重要的职业素养是什么？请结合实例说明。",
     "hint": "建议覆盖：严谨与规范、责任意识、持续学习",
     "skill_tags": [], "domain": "aquatic"},

    # ===== Phase 2：压力面试 hard 题（IT 类 179-193） =====
    {"id": 179, "category": "technical", "dimension": "technical_depth", "difficulty": "hard",
     "text": "如果数据库出现幻读导致超卖，你会从隔离级别、锁和幂等三个层面分别给出什么方案？各自代价是什么？",
     "hint": "建议覆盖：隔离级别边界、悲观/乐观锁、幂等设计、代价权衡",
     "skill_tags": ["MySQL", "分布式"], "domain": "it"},
    {"id": 180, "category": "technical", "dimension": "technical_depth", "difficulty": "hard",
     "text": "缓存与数据库双写不一致有哪些典型场景？请给出一套你验证过的最终一致性方案。",
     "hint": "建议覆盖：先写库/先删缓存、延迟双删、binlog 订阅、补偿校验",
     "skill_tags": ["Redis", "MySQL"], "domain": "it"},
    {"id": 181, "category": "technical", "dimension": "technical_depth", "difficulty": "hard",
     "text": "消息队列出现重复消费与消息堆积时，你的排查顺序和处理手段分别是什么？",
     "hint": "建议覆盖：消费位点、幂等消费、扩容与限流、死信兜底",
     "skill_tags": ["消息队列"], "domain": "it"},
    {"id": 182, "category": "technical", "dimension": "technical_depth", "difficulty": "hard",
     "text": "请解释分布式锁在 Redis 主从切换时失效的原因，并说明你生产环境的替代方案。",
     "hint": "建议覆盖：主从复制延迟、Redlock 争议、数据库/ZooKeeper 方案",
     "skill_tags": ["Redis", "分布式"], "domain": "it"},
    {"id": 183, "category": "design", "dimension": "technical_depth", "difficulty": "hard",
     "text": "设计一个支撑 10 万 QPS 的秒杀系统，请说明限流、库存扣减与降级熔断的完整链路。",
     "hint": "建议覆盖：前置限流、库存预扣、异步下单、降级与兜底",
     "skill_tags": ["高并发", "Redis"], "domain": "it"},
    {"id": 184, "category": "design", "dimension": "technical_depth", "difficulty": "hard",
     "text": "核心接口 P99 从 50ms 恶化到 800ms，请给出你的定位路径，并说明每一步如何排除假设。",
     "hint": "建议覆盖：监控分层、慢查询/GC/下游、压测复现、验证闭环",
     "skill_tags": ["性能", "监控"], "domain": "it"},
    {"id": 185, "category": "project", "dimension": "project_depth", "difficulty": "hard",
     "text": "请讲一个你在线上事故中做错误决策的经历：当时的判断依据是什么，代价多大，事后如何复盘？",
     "hint": "建议覆盖：决策背景、错误点、影响面、机制改进",
     "skill_tags": [], "domain": "it"},
    {"id": 186, "category": "project", "dimension": "project_depth", "difficulty": "hard",
     "text": "你在{project}中的贡献和团队成员如何区分？请给出只有主导者才知道的实现细节。",
     "hint": "建议覆盖：个人边界、关键决策点、可验证细节",
     "skill_tags": [], "domain": "it"},
    {"id": 187, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "hard",
     "text": "凌晨收到核心服务 OOM 告警且无法立即重启扩容，你的处置顺序是什么？",
     "hint": "建议覆盖：止损优先、流量降级、堆取证、根因与复盘",
     "skill_tags": ["JVM", "监控"], "domain": "it"},
    {"id": 188, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "hard",
     "text": "数据被误删且 binlog 只保留 7 天，事故发生在 10 天前，你还有哪些恢复手段？",
     "hint": "建议覆盖：备份策略、延迟从库、日志审计、业务补偿",
     "skill_tags": ["MySQL"], "domain": "it"},
    {"id": 189, "category": "collab", "dimension": "communication", "difficulty": "hard",
     "text": "如果架构师坚持的方案你认为有明显缺陷，而上线日期已定，你会怎么做？",
     "hint": "建议覆盖：数据论证、风险分级、升级路径、执行与记录",
     "skill_tags": ["团队协作"], "domain": "it"},
    {"id": 190, "category": "self_intro", "dimension": "motivation", "difficulty": "hard",
     "text": "你简历上写的「负责核心系统」，请用 30 秒说清你独立完成的、可被验证的最有价值一件事。",
     "hint": "建议覆盖：单一事件、个人贡献、可验证结果",
     "skill_tags": [], "domain": "it"},
    {"id": 191, "category": "technical", "dimension": "technical_depth", "difficulty": "hard",
     "text": "分库分表后跨分片的排序分页如何做？请比较至少两种方案在一致性和性能上的差异。",
     "hint": "建议覆盖：全局排序、二次查询法、ES/宽表、游标分页",
     "skill_tags": ["MySQL", "分布式"], "domain": "it"},
    {"id": 192, "category": "design", "dimension": "technical_depth", "difficulty": "hard",
     "text": "设计一个多租户 SaaS 的数据隔离方案，请说明共享库与独立库两种路线的取舍和迁移策略。",
     "hint": "建议覆盖：隔离级别、租户路由、成本、灰度迁移",
     "skill_tags": ["微服务", "MySQL"], "domain": "it"},
    {"id": 193, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "hard",
     "text": "上线后接口偶发超时且日志无任何异常，你会从哪些「看不见」的层面继续排查？",
     "hint": "建议覆盖：网络与连接池、DNS、GC 停顿、宿主机与容器",
     "skill_tags": ["Linux", "监控"], "domain": "it"},

    # ===== Phase 2：压力面试 hard 题（水生医学类 194-205） =====
    {"id": 194, "category": "technical", "dimension": "technical_depth", "difficulty": "hard",
     "text": "一批病鱼 PCR 检出两种病原，你如何判定哪个是主因、哪个是继发或背景携带？请给出证据链。",
     "hint": "建议覆盖：病程时间线、载量与分布、回归感染验证、病理对照",
     "skill_tags": ["病原检测", "PCR"], "domain": "aquatic"},
    {"id": 195, "category": "technical", "dimension": "technical_depth", "difficulty": "hard",
     "text": "药敏试验显示敏感的药物在现场治疗无效，你会从哪些环节找原因？请按可能性排序并说明验证方法。",
     "hint": "建议覆盖：体外体内差异、给药途径与剂量、水质与体质、混合感染",
     "skill_tags": ["药敏试验", "渔药"], "domain": "aquatic"},
    {"id": 196, "category": "design", "dimension": "technical_depth", "difficulty": "hard",
     "text": "为一个连片养殖区设计重大疫病应急预案：从首发病例报告到复产评估，请给出全流程与决策点。",
     "hint": "建议覆盖：报告与封锁、采样确诊、扑杀与消毒、监测复产",
     "skill_tags": ["生物安全", "疫病防控"], "domain": "aquatic"},
    {"id": 197, "category": "design", "dimension": "technical_depth", "difficulty": "hard",
     "text": "设计一套鱼苗场生物安全体系，说明人流、物流、水流、种苗四条线的关键控制点与验证指标。",
     "hint": "建议覆盖：分区管理、消毒制度、水源处理、种苗检疫、监测指标",
     "skill_tags": ["生物安全", "育苗"], "domain": "aquatic"},
    {"id": 198, "category": "project", "dimension": "project_depth", "difficulty": "hard",
     "text": "请讲一次你的诊断结论被后续检测推翻的经历：当时错在哪一步，你如何向客户或场长交代？",
     "hint": "建议覆盖：误判环节、纠偏过程、沟通方式、机制改进",
     "skill_tags": [], "domain": "aquatic"},
    {"id": 199, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "hard",
     "text": "台风过境后多个塘口同时暴发死亡，水质、病原、应激三个方向你只能先查一个，你选哪个？为什么？",
     "hint": "建议覆盖：致死速度判断、样本优先级、并行送检、止损措施",
     "skill_tags": ["水质", "疫病防控"], "domain": "aquatic"},
    {"id": 200, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "hard",
     "text": "越冬期鱼类不明原因持续死亡且常规检测均为阴性，你的下一步排查策略是什么？",
     "hint": "建议覆盖：低温病原、毒素与底质、代谢性因素、送上级实验室",
     "skill_tags": ["病原检测", "病理"], "domain": "aquatic"},
    {"id": 201, "category": "technical", "dimension": "technical_depth", "difficulty": "hard",
     "text": "请比较疫苗浸泡免疫与注射免疫在大规模苗种生产中的保护率、成本与操作风险，给出你的选型建议。",
     "hint": "建议覆盖：免疫途径机制、保护率数据、应激风险、适用场景",
     "skill_tags": ["疫苗", "免疫"], "domain": "aquatic"},
    {"id": 202, "category": "collab", "dimension": "communication", "difficulty": "hard",
     "text": "养殖户为保产量拒绝执行休药期，坚持提前出塘，你会如何处理？请给出你的底线与沟通策略。",
     "hint": "建议覆盖：法规与食品安全底线、替代方案、书面告知、上报机制",
     "skill_tags": ["兽药", "团队协作"], "domain": "aquatic"},
    {"id": 203, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "hard",
     "text": "同一水源的两个养殖场，一个暴发对虾白斑综合征一个正常，差异因素你会按什么顺序排查？",
     "hint": "建议覆盖：苗种来源、生物安全执行、水质与底质、管理操作差异",
     "skill_tags": ["白斑综合征", "流行病学"], "domain": "aquatic"},
    {"id": 204, "category": "design", "dimension": "technical_depth", "difficulty": "hard",
     "text": "设计一个区域性水产动物病原耐药监测网络：样本如何布点、数据如何汇总、结果如何指导用药？",
     "hint": "建议覆盖：采样布点、分离鉴定与药敏、数据库、用药指导闭环",
     "skill_tags": ["耐药", "药敏试验"], "domain": "aquatic"},
    {"id": 205, "category": "self_intro", "dimension": "motivation", "difficulty": "hard",
     "text": "请用 30 秒说清你独立诊断并处置成功的最难一例病例，只允许讲可验证的事实。",
     "hint": "建议覆盖：单一病例、诊断依据、处置与结果",
     "skill_tags": [], "domain": "aquatic"},

    # ===== 补齐抽题薄弱格（id 206 起）：这些 (domain, category, difficulty) 原本只有 0~1 题 =====
    # it / self_intro hard
    {"id": 206, "category": "self_intro", "dimension": "motivation", "difficulty": "hard",
     "text": "你说自己「熟悉分布式系统」，请现场推演一次你亲自排查过的分布式一致性问题：现象、你的误判、最终定位。",
     "hint": "建议覆盖：具体现象、错误假设、定位手段、结论证据",
     "skill_tags": ["分布式", "问题排查"], "domain": "it"},
    {"id": 207, "category": "self_intro", "dimension": "motivation", "difficulty": "hard",
     "text": "请用一分钟说明：你简历上哪一段经历最经不起追问，以及为什么。",
     "hint": "建议覆盖：自我识别、真实成分、补救与成长",
     "skill_tags": [], "domain": "it"},
    # it / design basic
    {"id": 208, "category": "design", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请设计一个文件上传功能，说明大小与类型限制、存储位置与上传失败的处理。",
     "hint": "建议覆盖：校验与限制、存储与目录规划、失败重试、安全校验",
     "skill_tags": ["文件存储"], "domain": "it"},
    {"id": 209, "category": "design", "dimension": "technical_depth", "difficulty": "basic",
     "text": "为一个内部后台系统设计权限模型，说明角色、菜单与数据权限如何划分。",
     "hint": "建议覆盖：RBAC 结构、数据范围控制、越权防护、操作审计",
     "skill_tags": ["权限", "RBAC"], "domain": "it"},
    # it / collab hard
    {"id": 210, "category": "collab", "dimension": "communication", "difficulty": "hard",
     "text": "跨团队需求被对方负责人当面否决，会议还有十分钟结束，你怎么既不撕破脸又把事情往前推？",
     "hint": "建议覆盖：分歧定位、可让步项、升级路径、会后跟进",
     "skill_tags": ["跨团队协作"], "domain": "it"},
    {"id": 211, "category": "collab", "dimension": "communication", "difficulty": "hard",
     "text": "评审会上你的方案被资深同事公开批评得很重，而你确认自己是对的，接下来你怎么做？",
     "hint": "建议覆盖：情绪处理、用数据说话、私下沟通、结论落地",
     "skill_tags": ["沟通"], "domain": "it"},
    # it / problem_solving basic
    {"id": 212, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "basic",
     "text": "页面报「接口 500」但你暂时没有服务器权限，你会先做哪些事把范围缩小？",
     "hint": "建议覆盖：前端可得信息、复现步骤、请求与参数比对、日志申请",
     "skill_tags": ["调试"], "domain": "it"},
    {"id": 213, "category": "problem_solving", "dimension": "problem_solving", "difficulty": "basic",
     "text": "测试反馈一个你在本地无法复现的缺陷，你的排查顺序是什么？",
     "hint": "建议覆盖：环境差异、数据差异、版本确认、埋点复现",
     "skill_tags": ["缺陷定位"], "domain": "it"},
    # it / motivation mid
    {"id": 214, "category": "motivation", "dimension": "motivation", "difficulty": "mid",
     "text": "如果这份工作 70% 的内容是你不擅长但必需的，你会如何安排入职前三个月？",
     "hint": "建议覆盖：自我评估、学习路径、阶段目标、与上级对齐",
     "skill_tags": ["职业规划"], "domain": "it"},
    {"id": 215, "category": "motivation", "dimension": "motivation", "difficulty": "mid",
     "text": "你希望三年后自己在技术上处于什么位置？为这个目标你现在具体在做什么？",
     "hint": "建议覆盖：目标具体化、当前行动、可验证产出",
     "skill_tags": ["学习能力"], "domain": "it"},
    # it / motivation hard（此前为空：末位动机题永远只能回退到同一道）
    {"id": 216, "category": "motivation", "dimension": "motivation", "difficulty": "hard",
     "text": "过去两年你主动放弃过哪些机会？当时怎么权衡，现在回看是否后悔？",
     "hint": "建议覆盖：真实取舍、权衡标准、事后复盘",
     "skill_tags": ["职业规划"], "domain": "it"},
    {"id": 217, "category": "motivation", "dimension": "motivation", "difficulty": "hard",
     "text": "如果薪资比预期低 30% 但技术挑战明显更大，你怎么决策？请给出判断标准，而不是「看情况」。",
     "hint": "建议覆盖：决策变量、优先级、时间窗口、不可让步的底线",
     "skill_tags": [], "domain": "it"},
    # aquatic / self_intro hard
    {"id": 218, "category": "self_intro", "dimension": "motivation", "difficulty": "hard",
     "text": "请只讲一件你能拿出记录凭证的病害处置：现场数据、你的判断、最终成活率。",
     "hint": "建议覆盖：病例数据、诊断依据、处置措施、结果凭证",
     "skill_tags": ["病害诊断"], "domain": "aquatic"},
    {"id": 219, "category": "self_intro", "dimension": "motivation", "difficulty": "hard",
     "text": "如果我只看你的病例台账、不看简历，你会挑哪三条记录来证明自己？为什么是这三条？",
     "hint": "建议覆盖：记录选择、代表性说明、可核查线索",
     "skill_tags": ["病例记录"], "domain": "aquatic"},
    # aquatic / project hard
    {"id": 220, "category": "project", "dimension": "project_depth", "difficulty": "hard",
     "text": "请挑一个你参与过的养殖周期项目，指出你当时的关键决策错在哪一步、代价多大、后来如何补救。",
     "hint": "建议覆盖：决策点、错误后果、量化损失、补救措施",
     "skill_tags": ["养殖管理"], "domain": "aquatic"},
    {"id": 221, "category": "project", "dimension": "project_depth", "difficulty": "hard",
     "text": "你有没有为了赶季节窗口而降低过检测或防控标准？结果如何，你会怎么改流程？",
     "hint": "建议覆盖：时间压力、标准取舍、后果、流程改进",
     "skill_tags": ["项目管理"], "domain": "aquatic"},
    # aquatic / design basic
    {"id": 222, "category": "design", "dimension": "technical_depth", "difficulty": "basic",
     "text": "请为一个小型精养鱼塘设计日常巡塘与记录方案，说明看什么、多久看一次、记什么。",
     "hint": "建议覆盖：巡塘要点、投喂与水质观察、记录表设计、异常上报",
     "skill_tags": ["水质", "养殖管理"], "domain": "aquatic"},
    {"id": 223, "category": "design", "dimension": "technical_depth", "difficulty": "basic",
     "text": "设计一批新到苗种的暂养与放行流程，说明隔离时长、检测项目与放行条件。",
     "hint": "建议覆盖：隔离观察、抽检项目、放行判定、台账留痕",
     "skill_tags": ["检疫", "苗种"], "domain": "aquatic"},
    # aquatic / collab hard
    {"id": 224, "category": "collab", "dimension": "communication", "difficulty": "hard",
     "text": "场长要求你今天出检测报告，但复检结果还没回来、客户已在催，你如何沟通并守住结论边界？",
     "hint": "建议覆盖：结论分级、口头与书面差异、风险告知、上报留痕",
     "skill_tags": ["检测报告", "沟通"], "domain": "aquatic"},
    {"id": 225, "category": "collab", "dimension": "communication", "difficulty": "hard",
     "text": "两个养殖区同时暴发疫情，你手上只有一支采样队伍，如何决定优先级并向被延后的一方解释？",
     "hint": "建议覆盖：优先级依据、损失评估、沟通方式、后续补偿",
     "skill_tags": ["疫病防控", "资源协调"], "domain": "aquatic"},
    # aquatic / motivation hard（此前为空）
    {"id": 226, "category": "motivation", "dimension": "motivation", "difficulty": "hard",
     "text": "这个岗位要长期泡在塘口，蚊虫、异味、节假日值班是常态。请讲一次你真想放弃的现场，以及最后是什么让你留下。",
     "hint": "建议覆盖：真实经历、困难细节、放弃与留下的转折点",
     "skill_tags": ["一线经验"], "domain": "aquatic"},
    {"id": 227, "category": "motivation", "dimension": "motivation", "difficulty": "hard",
     "text": "如果三年后你的诊断水平没有明显提升，你会把原因归到什么上？你会先改的两件事是什么？",
     "hint": "建议覆盖：自我归因、可改变变量、具体行动、检验方式",
     "skill_tags": ["职业规划"], "domain": "aquatic"},
]

# 每个 question_count 的类别编排，保证同一 category 不连续出现。
_PLANS = {
    3: ["self_intro", "project", "technical"],
    5: ["self_intro", "project", "technical", "project", "motivation"],
    6: ["self_intro", "project", "technical", "design", "project", "motivation"],
    7: ["self_intro", "project", "technical", "design", "collab", "project", "motivation"],
    8: ["self_intro", "project", "technical", "design", "collab", "problem_solving",
        "project", "motivation"],
    10: ["self_intro", "project", "technical", "design", "project", "collab",
         "problem_solving", "technical", "project", "motivation"],
    12: ["self_intro", "project", "technical", "design", "project", "collab",
         "problem_solving", "technical", "design", "project", "collab", "motivation"],
}


def _project_name(parsed: dict) -> str:
    for paragraph in parsed.get("projects") or []:
        line = paragraph.strip().splitlines()[0] if paragraph.strip() else ""
        line = re.sub(r"^[-•*·\s]+", "", line)
        matched = re.search(r"(?:项目名称|名称)\s*[：:]\s*(.+)", line)
        if matched:
            return matched.group(1).strip()[:30]
        name = re.split(r"[|｜:：\-—–\s]", line)[0].strip()
        if len(name) >= 2:
            return name[:30]
    return ""


def _enrich_text(question: dict, project_name: str) -> str:
    text = question["text"]
    if "{project}" in text:
        scope = f"「{project_name}」" if project_name else "项目"
        return text.replace("{project}", scope)
    if question["category"] == "project" and project_name:
        return f"结合你在「{project_name}」中的经历，{text}"
    return text


# 题库充足时优先避开该用户同方向所有历史场次用过的题，题库耗尽才允许复用。
# 保留上限避免被异常超长历史拖慢；正常使用下远达不到这个数量。
RECENT_AVOID_INTERVIEWS = 500
# 近似题比题号更难跨版本识别：额外比较最近 12 场的题干指纹。
RECENT_SIMILAR_INTERVIEWS = 12
NEAR_DUPLICATE_JACCARD = 0.60


class _RecentUsage(set):
    """已用题号，同时携带最近题干的近似指纹。"""

    __slots__ = ("text_signatures",)

    def __init__(self, ids=(), text_signatures=()):
        super().__init__(ids)
        self.text_signatures = tuple(text_signatures)


def _question_signature(text: str) -> frozenset[str]:
    """题干字符三元组。题号变化、同义改写但主干相同的题也能识破。"""
    key = re.sub(r"[\W_]+", "", str(text or ""), flags=re.UNICODE).casefold()
    if len(key) < 12:
        return frozenset()
    return frozenset(key[index:index + 3] for index in range(len(key) - 2))


def _is_near_recent_question(text: str, recent: set[int] | None) -> bool:
    signatures = getattr(recent, "text_signatures", ())
    if not signatures:
        return False
    signature = _question_signature(text)
    if not signature:
        return False
    for previous in signatures:
        if abs(len(signature) - len(previous)) > max(8, int(len(signature) * 0.22)):
            continue
        union = len(signature | previous)
        if union and len(signature & previous) / union >= NEAR_DUPLICATE_JACCARD:
            return True
    return False


def _is_used(question_id: int, used_ids: set[int]) -> bool:
    """题库条目与它的静态副本按同一道题处理。

    题库行是从静态列表种进去的，两条抽题路径都可能命中同一段题干，
    只比自己的 id 会在一场面试里问出重复题。
    """
    return (
        question_id in used_ids
        or (question_id + _BANK_ID_OFFSET) in used_ids
        or (question_id - _BANK_ID_OFFSET) in used_ids
    )


def _fresh_first(candidates: list[dict], recent_ids: set[int] | None) -> list[dict]:
    """Prefer questions not used in the recent sessions, but keep the category available.

    The bank has some small categories (for example only two questions for a
    behaviour slot), so a hard ban would eventually leave a slot empty.  If the
    current category still has fresh questions, use only those; otherwise fall
    back to the recently-used candidates in the same category.
    """
    recent = recent_ids if recent_ids is not None else set()
    if not candidates or (not recent and not getattr(recent, "text_signatures", ())):
        return candidates
    fresh = [question for question in candidates if not _is_used(question["id"], recent)]
    if not fresh:
        return candidates
    not_near = [question for question in fresh if not _is_near_recent_question(question.get("text", ""), recent)]
    return not_near or fresh


def _recent_used_ids(user_id: int | None, domain: str) -> set[int]:
    """取该用户同方向最近几场已经问过的题目 id（抽题内部 id 口径）。"""
    if not user_id:
        return _RecentUsage()
    try:
        with db_session() as conn:
            # MySQL 不支持在 IN (子查询) 中使用 LIMIT；先取最近几场，再查题目。
            sessions = conn.execute(
                "SELECT id FROM interviews WHERE user_id = ? AND domain = ? "
                "ORDER BY id DESC LIMIT ?",
                (user_id, domain, RECENT_AVOID_INTERVIEWS),
            ).fetchall()
            session_ids = [int(row["id"]) for row in sessions]
            if not session_ids:
                return _RecentUsage()
            placeholders = ",".join("?" for _ in session_ids)
            rows = conn.execute(
                "SELECT bank_id FROM questions WHERE bank_id IS NOT NULL "
                f"AND interview_id IN ({placeholders})",
                session_ids,
            ).fetchall()
            # 题号去重看不到“不同题号但同一题干/近乎改写”的重复，故额外
            # 取最近几场的题干指纹。只算最近一小段，避免历史很长时拖慢抽题。
            similar_sessions = session_ids[:RECENT_SIMILAR_INTERVIEWS]
            similar_placeholders = ",".join("?" for _ in similar_sessions)
            text_rows = conn.execute(
                "SELECT text FROM questions WHERE text IS NOT NULL "
                f"AND interview_id IN ({similar_placeholders})",
                similar_sessions,
            ).fetchall()
    except Exception:
        return _RecentUsage()
    signatures = [
        _question_signature(row["text"])
        for row in text_rows
        if _question_signature(row["text"])
    ]
    return _RecentUsage(
        {int(row["bank_id"]) for row in rows},
        text_signatures=signatures,
    )


def _choose(
    category: str,
    desired_difficulty: str,
    used_ids: set[int],
    last_category: str | None,
    hits: dict[int, int],
    pool: list[dict],
    recent_ids: set[int] | None = None,
    order: dict[int, int] | None = None,
    available_skills: set[str] | None = None,
    covered_skills: set[str] | None = None,
    priority_skills: set[str] | None = None,
    job_family: str = "",
    industry: str = "",
) -> dict | None:
    candidates = [
        question for question in pool
        if question["category"] == category and not _is_used(question["id"], used_ids)
    ]
    if not candidates:
        candidates = [
            question for question in pool if not _is_used(question["id"], used_ids)
        ]
    if last_category and len(candidates) > 1:
        filtered = [q for q in candidates if q["category"] != last_category]
        if filtered:
            candidates = filtered
    if not candidates:
        return None
    recent = recent_ids if recent_ids is not None else set()
    fresh = [q for q in candidates if not _is_used(q["id"], recent)]
    if recent or getattr(recent, "text_signatures", ()):
        not_near = [q for q in fresh if not _is_near_recent_question(q.get("text", ""), recent)]
        if not_near:
            candidates = not_near
        else:
            # 当前类别不是刚用过就是近似题：从整个题库找题号新且题干也新的题。
            fresh_any = [
                q for q in pool
                if not _is_used(q["id"], used_ids) and not _is_used(q["id"], recent)
            ]
            not_near_any = [q for q in fresh_any if not _is_near_recent_question(q.get("text", ""), recent)]
            candidates = not_near_any or fresh_any or fresh or candidates
    ranking = order or {}
    available = available_skills or set()
    covered = covered_skills or set()
    priority = priority_skills or available

    def tier(question: dict) -> tuple[int, int]:
        return (
            0 if question["difficulty"] == desired_difficulty else 1,
            0 if not _is_used(question["id"], recent) else 1,
        )

    def skill_tier(question: dict) -> tuple[int, int, int]:
        tags = {
            str(tag).casefold()
            for tag in (question.get("skill_tags") or [])
            if str(tag).strip()
        }
        matched = tags & available
        new = (matched & priority) - covered
        # 先保证“能新增岗位技能覆盖”，再考虑难度/近期使用/随机顺序。
        return (0 if new else 1, -len(new), -len(matched))

    candidates.sort(
        key=lambda q: (
            0
            if job_family and str(q.get("job_family") or "") == job_family
            else (1 if job_family else 0),
            0
            if industry and str(q.get("industry") or "") == industry
            else (1 if industry else 0),
            skill_tier(q),
            tier(q),
            -hits.get(q["id"], 0),
            ranking.get(q["id"], q["id"]),
        )
    )
    return candidates[0]


# 压力模式：对专业类题目追加质疑型前缀，营造追问与施压感。
_STRESS_PREFIXES = [
    "请直接给结论，不要铺垫：",
    "这个问题很多人会答得很空泛，请用实例证明你不是：",
    "我需要可验证的细节，不要套话：",
]
_STRESS_WRAP_CATEGORIES = {"technical", "design", "project", "problem_solving"}


def _stress_wrap(picked: list[dict]) -> None:
    index = 0
    for question in picked:
        if question["category"] not in _STRESS_WRAP_CATEGORIES:
            continue
        prefix = _STRESS_PREFIXES[index % len(_STRESS_PREFIXES)]
        question["text"] = f"{prefix}{question['text']}"
        index += 1


# 题库类别映射到原五维，保持与历史题目结构一致。
_BANK_TYPE_DIMENSIONS = {
    "self_intro": "motivation",
    "project": "project_depth",
    "technical": "technical_depth",
    "design": "technical_depth",
    "collab": "communication",
    "problem_solving": "problem_solving",
    "motivation": "motivation",
}
# 抽题计划用到的类别，就是题库 type 字段的合法词表。
QUESTION_CATEGORIES = tuple(dict.fromkeys(
    category for plan in _PLANS.values() for category in plan
))
# 管理端常见的中文写法。不在词表里的 type 永远抽不到，等于白录一条题。
_CATEGORY_ALIASES = {
    "自我介绍": "self_intro",
    "项目": "project",
    "项目经历": "project",
    "项目深挖": "project",
    "技术": "technical",
    "技术基础": "technical",
    "技术题": "technical",
    "行为": "collab",
    "行为面": "collab",
    "场景": "design",
    "场景设计": "design",
    "设计": "design",
    "协作": "collab",
    "协作沟通": "collab",
    "沟通": "collab",
    "问题解决": "problem_solving",
    "动机": "motivation",
    "动机与规划": "motivation",
}


def normalize_category(value: str) -> str:
    """把外部输入（CSV 列、表单）的类别写法收敛到抽题词表，识别不了返回空串。"""
    text = (value or "").strip()
    if text in QUESTION_CATEGORIES:
        return text
    return _CATEGORY_ALIASES.get(text.lower(), "")


# 题库 id 加偏移，避免与静态题库 id 冲突（抽题内部按 id 去重）。
_BANK_ID_OFFSET = 10000


def _plan_for(count: int) -> list[str]:
    """没有专门编排的题量（9、11）按 12 题编排截断，不能退回默认 6 题。"""
    return _PLANS.get(count) or _PLANS[12][:count]


# 岗位族：按岗位标题自动归类，供题库优先匹配与后台校正。
JOB_FAMILY_KEYWORDS = (
    ("backend", ("后端", "服务端", "java", "go", "golang", "python", "架构")),
    ("frontend", ("前端", "web", "vue", "react", "小程序", "客户端")),
    ("product", ("产品", "pm", "需求")),
    ("data", ("数据", "算法", "机器学习", "bi", "分析")),
    ("testing", ("测试", "qa", "质量")),
    ("ops", ("运营", "市场", "增长", "用户运营")),
    ("hr", ("人力", "招聘", "hr", "人事")),
    ("design", ("设计", "ui", "ux", "交互")),
)


def job_family_of(job_title: str) -> str:
    """把岗位标题归入基础岗位族；识别不了返回空串。"""
    text = (job_title or "").strip().lower()
    if not text:
        return ""
    for family, keywords in JOB_FAMILY_KEYWORDS:
        if any(keyword in text for keyword in keywords):
            return family
    return ""


def _bank_questions(domain: str) -> list[dict]:
    """从题库读取已审核通过的题目，映射为原有题目结构。"""
    try:
        with db_session() as conn:
            # 状态词表历史上混用 approved / published，两边都认，
            # 否则管理端审核通过的题会被这里静默过滤掉。
            rows = conn.execute(
                "SELECT q.*, k.name AS knowledge_point_name, "
                "k.description AS knowledge_point_description "
                "FROM question_bank_items q "
                "LEFT JOIN knowledge_points k ON k.id = q.knowledge_point_id "
                "WHERE q.status IN ('approved', 'published') AND q.domain = ? "
                "ORDER BY q.id",
                (domain,),
            ).fetchall()
    except Exception:
        return []
    questions: list[dict] = []
    seen_texts: set[str] = set()
    for row in rows:
        # 中文写法先收敛到词表；仍识别不了的保留原值，
        # 让它像以前一样落在计划之外，而不是被强行当成技术题。
        item_type = (
            normalize_category(row["type"] or "")
            or (row["type"] or "").strip()
            or "technical"
        )
        text = (row["text"] or "").strip()
        if not text:
            continue
        text_key = re.sub(r"[\W_]+", "", text, flags=re.UNICODE).casefold()
        if text_key in seen_texts:
            continue
        seen_texts.add(text_key)
        questions.append(
            {
                "id": _BANK_ID_OFFSET + int(row["id"]),
                "bank_id": int(row["id"]),
                "category": item_type,
                "dimension": _BANK_TYPE_DIMENSIONS.get(item_type, "technical_depth"),
                "difficulty": row["difficulty"] or "mid",
                "text": text,
                "hint": row["hint"] or "",
                "skill_tags": loads(row["skill_tags_json"], []) or [],
                "domain": row["domain"] or domain,
                "industry": (row["industry"] if "industry" in row.keys() else "") or "",
                "job_family": (row["job_family"] if "job_family" in row.keys() else "") or "",
                "knowledge_point_id": row["knowledge_point_id"],
                "knowledge_point": (
                    row["knowledge_point_name"] if "knowledge_point_name" in row.keys() else ""
                ) or "",
                "knowledge_point_description": (
                    row["knowledge_point_description"] if "knowledge_point_description" in row.keys() else ""
                ) or "",
            }
        )
    return questions


def _repair_skill_coverage(
    picked: list[dict],
    pool: list[dict],
    available: set[str],
    priority: set[str],
    project_name: str,
    order: dict[int, int],
    recent_ids: set[int] | None = None,
) -> list[dict]:
    """在保留自我介绍/动机题的前提下，用技能命中题替换泛题。

    题库按 category 编排，天然会出现“专业题都对、但岗位技能覆盖不全”。
    这里做一次轻量修补：只替换非 self_intro/motivation 的槽位，优先补齐
    尚未覆盖的 JD 技能，避免为了覆盖率把整场面试改成技术题。
    """
    if not picked or not available:
        return picked

    def tags_of(question: dict) -> set[str]:
        return {
            str(tag).casefold()
            for tag in (question.get("skill_tags") or [])
            if str(tag).strip()
        }

    used = {question["id"] for question in picked}
    covered = set().union(*(tags_of(question) & priority for question in picked))
    replaceable = [
        index for index, question in enumerate(picked)
        if question.get("category") not in ("self_intro", "motivation")
    ]
    if not replaceable:
        return picked

    used_slots: set[int] = set()
    for skill in sorted(priority - covered):
        if skill in covered:
            continue
        candidates = [
            question for question in pool
            if question["id"] not in used
            and question["category"] not in ("self_intro", "motivation")
            and skill in tags_of(question)
        ]
        if not candidates:
            continue
        fresh = [
            q for q in candidates
            if not _is_used(q["id"], recent_ids or set())
        ]
        not_near = [
            q for q in fresh
            if not _is_near_recent_question(q.get("text", ""), recent_ids)
        ]
        if not fresh or not not_near:
            # 这个技能的题近几场都问过或只是换了个题号的近似题；
            # 宁可这次少覆盖一个技能，也不重复旧题。
            continue
        candidates = not_near
        candidates.sort(
            key=lambda question: (
                -len(tags_of(question) & (priority - covered)),
                0 if question.get("bank_id") else 1,
                order.get(question["id"], question["id"]),
            )
        )
        # 替换“技能价值最低”的槽位；同价值时优先保留只出现一次的分类。
        category_counts = {}
        for question in picked:
            category_counts[question["category"]] = category_counts.get(question["category"], 0) + 1

        def slot_score(index: int) -> tuple[int, int, int]:
            question = picked[index]
            return (
                0 if category_counts.get(question["category"], 0) > 1 else 1,
                len(tags_of(question) & available),
                order.get(question["id"], question["id"]),
            )

        slots = [index for index in replaceable if index not in used_slots]
        if not slots:
            break
        slot = min(slots, key=slot_score)
        used_slots.add(slot)
        candidate = candidates[0]
        old_id = picked[slot]["id"]
        used.discard(old_id)
        used.add(candidate["id"])
        covered |= tags_of(candidate) & priority
        picked[slot] = {
            "id": candidate["id"],
            "category": candidate["category"],
            "dimension": candidate["dimension"],
            "difficulty": candidate["difficulty"],
            "text": _enrich_text(candidate, project_name),
            "hint": candidate["hint"],
            "skill_tags": list(candidate["skill_tags"]),
            "domain": candidate.get("domain", "it"),
            "focus": False,
            "bank_id": candidate.get("bank_id"),
            "knowledge_point_id": candidate.get("knowledge_point_id"),
            "knowledge_point": candidate.get("knowledge_point") or "",
            "knowledge_point_description": candidate.get("knowledge_point_description") or "",
        }
    return picked


def _user_learning_profile(user_id: int | None) -> dict:
    """读取用户最近 5 场报告与错题标签，供自适应难度与个性化题序使用。

    只做轻量聚合：最近均分决定难度偏移，低分知识点与错题标签决定优先顺序。
    查询失败时返回空画像，不影响正常抽题。
    """
    empty = {"avg": None, "weak_tags": []}
    if not user_id:
        return empty
    try:
        with db_session() as conn:
            rows = conn.execute(
                "SELECT r.total_score, r.extra_json FROM interviews i "
                "JOIN reports r ON r.interview_id = i.id AND r.is_current = 1 "
                "WHERE i.user_id = ? AND r.status = 'ready' "
                "ORDER BY i.created_at DESC, i.id DESC LIMIT 5",
                (user_id,),
            ).fetchall()
            scores = [float(row["total_score"] or 0) for row in rows]
            weak: dict[str, int] = {}
            for row in rows:
                extra = loads(row["extra_json"], {}) or {}
                for item in extra.get("knowledge_points") or []:
                    name = str(item.get("name") or "").strip()
                    score = int(item.get("score") or 0)
                    if name and score < 65:
                        weak[name] = weak.get(name, 0) + 1
            wrong_rows = conn.execute(
                "SELECT skill_tags_json FROM wrong_questions "
                "WHERE user_id = ? AND status = 'open' ORDER BY wrong_count DESC LIMIT 20",
                (user_id,),
            ).fetchall()
            for row in wrong_rows:
                for tag in loads(row["skill_tags_json"], []) or []:
                    text = str(tag).strip()
                    if text:
                        weak[text] = weak.get(text, 0) + 1
    except Exception:
        return empty
    ranked = sorted(weak.items(), key=lambda item: (-item[1], item[0]))[:5]
    return {
        "avg": round(sum(scores) / len(scores)) if scores else None,
        "weak_tags": [name for name, _count in ranked],
    }


def _personalized_order(picked: list[dict], weak_tags: list[str]) -> list[dict]:
    """个性化题序：自我介绍仍放首位，其余把命中薄弱标签的题提前。"""
    weak = {tag.casefold() for tag in weak_tags if tag}
    if not weak:
        return picked

    def rank(question: dict) -> tuple[int, int]:
        tags = {str(tag).casefold() for tag in question.get("skill_tags") or []}
        text = str(question.get("text") or "").casefold()
        hits = len(weak & tags) + sum(1 for tag in weak if tag in text)
        return (0 if question.get("category") == "self_intro" else 1, -hits)

    return sorted(picked, key=rank)


def pick_questions(
    parsed: dict,
    jd_text: str,
    count: int,
    domain: str = "it",
    mode: str = "normal",
    difficulty: str = "adaptive",
    focus_knowledge: str = "",
    user_id: int | None = None,
    target_skills: list[str] | None = None,
    job_family: str = "",
    industry: str = "",
) -> list[dict]:
    # 快速体验允许 3 题；正式模式仍保持至少 5 题。
    minimum = 3 if mode == "quick" else 5
    count = max(minimum, min(12, int(count)))
    plan = _plan_for(count)
    stress = mode == "stress"
    difficulty = difficulty if difficulty in {"basic", "mid", "hard"} else "adaptive"
    # 自适应难度偏移：最近均分高时更早出进阶题，均分低时多留基础题。
    profile = _user_learning_profile(user_id)
    level_offset = 0
    if difficulty == "adaptive" and profile["avg"] is not None:
        if profile["avg"] >= 82:
            level_offset = 1
        elif profile["avg"] <= 60:
            level_offset = -1
    levels = ("basic", "mid", "hard")

    # 优先使用已审核通过的题库题目，数量不足时回退静态题库补齐。
    db_pool = _bank_questions(domain)
    static_pool = [q for q in QUESTIONS if q.get("domain", "it") == domain]
    fallback_pool = (
        []
        if db_pool or static_pool
        else [q for q in QUESTIONS if q.get("domain", "it") == "it"]
    )
    pool = db_pool + static_pool or fallback_pool
    # 每场面试一套随机全序：同难度同类别的候选之间轮换，跨槽位仍保持唯一。
    order = {
        question["id"]: index
        for index, question in enumerate(random.sample(pool, len(pool)))
    }
    recent_ids = _recent_used_ids(user_id, domain)

    # 专项聚焦：题干或 skill_tags 命中关键词（不区分大小写）的题优先。
    focus = (focus_knowledge or "").strip().lower()
    focus_pool = [
        question for question in pool
        if focus
        and (
            focus in question["text"].lower()
            or any(focus in str(tag).lower() for tag in question["skill_tags"])
            or focus in str(question.get("knowledge_point") or "").lower()
        )
    ] if focus else []

    profile_skills = set(parsed.get("skills") or [])
    jd_skills = set(match_skills(jd_text))
    # 评测/模板试跑可显式传入目标技能；线上仍以简历 + JD 识别结果为准。
    target = {str(skill).strip() for skill in (target_skills or []) if str(skill).strip()}
    available_skills = profile_skills | jd_skills | target
    available_folded = {str(skill).casefold() for skill in available_skills}
    priority_folded = (
        {str(skill).casefold() for skill in target}
        if target else available_folded
    )
    covered_skills: set[str] = set()
    hits = {
        question["id"]: sum(1 for tag in question["skill_tags"] if tag in available_skills)
        for question in pool
    }

    project_name = _project_name(parsed)
    used_ids: set[int] = set()
    picked: list[dict] = []
    last_category: str | None = None
    for position, category in enumerate(plan):
        if stress:
            desired = "hard"
        elif difficulty != "adaptive":
            desired = difficulty
        else:
            # 自适应：由浅入深，并按个人最近表现整体上调或下调一档。
            ratio = position / max(1, count - 1)
            level = 0 if ratio < 0.34 else (1 if ratio < 0.67 else 2)
            desired = levels[max(0, min(2, level + level_offset))]
        question = None
        focused = False
        if focus_pool:
            # 优先选同类别且命中焦点知识点的题，命中不足时该槽位回退常规抽题。
            candidates = [
                q for q in focus_pool
                if q["category"] == category and not _is_used(q["id"], used_ids)
            ]
            if candidates:
                fresh = [
                    q for q in candidates
                    if not _is_used(q["id"], recent_ids or set())
                ]
                # 焦点题如果全都在最近几场用过，就让位给常规抽题里的新题，
                # 不要为了“补弱项”把同一道题反复端上来。
                not_near = [
                    q for q in fresh
                    if not _is_near_recent_question(q.get("text", ""), recent_ids)
                ]
                if not_near:
                    candidates = not_near
                    candidates.sort(
                        key=lambda q: (
                            0 if q.get("bank_id") else 1,
                            0 if q["difficulty"] == desired else 1,
                            0 if hits.get(q["id"], 0) else 1,
                            order.get(q["id"], q["id"]),
                        )
                    )
                    question = candidates[0]
                    focused = True
        if question is None:
            # 先题库、再静态题库、最后跨方向兜底，实现“优先读库、不足补齐”。
            question = _choose(
                category, desired, used_ids, last_category, hits, db_pool,
                recent_ids, order, available_folded, covered_skills, priority_folded,
                job_family, industry,
            )
        if question is None:
            question = _choose(
                category, desired, used_ids, last_category, hits, static_pool,
                recent_ids, order, available_folded, covered_skills, priority_folded,
                job_family, industry,
            )
        if question is None:
            question = _choose(
                category, desired, used_ids, last_category, hits, fallback_pool,
                recent_ids, order, available_folded, covered_skills, priority_folded,
                job_family, industry,
            )
        if question is None:
            break
        used_ids.add(question["id"])
        covered_skills |= {
            str(tag).casefold()
            for tag in (question.get("skill_tags") or [])
            if str(tag).casefold() in priority_folded
        }
        last_category = question["category"]
        picked.append(
            {
                "id": question["id"],
                "category": question["category"],
                "dimension": question["dimension"],
                "difficulty": question["difficulty"],
                "text": _enrich_text(question, project_name),
                "hint": question["hint"],
                "skill_tags": list(question["skill_tags"]),
                "domain": question.get("domain", "it"),
                "focus": focused,
                "bank_id": question.get("bank_id"),
                "knowledge_point_id": question.get("knowledge_point_id"),
                "knowledge_point": question.get("knowledge_point") or "",
                "knowledge_point_description": question.get("knowledge_point_description") or "",
            }
        )
    picked = _repair_skill_coverage(
        picked, pool, available_folded, priority_folded, project_name, order, recent_ids
    )
    if stress:
        _stress_wrap(picked)
    return _personalized_order(picked, profile["weak_tags"])


def pick_replacement(
    domain: str,
    difficulty: str,
    used_ids: set[int],
    prefer_category: str | None = None,
    parsed: dict | None = None,
    user_id: int | None = None,
) -> dict | None:
    """自适应难度补题：同方向优先已审核题库，取不到再回退静态题库。

    以前只读静态列表，管理端导入的题永远当不了补题候选。
    """
    recent = _recent_used_ids(user_id, domain)
    pools = (
        _bank_questions(domain),
        [q for q in QUESTIONS if q.get("domain", "it") == domain],
    )
    for pool in pools:
        candidates = [
            question for question in pool
            if question["difficulty"] == difficulty
            and not _is_used(question["id"], used_ids)
        ]
        if prefer_category:
            same = [q for q in candidates if q["category"] == prefer_category]
            if same:
                candidates = same
        if not candidates:
            continue
        candidates = _fresh_first(candidates, recent)
        random.shuffle(candidates)
        # 稳定排序把近几场问过的整组压到最后，同组内仍是随机顺序。
        candidates.sort(key=lambda question: 0 if not _is_used(question["id"], recent) else 1)
        question = dict(candidates[0])
        question["text"] = _enrich_text(question, _project_name(parsed or {}))
        return question
    return None


# 六维覆盖目标反查题库类别：追问维度不靠题干预先覆盖，由追问链路承担。
SCORING_CATEGORIES = {
    "professional": ("project", "technical", "design"),
    "logic": ("problem_solving",),
    "expression": ("collab",),
    "job_match": ("motivation",),
    "professionalism": ("self_intro",),
    "adaptability": (),
}


def plan_for(count: int) -> list[str]:
    """对外暴露题量对应的类别编排，供面试蓝图与覆盖校验复用。"""
    return list(_plan_for(max(3, min(12, int(count or 5)))))


def pick_dimension_replacement(
    domain: str,
    scoring_dimension: str,
    used_ids: set[int],
    parsed: dict | None = None,
    user_id: int | None = None,
) -> dict | None:
    """按六维目标补题：同方向优先已审核题库，取不到再回退静态题库。"""
    categories = SCORING_CATEGORIES.get(scoring_dimension or "", ())
    if not categories:
        return None
    recent = _recent_used_ids(user_id, domain)
    pools = (
        _bank_questions(domain),
        [q for q in QUESTIONS if q.get("domain", "it") == domain],
    )
    for pool in pools:
        candidates = [
            question
            for question in pool
            if question["category"] in categories
            and not _is_used(question["id"], used_ids)
        ]
        if not candidates:
            continue
        candidates = _fresh_first(candidates, recent)
        candidates.sort(
            key=lambda question: (
                0 if not _is_used(question["id"], recent or set()) else 1,
                0 if question.get("bank_id") else 1,
            )
        )
        question = dict(candidates[0])
        question["text"] = _enrich_text(question, _project_name(parsed or {}))
        question["focus"] = False
        return question
    return None
