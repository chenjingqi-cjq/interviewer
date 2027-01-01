"""MySQL 数据访问层：建表脚本、连接与 JSON 字段辅助。

SQL 写法保持 SQLite 时代的风格（`?` 占位符、`row["col"]`、`cursor.lastrowid`），
方言差异由 app.mysql_client 统一处理，业务模块不需要感知驱动。
"""

from __future__ import annotations

import json
import logging
import os
import secrets
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .mysql_client import (  # noqa: F401  IntegrityError/OperationalError 供业务按 db 层捕获
    Connection,
    DatabaseError,
    IntegrityError,
    OperationalError,
    ProgrammingError,
    connect,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BACKEND_DIR / "data"
RECORDINGS_DIR = DATA_DIR / "recordings"

# 建表脚本：由原 SQLite SCHEMA 逐字段翻译而来，类型与索引一一对应。
SCHEMA_PATH = Path(__file__).with_name("schema_mysql.sql")
SCHEMA_SQL = SCHEMA_PATH.read_text(encoding="utf-8")


def recording_file(stored: str) -> Path:
    """recordings.file_path 存相对 RECORDINGS_DIR 的 posix 路径。

    绝对路径会把部署环境写进数据库：本地跑记的是 D:\\...，切到 Docker
    （/app/backend/data）后全部录像都会定位失败。
    """
    return RECORDINGS_DIR / stored


# 数据归属：无主的历史业务数据统一归给默认账号。
_USER_TABLES = (
    "resumes",
    "screenings",
    "interviews",
    "batches",
    "job_templates",
    "training_plans",
)

def _ensure_builtin_roles(conn: Connection) -> None:
    """初始化内置角色与权限。"""
    now = datetime.now().isoformat(timespec="seconds")
    builtin = [
        (
            "admin",
            "管理员",
            "系统管理员，拥有全部权限",
            ["*"],
        ),
        (
            "operator",
            "运营",
            "内容与配置运营，不含系统管理与用户管理",
            [
                "dashboard", "users:view", "positions", "questions", "knowledge",
                "templates", "scoring", "moderation", "feedback", "funnel",
                "ops", "dimensions", "capmodels", "dicts", "jobs", "ailogs",
            ],
        ),
        (
            "auditor",
            "审计员",
            "只读审计与数据查看",
            [
                "dashboard", "users:view", "positions:view", "questions:view",
                "knowledge:view", "templates:view", "scoring:view", "moderation:view",
                "feedback:view", "funnel:view", "ops:view", "dimensions:view",
                "capmodels:view", "dicts:view", "jobs:view", "ailogs:view",
            ],
        ),
    ]
    for code, name, description, permissions in builtin:
        existing = conn.execute("SELECT id FROM roles WHERE code = ?", (code,)).fetchone()
        if existing is None:
            conn.execute(
                "INSERT INTO roles (code, name, description, permissions_json, builtin, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                (code, name, description, json.dumps(permissions, ensure_ascii=False), now, now),
            )
        else:
            conn.execute(
                "UPDATE roles SET name = ?, description = ?, permissions_json = ?, "
                "updated_at = ? WHERE code = ?",
                (name, description, json.dumps(permissions, ensure_ascii=False), now, code),
            )
    # 历史账号迁移：role=admin 且无 role_id 的绑定到内置 admin 角色。
    admin_role = conn.execute("SELECT id FROM roles WHERE code = 'admin'").fetchone()
    if admin_role is not None:
        admin_role_id = admin_role["id"] if hasattr(admin_role, "keys") else admin_role[0]
        conn.execute(
            "UPDATE users SET role_id = ? WHERE role = 'admin' AND role_id IS NULL",
            (admin_role_id,),
        )


def ensure_template_version_snapshots(conn: Connection) -> None:
    """为既有模板补一份初始版本快照。"""
    cur = conn.execute("SELECT * FROM interview_templates ORDER BY id")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, record)) for record in cur.fetchall()]
    for row in rows:
        existing = conn.execute(
            "SELECT 1 FROM interview_template_versions WHERE template_id = ? AND version = ?",
            (row["id"], row["version"]),
        ).fetchone()
        if existing is not None:
            continue
        conn.execute(
            "INSERT INTO interview_template_versions (template_id, version, name, "
            "domain, question_count, duration_minutes, difficulty, followup_layers, "
            "dimension_weights_json, opening_text, closing_text, status, snapshot_at, "
            "created_by, created_by_name, change_note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row["id"],
                row["version"],
                row["name"],
                row["domain"],
                row["question_count"],
                row["duration_minutes"],
                row["difficulty"],
                row["followup_layers"],
                row["dimension_weights_json"],
                row["opening_text"],
                row["closing_text"],
                row["status"],
                row["updated_at"] or row["created_at"],
                None,
                "",
                "初始版本",
            ),
        )


DEFAULT_USERNAME = "local"
DEFAULT_NICKNAME = "本地用户"

logger = logging.getLogger("app.db")


def default_admin_credentials() -> tuple[str, str, bool]:
    """默认管理员账号只从环境变量读取口令；未设置时生成一次性随机口令。

    绝不允许在源码里内置可用的默认口令。随机口令会在首次建号时写一条
    warning 日志，部署者必须登录后立即修改。
    """
    username = (os.environ.get("DEFAULT_ADMIN_USERNAME") or DEFAULT_USERNAME).strip()
    password = (os.environ.get("DEFAULT_ADMIN_PASSWORD") or "").strip()
    generated = not password
    if generated:
        password = secrets.token_urlsafe(12)
    return username or DEFAULT_USERNAME, password, generated


def ensure_default_account(conn: Connection) -> int | None:
    """首次启动（users 为空）时创建默认管理员账号，并把既有无归属数据迁移给它。

    只在用户表为空时创建 admin；既有同名账号不会被自动提权，避免抢注用户名后
    通过重启获得管理员权限。
    """
    username, password, generated = default_admin_credentials()
    existing = conn.execute(
        "SELECT id, role FROM users WHERE username = ?", (username,)
    ).fetchone()
    if existing is not None:
        # 不能按用户名把既有账号静默提权：否则任何人抢注配置里的管理员用户名，
        # 重启后就能拿到 admin。需要提权时由现有管理员在后台显式操作。
        if existing["role"] != "admin":
            logger.warning(
                "default_admin_not_elevated username=%s role=%s "
                "如需管理员权限，请用现有管理员账号在后台调整角色",
                username,
                existing["role"],
            )
        return int(existing["id"])
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        logger.warning(
            "default_admin_skipped username=%s 用户表非空，未自动创建管理员",
            username,
        )
        return None

    from .services.auth import hash_password

    if generated:
        logger.warning(
            "default_admin_generated username=%s password=%s "
            "请立即登录并修改密码；生产环境请设置 DEFAULT_ADMIN_PASSWORD",
            username,
            password,
        )
    created_at = datetime.now().isoformat(timespec="seconds")
    cursor = conn.execute(
        "INSERT INTO users (username, password_hash, nickname, role, status, "
        "is_guest, created_at) VALUES (?, ?, ?, 'admin', 'active', 0, ?)",
        (
            username,
            hash_password(password),
            DEFAULT_NICKNAME,
            created_at,
        ),
    )
    user_id = int(cursor.lastrowid)
    for table in _USER_TABLES:
        if table == "job_templates":
            # 内置模板保持 user_id 为空表示全局模板，仅归入既有自建模板。
            conn.execute(
                "UPDATE job_templates SET user_id = ? WHERE user_id IS NULL "
                "AND builtin = 0",
                (user_id,),
            )
        else:
            conn.execute(
                f"UPDATE {table} SET user_id = ? WHERE user_id IS NULL", (user_id,)
            )
    return user_id


# 岗位库 seed：内置模板补充企业/城市等默认值，另补 4 条常见岗位。
_POSITION_DEFAULTS = {
    "后端工程师": ("星河科技", "互联网", "北京", "本科", "3-5 年"),
    "前端工程师": ("云帆互联", "互联网", "上海", "本科", "1-3 年"),
    "数据分析师": ("数联智能", "人工智能", "杭州", "本科", "1-3 年"),
    "水生动物医学": ("蓝海生物", "农林牧渔", "广州", "本科", "不限"),
    "水产养殖": ("碧水渔业", "农林牧渔", "湛江", "大专", "1-3 年"),
    "鱼病防治": ("清源水产", "农林牧渔", "海口", "大专", "不限"),
}

_EXTRA_POSITIONS = [
    {
        "title": "Java 后端开发",
        "company": "云启科技",
        "industry": "互联网",
        "city": "深圳",
        "education": "本科",
        "experience": "3-5 年",
        "domain": "it",
        "skills": ["Java", "Spring Boot", "MySQL", "Redis", "微服务", "Kafka"],
        "jd_text": (
            "岗位职责：\n"
            "1. 负责交易核心链路的后端服务设计与开发；\n"
            "2. 优化接口性能与数据库访问，保障高并发稳定性；\n"
            "3. 参与技术方案评审与线上问题排查。\n"
            "任职要求：\n"
            "1. 3 年以上 Java 后端开发经验；\n"
            "2. 熟悉 Spring Boot、MySQL、Redis 与消息队列；\n"
            "3. 有微服务与分布式系统实践经验者优先。"
        ),
    },
    {
        "title": "Web 前端开发",
        "company": "星野网络",
        "industry": "互联网",
        "city": "成都",
        "education": "本科",
        "experience": "1-3 年",
        "domain": "it",
        "skills": ["JavaScript", "TypeScript", "React", "CSS", "Webpack"],
        "jd_text": (
            "岗位职责：\n"
            "1. 负责中后台产品的前端开发与体验优化；\n"
            "2. 参与组件库与前端工程化建设；\n"
            "3. 与设计和后端协作完成需求交付。\n"
            "任职要求：\n"
            "1. 1 年以上前端开发经验，熟悉 React 或 Vue；\n"
            "2. 掌握 JavaScript/TypeScript、CSS 与构建工具；\n"
            "3. 有可视化或低代码项目经验者优先。"
        ),
    },
    {
        "title": "数据分析工程师",
        "company": "数联智能",
        "industry": "人工智能",
        "city": "杭州",
        "education": "本科",
        "experience": "1-3 年",
        "domain": "it",
        "skills": ["SQL", "Python", "Pandas", "统计学", "Tableau"],
        "jd_text": (
            "岗位职责：\n"
            "1. 建设业务指标体系与数据看板；\n"
            "2. 通过数据分析定位问题并输出改进建议；\n"
            "3. 支持业务团队自助取数与专题分析。\n"
            "任职要求：\n"
            "1. 1 年以上数据分析经验，熟练使用 SQL 与 Python；\n"
            "2. 掌握常见统计方法与可视化工具；\n"
            "3. 有增长分析或用户行为分析经验者优先。"
        ),
    },
    {
        "title": "水生动物兽医",
        "company": "蓝海生物",
        "industry": "农林牧渔",
        "city": "上海",
        "education": "硕士",
        "experience": "3-5 年",
        "domain": "aquatic",
        "skills": ["水生动物医学", "病理", "病原检测", "药敏试验", "疫苗", "生物安全"],
        "jd_text": (
            "岗位职责：\n"
            "1. 负责养殖场疫病诊断、用药方案制定与效果评估；\n"
            "2. 组织病原检测、药敏试验与流行病学调查；\n"
            "3. 建立生物安全与免疫程序标准并培训一线人员。\n"
            "任职要求：\n"
            "1. 水生动物医学或兽医相关专业硕士及以上学历；\n"
            "2. 3 年以上水产疫病防控一线经验；\n"
            "3. 持有执业兽医（水生生物类）资格者优先。"
        ),
    },
]

# 默认评分规则：面试官现有六维为等权汇总，这里换算成整数百分比。
_DEFAULT_DIMENSION_WEIGHTS = {
    "professional": 17,
    "logic": 17,
    "expression": 17,
    "job_match": 17,
    "adaptability": 16,
    "professionalism": 16,
}
_DEFAULT_GRADE_RANGES = [
    {"min": 80, "grade": "strong_hire", "label": "强烈推荐"},
    {"min": 65, "grade": "hire", "label": "推荐"},
    {"min": 50, "grade": "hold", "label": "待定"},
    {"min": 0, "grade": "no_hire", "label": "不推荐"},
]
_DEFAULT_REPORT_MODULES = {
    "overview": True,
    "dimensions": True,
    "questions": True,
    "suggestions": True,
    "knowledge_points": True,
    "playback": True,
}


def _seed_positions(conn: Connection) -> None:
    if conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0]:
        return
    now = datetime.now().isoformat(timespec="seconds")
    templates = conn.execute(
        "SELECT title, jd_text, skills_json, domain FROM job_templates "
        "ORDER BY builtin DESC, id ASC"
    ).fetchall()
    for row in templates:
        company, industry, city, education, experience = _POSITION_DEFAULTS.get(
            row["title"], ("合作企业", "互联网", "不限", "本科", "不限")
        )
        conn.execute(
            "INSERT INTO positions (title, company, industry, city, education, "
            "experience, jd_text, skills_json, domain, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)",
            (
                row["title"],
                company,
                industry,
                city,
                education,
                experience,
                row["jd_text"],
                row["skills_json"],
                row["domain"] or "it",
                now,
                now,
            ),
        )
    for item in _EXTRA_POSITIONS:
        conn.execute(
            "INSERT INTO positions (title, company, industry, city, education, "
            "experience, jd_text, skills_json, domain, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)",
            (
                item["title"],
                item["company"],
                item["industry"],
                item["city"],
                item["education"],
                item["experience"],
                item["jd_text"],
                dumps(item["skills"]),
                item["domain"],
                now,
                now,
            ),
        )


def _seed_question_bank(conn: Connection) -> None:
    """按 (domain, text) 幂等补种内置题库。

    原来只在表为空时写入：以后往 QUESTIONS 里加题，对已有部署完全无效，
    只能靠删表重种。已下架或驳回过的行仍占着同一个 text，不会被重新塞回去。
    """
    from .services.question_bank import QUESTIONS

    existing = {
        (row[0], row[1])
        for row in conn.execute("SELECT domain, text FROM question_bank_items")
    }
    now = datetime.now().isoformat(timespec="seconds")
    for question in QUESTIONS:
        text = question.get("text") or ""
        domain = question.get("domain") or "it"
        if not text.strip() or (domain, text) in existing:
            continue
        existing.add((domain, text))
        conn.execute(
            "INSERT INTO question_bank_items (knowledge_point_id, type, difficulty, "
            "text, hint, reference_answer, skill_tags_json, domain, status, source, "
            "version, created_at, updated_at) VALUES (NULL, ?, ?, ?, ?, '', ?, ?, "
            "'approved', 'builtin', 1, ?, ?)",
            (
                question.get("category") or "",
                question.get("difficulty") or "mid",
                text,
                question.get("hint") or "",
                dumps(question.get("skill_tags") or []),
                domain,
                now,
                now,
            ),
        )


def _seed_scoring_rule(conn: Connection) -> None:
    if conn.execute("SELECT COUNT(*) FROM scoring_rules").fetchone()[0]:
        return
    conn.execute(
        "INSERT INTO scoring_rules (name, dimension_weights_json, grade_ranges_json, "
        "report_modules_json, is_active, version, created_at) "
        "VALUES ('默认规则', ?, ?, ?, 1, 1, ?)",
        (
            dumps(_DEFAULT_DIMENSION_WEIGHTS),
            dumps(_DEFAULT_GRADE_RANGES),
            dumps(_DEFAULT_REPORT_MODULES),
            datetime.now().isoformat(timespec="seconds"),
        ),
    )


# 能力维度 seed：与面试官六维一一对应，运营可在此扩展新维度。
_DEFAULT_CAPABILITY_DIMENSIONS = [
    ("专业知识", "岗位相关专业知识掌握深度与广度", "概念准确、能结合项目举例、答到关键点得分高", 10, 30),
    ("逻辑思维", "分析问题的条理性、结构化与推理能力", "结构清晰、因果严谨、能分层次展开得分高", 10, 30),
    ("表达沟通", "语言表达清晰度、凝练度与互动感", "表达流畅、重点突出、无长时间卡顿得分高", 10, 30),
    ("岗位匹配", "经历、技能与目标岗位 JD 的匹配程度", "经历与 JD 关键词命中多、动机明确得分高", 10, 30),
    ("应变追问", "面对追问与压力题的临场应变能力", "追问下能自圆其说、补充细节、不回避得分高", 5, 20),
    ("职业素养", "职业规划、价值观与团队协作意识", "规划清晰、态度积极、价值导向正得分高", 5, 20),
]

# 系统字典 seed：题型、难度、岗位族与评级档位等基础枚举。
_DEFAULT_SYS_DICTS = [
    ("question_type", "behavioral", "行为面", "", 1),
    ("question_type", "professional", "专业面", "", 2),
    ("question_type", "situational", "情景面", "", 3),
    ("question_type", "stress", "压力面", "", 4),
    ("difficulty", "basic", "基础", "", 1),
    ("difficulty", "mid", "进阶", "", 2),
    ("difficulty", "hard", "高难", "", 3),
    ("difficulty", "adaptive", "自适应", "", 4),
    ("job_family", "it", "互联网技术", "", 1),
    ("job_family", "aquatic", "水生医学", "", 2),
    ("grade", "excellent", "优秀", "85", 1),
    ("grade", "good", "良好", "70", 2),
    ("grade", "pass", "合格", "60", 3),
    ("grade", "improve", "待提升", "0", 4),
    ("retention", "video_days", "视频保留天数", "30", 1),
    ("retention", "report_days", "报告保留天数", "730", 2),
    # 系统参数：运营后台「系统参数」页读写，同时在注册/游客/面试创建处生效。
    ("setting", "allow_register", "允许账号注册", "1", 1),
    ("setting", "allow_guest", "允许游客体验", "1", 2),
    ("setting", "max_interviews_per_day", "每人每日面试上限", "10", 3),
]

# 默认定时任务：报告补偿每小时，数据统计与过期清理每天，训练提醒每小时，
# 反馈超时扫描每天（超过 7 天未处理的用户反馈提醒管理员）。
_DEFAULT_SCHEDULED_JOBS = [
    ("报告补偿", "report_compensation", 60),
    ("数据统计", "data_stats", 1440),
    ("过期清理", "expiry_cleanup", 1440),
    ("训练提醒", "reminder", 60),
    ("反馈超时扫描", "feedback_sla", 1440),
]


def _seed_capability_dimensions(conn: Connection) -> None:
    if conn.execute("SELECT COUNT(*) FROM capability_dimensions").fetchone()[0]:
        return
    now = datetime.now().isoformat(timespec="seconds")
    for name, description, scoring_standard, weight_min, weight_max in (
        _DEFAULT_CAPABILITY_DIMENSIONS
    ):
        conn.execute(
            "INSERT INTO capability_dimensions (name, description, scoring_standard, "
            "weight_min, weight_max, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'active', ?, ?)",
            (name, description, scoring_standard, weight_min, weight_max, now, now),
        )


def _seed_sys_dicts(conn: Connection) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    for dict_type, dict_key, label, value, sort in _DEFAULT_SYS_DICTS:
        exists = conn.execute(
            "SELECT 1 FROM sys_dicts WHERE dict_type = ? AND dict_key = ?",
            (dict_type, dict_key),
        ).fetchone()
        if exists:
            continue
        conn.execute(
            "INSERT INTO sys_dicts (dict_type, dict_key, label, value, sort, status, "
            "created_at) VALUES (?, ?, ?, ?, ?, 'active', ?)",
            (dict_type, dict_key, label, value, sort, now),
        )


def _seed_scheduled_jobs(conn: Connection) -> None:
    """按 job_type 幂等补齐默认任务：老库升级后也能拿到新增任务。"""
    now = datetime.now().isoformat(timespec="seconds")
    for name, job_type, interval_minutes in _DEFAULT_SCHEDULED_JOBS:
        exists = conn.execute(
            "SELECT 1 FROM scheduled_jobs WHERE job_type = ?", (job_type,)
        ).fetchone()
        if exists:
            continue
        conn.execute(
            "INSERT INTO scheduled_jobs (name, job_type, enabled, interval_minutes, "
            "last_run_at, last_result, created_at) VALUES (?, ?, 1, ?, NULL, NULL, ?)",
            (name, job_type, interval_minutes, now),
        )


def seed_reference_data() -> None:
    """初始化参考数据：岗位、内置题库与默认评分规则（已存在则跳过）。"""
    with db_session() as conn:
        _seed_positions(conn)
        _seed_question_bank(conn)
        _seed_scoring_rule(conn)
        _seed_capability_dimensions(conn)
        _seed_sys_dicts(conn)
        _seed_scheduled_jobs(conn)


# positions 真实数据源增量列：老库启动时按需补齐，避免重建表。
_POSITION_SOURCE_COLUMNS = (
    ("source", "VARCHAR(64) NOT NULL DEFAULT 'generated'"),
    ("source_ref", "VARCHAR(191) NOT NULL DEFAULT ''"),
    ("source_url", "VARCHAR(512) NOT NULL DEFAULT ''"),
    ("salary", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("published_at", "VARCHAR(32) NOT NULL DEFAULT ''"),
    ("dedup_key", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("raw_json", "LONGTEXT NULL"),
)


def ensure_position_source_schema(conn: Connection) -> None:
    """positions 增量迁移：补来源/薪资/原始链接列与索引，并回填去重键。"""
    columns = {
        row["Field"] for row in conn.execute("SHOW COLUMNS FROM positions").fetchall()
    }
    for name, ddl in _POSITION_SOURCE_COLUMNS:
        if name not in columns:
            conn.execute(f"ALTER TABLE positions ADD COLUMN `{name}` {ddl}")
    indexes = {
        row["Key_name"] for row in conn.execute("SHOW INDEX FROM positions").fetchall()
    }
    if "idx_positions_source" not in indexes:
        conn.execute("CREATE INDEX idx_positions_source ON positions (source)")
    if "idx_positions_dedup" not in indexes:
        conn.execute("CREATE INDEX idx_positions_dedup ON positions (dedup_key)")
    # 历史数据没有去重键：用标题+公司+城市生成，供同步时幂等更新。
    conn.execute(
        "UPDATE positions SET dedup_key = SHA1(CONCAT(title, '|', company, '|', city)) "
        "WHERE dedup_key = '' OR dedup_key IS NULL"
    )


def ensure_question_code_schema(conn: Connection) -> None:
    """questions 增量迁移：技术双考核需要保存候选人提交的代码文本。"""
    columns = {
        row["Field"] for row in conn.execute("SHOW COLUMNS FROM questions").fetchall()
    }
    if "code_text" not in columns:
        conn.execute("ALTER TABLE questions ADD COLUMN `code_text` LONGTEXT NULL")


def ensure_report_progress_schema(conn: Connection) -> None:
    """reports 增量迁移：报告生成进度落库，刷新与重启后仍可读。"""
    columns = {
        row["Field"] for row in conn.execute("SHOW COLUMNS FROM reports").fetchall()
    }
    if "progress" not in columns:
        conn.execute("ALTER TABLE reports ADD COLUMN `progress` BIGINT NOT NULL DEFAULT 0")
    if "progress_updated_at" not in columns:
        conn.execute(
            "ALTER TABLE reports ADD COLUMN `progress_updated_at` VARCHAR(32) DEFAULT NULL"
        )


def _has_index(conn: Connection, table: str, name: str) -> bool:
    return any(
        row["Key_name"] == name
        for row in conn.execute(f"SHOW INDEX FROM `{table}`").fetchall()
    )


def ensure_guest_identity_schema(conn: Connection) -> None:
    """游客配额持久化：记录匿名游客凭据摘要和创建时 IP 摘要（不存原 IP）。"""
    columns = {
        row["Field"] for row in conn.execute("SHOW COLUMNS FROM users").fetchall()
    }
    if "guest_device_hash" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN `guest_device_hash` VARCHAR(64) DEFAULT NULL")
    if "guest_ip_hash" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN `guest_ip_hash` VARCHAR(64) DEFAULT NULL")
    if not _has_index(conn, "users", "idx_users_guest_device"):
        conn.execute("CREATE INDEX idx_users_guest_device ON users (guest_device_hash)")
    if not _has_index(conn, "users", "idx_users_guest_ip"):
        conn.execute("CREATE INDEX idx_users_guest_ip ON users (guest_ip_hash)")


def ensure_query_indexes(conn: Connection) -> None:
    """补齐按用户查询的索引，并为训练计划加唯一约束。"""
    if not _has_index(conn, "resumes", "idx_resumes_user"):
        conn.execute("CREATE INDEX idx_resumes_user ON resumes (user_id)")
    if not _has_index(conn, "batches", "idx_batches_user"):
        conn.execute(
            "CREATE INDEX idx_batches_user ON batches (user_id, created_at)"
        )
    # 历史列表 / 成长 / 周报：按用户取最近若干场，再按状态过滤。
    if not _has_index(conn, "interviews", "idx_interviews_user_created"):
        conn.execute(
            "CREATE INDEX idx_interviews_user_created ON interviews (user_id, created_at)"
        )
    if not _has_index(conn, "interviews", "idx_interviews_status_created"):
        conn.execute(
            "CREATE INDEX idx_interviews_status_created ON interviews (status, created_at)"
        )
    # 逐题读取固定按 idx 排序；报告固定取 is_current=1 的最新一份。
    if not _has_index(conn, "questions", "idx_questions_interview_idx"):
        conn.execute(
            "CREATE INDEX idx_questions_interview_idx ON questions (interview_id, idx)"
        )
    if not _has_index(conn, "reports", "idx_reports_interview_current"):
        conn.execute(
            "CREATE INDEX idx_reports_interview_current ON reports (interview_id, is_current)"
        )
    if not _has_index(conn, "report_feedback", "idx_report_feedback_interview"):
        conn.execute(
            "CREATE INDEX idx_report_feedback_interview ON report_feedback (interview_id, id)"
        )
    if not _has_index(conn, "training_plans", "uk_training_plan_item"):
        # 历史并发可能已写入重复计划：保留最早一条，再加唯一键。
        conn.execute(
            "DELETE t1 FROM training_plans t1 JOIN training_plans t2 "
            "ON t1.interview_id = t2.interview_id "
            "AND t1.day_index = t2.day_index "
            "AND LEFT(t1.knowledge_point, 191) = LEFT(t2.knowledge_point, 191) "
            "AND t1.id > t2.id"
        )
        conn.execute(
            "ALTER TABLE training_plans ADD UNIQUE KEY "
            "uk_training_plan_item (interview_id, knowledge_point(191), day_index)"
        )


def init_db() -> None:
    """建表 + 内置角色 + 模板版本快照；DDL 全是 IF NOT EXISTS，可反复启动。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    conn = get_conn()
    try:
        conn.executescript(SCHEMA_SQL)
        ensure_position_source_schema(conn)
        ensure_question_code_schema(conn)
        ensure_guest_identity_schema(conn)
        ensure_query_indexes(conn)
        ensure_report_progress_schema(conn)
        _ensure_builtin_roles(conn)
        ensure_template_version_snapshots(conn)
        conn.commit()
    finally:
        conn.close()


def get_conn() -> Connection:
    """取一条会话：连接在 mysql_client 里池化复用，close() 是归还而不是断开。"""
    return connect()


@contextmanager
def db_session():
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def loads(value, default=None):
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)
