"""Mistyped tool arguments are read as declared, ambiguous ones are left (ADR 0080)."""

import pytest

from app.services.llm.argument_repair import repair_arguments
from app.services.llm.tool_schema import compact_schema


def _optional(schema):
    return {"anyOf": [schema, {"type": "null"}], "default": None}


STRINGS = {"type": "array", "items": {"type": "string"}}
SCHEMA = {
    "type": "object",
    "properties": {
        "count": {"type": "integer"},
        "size": _optional({"type": "number"}),
        "flag": {"type": "boolean"},
        "ids": _optional(STRINGS),
        "targets": STRINGS,
        "name": {"type": "string"},
        "weight": _optional({"type": "string"}),
        "order": {"type": "string", "enum": ["desc", "asc"]},
        "mapping": _optional(
            {"type": "object", "additionalProperties": {"type": "string"}}
        ),
        "value": {"anyOf": [{"type": "string"}, {"type": "number"}]},
        "conditions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"attribute_name": {"type": "string"}, "ranges": STRINGS},
                "required": ["attribute_name"],
            },
        },
    },
}


@pytest.mark.parametrize(
    "name, given, expected",
    [
        ("count", "5", 5),
        ("size", "2.5", 2.5),
        ("flag", "true", True),
        ("flag", "False", False),
        ("ids", "7", ["7"]),
        ("ids", 7, ["7"]),
        ("ids", [0, 1], ["0", "1"]),
        ("ids", '["a", "b"]', ["a", "b"]),
        ("ids", "null", None),
        ("mapping", "", None),
        ("mapping", '{"a": "#fff"}', {"a": "#fff"}),
        ("targets", "node_color", ["node_color"]),
        ("name", 12, "12"),
        ("order", "DESC", "desc"),
        ("conditions", {"attribute_name": "a"}, [{"attribute_name": "a"}]),
        ("conditions", '[{"attribute_name": "a"}]', [{"attribute_name": "a"}]),
    ],
)
def test_a_value_with_one_reading_is_rewritten_and_reported(name, given, expected):
    args, notes = repair_arguments({name: given}, SCHEMA)

    assert args == {name: expected}
    assert type(args[name]) is type(expected)
    assert len(notes) == 1 and name in notes[0]


@pytest.mark.parametrize(
    "args",
    [
        {"count": "five"},
        {"count": "2.5"},
        {"size": "nan"},
        {"ids": "a, b"},
        {"flag": "maybe"},
        {"flag": 1},
        {"order": "up"},
        {"weight": "none"},  # A real value for a string parameter.
        {"value": "5"},
        {"unknown": "5"},
        {"count": 5, "ids": ["1"], "size": None},
    ],
)
def test_ambiguous_or_valid_values_are_left_alone(args):
    assert repair_arguments(args, SCHEMA) == (args, [])


def test_a_container_that_still_does_not_fit_is_unpacked_for_the_error():
    args, _ = repair_arguments({"conditions": '[{"attribute": "a"}]'}, SCHEMA)

    assert args == {"conditions": [{"attribute": "a"}]}


def test_an_invalid_color_reaches_the_guard_unchanged():
    """The highlight guard explains it (PR 67); a repair must not hide it."""
    schema = {"properties": {"color": _optional({"type": "string"})}}

    assert repair_arguments({"color": {}}, schema) == ({"color": {}}, [])


def test_a_wrapped_call_is_unwrapped():
    args, notes = repair_arguments({"arguments": {"count": "3"}}, SCHEMA)

    assert args == {"count": 3}
    assert len(notes) == 2


def test_compact_schema_drops_null_only_where_omitting_means_the_same():
    schema = {
        "type": "object",
        "properties": {
            "a": {**_optional({"type": "string"}), "description": "A."},
            "b": _optional({"type": "string"}),
            "c": {"anyOf": [{"type": "string"}, {"type": "number"}]},
            "d": {"type": "integer", "default": 3},
        },
        "required": ["b"],
    }

    properties = compact_schema(schema)["properties"]

    assert properties["a"] == {"type": "string", "description": "A."}
    for name in "bcd":
        assert properties[name] == schema["properties"][name]
