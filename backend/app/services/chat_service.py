"""Chats as the user sees them: owning, listing, creating, opening and messaging one.

The HTTP layer (`api/v1/endpoints/chat.py`) maps these results and exceptions
to responses; the agent turn and the upload pipeline that follow a request run
in `turn_service` and `upload_service`.
"""

import os
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy.orm import Session, joinedload

from app import schemas
from app.core import database
from app.core.logging import get_logger
from app.services import network_service
from app.services.llm import inputs, language, tuning
from common import models

logger = get_logger(__name__)


def get_owned_chat(db: Session, chat_id: int, user_id: int) -> Optional[models.Chat]:
    """The chat, or None when it does not exist or belongs to someone else."""
    return (
        db.query(models.Chat)
        .filter(models.Chat.id == chat_id, models.Chat.user_id == user_id)
        .first()
    )


def list_chats(db: Session, user_id: int) -> list[models.Chat]:
    """The user's chats, most recently updated first."""
    return (
        db.query(models.Chat)
        .filter(models.Chat.user_id == user_id)
        .order_by(models.Chat.updated_at.desc())
        .all()
    )


def list_messages(db: Session, chat_id: int) -> list[models.ChatMessage]:
    """The chat's messages, oldest first, with each one's token usage."""
    return (
        db.query(models.ChatMessage)
        .options(joinedload(models.ChatMessage.usage))
        .filter(models.ChatMessage.chat_id == chat_id)
        .order_by(models.ChatMessage.created_at.asc())
        .all()
    )


PRESENTATION_MODES = ("ui", "text")


def default_presentation_mode() -> str:
    """The mode of a chat created without one: `DEFAULT_PRESENTATION_MODE`, else ui."""
    value = (os.getenv("DEFAULT_PRESENTATION_MODE") or "ui").strip().lower()
    return value if value in PRESENTATION_MODES else "ui"


def create_chat(
    db: Session,
    user_id: int,
    name: str,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    presentation_mode: Optional[str] = None,
) -> models.Chat:
    """A chat with its own, still empty, network."""
    network = models.Network(name=f"{name} Network")
    db.add(network)
    db.commit()
    db.refresh(network)

    chat = models.Chat(
        name=name,
        user_id=user_id,
        network_id=network.id,
        provider=provider,
        model=model,
        presentation_mode=presentation_mode or default_presentation_mode(),
    )
    db.add(chat)
    db.commit()
    db.refresh(chat)
    return chat


def update_chat(db: Session, chat: models.Chat, changes: dict[str, Any]) -> models.Chat:
    """Apply a rename or a provider/model pin."""
    for field, value in changes.items():
        setattr(chat, field, value)
    # A name the user typed is final: pin it so neither the upload-filename nor
    # the LLM-generated title can overwrite it later.
    if changes.get("name"):
        chat.name_is_custom = True
    db.commit()
    db.refresh(chat)
    return chat


def _network_has_nodes(db: Session, network_id: Optional[int]) -> bool:
    """Whether any data has been imported into `network_id` yet."""
    if network_id is None:
        return False
    return (
        db.query(models.Node.id).filter(models.Node.network_id == network_id).first()
        is not None
    )


async def _drawing_for(db: Session, chat: models.Chat) -> Optional[dict]:
    """What the canvas shows when the chat is opened, or None for nothing yet.

    The saved state when there is one; otherwise the network drawn from its
    saved style, over REST (ADR 0045). An MCP drawing tool would return only a
    receipt, which the canvas cannot draw.
    """
    if chat.visualization_state:
        return chat.visualization_state
    if not _network_has_nodes(db, chat.network_id):
        # A new chat whose file is not uploaded yet: there is nothing to draw,
        # and asking networkx-api only fails for want of a layout.
        return None
    logger.info(f"No saved visualization for chat {chat.id}, generating default.")
    try:
        return await network_service.build_visualization(chat.network_id)
    except network_service.NetworkPipelineError:
        # The chat still opens, with an empty canvas; the next drawing fills it.
        logger.exception(f"Failed to fetch visualization for chat {chat.id}")
        return None


async def open_chat(db: Session, chat: models.Chat) -> dict[str, Any]:
    """The chat with what its canvas should show, as `schemas.ChatWithNetwork`."""
    return {
        **schemas.Chat.model_validate(chat).model_dump(),
        "network": await _drawing_for(db, chat),
    }


def get_input_request(
    db: Session, chat_id: int, request_id: str
) -> Optional[models.AnalysisInput]:
    return (
        db.query(models.AnalysisInput).filter_by(id=request_id, chat_id=chat_id).first()
    )


def get_tuning(
    db: Session, chat_id: int, tuning_id: str
) -> Optional[models.ParameterTuning]:
    return (
        db.query(models.ParameterTuning)
        .filter_by(id=tuning_id, chat_id=chat_id)
        .first()
    )


@dataclass(frozen=True)
class AcceptedMessage:
    """A user message stored and ready for the agent."""

    content: str
    # True when it answers a question or confirms a tuning panel: the turn then
    # resumes the task that asked (ADR 0014, 0016).
    resumed_from_input: bool
    # For a question's answer: `card`, `typed_number` or `typed_free` (ADR 0069).
    answer_channel: Optional[str] = None


def _resolve_message(
    db: Session, chat: models.Chat, request: schemas.ChatProcessRequest
) -> tuple[Optional[str], bool, Optional[str]]:
    """The text to store, whether it resumes a task, and how a question was answered.

    None text = already taken.

    Raises LookupError for a question or panel that is not in this chat, and
    ValueError for one that is no longer active.
    """
    content = request.message.content
    if request.parameter_tuning_id is not None:
        # Confirming a tuning panel resumes its task like an answer does (ADR 0016).
        return (
            tuning.confirm(chat, db, request.parameter_tuning_id, content),
            True,
            None,
        )
    if request.input_request_id is not None:
        text = inputs.accept_answer(
            chat, db, request.input_request_id, request.input_values, content
        )
        channel = _answer_channel(db, chat, request) if text is not None else None
        return text, True, channel
    if request.input_values is not None:
        raise ValueError("No active question")
    # A message that does not name the question is a new request, not an
    # answer: it may have been written before the question arrived. The open
    # question is retired so it cannot be answered later (ADR 0039).
    db.query(models.AnalysisInput).filter_by(chat_id=chat.id, status="pending").update(
        {"status": "superseded"}
    )
    return content, False, None


def _answer_channel(
    db: Session, chat: models.Chat, request: schemas.ChatProcessRequest
) -> Optional[str]:
    row = get_input_request(db, chat.id, request.input_request_id)
    if row is None:
        return None
    form = inputs.InputForm.model_validate(row.specification)
    return inputs.answer_channel(request.input_values, request.message.content, form)


def accept_message(
    db: Session, chat_id: int, request: schemas.ChatProcessRequest
) -> Optional[AcceptedMessage]:
    """Store the user's message under the chat row lock; None for a retried one.

    The lock serialises it with a running turn's own writes (ADR 0038). See
    `_resolve_message` for what it raises.
    """
    chat = database.for_update(db, db.query(models.Chat).filter_by(id=chat_id)).one()
    content, resumed_from_input, channel = _resolve_message(db, chat, request)
    if content is None:
        db.commit()
        return None
    # The typed number and the click store the same answer, so how it arrived is
    # kept with the message; the model's history never reads this (ADR 0072).
    meta_data = (
        {"answer_channel": channel, "input_request_id": request.input_request_id}
        if channel is not None
        else {}
    )
    if request.parameter_tuning_id is not None:
        # The words are the button's, not the user's (ADR 0085).
        meta_data[language.TUNING_CONFIRMED] = request.parameter_tuning_id
    if request.sent_via is not None:
        meta_data["sent_via"] = request.sent_via  # ADR 0076
    meta_data = meta_data or None
    db.add(
        models.ChatMessage(
            chat_id=chat_id, role="user", content=content, meta_data=meta_data
        )
    )
    db.commit()
    return AcceptedMessage(
        content=content,
        resumed_from_input=resumed_from_input,
        answer_channel=channel,
    )
