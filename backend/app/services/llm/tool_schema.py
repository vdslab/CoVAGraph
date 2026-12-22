"""Turn a JSON Schema into one every provider accepts as a tool's parameters.

Both MCP tools (rendered by FastMCP from Pydantic) and local tools (rendered
from their own Pydantic models) go through `provider_safe_schema`, so a schema
feature one provider rejects is removed in one place for all of them.
"""

from typing import Any

from pydantic import BaseModel

# Keys Gemini's `Schema` type rejects with `extra_forbidden`. The server still
# validates the arguments against the full schema, so dropping them from the
# advertised schema loses nothing.
_UNSUPPORTED_KEYS = (
    "title",
    "$defs",
    "definitions",
    "exclusiveMinimum",
    "exclusiveMaximum",
)

# Keys whose value maps names (of properties) to schemas. A name there is data,
# not a schema keyword: a parameter called `title` must survive.
_NAME_MAPS = ("properties", "patternProperties")


def provider_safe_schema(schema: dict | None) -> dict | None:
    """Inline local `$ref`s, then strip the keywords providers reject."""
    if not schema:
        return schema
    return _sanitize(_resolve_refs(schema, schema))


def compact_schema(schema: Any) -> Any:
    """The same schema, shorter, for the model to read (ADR 0080).

    An optional parameter is rendered as `anyOf: [X, null]` with
    `default: null`. Leaving it out means the same, so the model is shown plain
    `X`: a little less text, and no union for a weaker model to misread.
    Calls are still checked against the full schema, which accepts null.
    """
    if isinstance(schema, list):
        return [compact_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    required = schema.get("required") or ()
    compacted = {}
    for key, value in schema.items():
        if key == "properties" and isinstance(value, dict):
            compacted[key] = {
                name: compact_schema(sub if name in required else _without_null(sub))
                for name, sub in value.items()
            }
        else:
            compacted[key] = compact_schema(value)
    return compacted


def _without_null(schema: Any) -> Any:
    if not isinstance(schema, dict) or "anyOf" not in schema:
        return schema
    branches = [b for b in schema["anyOf"] if b != {"type": "null"}]
    if len(branches) == len(schema["anyOf"]) or not branches:
        return schema
    rest = {
        key: value
        for key, value in schema.items()
        if key != "anyOf" and not (key == "default" and value is None)
    }
    if len(branches) == 1:
        # The parameter's own description wins over its type's.
        return {**branches[0], **rest}
    return {"anyOf": branches, **rest}


def model_tool_schema(model: type[BaseModel]) -> dict:
    """The provider-safe parameter schema of a Pydantic model."""
    return provider_safe_schema(model.model_json_schema())


def _resolve_refs(schema: Any, root: dict) -> Any:
    """Replace each local `$ref` (`#/$defs/Name`) with the definition it names."""
    if isinstance(schema, list):
        return [_resolve_refs(item, root) for item in schema]
    if not isinstance(schema, dict):
        return schema

    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        definition: Any = root
        for part in ref[2:].split("/"):
            definition = definition.get(part) if isinstance(definition, dict) else None
        if definition:
            return _resolve_refs(definition, root)
        return schema

    return {
        key: _resolve_refs(value, root)
        for key, value in schema.items()
        if key not in ("$defs", "definitions")
    }


def _sanitize(schema: Any) -> Any:
    if isinstance(schema, list):
        return [_sanitize(item) for item in schema]
    if not isinstance(schema, dict):
        return schema

    cleaned = {
        key: value for key, value in schema.items() if key not in _UNSUPPORTED_KEYS
    }

    # Pydantic renders Tuple[...] as a draft 2020-12 `prefixItems` tuple, which
    # Gemini rejects. Downgrade it to a homogeneous `items` schema; minItems and
    # maxItems still carry the length.
    prefix_items = cleaned.pop("prefixItems", None)
    if prefix_items and "items" not in cleaned:
        cleaned["items"] = prefix_items[0]

    for key, value in cleaned.items():
        if key in _NAME_MAPS and isinstance(value, dict):
            cleaned[key] = {name: _sanitize(sub) for name, sub in value.items()}
        else:
            cleaned[key] = _sanitize(value)
    return cleaned
