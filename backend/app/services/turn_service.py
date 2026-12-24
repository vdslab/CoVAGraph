"""Running one agent turn in the background and storing what it produced.

Runs after `POST /chat/{id}/process` has stored the user's message: the agent
answers, and its reply, tool executions and token usage are persisted before
the terminal `message_complete` event goes out.
"""

from datetime import datetime, timezone
from typing import Any, Iterator, Optional, Tuple

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core import app_version, database
from app.core.logging import get_logger
from app.services import agent_turns, view_versions
from app.services import llm as llm_service
from app.services.llm import emitters, service, titles
from app.services.llm import usage as llm_usage
from app.services.llm.catalog import read_policy
from app.services.llm.providers.types import UsageData
from app.services.llm.trace import TurnTrace
from common import models

logger = get_logger(__name__)


def _record_usage(
    db: Session,
    usage: UsageData,
    provider_name: str,
    model_name: str,
    chat_id: int,
    **kwargs: Any,
) -> None:
    if llm_usage.record_usage(
        db, usage, provider=provider_name, model=model_name, chat_id=chat_id, **kwargs
    ):
        db.commit()


def _record_lost_usage(
    chat_id: int, usage: UsageData, provider_name: str, model_name: str
) -> None:
    """Keep the usage of a turn whose reply could not be stored."""
    db = database.SessionLocal()
    try:
        _record_usage(db, usage, provider_name, model_name, chat_id)
    except SQLAlchemyError as e:
        logger.error(f"Failed to record usage for chat {chat_id}: {e}")
    finally:
        db.close()


async def _apply_chat_name(db: Session, chat: models.Chat, name: str) -> None:
    """Persist an auto-generated chat name and tell the open UI about it.

    Only ever called for chats the user has not renamed themselves — the
    `name_is_custom` check belongs to the caller, which already holds the row.
    """
    chat.name = name
    db.commit()
    queue = await llm_service.get_event_queue(chat.id)
    await emitters.emit_chat_renamed(queue, chat.id, name)
    logger.info(f"Auto-named chat {chat.id}: {name!r}")


def _is_first_exchange(db: Session, chat_id: int) -> bool:
    user_message_count = (
        db.query(models.ChatMessage)
        .filter(
            models.ChatMessage.chat_id == chat_id,
            models.ChatMessage.role == "user",
        )
        .count()
    )
    return user_message_count == 1


async def _maybe_autoname_chat(
    db: Session,
    chat_id: int,
    user_message: str,
    assistant_message: str,
    provider_name: str,
    model_name: str,
) -> None:
    """Title the chat from its first exchange.

    Runs at most once per chat — it requires the chat to still have exactly one
    user message — and never touches a chat the user has renamed. The title
    call swallows its own provider errors; a database failure is logged and
    dropped here, since the turn itself has already succeeded.
    """
    try:
        if not provider_name:
            return  # No agent was built, e.g. the pinned model was disabled.
        chat = db.query(models.Chat).filter(models.Chat.id == chat_id).first()
        if not chat or chat.name_is_custom or not _is_first_exchange(db, chat_id):
            return

        title_usage = UsageData()
        current_name, policy = chat.name, read_policy(db)
        database.end_transaction(db)
        title = await titles.generate_chat_title(
            user_message=user_message,
            assistant_message=assistant_message,
            provider_name=provider_name or None,
            model_name=model_name or None,
            current_name=current_name,
            usage=title_usage,
            policy=policy,
        )
        _record_usage(
            db,
            title_usage,
            provider_name,
            model_name,
            chat_id,
            purpose=llm_usage.PURPOSE_TITLE,
        )
        if title and title != chat.name:
            await _apply_chat_name(db, chat, title)
    except SQLAlchemyError as e:
        logger.warning(f"Failed to auto-name chat {chat_id}: {e}")
        db.rollback()


def _tool_calls(execution_log: Optional[list]) -> Iterator[Tuple[dict, dict]]:
    """Each `(step, tool_call)` of the turn's tool-execution steps, in order."""
    for step in execution_log or []:
        if step.get("step_type") != "tool_execution":
            continue
        for tool_call in step.get("tool_calls", []):
            yield step, tool_call


def _add_tool_executions(
    db: Session, message_id: int, execution_log: Optional[list]
) -> None:
    """Add the turn's tool executions to the session; the caller commits."""
    for step, call in _tool_calls(execution_log):
        db.add(
            models.ToolExecution(
                message_id=message_id,
                tool_name=call.get("name"),
                arguments=call.get("args"),
                result=call.get("result"),
                thought=step.get("thought"),
                status=call.get("status", "unknown"),
                error=call.get("error"),
                call_id=call.get("call_id"),
                thought_signature=call.get("thought_signature"),
                started_at=call.get("started_at"),
                completed_at=call.get("completed_at"),
            )
        )


def _isoformat(moment: Any) -> Optional[str]:
    return moment.isoformat() if moment else None


def _tool_executions_payload(execution_log: Optional[list]) -> list[dict]:
    """The turn's tool executions as the chat panel lists them."""
    return [
        {
            "tool_name": call.get("name"),
            "arguments": call.get("args"),
            "result": call.get("result"),
            "thought": step.get("thought"),
            "status": call.get("status", "unknown"),
            "error": call.get("error"),
            "started_at": _isoformat(call.get("started_at")),
            "completed_at": _isoformat(call.get("completed_at")),
        }
        for step, call in _tool_calls(execution_log)
    ]


def _store_reply(
    db: Session,
    chat_id: int,
    reply_text: str,
    execution_log: Optional[list],
    total_usage: UsageData,
    provider_name: str,
    model_name: str,
) -> int:
    """Store the reply, its usage and its tool executions in one transaction.

    A failure stores none of them, so the failure reply that follows is the
    chat's only reply to the turn. Returns the reply's id.
    """
    try:
        meta_data = {"completed_at": datetime.now(timezone.utc).isoformat()}
        version = app_version.current()
        if version is not None:
            meta_data["app_version"] = version
        message = models.ChatMessage(
            chat_id=chat_id,
            role="model",
            content=reply_text,
            # `created_at` is when this transaction began, which is before the
            # model wrote the reply (ADR 0072).
            meta_data=meta_data,
        )
        db.add(message)
        db.flush()
        llm_usage.record_usage(
            db,
            total_usage,
            provider=provider_name,
            model=model_name,
            chat_id=chat_id,
            message_id=message.id,
        )
        _add_tool_executions(db, message.id, execution_log)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return message.id


async def handle_process_background(
    chat_id: int,
    user_message: str,
    resumed_from_input: bool = False,
    answer_channel: Optional[str] = None,
) -> None:
    """Run the agent on `user_message` and store and announce its reply."""
    logger.info(
        f"Background process started for chat_id={chat_id}, "
        f"message='{user_message[:50]}...'"
    )
    db = database.SessionLocal()
    # Stored with the reply, once it is (ADR 0075).
    trace = TurnTrace(chat_id=chat_id)
    unrecorded = None  # (usage, provider, model) spent but not stored yet
    try:
        try:
            (
                reply_text,
                execution_log,
                total_usage,
                provider_name,
                model_name,
            ) = await llm_service.process_chat(
                chat_id,
                user_message,
                db,
                resumed_from_input=resumed_from_input,
                answer_channel=answer_channel,
                trace=trace,
            )
            unrecorded = (total_usage, provider_name, model_name)
            queue = await llm_service.get_event_queue(chat_id)

            if not reply_text:
                # Even an empty response must emit a terminal event, otherwise
                # the frontend stream stays in the loading state forever.
                logger.warning(f"Empty LLM response for chat_id={chat_id}")
                # The tokens were still spent; keep them attributed to the chat.
                _record_usage(db, total_usage, provider_name, model_name, chat_id)
                unrecorded = None
                agent_turns.store(db, trace, None)
                await emitters.emit_message_complete(
                    queue, {"id": None, "content": None, "tool_executions": []}
                )
                return

            message_id = _store_reply(
                db,
                chat_id,
                reply_text,
                execution_log,
                total_usage,
                provider_name,
                model_name,
            )
            unrecorded = None
            logger.info(f"Saved assistant message for chat_id={chat_id}")
            agent_turns.store(db, trace, message_id)
            if view_versions.drew_something(
                call for _, call in _tool_calls(execution_log)
            ):
                # Never raises: a lost version must not fail the stored reply.
                await view_versions.record(db, chat_id, "turn", message_id=message_id)
        except Exception as e:
            # A background task has no caller to raise to: the user is told,
            # and the failure is kept in the chat.
            await _report_turn_failure(chat_id, e, trace)
            if unrecorded is not None and not unrecorded[0].is_empty:
                _record_lost_usage(chat_id, *unrecorded)
            return

        # The reply is stored: nothing from here on may report the turn as
        # failed, which would store a second reply beside it.
        try:
            await emitters.emit_message_complete(
                queue,
                {
                    "id": message_id,
                    "content": reply_text,
                    "tool_executions": _tool_executions_payload(execution_log),
                },
            )
            # Name the chat from what it turned out to be about. Runs after the
            # turn is already reported as complete, so a slow or failing title
            # call cannot delay the answer.
            await _maybe_autoname_chat(
                db, chat_id, user_message, reply_text, provider_name, model_name
            )
        except Exception:
            logger.exception(f"Post-reply work failed for chat_id={chat_id}")
    finally:
        db.close()


async def _report_turn_failure(
    chat_id: int, error: Exception, trace: Optional[TurnTrace] = None
) -> None:
    """Report a failed turn and store it as the reply, then end the turn.

    `process_chat` already turns an agent failure into an error reply; this is
    for a failure around it, such as storing that reply.
    """
    logger.exception(f"Error in process background task: {error}")
    queue = await llm_service.get_event_queue(chat_id)
    await emitters.emit_agent_error(queue, RuntimeError(service.INTERNAL_ERROR_SUMMARY))

    db = database.SessionLocal()
    try:
        chat = db.get(models.Chat, chat_id)
        message = models.ChatMessage(
            chat_id=chat_id,
            role="model",
            content=service.internal_error_reply(
                error, chat.user.language if chat else "en"
            ),
        )
        db.add(message)
        db.commit()
        if trace is not None:
            agent_turns.store(db, trace, message.id)
        await emitters.emit_message_complete(queue, {"id": message.id})
    except SQLAlchemyError as e:
        logger.error(f"Failed to save error message to DB: {e}")
        db.rollback()
    finally:
        db.close()
