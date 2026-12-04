"""Realtime task state & incremental progress schemas (Phase 7)."""

from datetime import datetime, timezone
from enum import Enum
from pydantic import BaseModel, Field


class TaskLifecycleState(str, Enum):
    LISTENING = "listening"
    UNDERSTANDING = "understanding"
    EXECUTING = "executing"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskProgressEvent(BaseModel):
    task_id: str
    state: TaskLifecycleState
    step_index: int = 0
    total_steps: int = 0
    message: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
