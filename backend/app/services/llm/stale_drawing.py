"""Redraw a canvas whose attributes were recomputed after it was drawn (ADR 0095).

A turn that runs out of rounds between a computation and its drawing would
report values the canvas does not show.
"""

from typing import Any, Dict, Set

from sqlalchemy.orm import Session

from app.core import database
from app.core.logging import get_logger
from app.services import network_service
from common import models

from . import drawing, emitters

logger = get_logger(__name__)

REDRAWN_NOTE = (
    " The canvas has been redrawn by the application: it now shows the latest "
    "computed values of {names}, not those of the previous drawing."
)
NOT_REDRAWN_NOTE = (
    " The canvas still shows earlier values of {names}; say so to the user."
)


def _strings_in(value: Any) -> Set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        return set().union(*(_strings_in(item) for item in value))
    return set()


def _attributes_on_canvas(db: Session, network_id: int) -> Set[str]:
    network = db.get(models.Network, network_id)
    if network is None:
        return set()
    return _strings_in(
        [
            network.last_node_size_config,
            network.last_node_color_config,
            network.last_edge_width_config,
            network.last_edge_color_config,
            network.last_node_label_config,
            network.last_filter_config,
        ]
    )


async def refresh(
    db: Session, chat_id: int, queue: Any, turn_state: Dict[str, Any]
) -> str:
    """Redraw if needed; returns what to tell the model about it, or ""."""
    network_id = turn_state.get("network_id")
    undrawn = {
        name
        for owner, name in turn_state.get("undrawn_attributes", set())
        if owner == network_id
    }
    if db is None or not undrawn:
        return ""
    names = ", ".join(sorted(undrawn & _attributes_on_canvas(db, network_id)))
    if not names:
        return ""
    database.end_transaction(db)
    try:
        payload = await drawing.fetch(network_id)
    except network_service.NetworkPipelineError as exc:
        logger.error(f"Redrawing network {network_id} failed: {exc}")
        return NOT_REDRAWN_NOTE.format(names=names)
    if not drawing.is_drawing(payload):
        return NOT_REDRAWN_NOTE.format(names=names)
    await emitters.emit_render_update(queue, payload)
    chat = db.get(models.Chat, chat_id)
    if chat is not None:
        chat.visualization_state = payload
        db.commit()
    turn_state["undrawn_attributes"] = set()
    return REDRAWN_NOTE.format(names=names)
