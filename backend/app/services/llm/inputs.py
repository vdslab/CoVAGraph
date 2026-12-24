"""Validated, persistent questions; the model declares controls, never HTML."""

import json
import re
import unicodedata
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.database import for_update
from app.core.timeutil import as_utc
from common import models

from . import language
from .numbers import is_valid_number
from .tuning import latest_confirmed


class OptionDetail(BaseModel):
    """What choosing one option would compute and draw (ADR 0092)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    calculation: str = Field(
        min_length=1,
        max_length=160,
        description="One short phrase: what is calculated, in plain words with the "
        "method name, or that a recorded attribute is used as it is.",
    )
    display: str = Field(
        min_length=1,
        max_length=160,
        description="One short phrase: which value the drawing shows by which "
        "visual channel.",
    )


class InputField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(
        pattern=r"^[a-z][a-z0-9_]{0,39}$",
        description="Stable field key, lowercase letters/numbers/underscores.",
    )
    label: str = Field(
        min_length=1,
        max_length=160,
        description="Short user-facing label in the conversation language.",
    )
    kind: Literal["select", "multiselect", "slider", "number", "text"] = Field(
        description="select for one goal; multiselect for combinable choices; "
        "slider/number for numeric settings; text for an open question."
    )
    options: list[str] = Field(
        default_factory=list,
        max_length=12,
        description="2–12 actual candidates for selection controls. Usually 3 "
        "for analysis goals. Do not include Other: it is added separately.",
    )
    option_details: list[OptionDetail] | None = Field(
        default=None,
        description=(
            "Selection controls only, whenever the options are alternative analyses "
            "or views: one entry per option, in the same order as `options`. Shown "
            "with each option, so the user can compare them. Write in the "
            "conversation language."
        ),
    )
    allow_other: bool = Field(
        default=True,
        description=(
            "Selection controls include Other/free-text by default. "
            "Do not add Other to options. Ignored for non-selection controls."
        ),
    )
    minimum: float | None = Field(default=None, allow_inf_nan=False)
    maximum: float | None = Field(default=None, allow_inf_nan=False)
    step: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    preview_layouts: dict[str, str] | None = Field(
        default=None,
        description=(
            "select only, when the options are alternative layouts: maps each option "
            "to the layout it would draw (a layout_* tool name without the prefix, "
            "e.g. 'forceatlas2', 'circular', 'kamada_kawai'). A hint for display "
            "only: describe each layout in your text and never refer to a preview. "
            "Nothing is drawn until the user answers; then run the chosen layout_* "
            "tool."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_title_alias(cls, value):
        """Accept a common model-generated `title` alias as `label`.

        The advertised schema remains `label`; this normalization only prevents
        a recoverable chat error when a model adds or substitutes `title`.
        Unknown keys still fail under ``extra='forbid'``.
        """
        if not isinstance(value, dict) or "title" not in value:
            return value
        normalized = dict(value)
        title = normalized.pop("title")
        if not normalized.get("label"):
            normalized["label"] = title
        return normalized

    @model_validator(mode="after")
    def check_controls(self):
        if any(not option.strip() or len(option) > 160 for option in self.options):
            raise ValueError("Options must be nonempty and at most 160 characters")
        if len(set(self.options)) != len(self.options):
            raise ValueError("Options must be unique")
        if self.kind in {"select", "multiselect"}:
            if len(self.options) < 2:
                raise ValueError("Selection controls need at least two options")
        elif self.options:
            raise ValueError("Only selection controls accept options")
        if self.option_details:
            if self.kind not in {"select", "multiselect"}:
                raise ValueError("Only selection controls accept option_details")
            if len(self.option_details) != len(self.options):
                raise ValueError(
                    "option_details needs one entry per option, in the same order: "
                    f"{len(self.options)} options, {len(self.option_details)} details"
                )
        if self.kind == "slider" and (self.minimum is None or self.maximum is None):
            raise ValueError("Sliders require minimum and maximum")
        if self.minimum is not None and self.maximum is not None:
            if self.minimum >= self.maximum:
                raise ValueError("minimum must be less than maximum")
        if self.kind not in {"slider", "number"}:
            if any(
                value is not None for value in (self.minimum, self.maximum, self.step)
            ):
                raise ValueError("Only numeric controls accept bounds/step")
        if self.preview_layouts:
            if self.kind != "select":
                raise ValueError("preview_layouts needs kind='select'")
            unknown = set(self.preview_layouts) - set(self.options)
            if unknown:
                raise ValueError(
                    "preview_layouts keys must be options; not options: "
                    f"{sorted(unknown)}"
                )
            for name in self.preview_layouts.values():
                if not re.fullmatch(
                    r"[a-z][a-z0-9_]{0,39}", name.removeprefix("layout_")
                ):
                    raise ValueError(f"preview_layouts: '{name}' is not a layout name")
            self.preview_layouts = {
                option: name.removeprefix("layout_")
                for option, name in self.preview_layouts.items()
            }
        return self

    def _valid_other(self, value):
        return (
            self.allow_other
            and isinstance(value, dict)
            and set(value) == {"other"}
            and isinstance(value["other"], str)
            and bool(value["other"].strip())
            and len(value["other"]) <= 4000
        )

    def validate_answer(self, value):
        if self.kind == "select":
            valid = (
                isinstance(value, str) and value in self.options
            ) or self._valid_other(value)
        elif self.kind == "multiselect":
            valid = (
                isinstance(value, list)
                and bool(value)
                and all(
                    (isinstance(item, str) and item in self.options)
                    or self._valid_other(item)
                    for item in value
                )
            )
            valid = valid and (
                len([item for item in value if isinstance(item, str)])
                == len({item for item in value if isinstance(item, str)})
                and sum(isinstance(item, dict) for item in value) <= 1
            )
        elif self.kind == "text":
            valid = (
                isinstance(value, str) and bool(value.strip()) and len(value) <= 4000
            )
        else:
            valid = is_valid_number(value, self.minimum, self.maximum, self.step)
        if not valid:
            raise ValueError(f"Invalid answer for '{self.label}'")
        return value


def format_answer(value):
    if isinstance(value, dict):
        return f"Other: {value['other']}"
    if isinstance(value, list):
        return ", ".join(format_answer(item) for item in value)
    return str(value)


# Keys of one field, as a model sometimes flattens them into the arguments.
_FIELD_KEYS = frozenset(
    {
        "id",
        "label",
        "kind",
        "options",
        "option_details",
        "allow_other",
        "minimum",
        "maximum",
        "step",
        "title",
    }
)
_FIELD_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_TAG = re.compile(r"<[^>]+>")


def _parse_fields_string(raw: str):
    """The JSON list or object inside a `fields` string, or None if there is none.

    The JSON may be wrapped in leaked XML tags; the first bracketed span is
    tried before the tag-stripped whole.
    """
    cleaned = raw.strip()
    parsed = None
    match = re.search(r"(\[[\s\S]*\]|\{[\s\S]*\})", cleaned)
    if match:
        try:
            parsed = json.loads(match.group(1))
        except json.JSONDecodeError:
            parsed = None
    if parsed is None:
        stripped = _TAG.sub("", cleaned).strip()
        if stripped.startswith(("[", "{")):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                parsed = None
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        return [parsed]
    return None


def _lift_flattened_field(arguments: dict, raw_fields) -> dict:
    """Move field keys out of `arguments` (in place) into one field.

    A `fields` string that is not JSON may be the field's id, tags aside.
    """
    field = {key: arguments.pop(key) for key in list(arguments) if key in _FIELD_KEYS}
    if "id" not in field and isinstance(raw_fields, str):
        candidate_id = _TAG.sub("", raw_fields).strip()
        if candidate_id and _FIELD_ID.fullmatch(candidate_id):
            field["id"] = candidate_id
    field.setdefault("id", "goal")
    return field


def _strip_tags(item):
    """A field with leaked XML tags removed from its string values."""
    if not isinstance(item, dict):
        return item
    return {
        key: _TAG.sub("", value).strip()
        if isinstance(value, str) and "<" in value and ">" in value
        else value
        for key, value in item.items()
    }


def _is_single_option_select(field) -> bool:
    return (
        isinstance(field, dict)
        and field.get("kind") == "select"
        and isinstance(field.get("options"), list)
        and len(field["options"]) == 1
        and isinstance(field["options"][0], str)
    )


def _merge_single_option_selects(fields: list, question: str):
    """One select holding every field's option, or None with fewer than two."""
    options = []
    details = []
    for field in fields:
        option = field["options"][0].strip()
        if option and option not in options:
            options.append(option)
            details.extend((field.get("option_details") or [])[:1])
    if len(options) < 2:
        return None

    # "goal_1", "goal_2", ... were meant as one field called "goal".
    primary_id = str(fields[0].get("id", "goal"))
    base, _, suffix = primary_id.rpartition("_")
    field_id = base if base and suffix.isdigit() else primary_id
    if not field_id or not field_id[0].isalpha():
        field_id = "goal"

    return {
        "id": field_id,
        "kind": "select",
        "label": "分析目的" if language.has_japanese(question) else "Analysis goal",
        "options": options,
        # Kept only when every option has one; they are matched by position.
        "option_details": details if len(details) == len(options) else None,
        "allow_other": any(f.get("allow_other", True) is not False for f in fields),
    }


class InputForm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(
        min_length=1,
        max_length=500,
        description="Required top-level question text, separate from fields and their "
        "labels, in the conversation language. The "
        "explanation of each alternative belongs in option_details, not here.",
    )
    fields: list[InputField] = Field(
        min_length=1,
        max_length=6,
        description="A JSON array of field objects, never a string and never a "
        "single object. Offering alternative goals takes exactly one select "
        'field: [{"id": "analysis_goal", "label": "Analysis goal", "kind": '
        '"select", "options": ["...", "...", "..."]}]. Put every candidate in '
        "that one field's options; do not create one field per candidate.",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_fields_input(cls, value):
        r"""Recover from malformed model outputs for the fields parameter.

        Models (notably Claude/Anthropic) occasionally emit tool calls where:
        1. `fields` is a JSON-encoded string, sometimes prefixed or wrapped by
           internal XML tags such as `\n<parameter name="fields">[{"id": ...}]`.
        2. `fields` is a single dict rather than a list of dicts.
        3. Field parameters (`id`, `label`, `kind`, `options`) are flattened
           into the top-level arguments dictionary rather than nested under `fields`.
        4. Field strings (e.g., `id`, `label`) contain leaked XML tags.
        """
        if not isinstance(value, dict):
            return value

        normalized = dict(value)
        raw_fields = normalized.get("fields")
        if isinstance(raw_fields, str):
            parsed = _parse_fields_string(raw_fields)
            if parsed is not None:
                normalized["fields"] = parsed
        if isinstance(normalized.get("fields"), dict):
            normalized["fields"] = [normalized["fields"]]
        if not isinstance(normalized.get("fields"), list) and any(
            key in normalized for key in ("kind", "options", "label")
        ):
            normalized["fields"] = [_lift_flattened_field(normalized, raw_fields)]
        if isinstance(normalized.get("fields"), list):
            normalized["fields"] = [_strip_tags(item) for item in normalized["fields"]]
        return normalized

    @model_validator(mode="before")
    @classmethod
    def normalize_split_selection_fields(cls, value):
        """Recover when a model creates multiple select fields each holding one option.

        When presenting a set of alternative analysis goals, models occasionally
        declare N separate `select` fields, each with a single candidate in its
        `options` list, instead of declaring one `select` field containing N options.
        Because select controls require at least two options, every field in that
        structure fails validation.
        When all fields in the request are select controls with exactly one option,
        merge them into a single select control with all distinct options.
        """
        if not isinstance(value, dict) or "fields" not in value:
            return value
        raw_fields = value.get("fields")
        if not isinstance(raw_fields, list) or len(raw_fields) < 2:
            return value
        if not all(_is_single_option_select(f) for f in raw_fields):
            return value
        merged = _merge_single_option_selects(
            raw_fields, str(value.get("question", ""))
        )
        if merged is None:
            return value
        return {**value, "fields": [merged]}

    @model_validator(mode="after")
    def unique_fields(self):
        if len({field.id for field in self.fields}) != len(self.fields):
            raise ValueError("Field IDs must be unique")
        return self

    def answer_text(self, values: dict) -> str:
        if set(values) != {field.id for field in self.fields}:
            raise ValueError("Answer every field, using only the requested field IDs")
        lines = [self.question]
        for field in self.fields:
            value = field.validate_answer(values[field.id])
            text = format_answer(value)
            lines.append(f"{field.label}: {text}")
        return "\n".join(lines)


FIELDS_SHAPE_HINT = (
    'fields must be a JSON array of field objects, e.g. [{"id": "analysis_goal", '
    '"label": "Analysis goal", "kind": "select", "options": ["A", "B", "C"]}]. '
    "Use the keys id, label and kind; selection controls need 2-12 distinct "
    "options and Other/free-text is added automatically, so leave it out."
)


def _readable_validation_error(error: ValidationError) -> str:
    """Turn a pydantic dump into one line the model can act on.

    The raw ValidationError reaches the model verbatim as the tool result
    (`ToolExecutor.run`), and its `[type=..., input_value=..., input_type=...]`
    tail says nothing about the shape that would have worked.
    """
    problems = []
    for detail in error.errors():
        location = ".".join(str(part) for part in detail["loc"]) or "(root)"
        problems.append(f"{location}: {detail['msg']}")
    question_hint = ""
    if any(detail["loc"] == ("question",) for detail in error.errors()):
        question_hint = (
            'Include a nonempty top-level "question" alongside "fields", e.g. '
            '{"question": "Which view would you like?", "fields": [...]}. '
            'The field "label" is not the top-level question. '
        )
    return "; ".join(problems) + ". " + question_hint + FIELDS_SHAPE_HINT


def present_question(chat_id, db, arguments, turn_state):
    try:
        form = InputForm.model_validate(arguments)
    except ValidationError as error:
        return {"error": _readable_validation_error(error)}
    chat = for_update(db, db.query(models.Chat).filter_by(id=chat_id)).one()
    db.query(models.AnalysisInput).filter_by(chat_id=chat_id, status="pending").update(
        {"status": "superseded"}
    )
    request = models.AnalysisInput(
        id=str(uuid4()),
        chat_id=chat_id,
        network_id=chat.network_id,
        specification=form.model_dump(),
        status="pending",
        # Answering resumes this same task in a new turn; without this the turn
        # would restart from the three discovery tools and have to re-earn the
        # exposure it already paid for. See ADR 0014.
        activated_tools=sorted(turn_state.get("enabled_tool_names") or ()),
    )
    db.add(request)
    db.commit()
    result = serialize_request(request, chat.network_id)
    turn_state["input_request"] = result
    return {"input_request": result}


def serialize_request(request, active_network_id):
    status = request.status
    if status == "pending" and request.network_id != active_network_id:
        status = "expired"
    return {
        "id": request.id,
        "chat_id": request.chat_id,
        "network_id": request.network_id,
        "status": status,
        **request.specification,
        "answer": request.answer,
    }


def restore_activation(db, chat_id, active_network_id) -> set[str]:
    """Tool names exposed when the most recent answered question was asked.

    Called only on a turn that resumes from an answer. A question asked against
    a different network is ignored: the answer belongs to a view that is no
    longer active, so its exposure is not the exposure this turn wants.

    Confirming a tuning panel resumes its task the same way (ADR 0016); when a
    panel was confirmed after the latest question was asked, its exposure wins.
    """
    request = (
        db.query(models.AnalysisInput)
        .filter_by(chat_id=chat_id, status="answered", network_id=active_network_id)
        .order_by(models.AnalysisInput.created_at.desc())
        .first()
    )
    source = request
    confirmed = latest_confirmed(db, chat_id, active_network_id)
    if confirmed is not None and confirmed.confirmed_at is not None:
        if (
            request is None
            or request.created_at is None
            or as_utc(confirmed.confirmed_at) > as_utc(request.created_at)
        ):
            source = confirmed
    if source is None or not source.activated_tools:
        return set()
    return {name for name in source.activated_tools if isinstance(name, str)}


# "2", "1,3", "1 と 3" after NFKC: numbers separated by commas, spaces or と.
_NUMBERED_ANSWER = re.compile(r"^\d+(?:\s*(?:[,、]|と|and)?\s*\d+)*$")


def numbered_answer(form: "InputForm", text: str) -> dict | None:
    """The values a typed option number stands for, or None to keep it as text.

    Only a question with a single select or multiselect field is answered by
    number, in every presentation mode (ADR 0069): "2" picks the second option
    exactly as clicking it on the card would. Anything else (several fields, a
    number out of range, prose) stays a free-text answer.
    """
    if len(form.fields) != 1:
        return None
    field = form.fields[0]
    if field.kind not in {"select", "multiselect"}:
        return None
    normalized = unicodedata.normalize("NFKC", text).strip().rstrip("。.")
    if not _NUMBERED_ANSWER.match(normalized):
        return None
    numbers = [int(number) for number in re.findall(r"\d+", normalized)]
    if any(not 1 <= number <= len(field.options) for number in numbers):
        return None
    if len(set(numbers)) != len(numbers):
        return None
    chosen = [field.options[number - 1] for number in numbers]
    if field.kind == "select":
        return {field.id: chosen[0]} if len(chosen) == 1 else None
    return {field.id: chosen}


def answer_channel(values, content, form: "InputForm") -> str:
    """How an answer arrived: `card`, `typed_number` or `typed_free` (ADR 0069)."""
    if values is not None:
        return "card"
    return "typed_number" if numbered_answer(form, content or "") else "typed_free"


def accept_answer(chat, db, request_id, values, content):
    """Called under the chat row lock; caller commits with the user message."""
    request = for_update(
        db, db.query(models.AnalysisInput).filter_by(id=request_id, chat_id=chat.id)
    ).first()
    if request is None:
        raise LookupError("Question not found in this chat")
    form = InputForm.model_validate(request.specification)
    if values is None:
        # A typed option number is the same answer as the click (ADR 0069).
        values = numbered_answer(form, content or "")
    answer = values if values is not None else {"free_text": content.strip()}
    if request.status == "answered" and request.answer == answer:
        return None  # Idempotent retry: no second message or LLM execution.
    if request.status != "pending" or request.network_id != chat.network_id:
        raise ValueError("This question is no longer active")
    text = form.answer_text(values) if values is not None else content.strip()
    if not text:
        raise ValueError("An answer is required")
    request.status = "answered"
    request.answer = values if values is not None else {"free_text": text}
    return text
