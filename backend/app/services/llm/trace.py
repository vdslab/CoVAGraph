"""Structured trace of one agent turn (ADR 0032, 0075).

Each event is kept whole in `events`, which `turn_service` stores as the turn's
`agent_turns` row, and appended clipped to a JSONL file, one line per event;
`turn_id` groups the events of a turn and `seq` orders them. The trace only
observes: a write that fails is logged and dropped, never raised into the turn.
`scripts/analyze_turns.py` reads the files.

Environment:
    AGENT_TRACE=0      disable tracing
    AGENT_TRACE_DIR    directory for `<YYYY-MM-DD>.jsonl` (default `backend/logs/turns`)
"""

import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

_DEFAULT_DIR = Path(__file__).resolve().parents[3] / "logs" / "turns"
# Long enough to read what the model said or a tool returned, short enough that
# a trace stays an index into the conversation rather than a copy of it.
TEXT_LIMIT = 600
VALUE_LIMIT = 1200

_write_lock = threading.Lock()

# How each long field is shortened in the file. Fields named in _ROW_ONLY are
# left out of it: the database row keeps them whole.
_FILE_CLIP = {
    "user_text": "text",
    "text": "text",
    "prompt": "text",
    "reason": "text",
    "error": "text",
    "final_text": "text",
    "args": "value",
    "effective_args": "value",
    "result": "value",
}
_ROW_ONLY = frozenset({"thought", "raw_result"})


def enabled() -> bool:
    value = os.getenv("AGENT_TRACE", "1").strip().lower()
    return value not in {"0", "false", "off", "no"}


def trace_dir() -> Path:
    configured = os.getenv("AGENT_TRACE_DIR")
    return Path(configured) if configured else _DEFAULT_DIR


def clip(text: Optional[str], limit: int = TEXT_LIMIT) -> Optional[str]:
    if text is None:
        return None
    if len(text) <= limit:
        return text
    return f"{text[:limit]}… (+{len(text) - limit} chars)"


def clip_value(value: Any, limit: int = VALUE_LIMIT) -> Any:
    """A JSON-safe value, replaced by a clipped string when it is too large."""
    try:
        encoded = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):  # Mixed-type keys, or a circular value.
        return clip(repr(value), limit)
    if len(encoded) <= limit:
        return json.loads(encoded)
    return clip(encoded, limit)


def _for_file(record: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for key, value in record.items():
        if key in _ROW_ONLY:
            continue
        kind = _FILE_CLIP.get(key)
        if kind == "text" and isinstance(value, str):
            value = clip(value)
        elif kind == "value":
            value = clip_value(value)
        out[key] = value
    return out


class TurnTrace:
    """The events of one turn: kept whole in `events`, clipped in the day's file.

    `active` is whether the file is written; `events` is kept regardless, so
    the database row exists with `AGENT_TRACE=0` too.
    """

    def __init__(self, chat_id: Any = None, network_id: Any = None) -> None:
        self.turn_id = uuid.uuid4().hex
        self.chat_id = chat_id
        self.network_id = network_id
        self._seq = 0
        self._started = time.monotonic()
        self.started_at = datetime.now(timezone.utc)
        self.active = enabled()
        self.recording = True
        self.events: List[Dict[str, Any]] = []
        # Set by the engine once the turn's system prompt is fixed.
        self.system_prompt: Optional[str] = None
        self.provider: Optional[str] = None
        self.model: Optional[str] = None

    def elapsed_ms(self) -> int:
        return int((time.monotonic() - self._started) * 1000)

    def bind(self, chat_id: Any, network_id: Any) -> None:
        """Name the chat and network of a trace made before the turn knew them."""
        self.chat_id = chat_id
        self.network_id = network_id

    def emit(self, event: str, **fields: Any) -> None:
        if not (self.active or self.recording):
            return
        self._seq += 1
        record: Dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "turn_id": self.turn_id,
            "seq": self._seq,
            "event": event,
            "chat_id": self.chat_id,
            "network_id": self.network_id,
            "elapsed_ms": self.elapsed_ms(),
            **fields,
        }
        if self.recording:
            self.events.append(_json_safe(record))
        if not self.active:
            return
        try:
            line = json.dumps(_for_file(record), ensure_ascii=False, default=str)
            directory = trace_dir()
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"{datetime.now().strftime('%Y-%m-%d')}.jsonl"
            with _write_lock, path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except Exception as exc:  # Observability must never break a turn.
            logger.warning("Turn trace write failed (%s); disabling for this turn", exc)
            self.active = False


def _json_safe(record: Dict[str, Any]) -> Dict[str, Any]:
    """A copy the JSON column accepts: datetimes and other objects as strings."""
    try:
        return json.loads(json.dumps(record, ensure_ascii=False, default=str))
    except (TypeError, ValueError):  # Mixed-type keys, or a circular value.
        return {key: clip_value(value, 10**9) for key, value in record.items()}


class _NullTrace(TurnTrace):
    def __init__(self) -> None:
        super().__init__()
        self.active = False
        self.recording = False


NULL_TRACE = _NullTrace()
