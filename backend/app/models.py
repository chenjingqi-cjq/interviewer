"""Pydantic 数据模型与统一错误响应。"""

from __future__ import annotations

from typing import Literal

from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


def error_response(code: str, message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


class ParsedResume(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""
    education: list[str] = Field(default_factory=list)
    work: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


class ScreeningDimension(BaseModel):
    name: str
    score: float
    max: int
    note: str = ""


class ScreeningResult(BaseModel):
    score: int
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    summary: str = ""
    verdict: Literal["pass", "hold", "reject"]
    details: list[ScreeningDimension] = Field(default_factory=list)
    engine: str = "fallback"


class QuestionModel(BaseModel):
    id: int
    category: str
    dimension: str
    difficulty: Literal["basic", "mid", "hard"]
    text: str
    hint: str = ""
    skill_tags: list[str] = Field(default_factory=list)


class AnswerFeedback(BaseModel):
    score: int
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    follow_up: dict | None = None
    next_question: dict | None = None
    engine: str = "fallback"


class ReportModel(BaseModel):
    interview_id: int
    total_score: int
    dimension_scores: dict[str, int] = Field(default_factory=dict)
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    hire_verdict: Literal["strong_hire", "hire", "hold", "no_hire"]
    answered_count: int = 0
    question_total: int = 0
    engine: str = "fallback"
