from typing import List

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app import schemas
from app.api.v1.endpoints.auth import get_current_user
from app.core import database
from app.core.logging import get_logger
from app.services import (
    chat_service,
    network_service,
    sample_networks,
    turn_service,
    upload_service,
    usage_export,
    usage_report,
    view_versions,
)
from app.services import llm as llm_service
from app.services.llm import inputs, tuning
from app.services.llm.catalog import get_available_provider_catalog, read_policy
from app.services.llm.tool_summaries import tool_summaries
from common import models

logger = get_logger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])


def verify_chat_ownership(chat_id: int, user_id: int, db: Session) -> models.Chat:
    """The user's chat, or 404 whether it is missing or someone else's."""
    chat = chat_service.get_owned_chat(db, chat_id, user_id)
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found or access denied")
    return chat


@router.get("/providers", response_model=List[schemas.LlmProviderOption])
def list_llm_providers(
    db: Session = Depends(database.get_db),
    current_user: models.User = Depends(get_current_user),
):
    """List the LLM providers/models a chat can be pinned to."""
    return get_available_provider_catalog(read_policy(db))


@router.get("/tools", response_model=List[schemas.ToolSummary])
async def list_tool_summaries(
    current_user: models.User = Depends(get_current_user),
):
    """Summarize each tool for the chat panel's tooltip (ADR 0060)."""
    return await tool_summaries()


@router.get("/samples", response_model=List[schemas.SampleNetworkOption])
def list_sample_networks(
    current_user: models.User = Depends(get_current_user),
):
    """List the bundled networks available for starting an analysis."""
    return sample_networks.list_samples()


@router.get("", response_model=List[schemas.Chat])
def list_chats(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Get all chats for the current user."""
    return chat_service.list_chats(db, current_user.id)


@router.get("/{chat_id}", response_model=schemas.ChatWithNetwork)
async def get_chat(
    chat_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Get specific chat with network information."""
    chat = verify_chat_ownership(chat_id, current_user.id, db)
    return await chat_service.open_chat(db, chat)


@router.get("/{chat_id}/messages", response_model=List[schemas.ChatMessage])
def get_messages(
    chat_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Get all messages for a specific chat."""
    verify_chat_ownership(chat_id, current_user.id, db)
    return chat_service.list_messages(db, chat_id)


@router.get("/{chat_id}/usage", response_model=schemas.ChatUsageReport)
def get_chat_usage(
    chat_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Token usage and estimated cost of every LLM task in this chat, oldest first."""
    verify_chat_ownership(chat_id, current_user.id, db)
    return usage_report.chat_usage(db, chat_id)


@router.get("/{chat_id}/usage/export")
def export_chat_usage(
    chat_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Detailed usage of this chat as a JSON download (ADR 0065)."""
    verify_chat_ownership(chat_id, current_user.id, db)
    return JSONResponse(
        usage_export.export(db, current_user.id, chat_id=chat_id),
        headers={
            "Content-Disposition": f'attachment; filename="usage-chat{chat_id}.json"'
        },
    )


@router.get("/{chat_id}/export")
async def export_network(
    chat_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Export the chat's active network (a subgraph, if one is selected) as GraphML."""
    chat = verify_chat_ownership(chat_id, current_user.id, db)

    try:
        graphml_data = await network_service.export_graphml(chat.network_id)
    except network_service.NetworkNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Network not found") from exc
    except network_service.NetworkExportError as exc:
        logger.error(f"GraphML export failed for chat {chat_id}: {exc}")
        raise HTTPException(
            status_code=502, detail="The network could not be exported."
        ) from exc

    return Response(
        content=graphml_data,
        media_type="application/graphml+xml",
        headers={
            "Content-Disposition": (
                f"attachment; filename=network_{chat.network_id}.graphml"
            )
        },
    )


def _validate_pin(db, provider, model):
    if not provider and not model:
        return
    from app.services.llm.catalog import check_model

    try:
        check_model(provider, model, read_policy(db))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("", response_model=schemas.Chat)
def create_chat(
    chat: schemas.ChatCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    logger.info(f"Creating new chat: {chat.name} for user {current_user.id}")
    _validate_pin(db, chat.provider, chat.model)
    return chat_service.create_chat(
        db,
        current_user.id,
        chat.name,
        provider=chat.provider,
        model=chat.model,
        presentation_mode=chat.presentation_mode,
    )


MAX_UPLOAD_SIZE = 50 * 1024 * 1024  # 50MB


@router.post("/{chat_id}/upload", status_code=202)
async def upload_network(
    chat_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    # Verify chat exists and user owns it
    chat = verify_chat_ownership(chat_id, current_user.id, db)

    # Read in chunks with a hard cap so an oversized upload can't
    # exhaust server memory before we reject it.
    chunks = []
    total_size = 0
    while chunk := await file.read(1024 * 1024):
        total_size += len(chunk)
        if total_size > MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=413,
                detail=(
                    "File too large. Maximum size is "
                    f"{MAX_UPLOAD_SIZE // (1024 * 1024)}MB."
                ),
            )
        chunks.append(chunk)
    content = b"".join(chunks)

    # Decode assuming utf-8 for GraphML
    try:
        graphml_data = content.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid file encoding. Please upload a valid UTF-8 encoded GraphML "
                "file."
            ),
        )

    if "<graphml" not in graphml_data[:4096]:
        raise HTTPException(
            status_code=400,
            detail="File does not look like a GraphML document.",
        )

    background_tasks.add_task(
        upload_service.handle_upload_background,
        chat_id,
        chat.network_id,
        graphml_data,
        file.filename,
        language=current_user.language,
    )
    # The request's session stays open until the background task ends.
    database.end_transaction(db)

    return {"status": "accepted"}


@router.post("/{chat_id}/samples/{sample_id}", status_code=202)
async def load_sample_network(
    chat_id: int,
    sample_id: str,
    background_tasks: BackgroundTasks,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Initialize a chat from one allowlisted bundled sample network."""
    chat = verify_chat_ownership(chat_id, current_user.id, db)
    sample = sample_networks.get_sample(sample_id)
    if sample is None:
        raise HTTPException(status_code=404, detail="Sample network not found")

    background_tasks.add_task(
        upload_service.handle_upload_background,
        chat_id,
        chat.network_id,
        sample_networks.load_graphml(sample),
        sample.upload_filename,
        saved_layout=sample_networks.load_saved_layout(sample),
        language=current_user.language,
    )
    # The request's session stays open until the background task ends.
    database.end_transaction(db)

    return {"status": "accepted"}


# Plain `def`: FastAPI runs it in the threadpool, so waiting for the chat row
# lock blocks a worker thread, never the event loop (ADR 0038).
@router.post("/{chat_id}/process", status_code=202)
def process_message(
    chat_id: int,
    request: schemas.ChatProcessRequest,
    background_tasks: BackgroundTasks,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    logger.info(f"Process message request received for chat_id={chat_id}")
    verify_chat_ownership(chat_id, current_user.id, db)
    try:
        accepted = chat_service.accept_message(db, chat_id, request)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if accepted is None:
        return {"status": "already_accepted"}

    background_tasks.add_task(
        turn_service.handle_process_background,
        chat_id,
        accepted.content,
        accepted.resumed_from_input,
        accepted.answer_channel,
    )
    # The request's session stays open until the background task ends.
    database.end_transaction(db)
    return {"status": "accepted"}


@router.get("/{chat_id}/stream")
async def stream(
    chat_id: int,
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    # Verify chat exists and user owns it
    verify_chat_ownership(chat_id, current_user.id, db)
    # The stream outlives this request; without this its session would sit
    # idle in transaction, holding a pooled connection, until the tab closes.
    db.close()

    # Return SSE response with event generator
    return EventSourceResponse(llm_service.event_generator(chat_id, request), ping=15)


@router.patch("/{chat_id}", response_model=schemas.Chat)
def update_chat(
    chat_id: int,
    chat_update: schemas.ChatUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Update a chat (e.g. rename, or pin its LLM provider/model)."""
    logger.info(f"Updating chat {chat_id} with data: {chat_update}")
    chat = verify_chat_ownership(chat_id, current_user.id, db)

    if chat_update.model_fields_set & {"provider", "model"}:
        changes = chat_update.model_dump(exclude_unset=True)
        _validate_pin(
            db, changes.get("provider", chat.provider), changes.get("model", chat.model)
        )
    return chat_service.update_chat(
        db, chat, chat_update.model_dump(exclude_unset=True)
    )


@router.get("/{chat_id}/inputs/{request_id}")
def get_analysis_input(
    chat_id: int,
    request_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    chat = verify_chat_ownership(chat_id, current_user.id, db)
    request = chat_service.get_input_request(db, chat_id, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="Question not found")
    return inputs.serialize_request(request, chat.network_id)


@router.get("/{chat_id}/layout-preview")
async def get_layout_preview(
    chat_id: int,
    layout: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Thumbnail of one layout of the chat's current network (ADR 0055).

    Drawn beside a layout choice; nothing is saved and the view is unchanged.
    """
    chat = verify_chat_ownership(chat_id, current_user.id, db)
    network_id = chat.network_id
    db.commit()  # end the read transaction before the await (ADR 0038)
    if network_id is None:
        raise HTTPException(status_code=404, detail="This chat has no network yet")
    try:
        return await network_service.layout_preview(network_id, layout)
    except network_service.NetworkPipelineError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{chat_id}/view-versions")
def list_view_versions(
    chat_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Every display the chat showed, oldest first (ADR 0028)."""
    verify_chat_ownership(chat_id, current_user.id, db)
    return view_versions.list_versions(db, chat_id)


@router.get("/{chat_id}/view-versions/{number}/thumbnail")
def get_view_version_thumbnail(
    chat_id: int,
    number: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """A thinned copy of how version `number` looked, for a popup (ADR 0028)."""
    verify_chat_ownership(chat_id, current_user.id, db)
    version = view_versions.get(db, chat_id, number)
    if version is None:
        raise HTTPException(status_code=404, detail="View version not found")
    return {**view_versions.describe(db, version), "thumbnail": version.thumbnail}


@router.put("/{chat_id}/view-versions/{number}/image")
async def put_view_version_image(
    chat_id: int,
    number: int,
    request: Request,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Store a picture of the canvas for the latest version, once (ADR 0064).

    The body is the image itself (image/webp or image/png). A picture that came
    too late, after a newer version, is dropped: `has_image` in the answer tells
    whether the version has a picture.
    """
    data = await request.body()  # read before the transaction starts (ADR 0038)
    verify_chat_ownership(chat_id, current_user.id, db)
    try:
        version = view_versions.save_image(
            db, chat_id, number, data, request.headers.get("content-type", "")
        )
    except view_versions.ImageError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    return {"has_image": version.image_type is not None}


@router.get("/{chat_id}/view-versions/{number}/image")
def get_view_version_image(
    chat_id: int,
    number: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """The picture of version `number`; a version's picture never changes."""
    verify_chat_ownership(chat_id, current_user.id, db)
    version = view_versions.get(db, chat_id, number)
    if version is None or version.image_type is None:
        raise HTTPException(status_code=404, detail="This version has no picture")
    return Response(
        content=version.image,
        media_type=version.image_type,
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.post("/{chat_id}/view-versions/{number}/restore")
async def restore_view_version(
    chat_id: int,
    number: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Show version `number` again; it becomes a new version (ADR 0028)."""
    verify_chat_ownership(chat_id, current_user.id, db)
    db.commit()  # end the read transaction before the first await (ADR 0038)
    try:
        payload, version = await view_versions.restore(db, chat_id, number)
    except view_versions.RestoreError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "visualization": payload,
        "version": view_versions.describe(db, version) if version else None,
    }


@router.get("/{chat_id}/tunings/{tuning_id}")
def get_parameter_tuning(
    chat_id: int,
    tuning_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    chat = verify_chat_ownership(chat_id, current_user.id, db)
    row = chat_service.get_tuning(db, chat_id, tuning_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Tuning panel not found")
    return tuning.serialize_tuning(row, chat.network_id)


@router.post("/{chat_id}/tunings/{tuning_id}/apply")
async def apply_parameter_tuning(
    chat_id: int,
    tuning_id: str,
    request: schemas.TuningApplyRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(database.get_db),
):
    """Re-run the panel's pipeline with new field values, without the agent (ADR 0016).

    No row lock is taken here: `tuning.apply` locks and commits around the
    pipeline itself, never across an await (ADR 0038).
    """
    chat = verify_chat_ownership(chat_id, current_user.id, db)
    row = chat_service.get_tuning(db, chat_id, tuning_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Tuning panel not found")
    network_id = chat.network_id
    db.commit()  # end the read transaction before the first await
    try:
        outcome = await tuning.apply(
            db,
            row,
            request.values,
            source="form",
            via=request.sent_via,
            active_network_id=network_id,
            queue=await llm_service.get_event_queue(chat_id),
        )
    except tuning.TuningInactive as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except tuning.TuningError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except tuning.TuningExecutionError as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    await view_versions.record(db, chat_id, "panel")
    return {
        "tuning": tuning.serialize_tuning(row, network_id),
        "changes": outcome["changes"],
        "steps": outcome["steps"],
        "visualization": outcome["visualization"],
    }
