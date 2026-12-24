"""Versions of what the chat showed: record, list, restore (ADR 0028).

A version is recorded after a reply that drew something, after a panel apply,
and after a restore. Restoring writes the version's snapshot back, draws it,
and records a new version, so going back can itself be undone.
Recording never fails a turn: errors are logged and the turn goes on.
"""

import hashlib
import json
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.core import database
from app.core.logging import get_logger
from app.services import network_service
from app.services.llm import drawing, tuning
from common import models

logger = get_logger(__name__)

THUMBNAIL_NODES = 200
THUMBNAIL_EDGES = 400

# A picture of the canvas the browser sends once per version (ADR 0064).
MAX_IMAGE_BYTES = 3 * 1024 * 1024
_IMAGE_SIGNATURES = {
    "image/png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/webp": lambda data: data[:4] == b"RIFF" and data[8:12] == b"WEBP",
}

# Calls that change what the canvas shows. Read-only `visualization_get_*`
# calls change nothing, and the content hash drops them anyway.
_DRAWING_LOCAL_TOOLS = frozenset({"apply_parameter_tuning", "view_restore"})


def drew_something(calls: Iterable[Dict[str, Any]]) -> bool:
    """Whether a turn's tool calls redrew the canvas."""
    for call in calls:
        if call.get("status") != "completed":
            continue
        name = call.get("name") or call.get("tool_name") or ""
        if name.startswith("visualization_") or name in _DRAWING_LOCAL_TOOLS:
            return True
        if name == "node_update_label":
            return True
    return False


def thumbnail(drawing_payload: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A thinned copy of a drawing for a popup: largest nodes first.

    Nodes are `[x, y, color, state]`, state 0 = shown, 1 = dimmed; hidden nodes
    are not in the drawing at all. Edges are index pairs into `nodes`.
    """
    if not drawing.is_drawing(drawing_payload):
        return None
    nodes = [n for n in drawing_payload["nodes"] if "x" in n and "y" in n]
    nodes.sort(key=lambda n: -(n.get("size") or 0))
    kept = nodes[:THUMBNAIL_NODES]
    index = {str(n["id"]): i for i, n in enumerate(kept)}
    edges = []
    for link in drawing_payload["links"]:
        source = link.get("source")
        target = link.get("target")
        source = source.get("id") if isinstance(source, dict) else source
        target = target.get("id") if isinstance(target, dict) else target
        a, b = index.get(str(source)), index.get(str(target))
        if a is not None and b is not None:
            edges.append([a, b])
            if len(edges) >= THUMBNAIL_EDGES:
                break
    return {
        "nodes": [
            [
                round(float(n["x"]), 1),
                round(float(n["y"]), 1),
                n.get("color") or "#888888",
                1 if (n.get("opacity") is not None and n["opacity"] < 0.5) else 0,
            ]
            for n in kept
        ],
        "edges": edges,
        "total_nodes": len(drawing_payload["nodes"]),
    }


def _hash(snapshot: Dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, default=str).encode()
    ).hexdigest()


def latest(db: Session, chat_id: int) -> Optional[models.ViewVersion]:
    return (
        db.query(models.ViewVersion)
        .filter(models.ViewVersion.chat_id == chat_id)
        .order_by(models.ViewVersion.number.desc())
        .first()
    )


async def record(
    db: Session,
    chat_id: int,
    source: str,
    message_id: Optional[int] = None,
    restored_from: Optional[int] = None,
) -> Optional[models.ViewVersion]:
    """Record what the chat shows now, unless it equals the latest version.

    A reply that only repeated a restore (same content) takes over the
    restore's version as its own, so the version still points at the reply.
    """
    try:
        chat = db.get(models.Chat, chat_id)
        if chat is None:
            return None
        network_id = chat.network_id
        database.end_transaction(db)
        snapshot = await network_service.view_snapshot(network_id)
        content_hash = _hash(snapshot)
        previous = latest(db, chat_id)
        if previous is not None and previous.content_hash == content_hash:
            if message_id is not None and previous.message_id is None:
                previous.message_id = message_id
                db.commit()
            return previous if source == "restore" else None
        version = models.ViewVersion(
            chat_id=chat_id,
            network_id=network_id,
            message_id=message_id,
            number=(previous.number + 1) if previous else 1,
            source=source,
            restored_from=restored_from,
            snapshot=snapshot,
            thumbnail=thumbnail(chat.visualization_state),
            content_hash=content_hash,
        )
        db.add(version)
        db.commit()
        return version
    except Exception:
        db.rollback()
        logger.exception(f"Recording a view version failed for chat {chat_id}")
        return None


def _summary(db: Session, version: models.ViewVersion) -> str:
    """What produced the version, in tool names: the agent reads this."""
    if version.source == "restore":
        return f"restored version {version.restored_from}"
    if version.source == "panel":
        return "tuning panel applied"
    if version.message_id is None:
        return ""
    names = [
        name
        for (name,) in db.query(models.ToolExecution.tool_name)
        .filter(
            models.ToolExecution.message_id == version.message_id,
            models.ToolExecution.status == "completed",
        )
        .order_by(models.ToolExecution.id)
        .all()
        if name and not name.startswith(("skill_", "tool_search"))
    ]
    return ", ".join(dict.fromkeys(names))


def restored_block(db: Session, chat_id: int, network_id: int) -> Optional[str]:
    """What the agent must know when the user went back to an earlier display.

    The button restores without a turn, so nothing in the conversation says
    that the canvas no longer shows what the last reply describes.
    """
    version = latest(db, chat_id)
    if (
        version is None
        or version.source != "restore"
        or version.message_id is not None
        or version.network_id != network_id
    ):
        return None
    snapshot = version.snapshot or {}
    lines = [
        "# Restored Display",
        f"The user went back to display v{version.restored_from}. The canvas shows "
        "it now, not the display your last reply describes. Take relative requests "
        "from it.",
    ]
    for attributes in (snapshot.get("attributes") or {}).values():
        for name, attr in attributes.items():
            params = (attr.get("cache") or {}).get("computation_params")
            lines.append(f"- {name}: {json.dumps(params, ensure_ascii=False)}")
    return "\n".join(lines)


def describe(db: Session, version: models.ViewVersion) -> Dict[str, Any]:
    snapshot = version.snapshot or {}
    styles = snapshot.get("styles") or {}
    network = db.get(models.Network, version.network_id)
    return {
        "number": version.number,
        "message_id": version.message_id,
        "source": version.source,
        "restored_from": version.restored_from,
        "network_id": version.network_id,
        "network_name": network.name if network else None,
        "layout": snapshot.get("layout_name"),
        "styles": sorted(channel for channel, config in styles.items() if config),
        "made_by": _summary(db, version),
        "has_image": version.image_type is not None,
        "created_at": version.created_at.isoformat() if version.created_at else None,
    }


def list_versions(db: Session, chat_id: int) -> List[Dict[str, Any]]:
    versions = (
        db.query(models.ViewVersion)
        .filter(models.ViewVersion.chat_id == chat_id)
        .order_by(models.ViewVersion.number)
        .all()
    )
    return [describe(db, v) for v in versions]


def get(db: Session, chat_id: int, number: int) -> Optional[models.ViewVersion]:
    return (
        db.query(models.ViewVersion)
        .filter(
            models.ViewVersion.chat_id == chat_id,
            models.ViewVersion.number == number,
        )
        .first()
    )


class ImageError(Exception):
    """A picture that cannot be stored; `status` is the HTTP status to answer."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def save_image(
    db: Session, chat_id: int, number: int, data: bytes, content_type: str
) -> models.ViewVersion:
    """Store the picture of version `number`, once (ADR 0064).

    Only the chat's latest version takes a picture: that is the display the
    canvas shows, so the picture cannot belong to another version. A picture of
    an older version is dropped without an error: a newer version can be
    recorded while the picture is on its way, which the browser cannot prevent.
    The first picture wins: a second one (a reloaded page capturing the same
    display) is dropped too, since both show the same thing. The returned
    version's `image_type` tells whether it has a picture.
    """
    content_type = (content_type or "").split(";")[0].strip().lower()
    check = _IMAGE_SIGNATURES.get(content_type)
    if check is None:
        raise ImageError(f"Unsupported image type {content_type!r}", 415)
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ImageError("The image is empty or larger than allowed", 413)
    if not check(data):
        raise ImageError("The image does not match its type")
    version = get(db, chat_id, number)
    if version is None:
        raise ImageError(f"Version {number} does not exist in this chat.", 404)
    if version.image_type is not None or latest(db, chat_id).number != number:
        return version
    version.image = data
    version.image_type = content_type
    db.commit()
    return version


class RestoreError(Exception):
    pass


async def restore(
    db: Session, chat_id: int, number: int
) -> tuple[Dict[str, Any], Optional[models.ViewVersion]]:
    """Show version `number` again. Returns the drawing and the new version.

    Raises `RestoreError` when the version does not exist or the network
    service fails; nothing is changed then except what that service wrote.
    """
    version = get(db, chat_id, number)
    if version is None:
        raise RestoreError(f"Version {number} does not exist in this chat.")
    network_id, snapshot = version.network_id, version.snapshot
    database.end_transaction(db)
    try:
        await network_service.restore_view_snapshot(network_id, snapshot)
        payload = await drawing.fetch(network_id)
    except network_service.NetworkPipelineError as exc:
        raise RestoreError(str(exc)) from exc
    chat = db.get(models.Chat, chat_id)
    chat.network_id = network_id
    if drawing.is_drawing(payload):
        chat.visualization_state = payload
    if version.created_at is not None:
        tuning.rewind(
            db, chat_id, network_id, version.created_at, note=f"Restored v{number}"
        )
    db.commit()
    new_version = await record(db, chat_id, "restore", restored_from=number)
    return payload, new_version
