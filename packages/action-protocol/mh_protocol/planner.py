"""Structured AI task plan schemas (Phase 6)."""

from typing import Any
from pydantic import BaseModel, Field

from .actions import RiskLevel


class PlannedStep(BaseModel):
    step_id: str
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""
    risk_level: RiskLevel = RiskLevel.L0_READ_ONLY
    requires_approval: bool = False
    dependencies: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    expected_result: str = ""
    verification_method: str = ""
    can_parallel: bool = False


class ExecutionPlan(BaseModel):
    plan_id: str
    goal: str
    steps: list[PlannedStep] = Field(default_factory=list)
    spoken_reply: str = ""
    reply_lang: str = "en-IN"
    warnings: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    expected_result: str = ""
    verification_method: str = ""
    risk_level: RiskLevel = RiskLevel.L0_READ_ONLY
    clarification_question: str = ""
