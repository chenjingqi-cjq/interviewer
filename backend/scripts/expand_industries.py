"""
扩充行业与题库脚本：
  1. 新增 10 个 domain × 4 个岗位 = 40 个岗位
  2. 新增 10 个 domain × 35 道题 = 350 道题库
  3. 补齐 8 个现有 domain 每题类 ≥ 5 道

使用: python expand_industries.py [--positions-only] [--questions-only] [--fill-only]
"""
from __future__ import annotations
import os

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import pymysql

DB_CONFIG = dict(
    host="127.0.0.1",
    port=3306,
    user="teae",
    password=os.environ.get("MYSQL_PASSWORD", ""),
    database="teae",
    charset="utf8mb4",
    cursorclass=pymysql.cursors.DictCursor,
)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# ============== 10 个新行业 × 4 个岗位 ==============
NEW_POSITIONS = [
    # --- agriculture 农业 ---
    {
        "domain": "agriculture", "industry": "农业",
        "positions": [
            ("农业技术推广员", "绿源农业科技有限公司", "农学、园艺、植保相关专业，负责新品种、新技术的试验示范与推广应用",
             ["农业技术", "推广培训", "田间试验", "数据分析", "沟通协调"]),
            ("农产品质量检测员", "中农检测认证中心", "负责果蔬、粮油等农产品的理化指标、农药残留、重金属检测",
             ["仪器分析", "液相色谱", "气相色谱", "抽样检测", "质量标准"]),
            ("智慧农业工程师", "农芯科技有限公司", "负责物联网、无人机、大数据在农业生产中的应用方案设计与实施",
             ["物联网", "传感网络", "Python", "数据分析", "硬件调试"]),
            ("畜牧业兽医", "现代化养殖场", "负责畜禽疾病诊疗、疫苗接种、疫病防控、养殖健康管理",
             ["动物医学", "疾病诊断", "疫苗接种", "防疫管理", "化验分析"]),
        ],
    },
    # --- aerospace 航空航天 ---
    {
        "domain": "aerospace", "industry": "航空航天",
        "positions": [
            ("航空电子系统工程师", "中航工业集团", "负责航电系统架构设计、信号处理、总线通信与飞行控制软件开发",
             ["嵌入式开发", "VHDL", "C/C++", "航空总线", "控制系统"]),
            ("航天结构设计师", "中国航天科技集团", "负责卫星、火箭结构设计、有限元分析、材料选型与制造工艺",
             ["结构设计", "有限元", "CAD", "复合材料", "力学分析"]),
            ("飞行仿真工程师", "航空工业计算所", "负责飞行仿真系统建模、仿真器开发、飞行品质评估与训练系统",
             ["建模与仿真", "MATLAB/Simulink", "实时系统", "飞行力学", "C++"]),
            ("航空发动机测试工程师", "中国航发集团", "负责航空发动机台架试验、性能测试、故障诊断与数据分析",
             ["测试测量", "传感器", "数据采集", "发动机原理", "故障诊断"]),
        ],
    },
    # --- maritime 船舶海洋 ---
    {
        "domain": "maritime", "industry": "船舶海洋",
        "positions": [
            ("船舶电气设计工程师", "沪东中华造船", "负责船舶电气系统设计、配电方案、自动化系统集成与选型",
             ["电气设计", "AutoCAD", "PLC", "船舶规范", "电力系统"]),
            ("海洋工程结构工程师", "中国船舶工业集团", "负责海洋平台、水下结构物设计、海底管道设计与强度分析",
             ["结构设计", "海洋工程", "有限元", "管道设计", "材料力学"]),
            ("船舶轮机长/轮机工程师", "远洋运输集团", "负责船舶主机、辅机、动力系统运维、机舱管理与安全航行",
             ["船舶动力", "柴油机", "液压系统", "机舱管理", "安全规范"]),
            ("航海技术/船舶驾驶员", "中远海运集团", "负责船舶航行值班、导航定位、避碰操作、船舶安全与货物管理",
             ["航海技术", "雷达导航", "避碰规则", "GMDSS", "船舶管理"]),
        ],
    },
    # --- textile 纺织服装 ---
    {
        "domain": "textile", "industry": "纺织服装",
        "positions": [
            ("服装设计师", "海澜之家设计中心", "负责服装系列设计、款式开发、面料选型、打版指导与市场定位",
             ["服装设计", "面料知识", "打版", "色彩搭配", "时尚趋势"]),
            ("纺织工艺工程师", "恒力石化纺织事业部", "负责纺纱、织造、染整工艺优化、设备调试、质量控制",
             ["纺织工艺", "织造", "染整", "设备调试", "QA/QC"]),
            ("服装制版师", "报喜鸟股份", "负责服装结构制版、放码、排料、生产工艺单编写与样品制作",
             ["服装制版", "放码", "排料", "工艺单", "样衣制作"]),
            ("品牌买手/商品规划师", "ZARA中国采购中心", "负责采购计划制定、供应商管理、库存分析、销售数据分析",
             ["商品规划", "数据分析", "供应商管理", "库存管理", "时尚趋势"]),
        ],
    },
    # --- food_beverage 食品饮料 ---
    {
        "domain": "food_beverage", "industry": "食品饮料",
        "positions": [
            ("食品研发工程师", "农夫山泉研发中心", "负责新品配方开发、工艺优化、稳定性测试、感官评价",
             ["食品化学", "配方开发", "HACCP", "感官评价", "工艺优化"]),
            ("食品质量安全专员", "伊利集团", "负责原料验收、过程监控、成品检验、GMP执行与第三方审核",
             ["质量安全", "GMP", "HACCP", "微生物检验", "法规合规"]),
            ("乳品工艺工程师", "蒙牛乳业", "负责乳制品生产工艺设计、设备选型、产能提升与成本优化",
             ["乳品工艺", "UHT", "发酵工艺", "设备工程", "成本优化"]),
            ("饮品调香师/风味开发", "康师傅饮品", "负责饮料风味配方开发、香精香料应用、口感调试与竞品分析",
             ["风味化学", "感官品评", "配方调试", "竞品分析", "调香技艺"]),
        ],
    },
    # --- consumer_electronics 家电消费电子 ---
    {
        "domain": "consumer_electronics", "industry": "家电消费电子",
        "positions": [
            ("家电硬件设计工程师", "美的集团", "负责空调、冰箱、洗衣机等家电产品硬件设计、原理图绘制、PCB Layout",
             ["硬件设计", "原理图", "PCB", "ARM/MCU", "EMC整改"]),
            ("消费电子产品经理", "小米生态链", "负责智能硬件产品规划、需求分析、项目推动、供应链管理",
             ["产品规划", "用户研究", "供应链", "数据分析", "项目管理"]),
            ("家电嵌入式软件开发", "格力电器", "负责家电产品固件开发、电机控制、通信协议、OTA升级",
             ["嵌入式", "C语言", "FreeRTOS", "电机控制", "OTA"]),
            ("家电可靠性工程师", "海尔集团", "负责产品可靠性测试、失效分析、寿命评估、ROHS/REACH合规",
             ["可靠性工程", "失效分析", "环境测试", "DOE", "合规认证"]),
        ],
    },
    # --- home_decoration 家居建材 ---
    {
        "domain": "home_decoration", "industry": "家居建材",
        "positions": [
            ("室内设计师", "东易日盛装饰", "负责家装项目方案设计、效果图制作、材料选型、施工跟进",
             ["室内设计", "3DMAX", "CAD", "材料知识", "项目管理"]),
            ("定制家具设计师", "索菲亚家居", "负责定制衣柜/橱柜方案设计、测量、报价、下单与安装跟进",
             ["家具设计", "测量", "报价", "AutoCAD", "客户沟通"]),
            ("建材销售经理", "东方雨虹", "负责建材产品渠道拓展、经销商管理、工程项目对接与团队管理",
             ["渠道开发", "经销商管理", "大客户", "销售团队", "工程项目"]),
            ("安装/工艺工程师", "金牌橱柜", "负责橱柜/衣柜安装工艺标准制定、安装团队培训、售后问题处理",
             ["安装工艺", "培训", "售后", "现场测量", "质量控制"]),
        ],
    },
    # --- sports_fitness 体育健身 ---
    {
        "domain": "sports_fitness", "industry": "体育健身",
        "positions": [
            ("健身教练/私教", "威尔士健身", "负责会员一对一私教课程、体能评估、训练计划制定、营养指导",
             ["体能训练", "解剖学", "营养学", "沟通技巧", "课程设计"]),
            ("运动康复师", "中健银座", "负责运动损伤评估、康复训练方案制定、手法治疗、体能恢复",
             ["运动解剖", "康复训练", "手法治疗", "评估", "运动生理"]),
            ("体育赛事运营", "万达体育", "负责赛事策划、招商执行、媒体传播、现场执行、数据分析",
             ["赛事策划", "招商", "媒体传播", "项目管理", "数据分析"]),
            ("体育用品产品经理", "安踏集团", "负责运动装备产品规划、技术创新、市场调研、供应链协同",
             ["产品规划", "用户洞察", "运动科技", "供应链", "竞品分析"]),
        ],
    },
    # --- law 法律律所 ---
    {
        "domain": "law", "industry": "法律",
        "positions": [
            ("律师/诉讼律师", "金杜律师事务所", "负责民商事诉讼、仲裁案件代理、法律文书撰写、案件策略制定",
             ["民商法", "诉讼技巧", "法律文书", "案例研究", "庭审技巧"]),
            ("公司法务", "字节跳动", "负责合同审核、公司合规、知识产权管理、员工法律培训与纠纷处理",
             ["合同审查", "公司法", "知识产权", "合规管理", "劳动法"]),
            ("知识产权律师", "集佳知识产权", "负责专利申请、商标注册、版权登记、知识产权诉讼与许可",
             ["专利法", "商标法", "版权", "专利撰写", "侵权分析"]),
            ("合规风控专员", "蚂蚁集团", "负责企业合规体系建设、风险识别、内控审计、监管合规对接",
             ["合规管理", "风险评估", "内控", "审计", "金融监管"]),
        ],
    },
    # --- mom_baby 母婴儿童 ---
    {
        "domain": "mom_baby", "industry": "母婴儿童",
        "positions": [
            ("母婴产品经理", "Babycare", "负责母婴产品规划、用户研究、需求分析、品牌定位与营销推广",
             ["产品规划", "用户研究", "市场分析", "品牌营销", "母婴行业"]),
            ("育婴师/育儿嫂", "爱婴室", "负责婴幼儿护理、早教启蒙、辅食制作、健康监测与家长沟通",
             ["婴幼儿护理", "早教", "辅食", "健康管理", "沟通"]),
            ("儿童教育课程顾问", "新东方儿童", "负责课程推荐、家长沟通、试听转化、续费管理与学员服务",
             ["销售技巧", "课程产品", "客户关系", "续费管理", "教育培训"]),
            ("母婴电商运营", "蜜芽宝贝", "负责店铺运营、活动策划、流量获取、数据分析与库存管理",
             ["电商运营", "活动策划", "数据分析", "推广投放", "库存管理"]),
        ],
    },
]


def get_existing_titles(cur) -> set:
    cur.execute("SELECT title FROM positions")
    return {row[0] for row in cur.fetchall()}


def insert_positions(cur):
    existing = get_existing_titles(cur)
    inserted, skipped = 0, 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sql = (
        "INSERT INTO positions "
        "(title, company, industry, city, education, experience, jd_text, skills_json, "
        "domain, status, created_at, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'active', %s, %s)"
    )
    for block in NEW_POSITIONS:
        domain = block["domain"]
        industry = block["industry"]
        for title, company, jd, skills in block["positions"]:
            if title in existing:
                print(f"  [SKIP] 已存在: {title}")
                skipped += 1
                continue
            skills_json = json.dumps(skills, ensure_ascii=False)
            cur.execute(
                sql,
                (title, company, industry, "全国", "本科", "3-5年", jd, skills_json,
                 domain, now, now),
            )
            print(f"  [OK] {domain} / {title}")
            inserted += 1
    print(f"\n岗位插入完成：新增 {inserted}，跳过重复 {skipped}")
    return inserted


# ============== 题库插入 ==============
def load_new_questions() -> dict:
    """从 question_data.py 加载 10 个新 domain 的题库"""
    try:
        from question_data import NEW_QUESTIONS as qs
        print(f"已从 question_data.py 加载 {len(qs)} 个 domain 的题库")
        return qs
    except ImportError as e:
        print(f"[WARN] question_data.py 未找到: {e}")
        return {}


def insert_questions(cur, questions_by_domain: dict):
    inserted = 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sql = (
        "INSERT INTO question_bank_items "
        "(type, difficulty, text, hint, reference_answer, skill_tags_json, "
        "domain, status, source, version, created_at, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, 'approved', 'manual', 1, %s, %s)"
    )
    for domain, qs in questions_by_domain.items():
        domain_ins = 0
        for q in qs:
            cur.execute(
                sql,
                (q["type"], q["difficulty"], q["text"], q.get("hint", ""),
                 q.get("reference_answer", ""),
                 json.dumps(q.get("skill_tags", []), ensure_ascii=False),
                 domain, now, now),
            )
            domain_ins += 1
        print(f"  [OK] {domain}: {domain_ins} 道题")
        inserted += domain_ins
    print(f"\n题库插入完成：新增 {inserted} 道")
    return inserted


# ============== 补齐现有 domain 每题类 ≥ 5 ==============
FILL_DOMAINS = ["consulting", "gaming", "telecom", "real_estate",
                "petrochemical", "hospitality", "media", "automotive"]
ALL_TYPES = ["technical", "design", "problem_solving", "collab",
             "project", "motivation", "self_intro"]


def check_and_fill(cur):
    """检查 8 个 domain 每题类数量，不足 5 道则补齐"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sql_insert = (
        "INSERT INTO question_bank_items "
        "(type, difficulty, text, hint, reference_answer, skill_tags_json, "
        "domain, status, source, version, created_at, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, 'approved', 'fill', 1, %s, %s)"
    )

    from fill_data import FILL_QUESTIONS, get_fill_questions
    total_added = 0

    for domain in FILL_DOMAINS:
        print(f"\n检查 {domain}:")
        cur.execute(
            "SELECT type, COUNT(*) AS cnt FROM question_bank_items "
            "WHERE domain = %s AND status = 'approved' GROUP BY type",
            (domain,),
        )
        existing = {row["type"]: row["cnt"] for row in cur.fetchall()}
        for qtype in ALL_TYPES:
            current = existing.get(qtype, 0)
            need = max(0, 5 - current)
            if need == 0:
                print(f"  {qtype}: {current} ✓")
                continue
            # 从 fill_data 获取该 domain + type 的补充题
            fills = get_fill_questions(domain, qtype, need)
            for q in fills:
                cur.execute(
                    sql_insert,
                    (q["type"], q["difficulty"], q["text"], q.get("hint", ""),
                     q.get("reference_answer", ""),
                     json.dumps(q.get("skill_tags", []), ensure_ascii=False),
                     domain, now, now),
                )
            total_added += len(fills)
            print(f"  {qtype}: {current} → {current + len(fills)} (+{len(fills)})")

    print(f"\n补齐完成：新增 {total_added} 道")
    return total_added


# ============== 主流程 ==============
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--positions-only", action="store_true", help="只插入新岗位")
    parser.add_argument("--questions-only", action="store_true", help="只插入新题库")
    parser.add_argument("--fill-only", action="store_true", help="只补齐现有题库")
    parser.add_argument("--dry-run", action="store_true", help="只打印不执行")
    args = parser.parse_args()

    do_positions = not args.questions_only and not args.fill_only
    do_questions = not args.positions_only and not args.fill_only
    do_fill = not args.positions_only and not args.questions_only

    print("=" * 60)
    print("行业扩充与题库补齐脚本")
    print(f"  岗位: {'是' if do_positions else '否'}  "
          f"新题库: {'是' if do_questions else '否'}  "
          f"补齐: {'是' if do_fill else '否'}")
    print("=" * 60)

    conn = pymysql.connect(**DB_CONFIG)
    conn.begin()

    try:
        cur = conn.cursor()

        if do_positions:
            print("\n--- 步骤 1: 插入 40 个新岗位 ---")
            insert_positions(cur)

        if do_questions:
            print("\n--- 步骤 2: 插入 350 道新题库 ---")
            new_qs = load_new_questions()
            if new_qs:
                insert_questions(cur, new_qs)
            else:
                print("跳过：question_data.py 未加载")

        if do_fill:
            print("\n--- 步骤 3: 补齐 8 个现有 domain ---")
            check_and_fill(cur)

        if args.dry_run:
            conn.rollback()
            print("\n[DRY-RUN] 已回滚，未提交")
        else:
            conn.commit()
            print("\n[OK] 全部完成，已提交到数据库")

        # 最终校验
        cur.execute("SELECT COUNT(DISTINCT domain) AS c FROM positions")
        domains = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(*) AS c FROM positions")
        positions = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(*) AS c FROM question_bank_items WHERE status='approved'")
        questions = cur.fetchone()["c"]
        print(f"\n{'='*40}")
        print(f"最终状态:")
        print(f"  domain 数量: {domains}")
        print(f"  岗位数量:   {positions}")
        print(f"  题库数量:   {questions} (approved)")

    except Exception as exc:
        conn.rollback()
        print(f"\n[ERROR] 执行失败已回滚: {exc}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
