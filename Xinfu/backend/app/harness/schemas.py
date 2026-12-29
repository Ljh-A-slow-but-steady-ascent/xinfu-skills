from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


RunStatus = Literal[
    "RUNNING", "WAITING_USER", "WAITING_CONFIRM", "PAUSED", "COMPLETED", "FAILED", "CANCELLED"
]


class AgentEvent(StrictModel):
    sequence: int = Field(ge=1)
    event_type: str
    node: str
    message: str
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: str


class PendingAction(StrictModel):
    action_id: str
    kind: Literal[
        "CREATE_ANALYZE_CASE",
        "UPDATE_CASE",
        "GENERATE_REPORT",
        "CONFIRM_PHENOTYPE",
        "DELETE_REPORT",
        "DELETE_DOCUMENT",
    ]
    title: str
    summary: str
    preview: dict[str, Any] = Field(default_factory=dict)
    destructive: bool = False


class ReasoningBlock(StrictModel):
    id: str
    text: str
    running: bool


class HarnessResponse(StrictModel):
    run_id: str
    status: RunStatus
    current_node: str
    case_id: str | None = None
    message: str
    version: int = Field(ge=1)
    pending_action: PendingAction | None = None
    result: dict[str, Any] = Field(default_factory=dict)
    events: list[AgentEvent] = Field(default_factory=list)
    assistant_text: str = ""
    reasoning: list[ReasoningBlock] = Field(default_factory=list)
