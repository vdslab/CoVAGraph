from typing import Any, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.core import database
from app.core.logging import get_logger
from app.core.ui_text import say
from common import models

from . import context, emitters, engine, events, history, language, markup
from .providers import factory as provider_factory
from .providers.types import UsageData
from .trace import TurnTrace

logger = get_logger(__name__)


def _format_exception_message(e: BaseException) -> str:
    if isinstance(e, BaseExceptionGroup):
        return "; ".join(_format_exception_message(exc) for exc in e.exceptions)
    return f"{type(e).__name__}: {e}"


def _error_reply(e: BaseException) -> str:
    """The stored reply for a failed turn: an error card, not a raw repr.

    Provider SDK errors carry a readable `message` and an HTTP code and status
    next to a repr of the whole response body; the card shows the former and
    keeps the latter as folded detail.
    """
    if isinstance(e, BaseExceptionGroup):
        return markup.error_block("Error", _format_exception_message(e))
    code = getattr(e, "code", None) or getattr(e, "status_code", None)
    status = getattr(e, "status", None)
    title = " ".join(
        str(part)
        for part in (type(e).__name__, code, status)
        if isinstance(part, (int, str)) and part
    )
    message = getattr(e, "message", None)
    summary = message if isinstance(message, str) and message.strip() else str(e)
    return markup.error_block(title, summary or type(e).__name__, str(e))


INTERNAL_ERROR_SUMMARY = (
    "Something went wrong while finishing this reply. Please try again."
)


def internal_error_reply(e: BaseException, account_language: str) -> str:
    """The stored reply for a failure around the agent, such as storing its reply.

    The same error card as `_error_reply`, naming only the exception type: the
    message of such an error (a database error's SQL and parameters, say)
    describes the server, not the request, so it stays in the log.
    """
    return markup.error_block(
        type(e).__name__, say(account_language, INTERNAL_ERROR_SUMMARY)
    )


async def process_chat(
    chat_id: int,
    user_message: str,
    db: Session,
    *,
    resumed_from_input: bool = False,
    answer_channel: Optional[str] = None,
    trace: Optional[TurnTrace] = None,
) -> Tuple[str, List[Any], UsageData, str, str]:
    """Process a chat message with the configured LLM provider and its tools.

    `trace` receives the turn's events; the caller stores it (ADR 0075).
    """
    logger.info(f"Processing chat_id={chat_id}, message='{user_message[:50]}...'")
    queue = await events.get_event_queue(chat_id)
    agent = None

    try:
        chat = db.query(models.Chat).filter(models.Chat.id == chat_id).first()
        if not chat:
            raise ValueError("Chat not found")
        network_id = chat.network_id

        chat_history = history.build_history(chat_id, user_message, db)
        database.end_transaction(db)

        # The summary is appended to the system prompt (see engine.process_turn)
        # so the agent always knows the current network's contents, regardless
        # of what the user asked. Empty when the network cannot be read.
        context_summary, network_large = await context.build_turn_context(network_id)

        # Tell the UI the turn has started. This is our status line, not the
        # model's reasoning, so it goes out as `progress` — see emitters.py.
        await emitters.emit_progress(
            queue, say(chat.user.language, "Analyzing your request")
        )

        # The chat's pinned model, else the user's default.
        provider_name, model_name = provider_factory.resolve_chat_model(chat)
        agent = engine.CoVAGraphAgent(
            db, provider_name=provider_name, model_name=model_name
        )

        final_response_text, execution_log, total_usage = await agent.process_turn(
            history=chat_history,
            queue=queue,
            chat_id=chat_id,
            network_id=network_id,
            context_summary=context_summary,
            network_large=network_large,
            user_text=user_message,
            resumed_from_input=resumed_from_input,
            # Recorded in the trace and audit log only; the model never sees
            # either (ADR 0069).
            presentation_mode=chat.presentation_mode or "ui",
            answer_channel=answer_channel,
            trace=trace,
            turn_language=language.of_turn(db, chat),
        )

        return (
            final_response_text,
            execution_log,
            total_usage,
            agent.provider_name,
            agent.provider.model_name,
        )

    except Exception as e:
        logger.exception(f"Error in process_chat: {e}")
        await emitters.emit_agent_error(queue, e)

        error_reply = _error_reply(e)
        # Tokens spent and tools run before the failure are still recorded.
        if agent is not None:
            return (
                error_reply,
                agent.execution_log,
                agent.turn_usage,
                agent.provider_name,
                agent.provider.model_name,
            )
        return error_reply, [], UsageData(), "", ""
