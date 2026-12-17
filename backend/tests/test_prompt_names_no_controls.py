"""The model is never told which on-screen controls exist (ADR 0072).

A chat may draw a question or adjustable fields as controls or as plain text,
and the model is not told which (ADR 0069). Text that names a panel or a slider
makes it direct text-mode users to something that is not on their screen.
"""

import json
import re

import pytest
from test_parameter_tuning import LOUVAIN, PAYLOAD, _offer, _remote, chat  # noqa: F401

from app.services.llm import prompts, tuning
from app.services.llm.hooks.builtin import tuning as tuning_hooks
from app.services.llm.hooks.types import HookContext, HookEvent
from app.services.llm.local_tools.interaction import TOOLS
from app.services.llm.skills import registry
from common import models

CONTROLS = re.compile(
    r"\b(panels?|sliders?|cards?|buttons?|click\w*|press\w*)\b"
    r"|\bApply\b(?= button)|パネル|スライダー|カード|ボタン|「適用」",
    re.IGNORECASE,
)
# `slider` is also a value of the `kind` argument: the schema has to name it.
KIND_VALUE = re.compile(
    r"kind='slider'|\"slider\"|slider for a numeric parameter"
    r"|slider/number for numeric settings|Required for slider"
)


def _named_controls(text: str) -> list[str]:
    return [m.group(0) for m in CONTROLS.finditer(KIND_VALUE.sub("", text))]


@pytest.mark.parametrize("native_thinking", [True, False])
def test_system_prompt(native_thinking):
    assert not _named_controls(prompts.build_system_instruction(native_thinking))


def test_every_skill():
    found = {
        skill.name: names
        for skill in registry.all()
        if (names := _named_controls(f"{skill.description}\n{skill.body}"))
    }
    assert not found


@pytest.mark.parametrize("tool", TOOLS, ids=lambda tool: tool.name)
def test_question_and_tuning_tools(tool):
    schema = json.dumps(tool.arguments.model_json_schema(), ensure_ascii=False)
    # Class names and docstrings of the Pydantic models are not instructions.
    assert not _named_controls(f"{tool.description}\n{schema}")


@pytest.mark.asyncio
async def test_active_and_confirmed_context(db, chat):  # noqa: F811
    offered = _offer(db, chat)[0]["parameter_tuning"]
    row = db.get(models.ParameterTuning, offered["id"])
    with _remote({"content": "ok"}, PAYLOAD):
        await tuning.apply(
            db,
            row,
            {f"{LOUVAIN}.resolution": 2.0},
            source="form",
            active_network_id=chat.network_id,
        )
    block = tuning.context_block(db, row)
    assert "the user changed these directly" in block
    assert not _named_controls(block)
    assert not _named_controls(tuning.confirmed_block(db, row))
    assert not _named_controls(tuning.offer_hint([LOUVAIN]))


def test_offer_nudge():
    ctx = HookContext(
        event=HookEvent.NO_TOOL_CALLS,
        chat_id=1,
        network_id=1,
        turn_state={
            "executed_calls": [
                {"name": name, "args": {}, "status": "completed"}
                for name in (LOUVAIN, "visualization_set_node_color")
            ]
        },
        assistant_text="done",
    )
    tuning_hooks.nudge_tuning_offer(ctx)
    prompt = ctx.turn_state["continuation"]["prompt"]
    assert "offer_parameter_tuning" in prompt
    assert not _named_controls(prompt)
