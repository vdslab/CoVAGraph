"""The record of study chats (ADR 0072)."""

import csv
import io
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session
from test_parameter_tuning import LOUVAIN, PAYLOAD, _offer, _remote, chat  # noqa: F401
from test_presentation_mode import ONE_SELECT

from app import schemas, study_export
from app.services import chat_service, turn_service
from app.services import study_export as records
from app.services.llm import history, tuning
from app.services.llm.inputs import present_question
from app.services.llm.providers.types import UsageData
from app.services.llm.tuning.scope import MAX_HISTORY
from common import models

START = datetime(2026, 12, 15, 3, 0, tzinfo=timezone.utc)


# --- chat IDs in a response cell ----------------------------------------------


@pytest.mark.parametrize(
    "cell, ids",
    [
        ("392", [392]),
        (" ３９２ ", [392]),
        ("#392.", [392]),
        ("392.0", [392]),
        ("392, 393、394", [392, 393, 394]),
        ("393と392と393", [393, 392]),
        ("課題は392\n次は393", [392, 393]),
        ("http://localhost:5173/chat/392?x=5", [392]),
        ("/chat/392、393", [392, 393]),
        ("393 https://cova.example.com/chat/392", [393, 392]),
        ("https://cova.example.com/chat/392,393", [392, 393]),
    ],
)
def test_ids_are_read_from_numbers_and_urls(cell, ids):
    parsed = records.parse_chat_ids(cell)
    assert (parsed.ids, parsed.unreadable) == (ids, False)


@pytest.mark.parametrize("cell", ["", "  ", None, "なし", "なし。", "None", "-"])
def test_no_chat_is_not_an_error(cell):
    assert records.parse_chat_ids(cell) == records.ParsedCell()


@pytest.mark.parametrize("cell", ["わからない", "http://localhost:5173/settings"])
def test_other_text_is_reported_as_unreadable(cell):
    assert records.parse_chat_ids(cell) == records.ParsedCell([], unreadable=True)


# --- what is stored for the record --------------------------------------------


def _send(db, chat, content, **kwargs):  # noqa: F811
    request = schemas.ChatProcessRequest(message={"content": content}, **kwargs)
    chat_service.accept_message(db, chat.id, request)
    return (
        db.query(models.ChatMessage)
        .filter_by(chat_id=chat.id, role="user")
        .order_by(models.ChatMessage.id.desc())
        .first()
    )


def _reply(db, chat, log=()):  # noqa: F811
    message_id = turn_service._store_reply(
        db,
        chat.id,
        "返答",
        [{"step_type": "tool_execution", "tool_calls": list(log)}],
        UsageData(input_tokens=100, output_tokens=10),
        "google",
        "gemini-3.8-flash",
    )
    return db.get(models.ChatMessage, message_id)


def test_a_typed_number_and_a_click_are_told_apart(db, chat):  # noqa: F811
    channels = []
    for answer in (
        {"input_values": {"goal": "経路を調べる"}, "content": ""},
        {"content": "3"},
        {"content": "経路で"},
    ):
        content = answer.pop("content")
        question = present_question(chat.id, db, ONE_SELECT, {})["input_request"]
        message = _send(db, chat, content, input_request_id=question["id"], **answer)
        assert message.meta_data["input_request_id"] == question["id"]
        channels.append(message.meta_data["answer_channel"])
    assert channels == ["card", "typed_number", "typed_free"]
    assert _send(db, chat, "次の依頼").meta_data is None


def test_a_message_from_webmcp_is_marked(db, chat):  # noqa: F811
    message = _send(db, chat, "色分けして", sent_via="webmcp")
    assert message.meta_data == {"sent_via": "webmcp"}
    question = present_question(chat.id, db, ONE_SELECT, {})["input_request"]
    answer = _send(db, chat, "3", input_request_id=question["id"], sent_via="webmcp")
    assert answer.meta_data["sent_via"] == "webmcp"
    assert answer.meta_data["answer_channel"] == "typed_number"

    _reply(db, chat)
    record = records.chat_record(db, chat.id)
    assert record["turns"][0]["sent_via"] == "webmcp"
    assert records.summarize([record])["webmcp_turns"] == 2


def test_a_webmcp_tuning_change_is_marked(db, studied):
    row = db.query(models.ParameterTuning).filter_by(chat_id=studied.chat.id).one()
    row.history = [{**row.history[0], "via": "webmcp"}, row.history[1]]
    db.commit()
    record = records.chat_record(db, studied.chat.id)
    assert [c["sent_via"] for c in record["tuning_changes"]] == ["webmcp", None]
    assert records.summarize([record])["webmcp_tuning_changes"] == 1


def test_the_model_does_not_see_the_stored_record(db, chat):  # noqa: F811
    question = present_question(chat.id, db, ONE_SELECT, {})["input_request"]
    message = _send(db, chat, "3", input_request_id=question["id"])
    _reply(db, chat)
    sent = repr(history.build_history(chat.id, "次", db))
    assert message.content.splitlines()[0] in sent
    assert "typed_number" not in sent and "completed_at" not in sent


@pytest.mark.asyncio
async def test_every_change_is_stored_but_only_recent_ones_are_shown(db, chat):  # noqa: F811
    offered = _offer(db, chat)[0]["parameter_tuning"]
    row = db.get(models.ParameterTuning, offered["id"])
    total = MAX_HISTORY + 3
    for step in range(total):
        with _remote({"content": "ok"}, PAYLOAD):
            await tuning.apply(
                db,
                row,
                {f"{LOUVAIN}.resolution": round(1.1 + step / 10, 1)},
                source="form",
                active_network_id=chat.network_id,
            )
    assert len(row.history) == total
    shown = tuning.serialize_tuning(row, chat.network_id)["history"]
    assert shown == row.history[-MAX_HISTORY:]
    changes = records.chat_record(db, chat.id)["tuning_changes"]
    assert len(changes) == total
    assert changes[0]["changes"] == [
        {"param": f"{LOUVAIN}.resolution", "before": 1.0, "after": 1.1}
    ]


# --- the export ---------------------------------------------------------------


@pytest.fixture
def studied(db, chat):  # noqa: F811
    """Two turns: one that asks and offers fields, then a typed answer."""
    question = present_question(chat.id, db, ONE_SELECT, {})["input_request"]
    offered = _offer(db, chat)[0]["parameter_tuning"]
    first = _send_at(db, chat, START, "分けて")
    # Sending retired the question; put it back as the reply that asks would.
    db.get(models.AnalysisInput, question["id"]).status = "pending"
    reply = _reply(
        db,
        chat,
        [
            {
                "name": LOUVAIN,
                "args": {"resolution": 1.0},
                "status": "completed",
                "result": {"content": "ok"},
                "started_at": START + timedelta(seconds=1),
                "completed_at": START + timedelta(seconds=3),
            },
            {"name": "layout_spring", "status": "failed", "error": "boom"},
            {
                "name": "offer_parameter_tuning",
                "status": "completed",
                "result": {"parameter_tuning": offered},
            },
            {
                "name": "ask_user",
                "status": "completed",
                "result": {"input_request": question},
            },
        ],
    )
    reply.meta_data = {"completed_at": (START + timedelta(seconds=9)).isoformat()}
    row = db.get(models.ParameterTuning, offered["id"])
    row.history = [
        {
            "changes": [{"param": "p", "before": 1, "after": after}],
            "source": source,
            "at": (START + timedelta(seconds=at)).isoformat(),
        }
        for source, after, at in [("form", 2, 15), ("agent", 3, 25)]
    ]
    second = _send_at(
        db, chat, START + timedelta(seconds=20), "2", input_request_id=question["id"]
    )
    old_reply = _reply(db, chat)
    old_reply.meta_data = None
    old_reply.created_at = START + timedelta(seconds=24)
    # The first turn has its trace (ADR 0075); the second predates the record.
    for turn_id, message_id, status, seconds in [
        ("t1", reply.id, "completed", 0),
        ("t3", None, "empty", 30),
    ]:
        db.add(
            models.AgentTurn(
                id=turn_id,
                chat_id=chat.id,
                message_id=message_id,
                status=status,
                provider="google",
                model="m",
                system_prompt="You are CoVAGraph.",
                events=[{"event": "turn_start", "seq": 1}],
                started_at=START + timedelta(seconds=seconds),
                ended_at=START + timedelta(seconds=seconds + 9),
            )
        )
    db.commit()
    return SimpleNamespace(chat=chat, first=first, second=second, question=question)


def _send_at(db, chat, at, content, **kwargs):  # noqa: F811
    message = _send(db, chat, content, **kwargs)
    message.created_at = at
    db.commit()
    return message


def test_record_has_turns_tools_answers_and_changes(db, studied):
    data = records.chat_record(db, studied.chat.id)
    assert data["format_version"] == records.FORMAT_VERSION
    assert data["presentation_mode"] == "ui"
    assert data["network"]["name"] == data["network"]["root_name"] == "test"
    assert "tuning-test" not in json.dumps(data, ensure_ascii=False)  # the username

    first, second = data["turns"]
    assert first["user_message"] == "分けて"
    assert first["elapsed_ms"] == 9000 and not first["reply_time_is_lower_bound"]
    assert first["answer_channel"] is None
    assert first["questions_asked"] == [studied.question["id"]]
    assert first["tools"][0] | {"started_at": None} == {
        "name": LOUVAIN,
        "arguments": {"resolution": 1.0},
        "status": "completed",
        "started_at": None,
        "duration_ms": 2000,
        "error": None,
        "result": {"content": "ok"},
        "thought": None,
    }
    assert first["tools"][1]["error"] == "boom"
    assert first["usage"]["input_tokens"] == 100
    assert first["usage"]["calls"]

    prompt = first["trace"]["system_prompt"]
    assert data["system_prompts"] == {prompt: "You are CoVAGraph."}
    assert first["trace"]["turn_id"] == "t1"
    assert first["trace"]["events"] == [{"event": "turn_start", "seq": 1}]
    assert data["turns"][1]["trace"] is None
    assert [t["turn_id"] for t in data["turns_without_reply"]] == ["t3"]

    assert second["answer_channel"] == "typed_number"
    assert second["answer_channel_inferred"] is False
    # A reply stored before its completion time was recorded.
    assert second["elapsed_ms"] == 4000 and second["reply_time_is_lower_bound"]

    assert [
        (c["source"], c["turn_index"], c["changes"][0]["after"])
        for c in data["tuning_changes"]
    ] == [("panel", 1, 2), ("agent", 2, 3)]


@pytest.mark.parametrize(
    "mode, channel", [("text", "typed_number"), ("ui", records.UNKNOWN_CHANNEL)]
)
def test_channel_of_an_older_answer_is_inferred(db, studied, mode, channel):
    studied.chat.presentation_mode = mode
    studied.second.meta_data = None
    db.commit()
    turn = records.chat_record(db, studied.chat.id)["turns"][1]
    assert turn["answer_channel"] == channel
    assert turn["answer_channel_inferred"] is True


def test_summary_counts(db, studied):
    counts = records.summarize([records.chat_record(db, studied.chat.id)])
    expected = {
        "user_turns": 2,
        "tool_calls": 4,
        "tools_failed": 1,
        "questions_shown": 1,
        "answers_card": 0,
        "answers_typed_number": 1,
        "tunings_offered": 1,
        "tuning_changes_panel": 1,
        "tuning_changes_agent": 1,
        "llm_wait_ms": 13000,
        "llm_wait_is_lower_bound": True,
        "input_tokens": 200,
    }
    assert {name: counts[name] for name in expected} == expected
    assert counts["tools"]["ask_user"] == 1


# --- the command ----------------------------------------------------------------


def _run(db, tmp_path, *argv):
    out = tmp_path / "out"
    # The command's own session, on the test's connection.
    with patch.object(study_export, "SessionLocal", lambda: Session(db.connection())):
        study_export.main([*argv, "--out", str(out)])
    raw = (out / "summary.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    return out, list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


@pytest.mark.parametrize("encoding", ["utf-8-sig", "cp932"])
def test_a_row_per_response_and_column(db, studied, tmp_path, capsys, encoding):
    chat_id = studied.chat.id
    responses = tmp_path / "responses.csv"
    responses.write_text(
        "条件,課題1のチャットID,課題2のチャットID\n"
        f"CoVA,http://localhost/chat/{chat_id},{chat_id} 99999999999\n"
        "Gephi,なし,\n"
        "CoVA,忘れました,777\n",
        encoding=encoding,
    )
    columns = ["--column", "課題1のチャットID", "--column", "課題2のチャットID"]
    out, rows = _run(db, tmp_path, "--responses", str(responses), *columns)

    assert [p.name for p in sorted(out.glob("*.json"))] == [f"chat-{chat_id}.json"]
    assert [(r["条件"], r["chat_column"][:3]) for r in rows] == [
        ("CoVA", "課題1"),
        ("CoVA", "課題2"),
        ("Gephi", "課題1"),
        ("Gephi", "課題2"),
        ("CoVA", "課題1"),
        ("CoVA", "課題2"),
    ]
    assert rows[0]["user_turns"] == "2" and rows[0][f"tool:{LOUVAIN}"] == "1"
    assert rows[1]["unknown_chat_ids"] == "99999999999"
    assert rows[1]["user_turns"] == "2"
    # No chat means no counts, not zeros.
    assert rows[2]["user_turns"] == rows[2][f"tool:{LOUVAIN}"] == ""
    assert rows[4]["unreadable_chat_id"] == "True"
    assert rows[5]["unknown_chat_ids"] == "777"
    errors = capsys.readouterr().err
    assert "chat 777 does not exist" in errors and "忘れました" in errors


def test_a_row_per_chat_without_responses(db, studied, tmp_path):
    chat_id = str(studied.chat.id)
    _, rows = _run(db, tmp_path, "--chat", chat_id, "--chat", "777")
    assert [(r["chat_ids"], r["unknown_chat_ids"]) for r in rows] == [
        (chat_id, ""),
        ("777", "777"),
    ]


def test_a_wrong_column_name_lists_the_real_ones(tmp_path, capsys):
    responses = tmp_path / "responses.csv"
    responses.write_text("条件,ID\nCoVA,1\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        study_export.main(
            ["--responses", str(responses), "--column", "x", "--out", str(tmp_path)]
        )
    assert "'ID'" in capsys.readouterr().err
