"""Chats, their messages, and the requests that drive a turn."""

from datetime import datetime
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, ConfigDict

from .usage import LlmUsage


class ChatBase(BaseModel):
    name: str


PresentationMode = Literal["ui", "text"]


class ChatCreate(ChatBase):
    provider: Optional[str] = None
    model: Optional[str] = None
    # Omitted: DEFAULT_PRESENTATION_MODE, else "ui". Fixed once created (ADR 0069).
    presentation_mode: Optional[PresentationMode] = None


class ChatUpdate(BaseModel):
    name: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None


class Chat(ChatBase):
    id: int
    user_id: int
    network_id: int
    provider: Optional[str] = None
    model: Optional[str] = None
    # Read-only: set by PATCH /chat/{id} whenever the client sends a name.
    name_is_custom: bool = False
    presentation_mode: PresentationMode = "ui"
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class LlmModelOption(BaseModel):
    id: str
    label: str
    default: bool = False


class LlmProviderOption(BaseModel):
    id: str
    label: str
    models: List[LlmModelOption]


class ToolSummary(BaseModel):
    name: str
    summary: str


class SampleNetworkOption(BaseModel):
    id: str
    name: str
    description: str
    node_count: int
    edge_count: int
    source_url: str
    # "experiment": the thesis evaluation's networks, listed first (ADR 0070).
    group: Literal["experiment", "more"]


class ChatWithNetwork(Chat):
    """Chat with network information."""

    network: Optional[Any] = None  # Allow both Dict and Network model

    model_config = ConfigDict(from_attributes=True)


class ChatMessageBase(BaseModel):
    role: str
    content: str


class ToolExecutionBase(BaseModel):
    tool_name: str
    arguments: Optional[Any] = None
    result: Optional[Any] = None
    thought: Optional[str] = None
    status: str
    error: Optional[str] = None
    call_id: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class ToolExecution(ToolExecutionBase):
    id: int
    message_id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ChatMessage(ChatMessageBase):
    id: int
    chat_id: int
    meta_data: Optional[Any] = None
    tool_executions: List[ToolExecution] = []
    usage: Optional[LlmUsage] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ChatProcessMessage(BaseModel):
    content: str


class ChatProcessRequest(BaseModel):
    message: ChatProcessMessage
    input_request_id: Optional[str] = None
    input_values: Optional[dict] = None
    # "Use these values" on a tuning panel: confirms it and resumes its task.
    parameter_tuning_id: Optional[str] = None
    # "webmcp" when a development agent sent it through the page (ADR 0076).
    # A label kept with the message; it changes nothing the server does.
    sent_via: Optional[Literal["webmcp"]] = None


class TuningApplyRequest(BaseModel):
    # field id ("tool.argument") -> value. Only panel fields are accepted here.
    values: dict
    # "webmcp" when a development agent applied it through the page (ADR 0076).
    sent_via: Optional[Literal["webmcp"]] = None
