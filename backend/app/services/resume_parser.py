"""简历文件校验、文本抽取与规则结构化解析。"""

from __future__ import annotations

import io
import re
from pathlib import Path

from docx import Document
from pypdf import PdfReader

from .archive_guard import ArchiveTooLarge, validate_office_archive

ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}
MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_TEXT_LENGTH = 50000
MIN_TEXT_LENGTH = 50

# 技能词表：键为别名（小写），值为输出去重后的标准名。
SKILL_MAP = {
    # 编程语言
    "python": "Python", "python3": "Python",
    "java": "Java",
    "javascript": "JavaScript", "js": "JavaScript",
    "typescript": "TypeScript", "ts": "TypeScript",
    "golang": "Go", "go": "Go",
    "c++": "C++", "cpp": "C++",
    "c#": "C#", "csharp": "C#",
    "c语言": "C", "c": "C",
    "rust": "Rust", "php": "PHP", "ruby": "Ruby", "kotlin": "Kotlin",
    "swift": "Swift", "scala": "Scala",
    "objective-c": "Objective-C", "objc": "Objective-C",
    "dart": "Dart", "lua": "Lua",
    "r语言": "R", "r": "R", "matlab": "MATLAB", "sql": "SQL",
    "shell": "Shell", "bash": "Bash", "powershell": "PowerShell",
    "html": "HTML", "html5": "HTML", "css": "CSS", "css3": "CSS",
    "sass": "Sass", "scss": "Sass", "less": "Less",
    # 前端
    "react": "React", "react.js": "React", "reactjs": "React",
    "vue": "Vue", "vue.js": "Vue", "vuejs": "Vue",
    "angular": "Angular", "angularjs": "Angular", "svelte": "Svelte",
    "next.js": "Next.js", "nextjs": "Next.js", "nuxt": "Nuxt.js",
    "jquery": "jQuery", "redux": "Redux",
    "tailwind": "Tailwind CSS", "tailwind css": "Tailwind CSS",
    "bootstrap": "Bootstrap", "webpack": "Webpack", "vite": "Vite",
    # 后端
    "node.js": "Node.js", "nodejs": "Node.js", "node": "Node.js",
    "express": "Express", "nestjs": "NestJS",
    "django": "Django", "flask": "Flask", "fastapi": "FastAPI",
    "spring boot": "Spring Boot", "springboot": "Spring Boot", "spring": "Spring",
    "gin": "Gin", "laravel": "Laravel", "rails": "Ruby on Rails",
    "ruby on rails": "Ruby on Rails",
    ".net": ".NET", "dotnet": ".NET", "asp.net": "ASP.NET",
    # 移动端
    "react native": "React Native", "flutter": "Flutter",
    "android": "Android", "ios": "iOS", "uni-app": "uni-app", "uniapp": "uni-app",
    # 数据库
    "mysql": "MySQL", "postgresql": "PostgreSQL", "postgres": "PostgreSQL",
    "oracle": "Oracle", "sql server": "SQL Server", "sqlserver": "SQL Server",
    "mongodb": "MongoDB", "mongo": "MongoDB", "redis": "Redis",
    "elasticsearch": "Elasticsearch", "clickhouse": "ClickHouse",
    "hbase": "HBase", "cassandra": "Cassandra", "sqlite": "SQLite",
    "neo4j": "Neo4j", "dynamodb": "DynamoDB",
    # 中间件 / DevOps
    "kafka": "Kafka", "rabbitmq": "RabbitMQ", "rocketmq": "RocketMQ",
    "nginx": "Nginx", "docker": "Docker",
    "kubernetes": "Kubernetes", "k8s": "Kubernetes",
    "jenkins": "Jenkins", "git": "Git",
    "github actions": "GitHub Actions", "gitlab ci": "GitLab CI",
    "terraform": "Terraform", "ansible": "Ansible",
    "prometheus": "Prometheus", "grafana": "Grafana",
    "elk": "ELK", "elastic stack": "ELK", "zabbix": "Zabbix",
    "helm": "Helm", "istio": "Istio", "ci/cd": "CI/CD",
    "微服务": "微服务", "分布式": "分布式", "高并发": "高并发",
    # 云
    "aws": "AWS", "amazon web services": "AWS", "azure": "Azure",
    "gcp": "Google Cloud", "google cloud": "Google Cloud",
    "阿里云": "阿里云", "腾讯云": "腾讯云", "华为云": "华为云",
    # 大数据 / AI
    "hadoop": "Hadoop", "spark": "Spark", "flink": "Flink", "hive": "Hive",
    "mapreduce": "MapReduce", "tensorflow": "TensorFlow", "pytorch": "PyTorch",
    "keras": "Keras", "pandas": "Pandas", "numpy": "NumPy",
    "scikit-learn": "Scikit-learn", "sklearn": "Scikit-learn",
    "opencv": "OpenCV", "nlp": "NLP", "自然语言处理": "NLP",
    "机器学习": "机器学习", "深度学习": "深度学习", "大模型": "大模型",
    "llm": "LLM", "数据分析": "数据分析", "数据挖掘": "数据挖掘",
    "数据可视化": "数据可视化",
    # 测试
    "junit": "JUnit", "pytest": "Pytest", "selenium": "Selenium",
    "jmeter": "JMeter", "postman": "Postman", "loadrunner": "LoadRunner",
    # 协议
    "restful": "RESTful", "rest api": "RESTful", "graphql": "GraphQL",
    "grpc": "gRPC", "websocket": "WebSocket", "oauth": "OAuth",
    "jwt": "JWT", "tcp/ip": "TCP/IP", "http": "HTTP", "https": "HTTPS",
    # 产品 / 软技能
    "产品设计": "产品设计", "需求分析": "需求分析", "项目管理": "项目管理",
    "团队协作": "团队协作", "沟通协调": "沟通协调", "沟通能力": "沟通能力",
    "跨部门协作": "跨部门协作", "领导力": "领导力", "文档撰写": "文档撰写",
    "敏捷开发": "敏捷开发", "scrum": "Scrum", "用户研究": "用户研究",
    "竞品分析": "竞品分析", "用户增长": "用户增长", "运营": "运营",
    "成本控制": "成本控制", "风险控制": "风险控制", "抗压能力": "抗压能力",
    "时间管理": "时间管理", "学习能力": "学习能力", "解决问题": "解决问题",
    "服务意识": "服务意识", "客户关系": "客户关系", "商务谈判": "商务谈判",
    # 行业岗位技能（质量基准覆盖：岗位相关性依赖 JD 技能识别）
    "系统设计": "系统设计", "性能调优": "性能调优", "服务端开发": "服务端开发",
    "架构设计": "系统设计", "服务设计": "系统设计", "系统架构": "系统设计",
    "服务的设计": "系统设计",
    "ic设计": "IC设计", "集成电路设计": "IC设计",
    "工艺制程": "工艺制程", "工艺整合": "工艺制程",
    "流片": "流片", "良率": "良率", "dft": "DFT", "eda": "EDA",
    "光刻": "光刻", "刻蚀": "刻蚀", "薄膜": "薄膜", "晶圆": "晶圆",
    "spc": "SPC", "pdk": "PDK",
    "船舶设计": "船舶设计", "建造工艺": "建造工艺", "船舶动力": "船舶动力",
    "海事法规": "海事法规", "焊接技术": "焊接技术", "港口调度": "港口调度",
    "船级社": "船级社", "压载": "压载", "轴系": "轴系", "螺旋桨": "螺旋桨",
    "管系": "管系", "试航": "试航",
    "合同审查": "合同审查", "法律检索": "法律检索", "合规管理": "合规管理",
    "合同的审查": "合同审查", "合同审核": "合同审查",
    "法规检索": "法律检索", "案例检索": "法律检索",
    "合规制度": "合规管理", "合规体系": "合规管理", "数据合规": "合规管理",
    "诉讼技巧": "诉讼技巧", "商事诉讼": "诉讼技巧",
    "民商法": "民商法", "企业法务": "民商法", "法务": "民商法",
    "知识产权": "知识产权",
    "公司法": "公司法", "专利法": "专利法", "商标法": "商标法",
    "仲裁": "仲裁", "证据审查": "证据审查", "劳动法": "劳动法",
    "涉外法律": "涉外法律",
    "门店运营": "门店运营", "品类管理": "品类管理", "库存": "库存",
    "供应链": "供应链", "补货": "补货", "销售分析": "销售分析",
    "gmv": "GMV", "uv": "UV", "客单价": "客单价", "转化率": "转化率",
    "库存周转": "库存周转", "陈列": "陈列", "促销": "促销", "毛利": "毛利",
    "bms": "BMS", "储能": "储能", "电池包": "电池包", "光伏系统": "光伏系统",
    "ems": "EMS", "充电桩": "充电桩", "soc": "SOC", "soh": "SOH",
    "pcs": "PCS", "光伏": "光伏", "峰谷": "峰谷", "并网": "并网",
    "热管理": "热管理", "充放电": "充放电",
    "课程设计": "课程设计", "教研": "教研", "课堂管理": "课堂管理",
    "家长沟通": "家长沟通", "教学研发": "教学研发", "提分": "提分",
    "学情": "学情", "知识点": "知识点", "教案": "教案", "错题": "错题",
    "分层": "分层", "测评": "测评", "续报": "续报",
    "数值平衡": "数值平衡", "玩法设计": "玩法设计", "性能优化": "性能优化",
    "留存": "留存", "编辑器": "编辑器", "数值": "数值",
    "付费率": "付费率", "伤害公式": "伤害公式", "成长曲线": "成长曲线",
    "抽卡": "抽卡", "战斗": "战斗", "埋点": "埋点", "流失": "流失",
    "仓配运营": "仓配运营", "路径优化": "路径优化", "wms": "WMS",
    "调度": "调度", "库存计划": "库存计划", "配送管理": "配送管理",
    "vrp": "VRP", "tms": "TMS", "时效": "时效", "履约": "履约",
    "分拣": "分拣", "拣货": "拣货", "差错率": "差错率", "仓储": "仓储",
    "面料开发": "面料开发", "服装制版": "服装制版", "织造": "织造",
    "版型": "版型", "生产跟单": "生产跟单", "排产计划": "排产计划",
    "面料": "面料", "打样": "打样", "大货": "大货", "色卡": "色卡",
    "排产": "排产", "缝制": "缝制", "准交率": "准交率",
    "收益管理": "收益管理", "revpar": "RevPAR", "ota": "OTA",
    "前厅管理": "前厅管理", "服务管理": "服务管理", "应急": "应急",
    "入住率": "入住率", "平均房价": "平均房价", "adr": "ADR", "occ": "OCC",
    "客房": "客房", "客诉": "客诉", "超订": "超订",
    "行业研究": "行业研究", "战略": "战略", "转型": "转型",
    "估值建模": "估值建模", "财务分析": "财务分析", "组织诊断": "组织诊断",
    "mece": "MECE", "尽调": "尽调", "商业模式": "商业模式",
    "降本": "降本", "估值": "估值",
    # 水生医学 / 水产
    "水生动物医学": "水生动物医学", "水生动物": "水生动物医学",
    "水产养殖": "水产养殖", "水产养殖学": "水产养殖", "水产": "水产养殖",
    "水生生物学": "水生生物学", "水生生物": "水生生物学",
    "鱼类学": "鱼类学", "鱼类": "鱼类学",
    "鱼病学": "鱼病学", "鱼病": "鱼病学",
    "水产动物营养": "水产动物营养", "水产营养": "水产动物营养",
    "饲料配方": "饲料配方", "水产饲料": "水产饲料", "饲料": "水产饲料",
    "水质检测": "水质检测", "水质监测": "水质检测", "水质分析": "水质检测",
    "水质": "水质检测",
    "水质调控": "水质调控", "水质管理": "水质调控", "水质调节": "水质调控",
    "疫病防控": "疫病防控", "病害防控": "疫病防控", "疾病防控": "疫病防控",
    "水生动物检疫": "水生动物检疫", "检疫": "水生动物检疫",
    "检验检疫": "检验检疫",
    "病原微生物": "病原微生物", "病原": "病原微生物",
    "疫苗": "疫苗", "疫苗接种": "疫苗",
    "药敏试验": "药敏试验", "药敏": "药敏试验",
    "病理切片": "病理切片", "病理": "病理切片",
    "细菌分离": "细菌分离",
    "细胞培养": "细胞培养",
    "渔业资源": "渔业资源",
    "海洋生物": "海洋生物",
    "水族科学": "水族科学", "水族": "水族科学",
    "水环境": "水环境",
    "池塘养殖": "池塘养殖", "养殖": "水产养殖",
    "循环水养殖": "循环水养殖", "ras": "循环水养殖",
    "育苗": "育苗",
    "增殖放流": "增殖放流",
    "水产品质量安全": "水产品质量安全", "水产品安全": "水产品质量安全",
    "haccp": "HACCP",
    "兽药": "兽药",
    "渔药": "渔药",
    "生物统计": "生物统计",
    "spss": "SPSS",
    "r 语言": "R",
    "pcr": "PCR",
    "氨氮": "氨氮", "亚硝酸盐": "亚硝酸盐", "溶解氧": "溶解氧",
}

_SKILL_PATTERNS = []
for _alias, _standard in SKILL_MAP.items():
    if re.search(r"[\u4e00-\u9fff]", _alias):
        _SKILL_PATTERNS.append((None, _alias, _standard))
    else:
        _pattern = re.compile(
            r"(?<![A-Za-z0-9_+#.])" + re.escape(_alias) + r"(?![A-Za-z0-9_+#])",
            re.I,
        )
        _SKILL_PATTERNS.append((_pattern, None, _standard))


class ResumeParseError(Exception):
    def __init__(self, code: str, message: str, status_code: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def match_skills(text: str) -> list[str]:
    """不区分大小写匹配内置技能词表，按首次出现顺序返回去重标准名。"""
    if not text:
        return []
    hits: dict[str, int] = {}
    for pattern, substring, standard in _SKILL_PATTERNS:
        if pattern is not None:
            found = pattern.search(text)
            position = found.start() if found else None
        else:
            position = text.find(substring)
        if position is None or position < 0:
            continue
        current = hits.get(standard)
        if current is None or position < current:
            hits[standard] = position
    return sorted(hits, key=hits.get)


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return ""


def _extract_pdf(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                return ""
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception:
        return ""


def _extract_docx(data: bytes) -> str:
    try:
        validate_office_archive(data)
    except ArchiveTooLarge as exc:
        raise ResumeParseError("FILE_TOO_COMPLEX", str(exc), 422) from exc
    try:
        document = Document(io.BytesIO(data))
    except Exception:
        return ""
    lines = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(lines)


def extract_text(file_type: str, data: bytes) -> str:
    if file_type in ("txt", "md"):
        return _decode_text(data)
    if file_type == "pdf":
        return _extract_pdf(data)
    if file_type == "docx":
        return _extract_docx(data)
    return ""


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{5,18}\d")
_DATE_RE = re.compile(r"(?:19|20)\d{2}[-./]\d{1,2}[-./]\d{1,2}")

_SECTION_HEADING = [
    (
        "education",
        re.compile(
            r"^(?:教育背景|教育经历|学历背景|教育|学历|education|academic)"
            r"(?:\s*[（(].*?[)）])?\s*[：:]?\s*(.*)$",
            re.I,
        ),
    ),
    (
        "projects",
        re.compile(
            r"^(?:项目经历|项目经验|项目列表|项目|projects?|project experience)"
            r"\s*[：:]?\s*(.*)$",
            re.I,
        ),
    ),
    (
        "skills",
        re.compile(
            r"^(?:专业技能|技能清单|技能|skills?|technical skills)\s*[：:]?\s*(.*)$",
            re.I,
        ),
    ),
    (
        "work",
        re.compile(
            r"^(?:工作经历|工作经验|职业经历|工作履历|实习经历|工作|经历|"
            r"work experience|experience|employment)\s*[：:]?\s*(.*)$",
            re.I,
        ),
    ),
]

_NAME_EXCLUDE = (
    "简历", "求职", "个人", "信息", "电话", "手机", "邮箱", "地址",
    "性别", "年龄", "意向", "教育", "工作", "项目", "技能", "自我评价",
)


def _find_heading(line: str) -> tuple[str, str] | None:
    normalized = line.strip().lstrip("#*-•· \t")
    normalized = re.sub(r"^(?:\d{1,2}[.、)]|[\u4e00\u4e8c\u4e09]\u3001|【|\[)\s*", "", normalized)
    normalized = normalized.strip("】] ")
    if not normalized or len(normalized) > 40:
        return None
    for key, pattern in _SECTION_HEADING:
        matched = pattern.match(normalized)
        if matched:
            return key, (matched.group(1) or "").strip()
    return None


def _split_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"education": [], "work": [], "projects": [], "skills": []}
    current: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        if current and buffer:
            paragraph = "\n".join(buffer).strip()
            if paragraph:
                sections[current].append(paragraph)
        buffer = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        heading = _find_heading(line) if line else None
        if heading:
            flush()
            current, remainder = heading
            if remainder:
                buffer.append(remainder)
            continue
        if not line:
            flush()
            continue
        if current:
            buffer.append(line)
    flush()

    # 无空行时按行拆分，避免整段工作经历被当成一个段落。
    for key, paragraphs in sections.items():
        if len(paragraphs) == 1 and "\n" in paragraphs[0]:
            lines = [line.strip() for line in paragraphs[0].splitlines() if line.strip()]
            if len(lines) > 1:
                sections[key] = lines
    return sections


def extract_name(text: str, filename: str) -> str:
    candidates = []
    for line in text.splitlines()[:6]:
        value = line.strip()
        if not value or len(value) < 2 or len(value) > 4:
            continue
        if not re.search(r"[\u4e00-\u9fff]", value):
            continue
        if re.search(r"\d|@|\+", value):
            continue
        if any(word in value for word in _NAME_EXCLUDE):
            continue
        candidates.append(value)
    if candidates:
        return min(candidates, key=len)
    return Path(filename).stem


def extract_email(text: str) -> str:
    matched = _EMAIL_RE.search(text)
    return matched.group(0) if matched else ""


def extract_phone(text: str) -> str:
    for matched in _PHONE_RE.finditer(text):
        value = matched.group(0).strip()
        digits = re.sub(r"\D", "", value)
        if not 7 <= len(digits) <= 15:
            continue
        if _DATE_RE.fullmatch(value):
            continue
        return value
    return ""


def parse_resume(filename: str, file_type: str, text: str) -> dict:
    sections = _split_sections(text)
    return {
        "name": extract_name(text, filename),
        "email": extract_email(text),
        "phone": extract_phone(text),
        "education": sections["education"],
        "work": sections["work"],
        "projects": sections["projects"],
        "skills": match_skills(text),
    }


def validate_and_extract(filename: str, data: bytes) -> tuple[str, str, dict]:
    """校验文件并返回 (file_type, 截断后的文本, parsed)。"""
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ResumeParseError(
            "INVALID_FILE_TYPE",
            "仅支持 .txt、.md、.pdf、.docx 格式的简历",
            400,
        )
    if len(data) > MAX_FILE_SIZE:
        raise ResumeParseError("FILE_TOO_LARGE", "文件大小不能超过 5MB", 400)

    file_type = suffix.lstrip(".")
    text = extract_text(file_type, data).strip()
    if len(re.sub(r"\s+", "", text)) < MIN_TEXT_LENGTH:
        raise ResumeParseError(
            "NO_TEXT_CONTENT",
            "未能从文件中提取文本，请上传可选中文本的简历",
            422,
        )

    text = text[:MAX_TEXT_LENGTH]
    parsed = parse_resume(filename, file_type, text)
    return file_type, text, parsed
