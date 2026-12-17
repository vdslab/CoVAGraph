"""The shapes a tuning panel is declared and changed with, and value checks."""

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..numbers import is_valid_number


class TuningError(ValueError):
    """A request the caller can correct (bad value, unknown parameter)."""


class TuningInactive(TuningError):
    """The panel was superseded, confirmed, or belongs to another network."""


class TuningExecutionError(RuntimeError):
    def __init__(self, tool: str, message: str):
        super().__init__(f"{tool} failed: {message}")
        self.tool = tool


def _load_json_string(value):
    """Models occasionally send an array argument as a JSON string."""
    if isinstance(value, str):
        match = re.search(r"(\[[\s\S]*\])", value)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                return value
    return value


_NON_LATIN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def non_english(form, field) -> bool:
    """Whether the panel's own wording shows a CJK conversation."""
    texts = [form.question, field.rationale, field.low_label, field.high_label]
    return any(text and _NON_LATIN.search(text) for text in texts)


class TuningField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str = Field(
        min_length=1,
        max_length=80,
        description=(
            "Pipeline tool whose argument this field adjusts; must be listed in "
            "`tools`."
        ),
    )
    argument: str = Field(
        pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$",
        description="Exact parameter key of that tool, e.g. 'resolution'.",
    )
    kind: Literal["slider", "number", "select", "attribute"] = Field(
        description="slider for a numeric parameter with a sensible range (the usual "
        "case); number for an open-ended one; select for named choices; attribute "
        "for an argument that names a node or edge attribute (e.g. the `attribute` "
        "of visualization_set_node_color): the network's attributes "
        "that fit `accepts` are listed for you, so you give no options. A value of "
        "this schema, not a word for your reply."
    )
    accepts: Literal["numeric", "categorical", "any"] = Field(
        default="any",
        description="attribute only: which attributes to list. numeric for size, "
        "width and gradient colour; categorical for colour by group; any otherwise.",
    )
    entity: Literal["node", "edge"] = Field(
        default="node",
        description="attribute only: list node attributes or edge attributes.",
    )
    label: str | None = Field(
        default=None,
        max_length=40,
        description="A short plain-language name for the field in the conversation "
        "language (e.g. 'まとまりの細かさ' for resolution). Shown as its title; "
        "the real argument name is shown beside it, small.",
    )
    minimum: float | None = Field(
        default=None,
        allow_inf_nan=False,
        description="Low end of the range worth exploring on this data, inside the "
        "tool's own bounds. Required for slider.",
    )
    maximum: float | None = Field(
        default=None,
        allow_inf_nan=False,
        description="High end of the range worth exploring. Required for slider.",
    )
    step: float | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
        description="Granularity. Whole numbers for integer parameters.",
    )
    options: list[str] = Field(
        default_factory=list,
        max_length=12,
        description="select only: the values the parameter accepts.",
    )
    suggested: int | float | str | None = Field(
        default=None,
        description="Your recommended value for this data. It "
        "is shown as a guide and NOT applied. Required when the tool ran with an "
        "automatic default (pass the reported effective value if you have no better "
        "one).",
    )
    rationale: str | None = Field(
        default=None,
        max_length=200,
        description="One sentence, in the conversation language, on why `suggested` "
        "fits this data.",
    )
    explanation: str | None = Field(
        default=None,
        max_length=200,
        description="One sentence, in the conversation language, on what this "
        "parameter does to the view. Shown as the field's description in place of the "
        "tool's English one; required unless the conversation is in English.",
    )
    low_label: str | None = Field(
        default=None,
        max_length=40,
        description="What the low end does to the view, in the conversation language "
        "(e.g. 'larger groups').",
    )
    high_label: str | None = Field(
        default=None,
        max_length=40,
        description="What the high end does to the view (e.g. 'finer groups').",
    )

    @property
    def id(self) -> str:
        return f"{self.tool}.{self.argument}"

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, value):
        """Accept the short names models reach for (`min`, `max`, `default`).

        Seen with a local model that sent `min` twice and never recovered from
        the `extra_forbidden` error. Other unknown keys are still rejected.
        """
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        for alias, name in (
            ("min", "minimum"),
            ("max", "maximum"),
            ("default", "suggested"),
        ):
            if alias in normalized and normalized.get(name) is None:
                normalized[name] = normalized.pop(alias)
        return normalized

    @model_validator(mode="after")
    def check_controls(self):
        if self.kind == "attribute":
            if self.options or any(
                v is not None for v in (self.minimum, self.maximum, self.step)
            ):
                raise ValueError(
                    "attribute fields list the network's attributes themselves; "
                    "give no options, minimum, maximum or step"
                )
            return self
        if self.kind == "select":
            if len(self.options) < 2:
                raise ValueError("select needs at least two options")
            if len(set(self.options)) != len(self.options):
                raise ValueError("options must be unique")
            if any(v is not None for v in (self.minimum, self.maximum, self.step)):
                raise ValueError("select takes options, not minimum/maximum/step")
            return self
        if self.options:
            raise ValueError("Only select fields take options")
        if self.kind == "slider" and (self.minimum is None or self.maximum is None):
            raise ValueError("slider requires minimum and maximum")
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.minimum >= self.maximum
        ):
            raise ValueError("minimum must be less than maximum")
        return self


class TuningForm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(
        min_length=1,
        max_length=300,
        description="Short heading for the adjustable fields, in the conversation "
        "language.",
    )
    tools: list[str] = Field(
        min_length=1,
        max_length=6,
        description="The pipeline re-run on every change, in order: the analysis or "
        "layout call, the encoding call that consumes its output, and "
        "visualization_generate when it was needed to draw. Each must already have "
        "run successfully on the current view (in this or an earlier turn); the "
        "arguments it last ran with become the base, so you do not repeat them.",
    )
    fields: list[TuningField] = Field(
        min_length=1,
        max_length=4,
        description="1-4 parameters that most change the result, most influential "
        "first. Parameters that are meaningful to move together (e.g. ForceAtlas2 "
        "scaling_ratio and gravity) belong in the same call.",
    )

    @model_validator(mode="before")
    @classmethod
    def decode_string_arrays(cls, value):
        if isinstance(value, dict):
            value = dict(value)
            for key in ("tools", "fields"):
                if key in value:
                    value[key] = _load_json_string(value[key])
        return value

    @model_validator(mode="after")
    def check_structure(self):
        if len(set(self.tools)) != len(self.tools):
            raise ValueError("tools must be unique")
        ids = [field.id for field in self.fields]
        if len(set(ids)) != len(ids):
            raise ValueError("Each tool.argument may appear once")
        for field in self.fields:
            if field.tool not in self.tools:
                raise ValueError(f"fields: '{field.tool}' is not listed in tools")
        return self


class ParameterChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    param: str = Field(
        pattern=r"^[a-z][a-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$",
        description="'<tool>.<argument>' of a pipeline tool, e.g. "
        "'analysis_louvain_communities.resolution'. Arguments that are not "
        "offered fields are accepted too.",
    )
    value: int | float | str | bool | None = Field(
        description="The new absolute value (already converted from any relative "
        "request such as 'a bit finer'). null restores the tool's automatic default."
    )


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: list[ParameterChange] = Field(
        min_length=1,
        max_length=10,
        description="Every change the request asks for, in ONE call; the pipeline "
        "re-runs once.",
    )
    tuning_id: str | None = Field(
        default=None,
        description="Which adjustable fields. Omit for the active ones of the "
        "current view.",
    )

    @model_validator(mode="before")
    @classmethod
    def decode_string_array(cls, value):
        if isinstance(value, dict):
            value = dict(value)
            if "changes" in value:
                value["changes"] = _load_json_string(value["changes"])
        return value


# --- JSON schema helpers ----------------------------------------------------


def schema_types(prop: dict) -> set[str]:
    types: set[str] = set()
    declared = prop.get("type")
    if isinstance(declared, str):
        types.add(declared)
    elif isinstance(declared, list):
        types.update(t for t in declared if isinstance(t, str))
    for key in ("anyOf", "oneOf"):
        for sub in prop.get(key) or []:
            if isinstance(sub, dict):
                types |= schema_types(sub)
    return types - {"null"}


def schema_value(prop: dict, key: str):
    if key in prop:
        return prop[key]
    for group in ("anyOf", "oneOf"):
        for sub in prop.get(group) or []:
            if isinstance(sub, dict) and key in sub:
                return sub[key]
    return None


def tool_properties(catalog, tool: str) -> dict:
    definition = catalog.get(tool) if catalog is not None else None
    if definition is None:
        raise TuningError(f"'{tool}' is not an available tool")
    return (definition.parameters or {}).get("properties") or {}


def readable_error(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in detail['loc']) or '(root)'}: {detail['msg']}"
        for detail in error.errors()
    )


# --- values -----------------------------------------------------------------


def format_bounds(spec: dict) -> str:
    text = f"{spec.get('minimum')}–{spec.get('maximum')}"
    if spec.get("step") is not None:
        text += f" (step {spec['step']})"
    return text


def _nearest_step(spec: dict, value) -> str:
    """The grid value closest to `value`, inside the bounds."""
    start = spec.get("minimum") or 0
    step = spec["step"]
    nearest = start + round((value - start) / step) * step
    if spec.get("maximum") is not None and nearest > spec["maximum"]:
        nearest -= step
    return format_value(round(nearest, 10))


def coerce_value(spec: dict, value, *, label: str | None = None):
    """Validate one field value against the panel's own contract."""
    name = label or spec["id"]
    if spec["kind"] == "select":
        if value not in spec["options"]:
            raise TuningError(f"{name}: choose one of {spec['options']}")
        return value
    if spec.get("integer") and isinstance(value, float) and value.is_integer():
        value = int(value)
    if spec.get("integer") and (not isinstance(value, int) or isinstance(value, bool)):
        raise TuningError(f"{name} must be a whole number")
    if not is_valid_number(
        value, spec.get("minimum"), spec.get("maximum"), spec.get("step")
    ):
        if is_valid_number(value, spec.get("minimum"), spec.get("maximum")):
            # In range, between two steps: "outside" sent a model looking at
            # the bounds instead of the grid.
            raise TuningError(
                f"{name}={value!r} is not on the step grid of "
                f"{format_bounds(spec)}; use {_nearest_step(spec, value)}"
            )
        raise TuningError(f"{name}={value!r} is outside {format_bounds(spec)}")
    return value


def format_value(value) -> str:
    return "auto" if value is None else json.dumps(value, ensure_ascii=False)
