# -*- coding: utf-8 -*-
"""生成演示账号与样例报告（P0-4）。

用法（后端已在 127.0.0.1:8010 运行）：
    $env:DEMO_SEED_PASSWORD = "<你的本地演示口令>"
    python scripts/seed_demo.py

会创建/复用 3 个求职者账号，各生成 1 场已完成的 5 题面试与报告（用户名 demo_pm / demo_ops / demo_tech，口令取 DEMO_SEED_PASSWORD 环境变量）。

脚本只调用公开 API，不直接写数据库；重复执行会跳过已完成的同岗位样例。
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = "http://127.0.0.1:8010"
PASSWORD = os.environ.get("DEMO_SEED_PASSWORD", "").strip()
if not PASSWORD:
    raise SystemExit("请先设置环境变量 DEMO_SEED_PASSWORD 后再运行本脚本。")
TOKEN = {"v": ""}

PROFILES = [
    {
        "username": "demo_pm",
        "nickname": "演示 · 产品经理",
        "job": "产品经理",
        "jd": "负责需求分析、产品规划、跨团队协作与数据验证；要求 3 年以上 B 端产品经验，能独立推动项目落地。",
        "resume": (
            "姓名：演示用户\n求职意向：产品经理\n"
            "技能：需求分析、PRD、用户研究、数据分析、项目管理、跨团队协作\n"
            "经历：负责企业协作产品的需求规划与迭代，主导 3 个核心模块上线，"
            "把新用户激活率从 42% 提升到 61%。\n"
        ),
        "answer": (
            "我负责过企业协作产品的核心模块。背景是新用户激活率只有 42%，"
            "我先访谈 12 位客户并拆解漏斗，定位到引导流程过长；"
            "随后把 5 步引导压缩成 2 步，并加上模板推荐，"
            "灰度两周后激活率提升到 61%，客服咨询量下降 18%。"
        ),
    },
    {
        "username": "demo_ops",
        "nickname": "演示 · 运营专员",
        "job": "运营专员",
        "jd": "负责用户增长、活动运营与转化分析；要求熟悉 GMV、转化率、留存等指标，能独立复盘活动。",
        "resume": (
            "姓名：演示用户\n求职意向：运营专员\n"
            "技能：用户增长、活动运营、数据分析、内容运营、渠道投放\n"
            "经历：负责会员活动运营，策划 6 场拉新活动，单场最高带来 1.2 万新增，"
            "把 7 日留存从 23% 提升到 31%。\n"
        ),
        "answer": (
            "我负责过一场会员拉新活动。目标是 7 日留存偏低，只有 23%。"
            "我先按渠道拆数据，发现新用户首日没有完成关键行为；"
            "于是把活动奖励改成完成首单后发放，并加了 3 天召回短信，"
            "最终 7 日留存提升到 31%，活动 ROI 达到 2.4。"
        ),
    },
    {
        "username": "demo_tech",
        "nickname": "演示 · 后端工程师",
        "job": "后端开发工程师",
        "jd": "负责高并发交易接口与微服务架构；要求熟悉 Java、MySQL、Redis、消息队列，有性能优化经验。",
        "resume": (
            "姓名：演示用户\n求职意向：后端开发工程师\n"
            "技能：Java、Spring Boot、MySQL、Redis、Kafka、微服务、性能优化\n"
            "经历：负责交易下单链路，主导缓存与分库分表改造，"
            "接口 P99 从 820ms 降到 120ms，大促零故障。\n"
        ),
        "answer": (
            "我负责过交易下单链路的性能优化。背景是大促前 P99 达到 820ms，"
            "我先做压测和链路追踪，定位到热点商品查询和数据库连接池；"
            "随后加 Redis 缓存、拆分慢查询并扩容连接池，"
            "最后灰度上线，P99 降到 120ms，大促零故障。"
        ),
    },
]


def raw_call(method: str, path: str, payload=None, multipart=None, timeout: int = 180):
    data = None
    headers = {}
    if TOKEN["v"]:
        headers["Authorization"] = "Bearer " + TOKEN["v"]
    if multipart is not None:
        boundary = "demo" + uuid.uuid4().hex
        chunks = []
        for name, value in (multipart.get("fields") or {}).items():
            chunks.append(
                (
                    '--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                    % (boundary, name, value)
                ).encode("utf-8")
            )
        filename, content = multipart["file"]
        chunks.append(
            (
                '--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n'
                "Content-Type: text/plain\r\n\r\n" % (boundary, filename)
            ).encode("utf-8")
            + content.encode("utf-8")
            + b"\r\n"
        )
        chunks.append(("--%s--\r\n" % boundary).encode("utf-8"))
        data = b"".join(chunks)
        headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:  # noqa: BLE001
        return "ERR", (type(exc).__name__ + ": " + str(exc)).encode("utf-8")


def call(method: str, path: str, payload=None, expect=(200,), multipart=None):
    status, body = raw_call(method, path, payload, multipart)
    try:
        parsed = json.loads(body.decode("utf-8")) if body else None
    except Exception:  # noqa: BLE001
        parsed = {"raw": body[:200].decode("utf-8", "replace")}
    if status not in expect:
        raise RuntimeError(f"{method} {path} -> {status}: {str(parsed)[:240]}")
    return parsed


def login_or_register(profile: dict) -> None:
    TOKEN["v"] = ""
    payload = {
        "username": profile["username"],
        "password": PASSWORD,
        "agree_terms": True,
    }
    status, body = raw_call("POST", "/api/auth/login", payload)
    if status == 200:
        TOKEN["v"] = json.loads(body.decode("utf-8")).get("token") or ""
        return
    registered = call(
        "POST",
        "/api/auth/register",
        {
            "username": profile["username"],
            "password": PASSWORD,
            "nickname": profile["nickname"],
            "agree_terms": True,
        },
        expect=(200, 201),
    )
    TOKEN["v"] = registered.get("token") or ""
    if not TOKEN["v"]:
        logged = call("POST", "/api/auth/login", payload)
        TOKEN["v"] = logged.get("token") or ""
    if not TOKEN["v"]:
        raise RuntimeError("注册后未拿到登录令牌")


def ensure_resume(profile: dict) -> int:
    resumes = call("GET", "/api/resumes")
    items = (resumes or {}).get("items") or []
    if items:
        return int(items[0].get("id") or 0)
    uploaded = call(
        "POST",
        "/api/resumes",
        multipart={
            "file": (profile["username"] + "_resume.txt", profile["resume"]),
            "fields": {"job_title": profile["job"], "jd_text": profile["jd"]},
        },
        expect=(200, 201),
    )
    resume_id = int(uploaded.get("id") or 0)
    if not resume_id:
        raise RuntimeError("简历上传失败")
    return resume_id


def already_finished(profile: dict) -> bool:
    listing = call("GET", "/api/interviews?page=1&page_size=50")
    for item in (listing or {}).get("items") or []:
        if (item.get("job_title") or "") == profile["job"] and item.get("status") == "finished":
            return True
    return False


def create_interview(profile: dict, resume_id: int) -> int:
    created = call(
        "POST",
        "/api/interviews",
        {
            "resume_id": resume_id,
            "mode": "practice",
            "question_count": 5,
            "job_title": profile["job"],
            "jd_text": profile["jd"],
            "confirm_notice": True,
            "duration_minutes": 10,
            "settings": {
                "prep_seconds": 10,
                "answer_seconds": 60,
                "followup_seconds": 30,
                "record_video": False,
                "allow_retake": False,
                "followup_layers": 1,
            },
        },
        expect=(200, 201),
    )
    interview = created.get("interview") or created
    interview_id = int(interview.get("id") or created.get("interview_id") or 0)
    if not interview_id:
        raise RuntimeError("创建面试失败")
    return interview_id


def answer_all(profile: dict, interview_id: int) -> int:
    answered = 0
    for _ in range(20):
        state = call("GET", f"/api/interviews/{interview_id}")
        if not state.get("current_question"):
            break
        body = call(
            "POST",
            f"/api/interviews/{interview_id}/answers",
            {"answer": profile["answer"]},
            expect=(200, 409),
        )
        answered += 1
        if (body or {}).get("follow_up"):
            body = call(
                "POST",
                f"/api/interviews/{interview_id}/answers",
                {"follow_up_answer": profile["answer"]},
                expect=(200, 409),
            )
            if (body or {}).get("follow_up2"):
                call(
                    "POST",
                    f"/api/interviews/{interview_id}/answers",
                    {"follow_up2_answer": profile["answer"]},
                    expect=(200, 409),
                )
        if state.get("finished") or state.get("status") in ("finished", "expired"):
            break
    return answered


def finish_and_wait(profile: dict, interview_id: int) -> dict:
    call("POST", f"/api/interviews/{interview_id}/finish", {"confirm": True}, expect=(200, 409))
    deadline = time.time() + 120
    while time.time() < deadline:
        status, body = raw_call("GET", f"/api/interviews/{interview_id}/report")
        if status == 200:
            data = json.loads(body.decode("utf-8"))
            # 报告行可能先建后算：total_score 为空时继续等，避免把半成品当完成。
            if data.get("total_score") is None:
                time.sleep(2)
                continue
            return data
        if status not in (202, 409):
            raise RuntimeError(f"报告生成失败：{status} {body[:200]!r}")
        time.sleep(2)
    raise RuntimeError("报告生成超时")


def main() -> int:
    print(f"[seed_demo] 目标 {BASE}")
    for profile in PROFILES:
        try:
            login_or_register(profile)
            if already_finished(profile):
                print(f"  - {profile['username']}: 已有「{profile['job']}」样例，跳过")
                continue
            resume_id = ensure_resume(profile)
            interview_id = create_interview(profile, resume_id)
            answered = answer_all(profile, interview_id)
            report = finish_and_wait(profile, interview_id)
            print(
                f"  - {profile['username']}: 面试 {interview_id}，作答 {answered} 题，"
                f"报告 {report.get('total_score')} 分"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"  ! {profile['username']} 失败：{exc}")
            return 1
    print("[seed_demo] 完成。账号密码统一为：" + PASSWORD)
    return 0


if __name__ == "__main__":
    sys.exit(main())
