"""报告 PDF：一页纸可读，首屏固定「六维分值 + 3 条关键改进 + 7 天训练计划」。"""

from __future__ import annotations

from io import BytesIO
from xml.sax.saxutils import escape


DIMENSION_LABELS = {
    "professional": "专业能力",
    "logic": "逻辑思维",
    "expression": "表达沟通",
    "job_match": "岗位匹配",
    "adaptability": "应变追问",
    "professionalism": "职业素养",
}

VERDICT_LABELS = {
    "strong_hire": "强烈推荐",
    "hire": "推荐",
    "hold": "待定",
    "no_hire": "不推荐",
}

ENV_LABELS = {"back_switch": "切后台", "face_missing": "离开画面", "multi_person": "多人进入画面"}

DIMENSION_LABELS_EN = {
    "professional": "Professional",
    "logic": "Logic",
    "expression": "Communication",
    "job_match": "Role fit",
    "adaptability": "Adaptability",
    "professionalism": "Professionalism",
}

VERDICT_LABELS_EN = {
    "strong_hire": "Strong hire",
    "hire": "Hire",
    "hold": "Hold",
    "no_hire": "Not recommended",
}

ENV_LABELS_EN = {"back_switch": "Tab switch", "face_missing": "Left frame", "multi_person": "Extra person"}


def _is_en(language: str | None) -> bool:
    return str(language or "").lower().startswith("en")


def _clip(value, limit: int) -> str:
    """按字符裁剪长文本，保证一页纸内容不被挤到下一页。"""
    text = str(value or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_report_pdf(interview, report, questions, language: str = "zh") -> bytes:
    """生成单页 PDF 报告；未安装 reportlab 时由调用方返回 501。

    数据全部取自传入的同一份报告对象，不重新计算分数。
    英文面试（language=en）输出英文标签；正文内容本身已按面试语言生成。
    """
    english = _is_en(language or interview.get("language"))
    dim_labels = DIMENSION_LABELS_EN if english else DIMENSION_LABELS
    verdict_labels = VERDICT_LABELS_EN if english else VERDICT_LABELS
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase import pdfmetrics
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font_name = "STSong-Light"
    pdfmetrics.registerFont(UnicodeCIDFont(font_name))
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle", parent=styles["Title"], fontName=font_name, fontSize=16, leading=21
    )
    section_style = ParagraphStyle(
        "ReportSection",
        parent=styles["Heading2"],
        fontName=font_name,
        fontSize=10.5,
        leading=13,
        spaceBefore=5,
        spaceAfter=2,
        textColor=colors.HexColor("#1F2A3A"),
    )
    body = ParagraphStyle(
        "ReportBody", parent=styles["BodyText"], fontName=font_name, fontSize=9, leading=12.5
    )
    meta = ParagraphStyle(
        "ReportMeta",
        parent=styles["BodyText"],
        fontName=font_name,
        fontSize=7.8,
        leading=10.6,
        textColor=colors.HexColor("#5B6678"),
    )
    small = ParagraphStyle(
        "ReportSmall", parent=styles["BodyText"], fontName=font_name, fontSize=8, leading=10.8
    )

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )

    story = []
    job_title = interview.get("job_title") or ("Untitled role" if english else "未填写")
    story.append(
        Paragraph(
            "Mock Interview Practice Report" if english else "模拟面试练习报告", title_style
        )
    )
    if english:
        story.append(
            Paragraph(
                f"Role: {escape(job_title)} | Mode: {escape(str(interview.get('mode') or '—'))} | "
                f"Generated: {escape(str(report.get('created_at') or '—'))}",
                meta,
            )
        )
        story.append(
            Paragraph(
                f"Overall: <b>{report.get('total_score', 0)}</b> pts | "
                f"Verdict: {escape(verdict_labels.get(report.get('hire_verdict'), str(report.get('hire_verdict') or '—')))} | "
                f"Answered: {report.get('answered_count', 0)}/{report.get('question_total', 0)}",
                body,
            )
        )
    else:
        story.append(
            Paragraph(
                f"岗位：{escape(job_title)} ｜ 模式：{escape(str(interview.get('mode') or '—'))} ｜ "
                f"生成时间：{escape(str(report.get('created_at') or '—'))}",
                meta,
            )
        )
        story.append(
            Paragraph(
                f"综合得分：<b>{report.get('total_score', 0)}</b> 分 ｜ "
                f"结论：{escape(verdict_labels.get(report.get('hire_verdict'), str(report.get('hire_verdict') or '—')))} ｜ "
                f"作答进度：{report.get('answered_count', 0)}/{report.get('question_total', 0)}",
                body,
            )
        )

    # 1/3 六维分值：两列排布，压缩为 3 行数据。
    story.append(Paragraph("Six dimensions" if english else "六维评分", section_style))
    dims = report.get("dimension_scores") or {}
    dim_head = ["Dimension", "Score", "Dimension", "Score"] if english else ["能力维度", "得分", "能力维度", "得分"]
    dim_rows = [dim_head]
    dim_items = list(dim_labels.items())
    for index in range(0, len(dim_items), 2):
        left_key, left_label = dim_items[index]
        right_key, right_label = dim_items[index + 1] if index + 1 < len(dim_items) else ("", "")
        dim_rows.append(
            [
                left_label,
                str(dims.get(left_key, 0)),
                right_label,
                str(dims.get(right_key, 0)) if right_key else "",
            ]
        )
    dim_table = Table(dim_rows, colWidths=[52 * mm, 17 * mm, 52 * mm, 17 * mm])
    dim_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), font_name),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF0FB")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D4E5")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(dim_table)

    # 2/3 3 条关键改进：直接取报告改进建议数组前 3 条，不做任何编造。
    story.append(Paragraph("3 key improvements" if english else "3 条关键改进", section_style))
    suggestions = [
        str(item).strip() for item in (report.get("suggestions") or []) if str(item).strip()
    ]
    if not suggestions:
        story.append(
            Paragraph(
                "No key improvements were generated for this report."
                if english
                else "本次报告未生成关键改进建议。",
                small,
            )
        )
    else:
        for index, item in enumerate(suggestions[:3], 1):
            story.append(Paragraph(f"{index}. {escape(_clip(item, 90))}", body))

    # 3/3 7 天训练计划：主薄弱知识点最多 7 行，超出内容见完整训练计划。
    story.append(Paragraph("7-day training plan" if english else "7 天训练计划", section_style))
    plan_groups = [
        group
        for group in (report.get("training_plan") or [])
        if isinstance(group, dict) and group.get("days")
    ]
    primary_plan = plan_groups[0] if plan_groups else None
    plan_days = (primary_plan.get("days") or [])[:7] if primary_plan else []
    if not plan_days:
        story.append(
            Paragraph(
                "No training plan was generated for this report."
                if english
                else "本次报告未生成训练计划。",
                small,
            )
        )
    else:
        point = escape(_clip(primary_plan.get("knowledge_point"), 20))
        story.append(
            Paragraph(f"Focus: {point}" if english else f"围绕「{point}」", meta)
        )
        story.append(Spacer(1, 2))
        for day in plan_days:
            task = escape(_clip(day.get("task_text"), 60))
            story.append(
                Paragraph(
                    f"Day {day.get('day_index')}: {task}"
                    if english
                    else f"第 {day.get('day_index')} 天：{task}",
                    small,
                )
            )

    # 其余摘要：保持一页，只展示紧凑结果，不重复首屏三块。
    job_match = report.get("job_match") or {}
    strengths = [str(item).strip() for item in (report.get("strengths") or []) if str(item).strip()]
    weaknesses = [str(item).strip() for item in (report.get("weaknesses") or []) if str(item).strip()]
    if job_match or strengths or weaknesses:
        story.append(
            Paragraph(
                "Strengths, gaps and role fit" if english else "优势、短板与岗位匹配",
                section_style,
            )
        )
        if job_match:
            missing = "、".join(str(item) for item in (job_match.get("missing") or []))
            if english:
                missing = ", ".join(str(item) for item in (job_match.get("missing") or [])) or "none"
                story.append(
                    Paragraph(
                        f"Role fit: {job_match.get('score', 0)} pts ("
                        f"{escape(str(job_match.get('basis') or ''))}), to fill: {escape(missing)}",
                        small,
                    )
                )
            else:
                missing = missing or "暂无缺口"
                story.append(
                    Paragraph(
                        f"岗位匹配：{job_match.get('score', 0)} 分（"
                        f"{escape(str(job_match.get('basis') or ''))}），待补齐：{escape(missing)}",
                        small,
                    )
                )
        if strengths:
            joined = escape(_clip("；".join(strengths) if not english else "; ".join(strengths), 110))
            story.append(
                Paragraph(f"Strengths: {joined}" if english else f"优势：{joined}", small)
            )
        if weaknesses:
            joined = escape(_clip("；".join(weaknesses) if not english else "; ".join(weaknesses), 110))
            story.append(
                Paragraph(f"To improve: {joined}" if english else f"待改进：{joined}", small)
            )

    knowledge = [item for item in (report.get("knowledge_points") or []) if isinstance(item, dict)]
    if knowledge:
        story.append(Paragraph("Weak knowledge points" if english else "薄弱知识点", section_style))
        parts = [
            f"{item.get('name')} {item.get('score')} {'pts' if english else '分'}"
            for item in knowledge[:5]
            if item.get("name")
        ]
        story.append(
            Paragraph(escape(_clip(("; " if english else "；").join(parts), 130)), small)
        )

    if questions:
        story.append(Paragraph("Scores by question" if english else "逐题得分", section_style))
        score_parts = []
        for question in questions:
            if question.get("skipped"):
                note = "skipped" if english else "已跳过"
            elif question.get("answer_score") is None:
                note = "no answer" if english else "未作答"
            else:
                note = f"{question.get('answer_score')} {'pts' if english else '分'}"
            score_parts.append(f"Q{question.get('idx')} {note}")
        story.append(
            Paragraph(escape(_clip(("; " if english else "；").join(score_parts), 160)), small)
        )

    env_events = report.get("env_events") or {}
    env_labels = ENV_LABELS_EN if english else ENV_LABELS
    env_parts = [
        f"{env_labels.get(key, key)} {'times' if english else '次'}"
        for key, count in env_events.items()
        if count
    ]
    difficulty_changes = report.get("difficulty_changes") or []
    if env_parts or difficulty_changes:
        story.append(Paragraph("Process notes" if english else "过程提示", section_style))
        if env_parts:
            text = _clip(("; " if english else "；").join(env_parts), 140)
            story.append(
                Paragraph(
                    f"Environment: {escape(text)} (not scored)"
                    if english
                    else f"环境提示：{escape(text)}（不影响评分）",
                    small,
                )
            )
        for item in difficulty_changes:
            if english:
                story.append(
                    Paragraph(
                        f"Q {item.get('after_idx')} difficulty: {escape(str(item.get('from') or ''))} → "
                        f"{escape(str(item.get('to') or ''))}",
                        small,
                    )
                )
            else:
                story.append(
                    Paragraph(
                        f"第 {item.get('after_idx')} 题难度：{escape(str(item.get('from') or ''))} → "
                        f"{escape(str(item.get('to') or ''))}",
                        small,
                    )
                )

    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            "Generated by a rule engine and AI for interview practice only; "
            "it is not a hiring decision. See the in-app report for full questions, "
            "answers and reference answers."
            if english
            else "本报告由规则引擎与 AI 生成，仅用于面试练习参考，不构成录用结论；"
            "题目原文、作答全文与参考答案请在站内报告查看。",
            meta,
        )
    )

    doc.build(story)
    return buffer.getvalue()
