"""Voice command and intent routing schemas (Phase 5)."""

from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


class IntentRouteType(str, Enum):
    LOCAL_ACTION = "local_action"
    AI_PLANNER = "ai_planner"
    CANCEL = "cancel"
    UNKNOWN = "unknown"


class VoiceCommandRequest(BaseModel):
    request_id: str
    transcript: str
    language_hint: str = "en-IN"
    preferred_language: str = "Auto"
    preferred_model: str | None = "gemini-3.5-flash-lite"
    conversation_id: str | None = None
    user_name: str = "You"
    interrupt_active: bool = False
    push_to_talk_confirmed: bool = True


class VoiceIntentResult(BaseModel):
    request_id: str
    route: IntentRouteType
    normalized_text: str
    action: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    spoken_response: str
    reply_lang: str = "en-IN"
    requires_ai_planner: bool = False
