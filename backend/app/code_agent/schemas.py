from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ReviewTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=600)
    answer: str = Field(min_length=1, max_length=3000)


class FollowUp(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    review: str = Field(min_length=1, max_length=4000)
    turns: list[ReviewTurn] = Field(default_factory=list, max_length=3)
    question: str = Field(min_length=1, max_length=600)


class CodeAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: Literal["review", "explain", "refactor", "testgen"] = "review"
    code: str = Field(min_length=1, max_length=100_000)
    follow_up: FollowUp | None = None
    language: Literal["python"] = "python"
    session_id: str = Field(default="homework-session", min_length=1, max_length=100)

    @field_validator("code")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("源码不能为空")
        return value


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str
    success: bool
    data: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None


class CodeIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fingerprint: str = ""
    scope: str = "<module>"
    rule_id: str
    severity: Literal["error", "warning", "info"]
    line: int | None = Field(default=None, ge=1)
    message: str
    suggestion: str


class TraceEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: str
    detail: dict[str, Any] = Field(default_factory=dict)


class CodeAgentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: str
    answer: str
    issues: list[CodeIssue] = Field(default_factory=list)
    tool_results: list[ToolResult] = Field(default_factory=list)
    trace: list[TraceEvent] = Field(default_factory=list)
    memory_used: list[str] = Field(default_factory=list)
    degraded_mode: list[str] = Field(default_factory=list)
