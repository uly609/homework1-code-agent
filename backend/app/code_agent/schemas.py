from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class CodeAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: Literal["review", "explain", "refactor"] = "review"
    code: str = Field(min_length=1, max_length=100_000)
    language: Literal["python"] = "python"
    session_id: str = Field(default="homework-session", min_length=1, max_length=100)


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1)
    arguments: Dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str
    success: bool
    data: Optional[Dict[str, Any]] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None


class CodeIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    severity: Literal["error", "warning", "info"]
    line: Optional[int] = Field(default=None, ge=1)
    message: str
    suggestion: str


class TraceEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: str
    detail: Dict[str, Any] = Field(default_factory=dict)


class CodeAgentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: str
    answer: str
    issues: List[CodeIssue] = Field(default_factory=list)
    metrics: Dict[str, Any] = Field(default_factory=dict)
    tool_results: List[ToolResult] = Field(default_factory=list)
    trace: List[TraceEvent] = Field(default_factory=list)
    memory_used: List[str] = Field(default_factory=list)
    degraded_mode: List[str] = Field(default_factory=list)
