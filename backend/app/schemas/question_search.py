"""Deterministic query preparation, not an AI output contract."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.retrieval import SearchMode


class QuestionPlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=4000)
    query_override: str | None = Field(default=None, max_length=4000)
    search_mode: SearchMode = "all_terms"
    limit: int = Field(default=10, ge=1, le=20, strict=True)


class QuestionSearchRequest(QuestionPlanInput):
    request_id: UUID


class QuestionToken(BaseModel):
    text: str
    normalized: str
    start: int
    end: int
    action: Literal["KEEP", "FUNCTION_WORD", "DUPLICATE"]


class QuestionSearchPlan(BaseModel):
    version: Literal["case_question_lexical_plan_v1", "case_question_lexical_plan_v2"] = "case_question_lexical_plan_v2"
    original_question: str
    question_sha256: str
    tokens: list[QuestionToken]
    generated_query: str
    query_override: str | None
    effective_query: str | None
    status: Literal["READY", "NEEDS_CLARIFICATION"]
    messages: list[str]
    search_mode: SearchMode
    limit: int
    plan_sha256: str


class QuestionPlanResponse(BaseModel):
    case_package_id: str
    plan: QuestionSearchPlan
