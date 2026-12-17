"""Text presentation changes how questions are shown, never the model (ADR 0069)."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app import schemas
from app.services import chat_service, usage_export
from app.services.llm.engine import CoVAGraphAgent
from app.services.llm.inputs import (
    InputForm,
    accept_answer,
    answer_channel,
    numbered_answer,
    present_question,
)
from app.services.llm.providers.types import (
    FunctionCallData,
    StreamChunk,
    ToolDefinition,
)
from common import models

ONE_SELECT = {
    "question": "どの分析から始めますか？",
    "fields": [
        {
            "id": "goal",
            "label": "分析の目的",
            "kind": "select",
            "options": [
                "中心性で重要な人物を探す",
                "コミュニティに分ける",
                "経路を調べる",
            ],
        }
    ],
}

ONE_MULTISELECT = {
    "question": "どれを重ねますか？",
    "fields": [
        {
            "id": "channels",
            "label": "表示",
            "kind": "multiselect",
            "options": ["色", "大きさ", "ラベル"],
        }
    ],
}

TWO_FIELDS = {
    "question": "条件は？",
    "fields": [
        {"id": "method", "label": "方法", "kind": "select", "options": ["A", "B"]},
        {
            "id": "iterations",
            "label": "反復",
            "kind": "slider",
            "minimum": 10,
            "maximum": 100,
            "step": 10,
        },
    ],
}


def _chat(db, username, mode=None):
    user = models.User(username=username, hashed_password="unused")
    db.add(user)
    db.commit()
    return chat_service.create_chat(db, user.id, "study", presentation_mode=mode)


# --- storage ----------------------------------------------------------------


def test_chat_defaults_to_ui_and_keeps_the_mode_it_was_created_with(db):
    assert _chat(db, "a").presentation_mode == "ui"
    chat = _chat(db, "b", "text")
    assert chat.presentation_mode == "text"
    assert schemas.Chat.model_validate(chat).presentation_mode == "text"
    # There is no API to change it afterwards.
    assert "presentation_mode" not in schemas.ChatUpdate.model_fields


def test_environment_default_applies_only_when_creation_names_no_mode(db, monkeypatch):
    monkeypatch.setenv("DEFAULT_PRESENTATION_MODE", "text")
    assert _chat(db, "c").presentation_mode == "text"
    assert _chat(db, "d", "ui").presentation_mode == "ui"
    monkeypatch.setenv("DEFAULT_PRESENTATION_MODE", "bogus")
    assert _chat(db, "e").presentation_mode == "ui"


def test_create_rejects_an_unknown_mode():
    with pytest.raises(ValueError):
        schemas.ChatCreate(name="x", presentation_mode="slider")


# --- typed option numbers -----------------------------------------------------


@pytest.mark.parametrize(
    "typed, expected",
    [
        ("2", {"goal": "コミュニティに分ける"}),
        (" ２。", {"goal": "コミュニティに分ける"}),
        ("4", None),
        ("0", None),
        ("1,2", None),
        ("2番", None),
        ("コミュニティ", None),
    ],
)
def test_a_typed_number_picks_that_option_of_a_single_select(typed, expected):
    assert numbered_answer(InputForm.model_validate(ONE_SELECT), typed) == expected


def test_a_multiselect_takes_several_numbers_in_the_order_typed():
    form = InputForm.model_validate(ONE_MULTISELECT)
    assert numbered_answer(form, "3, 1") == {"channels": ["ラベル", "色"]}
    assert numbered_answer(form, "1と2") == {"channels": ["色", "大きさ"]}
    assert numbered_answer(form, "1,1") is None


def test_questions_with_several_fields_are_answered_in_free_text():
    assert numbered_answer(InputForm.model_validate(TWO_FIELDS), "1") is None


@pytest.mark.parametrize("mode", ["ui", "text"])
def test_typed_number_is_the_same_answer_as_the_click_in_both_modes(db, mode):
    clicked_chat = _chat(db, f"click-{mode}", mode)
    typed_chat = _chat(db, f"typed-{mode}", mode)
    clicked = present_question(clicked_chat.id, db, ONE_SELECT, {})["input_request"]
    typed = present_question(typed_chat.id, db, ONE_SELECT, {})["input_request"]

    click_text = accept_answer(
        clicked_chat, db, clicked["id"], {"goal": "コミュニティに分ける"}, ""
    )
    typed_text = accept_answer(typed_chat, db, typed["id"], None, "2")
    db.commit()

    assert typed_text == click_text
    assert (
        db.get(models.AnalysisInput, typed["id"]).answer
        == db.get(models.AnalysisInput, clicked["id"]).answer
    )
    # A retried send of the same number is not a second answer.
    assert accept_answer(typed_chat, db, typed["id"], None, "2") is None


def test_free_text_stays_free_text(db):
    chat = _chat(db, "free", "text")
    question = present_question(chat.id, db, ONE_SELECT, {})["input_request"]
    text = accept_answer(chat, db, question["id"], None, "おまかせで")
    assert text == "おまかせで"
    assert db.get(models.AnalysisInput, question["id"]).answer == {
        "free_text": "おまかせで"
    }


def test_answer_channel_names_how_the_answer_arrived():
    form = InputForm.model_validate(ONE_SELECT)
    assert answer_channel({"goal": "経路を調べる"}, "", form) == "card"
    assert answer_channel(None, "3", form) == "typed_number"
    assert answer_channel(None, "経路で", form) == "typed_free"


def test_accepted_message_carries_the_answer_channel(db):
    chat = _chat(db, "accept", "text")
    question = present_question(chat.id, db, ONE_SELECT, {})["input_request"]
    accepted = chat_service.accept_message(
        db,
        chat.id,
        schemas.ChatProcessRequest(
            message=schemas.ChatProcessMessage(content="1"),
            input_request_id=question["id"],
        ),
    )
    assert accepted.resumed_from_input is True
    assert accepted.answer_channel == "typed_number"
    assert accepted.content.endswith("分析の目的: 中心性で重要な人物を探す")


# --- the model sees the same thing in both modes -----------------------------


async def _run_asking_turn(db, chat):
    """One turn that asks a question; returns what the provider was given."""
    with patch("app.services.llm.providers.factory.build", return_value=MagicMock()):
        agent = CoVAGraphAgent(db=db)
    agent.provider.supports_native_thinking = False
    agent.provider.model_name = "fake"
    sent = []

    def generate(history, tools, system_instruction):
        sent.append(
            (
                system_instruction,
                [(t.name, t.description, t.parameters) for t in tools],
            )
        )

        async def stream():
            yield StreamChunk(
                text="三つの見方があります。",
                function_calls=[FunctionCallData(name="ask_user", args=ONE_SELECT)],
            )

        return stream()

    agent.provider.generate.side_effect = generate

    @asynccontextmanager
    async def no_session():
        yield None

    tools = [
        ToolDefinition(
            name="analysis_degree_centrality", description="d", parameters={}
        )
    ]
    with (
        patch(
            "app.services.llm.mcp_client.get_tools",
            new_callable=AsyncMock,
            return_value=tools,
        ),
        patch("app.services.llm.mcp_client.session_scope", no_session),
    ):
        _, log, _ = await agent.process_turn(
            [],
            AsyncMock(),
            chat.id,
            chat.network_id,
            user_text="何ができますか",
            presentation_mode=chat.presentation_mode,
        )
    results = [
        {
            key: value
            for key, value in call["result"]["input_request"].items()
            if key not in {"id", "chat_id", "network_id"}
        }
        for step in log
        for call in step.get("tool_calls", [])
    ]
    return sent, results


@pytest.mark.asyncio
async def test_system_prompt_tools_and_tool_results_do_not_depend_on_the_mode(db):
    ui_sent, ui_results = await _run_asking_turn(db, _chat(db, "inv-ui", "ui"))
    text_sent, text_results = await _run_asking_turn(db, _chat(db, "inv-text", "text"))

    assert ui_sent and ui_sent == text_sent
    assert ui_results and ui_results == text_results
    assert "presentation" not in ui_sent[0][0].lower()


# --- the export says which condition a turn ran under -------------------------


def test_usage_export_names_each_entrys_presentation_mode(db):
    chat = _chat(db, "export", "text")
    db.add(
        models.LlmUsage(
            user_id=chat.user_id,
            chat_id=chat.id,
            purpose="chat",
            provider="google",
            model="m",
            input_tokens=1,
            output_tokens=1,
        )
    )
    db.commit()
    entries = usage_export.export(db, chat.user_id, chat.id)["entries"]
    assert [entry["presentation_mode"] for entry in entries] == ["text"]
