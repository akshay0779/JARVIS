"""Pydantic schemas for JARVIS API requests and responses."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class ActionResult(BaseModel):
    """Represents a single automation or command action produced by JARVIS."""

    type: str
    target: str
    status: Literal["executed", "planned", "skipped", "failed"] = "executed"
    detail: str
    url: Optional[str] = None
    draft_id: Optional[str] = None


class ChatRequest(BaseModel):
    """Incoming chat message payload from the frontend."""

    message: str = Field(..., min_length=1, max_length=4000)
    session_id: str = Field(default="default", min_length=1, max_length=128)
    language: Literal["en", "hi"] = "en"
    execute_actions: bool = True
    confirm_before_send: bool = False


class ChatResponse(BaseModel):
    """Structured response returned by POST /chat."""

    success: bool
    reply: str
    intent: str = "chat"
    model: Optional[str] = None
    latency_ms: Optional[int] = None
    actions: list[ActionResult] = Field(default_factory=list)
    session_id: str = "default"
    error: Optional[str] = None


class ClearMemoryRequest(BaseModel):
    """Request body for clearing one or all conversation sessions."""

    session_id: Optional[str] = None


class ClearMemoryResponse(BaseModel):
    """Response returned by POST /clear-memory."""

    success: bool
    message: str
    cleared_sessions: int = 0


class HealthResponse(BaseModel):
    """Response returned by GET /health."""

    status: str
    service: str
    groq_configured: bool
    active_model: str
    automation_enabled: bool
    sessions_count: int


class HistoryMessage(BaseModel):
    """Single message stored in conversation history."""

    role: Literal["user", "assistant"]
    content: str
    timestamp: str
    intent: str = "chat"


class HistorySessionSummary(BaseModel):
    """Summary of a conversation session for the sidebar."""

    session_id: str
    title: str
    updated_at: str
    message_count: int


class HistorySessionDetail(BaseModel):
    """Full messages for a single conversation session."""

    session_id: str
    title: str
    messages: list[HistoryMessage]


class ContactInput(BaseModel):
    """Payload to save or update a contact."""

    name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=160)


class ContactUpdateInput(BaseModel):
    """Payload to edit/rename an existing contact."""

    new_name: str = Field(default="", max_length=120)
    phone: Optional[str] = Field(default=None, max_length=40)
    email: Optional[str] = Field(default=None, max_length=160)


class MessageActionResponse(BaseModel):
    """Response from confirming or cancelling a pending message draft."""

    success: bool
    message: str
    action: ActionResult


class NoteInput(BaseModel):
    """Payload to create a saved note."""

    title: str = Field(default="Note", max_length=160)
    content: str = Field(..., min_length=1, max_length=8000)


class TodoInput(BaseModel):
    """Payload to create a to-do task."""

    task: str = Field(..., min_length=1, max_length=400)
    due: str = Field(default="", max_length=120)


class AutomationInput(BaseModel):
    """Payload to create a recurring or scheduled JARVIS automation routine."""

    name: str = Field(default="", max_length=120)
    prompt: str = Field(..., min_length=1, max_length=1000)
    schedule_type: Literal["interval_minutes", "daily_time"] = "interval_minutes"
    interval_minutes: int = Field(default=60, ge=1, le=10080)
    daily_time: str = Field(default="08:00", max_length=20)


class LaptopActionInput(BaseModel):
    """Payload for quick hardware/system controls from the Laptop Control Deck."""

    action: str = Field(..., min_length=1, max_length=60)
    value: Optional[str] = Field(default=None, max_length=200)


class ModelSelectInput(BaseModel):
    """Payload to switch the active Groq chat model at runtime."""

    model: str = Field(..., min_length=1, max_length=120)


class PermissionsConfig(BaseModel):
    """Granular full-computer access permissions (all enabled by default)."""

    all_drives_access: bool = True
    process_service_control: bool = True
    ui_input_control: bool = True
    shell_access: bool = True
    system_hardware_control: bool = True
    allow_admin_elevation: bool = True


class VoiceToggleInput(BaseModel):
    """Payload to start/stop the OS-level background 'Hey JARVIS' listener."""

    enabled: bool


class VoiceSpeakInput(BaseModel):
    """Payload to speak text via Windows native speech synthesis."""

    text: str = Field(..., min_length=1, max_length=700)


class TrainRuleInput(BaseModel):
    """Payload to teach JARVIS a custom voice/text trigger rule."""

    phrase: str = Field(..., min_length=1, max_length=160)
    action_prompt: str = Field(default="", max_length=500)
    reply: str = Field(default="", max_length=500)


class TrainFeedbackInput(BaseModel):
    """Payload to record positive feedback or a learned correction for a JARVIS reply."""

    user_prompt: str = Field(..., min_length=1, max_length=600)
    assistant_reply: str = Field(..., min_length=1, max_length=1000)
    rating: Literal["good", "bad"] = "good"
    correction: str = Field(default="", max_length=1000)
