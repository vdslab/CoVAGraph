"""Initialising a chat's network from an uploaded (or bundled sample) GraphML file.

Runs as a background task after `POST /chat/{id}/upload`. Every step is a REST
call to networkx-api, not an MCP tool: uploading is the user's action, and MCP
capped the request below the upload size (ADR 0035).
"""

from typing import Any, Optional

from sqlalchemy.exc import SQLAlchemyError

from app.core import database
from app.core.logging import get_logger
from app.core.ui_text import say
from app.services import llm as llm_service
from app.services import network_service
from app.services.llm import context as llm_context
from app.services.llm import emitters, markup, titles
from common import models

logger = get_logger(__name__)

SUCCESS_TEXT = "Graph uploaded and initialized successfully."


class _StepLog:
    """The pipeline's fixed steps, reported as `progress` events.

    Not `thinking_stream`: no model reasoning happens during an upload, and
    labelling these as the agent's thoughts is simply untrue.
    """

    def __init__(self, queue: Any, language: str):
        self.queue = queue
        self.language = language
        self.labels: list[str] = []

    async def start(self, label: str) -> None:
        label = say(self.language, label)
        self.labels.append(label)
        await emitters.emit_progress(self.queue, label, status="running")

    async def finish(self) -> None:
        await emitters.emit_progress(self.queue, self.labels[-1], status="done")

    @property
    def current(self) -> str:
        return self.labels[-1] if self.labels else say(self.language, "Upload")


def _name_network_after_file(network_id: int, filename: Optional[str]) -> None:
    """Replace a network's placeholder name with one taken from the upload.

    A network is created as "<chat name> Network" before anything is uploaded
    to it, so an untouched chat leaves it called "New Chat Network" — a name
    that then reads, in the overview and in the agent's context, as though it
    were the graph's own. Only that placeholder shape is overwritten.
    """
    file_name = titles.name_from_filename(filename)
    if not file_name:
        return

    db = database.SessionLocal()
    try:
        network = (
            db.query(models.Network).filter(models.Network.id == network_id).first()
        )
        if not network:
            return
        current = (network.name or "").removesuffix(" Network")
        if not titles.is_placeholder_name(current):
            return
        network.name = file_name
        db.commit()
        logger.info(f"Named network {network_id} after the upload: {file_name!r}")
    except SQLAlchemyError as e:
        # Cosmetic: the import itself succeeded, so the upload goes on.
        logger.warning(f"Could not name network {network_id}: {e}")
        db.rollback()
    finally:
        db.close()


def _success_content(
    language: str, steps: list[str], overview_title: str, overview: str
) -> str:
    """The step log, the success line, and the data overview folded behind its title.

    Folded so the contents are available before the first message without
    filling the panel.
    """
    parts = [markup.steps_block(steps), say(language, SUCCESS_TEXT)]
    if overview:
        parts.append(markup.collapsible(overview_title, overview))
    return "\n\n".join(part for part in parts if part)


def _failure_content(steps: _StepLog, error: Exception) -> str:
    parts = (
        markup.steps_block(steps.labels),
        say(
            steps.language,
            'The upload failed during "{step}": {error}',
            step=steps.current,
            error=error,
        ),
    )
    return "\n\n".join(part for part in parts if part)


async def _save_result(
    queue: Any,
    chat_id: int,
    network_id: int,
    final_network_id: int,
    vis_data: dict,
    filename: Optional[str],
    content: str,
) -> None:
    """Point the chat at the imported network, store the reply and announce it."""
    db = database.SessionLocal()
    try:
        chat = db.query(models.Chat).filter(models.Chat.id == chat_id).first()
        if not chat:
            return
        if final_network_id != network_id:
            logger.info(
                f"Network ID updated from {network_id} to {final_network_id} "
                "due to collision/re-upload."
            )
            chat.network_id = final_network_id
        if vis_data:
            chat.visualization_state = vis_data

        # Provisional name from the uploaded file, so the chat stops being
        # "New Chat" before the first message is even sent. The LLM title
        # generated after the first exchange supersedes it.
        renamed_to = None
        if not chat.name_is_custom and titles.is_placeholder_name(chat.name):
            renamed_to = titles.name_from_filename(filename)
            if renamed_to:
                chat.name = renamed_to

        message = models.ChatMessage(chat_id=chat_id, role="model", content=content)
        db.add(message)
        db.commit()
        db.refresh(message)

        if renamed_to:
            logger.info(f"Named chat {chat_id} after upload: {renamed_to!r}")
            await emitters.emit_chat_renamed(queue, chat_id, renamed_to)
        # Before the message, which ends the turn: a request queued behind the
        # import goes out then, and must find the network on screen.
        await emitters.emit_render_update(queue, vis_data)
        await emitters.emit_stored_message(queue, message)
    finally:
        db.close()


async def handle_upload_background(
    chat_id: int,
    network_id: int,
    graphml_data: str,
    filename: Optional[str] = None,
    saved_layout: Optional[dict] = None,
    language: str = "en",
) -> None:
    """Import the file, lay it out, draw it, and describe it, reporting each step.

    `saved_layout` is a bundled sample's display snapshot (ADR 0070): it is
    restored in place of computing the initial layout. `language` is that of the
    uploader's account: the steps and overview are stored in it (ADR 0085).
    """
    logger.info(
        f"Background upload started for chat_id={chat_id}, network_id={network_id}"
    )
    queue = await llm_service.get_event_queue(chat_id)
    steps = _StepLog(queue, language)

    try:
        await steps.start("Importing GraphML data")
        final_network_id = await network_service.import_graphml(
            network_id, graphml_data
        )
        # Before the overview is built, so it reports the file's name and not
        # the placeholder the network was created with.
        _name_network_after_file(final_network_id, filename)

        if saved_layout:
            await steps.start("Loading saved layout")
            restored = await network_service.restore_view_snapshot(
                final_network_id, saved_layout
            )
            layout_name = restored["layout_name"]
        else:
            await steps.start("Calculating initial layout")
            layout_name = await network_service.calculate_initial_layout(
                final_network_id
            )

        await steps.start("Generating initial visualization")
        vis_data = await network_service.build_visualization(final_network_id)

        # A fixed step, not an LLM tool call: the user sees what the data
        # contains before sending their first message.
        await steps.start("Inspecting uploaded data")
        overview_title, overview = await llm_context.build_data_overview(
            final_network_id, layout_name=layout_name, language=language
        )
        await steps.finish()

        await _save_result(
            queue,
            chat_id,
            network_id,
            final_network_id,
            vis_data,
            filename,
            _success_content(language, steps.labels, overview_title, overview),
        )
    except Exception as e:
        # A background task has no caller to raise to: the user is the one to
        # tell, and the failure is kept in the chat.
        await _report_upload_failure(chat_id, queue, steps, e)


async def _report_upload_failure(
    chat_id: int, queue: Any, steps: _StepLog, error: Exception
) -> None:
    """Tell the user which upload step failed, and keep it in the chat.

    The stored reply goes out as `message`, which is terminal on the frontend,
    so this also ends the turn. If even that cannot be stored, `agent_error`
    ends it instead.
    """
    logger.exception(f"Error in upload background task: {error}")
    content = _failure_content(steps, error)

    db = database.SessionLocal()
    try:
        message = models.ChatMessage(chat_id=chat_id, role="model", content=content)
        db.add(message)
        db.commit()
        db.refresh(message)
    except SQLAlchemyError:
        logger.exception(f"Failed to save upload error for chat {chat_id}")
        db.rollback()
        await emitters.emit_agent_error(queue, error)
        return
    finally:
        db.close()
    await emitters.emit_stored_message(queue, message)
