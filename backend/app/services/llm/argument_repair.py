"""Reading tool arguments whose JSON type is wrong but whose meaning is not.

Models that are weaker at tool calling send `"5"` for 5, `"true"` for true, one
value where a list is declared, or a list written as a JSON string. Refusing
those costs a round each, and three refusals end the turn (ADR 0080).

A value is rewritten only when the declared schema leaves one reading. A list or
object that was found but still does not fit is unpacked anyway, so that the
refusal names the wrong key inside it rather than its wrapping.
Names are never guessed: an unknown
parameter or attribute is still refused with the real names.
"""

import json
import math
from typing import Any, Dict, List, Optional, Tuple

import jsonschema

_MISSING = object()
_NULL_WORDS = {"", "null", "none", "undefined"}


def _fits(value: Any, schema: Dict[str, Any]) -> bool:
    return jsonschema.Draft202012Validator(schema).is_valid(value)


def _from_text(text: str, kind: Optional[str]) -> Any:
    """`text` read as a JSON value of type `kind`, or `_MISSING`."""
    word = text.strip()
    if kind == "null" and word.lower() in _NULL_WORDS:
        return None
    if kind == "boolean" and word.lower() in ("true", "false"):
        return word.lower() == "true"
    if kind in ("integer", "number"):
        try:
            number = float(word)
        except ValueError:
            return _MISSING
        if not math.isfinite(number):
            return _MISSING
        if number.is_integer() and "e" not in word.lower() and "." not in word:
            return int(word)
        return number
    if kind in ("array", "object"):
        try:
            parsed = json.loads(word)
        except ValueError:
            return _MISSING
        if isinstance(parsed, list if kind == "array" else dict):
            return parsed
    return _MISSING


def _repair_children(value: Any, schema: Dict[str, Any]) -> Any:
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        return [_repair(item, schema["items"]) for item in value]
    if isinstance(value, dict):
        named = schema.get("properties") or {}
        extra = schema.get("additionalProperties")
        extra = extra if isinstance(extra, dict) else {}
        return {
            key: _repair(item, named.get(key, extra)) for key, item in value.items()
        }
    return value


def _candidate(value: Any, schema: Dict[str, Any]) -> Any:
    """`value` read as this one schema branch, or `_MISSING`."""
    kind = schema.get("type")
    if isinstance(value, str) and kind != "string":
        parsed = _from_text(value, kind)
        if parsed is not _MISSING:
            return _repair_children(parsed, schema)
    if kind == "string":
        if isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if isinstance(value, str):
            same = [
                option
                for option in schema.get("enum", [])
                if isinstance(option, str) and option.lower() == value.strip().lower()
            ]
            return same[0] if len(same) == 1 else value
    if kind == "array" and not isinstance(value, list) and value is not None:
        # "a, b" may be two values or one that contains a comma: leave it.
        # An empty or null word is an omitted value, not a list holding it.
        if isinstance(value, str) and (
            "," in value or value.strip().lower() in _NULL_WORDS
        ):
            return _MISSING
        value = [value]
    return _repair_children(value, schema)


def _repair(value: Any, schema: Dict[str, Any]) -> Any:
    """`value`, or its only reading that fits `schema`."""
    if not schema or _fits(value, schema):
        return value
    readings: List[Any] = []
    unpacked: List[Any] = []
    for branch in schema.get("anyOf") or [schema]:
        reading = _candidate(value, branch)
        if reading is _MISSING:
            continue
        if _fits(reading, branch):
            if reading not in readings:
                readings.append(reading)
        elif isinstance(reading, (list, dict)):
            unpacked.append(reading)
    if not readings:
        readings = unpacked
    return readings[0] if len(readings) == 1 else value


def repair_arguments(
    args: Dict[str, Any], schema: Optional[Dict[str, Any]]
) -> Tuple[Dict[str, Any], List[str]]:
    """`args` with mistyped values rewritten, and a note for each change."""
    properties = (schema or {}).get("properties")
    if not isinstance(properties, dict):
        return args, []

    notes: List[str] = []
    # The whole call wrapped once more: {"arguments": {...}}.
    if len(args) == 1:
        wrapper, inner = next(iter(args.items()))
        if (
            wrapper in ("arguments", "args", "parameters", "params")
            and wrapper not in properties
            and isinstance(inner, dict)
        ):
            args = inner
            notes.append(f"arguments were read from inside '{wrapper}'")

    repaired = {}
    for name, value in args.items():
        new = _repair(value, properties[name]) if name in properties else value
        repaired[name] = new
        if type(new) is not type(value) or new != value:
            notes.append(f"{name} was read as {_brief(new)}")
    return repaired, notes


def _brief(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= 120 else text[:119] + "…"
