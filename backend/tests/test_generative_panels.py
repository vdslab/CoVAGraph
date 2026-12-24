"""Attribute choices in tuning panels and layout previews in questions (ADR 0055)."""

import pytest
from test_parameter_tuning import COLOR, LOUVAIN, _turn, chat  # noqa: F401

from app.services.llm import inputs, tuning
from app.services.llm.history import build_history
from app.services.llm.providers.types import LLMFunctionCallPart
from common import models


def _attribute(db, network_id, name, role="data", measurement=None, data_type="float"):
    db.add(
        models.NodeAttribute(
            network_id=network_id,
            attribute_name=name,
            role=role,
            measurement=measurement,
            data_type=data_type,
        )
    )


def _color_form(**field):
    return {
        "question": "色分けに使う属性",
        "tools": [COLOR],
        "fields": [
            {
                "tool": COLOR,
                "argument": "attribute",
                "kind": "attribute",
                "label": "色分けの基準",
                "explanation": "ノードの色に使う属性を選びます。",
                **field,
            }
        ],
    }


def test_attribute_field_lists_fitting_attributes_metrics_first(db, chat):  # noqa: F811
    network_id = chat.network_id
    _attribute(
        db, network_id, "louvain_community", "community", "categorical", "string"
    )
    _attribute(db, network_id, "pagerank", "metric", "quantitative")
    _attribute(db, network_id, "country", "data", "categorical", "string")
    _attribute(db, network_id, "name", "data", "identifier", "string")
    _attribute(db, network_id, "forceatlas2_x", "coordinate", "quantitative")
    db.commit()
    state = _turn(chat, (COLOR, {"attribute": "louvain_community"}, "completed"))

    result = tuning.present_tuning(
        chat.id, db, _color_form(accepts="categorical"), state
    )
    field = result["parameter_tuning"]["fields"][0]

    assert field["kind"] == "select" and field["source"] == "attribute"
    assert field["options"] == ["louvain_community", "country"]
    assert field["label"] == "色分けの基準"
    assert result["parameter_tuning"]["values"] == {
        f"{COLOR}.attribute": "louvain_community"
    }


def test_attribute_field_needs_a_string_argument_and_takes_no_options(db, chat):  # noqa: F811
    state = _turn(chat, (LOUVAIN, {"resolution": 1.0}, "completed"))
    form = _color_form()
    form["tools"] = [LOUVAIN]
    form["fields"][0].update(tool=LOUVAIN, argument="resolution")
    assert (
        "does not name an attribute"
        in tuning.present_tuning(chat.id, db, form, state)["error"]
    )

    bad = _color_form(options=["a", "b"])
    assert "give no options" in tuning.present_tuning(chat.id, db, bad, state)["error"]


def _question(**field):
    return {
        "question": "どのレイアウトで見ますか？",
        "fields": [
            {
                "id": "layout",
                "label": "レイアウト",
                "kind": "select",
                "options": ["まとまり重視", "円形に並べる"],
                **field,
            }
        ],
    }


def test_layout_previews_map_options_to_layout_names(db, chat):  # noqa: F811
    form = inputs.InputForm.model_validate(
        _question(
            preview_layouts={
                "まとまり重視": "layout_forceatlas2",
                "円形に並べる": "circular",
            }
        )
    )
    assert form.fields[0].preview_layouts == {
        "まとまり重視": "forceatlas2",
        "円形に並べる": "circular",
    }


@pytest.mark.parametrize(
    "field, message",
    [
        ({"preview_layouts": {"ほか": "spring"}}, "keys must be options"),
        ({"preview_layouts": {"まとまり重視": "Spring Layout!"}}, "not a layout name"),
        (
            {"kind": "multiselect", "preview_layouts": {"まとまり重視": "spring"}},
            "needs kind='select'",
        ),
    ],
)
def test_layout_previews_are_validated(field, message):
    with pytest.raises(ValueError, match=message):
        inputs.InputForm.model_validate(_question(**field))


DETAILS = [
    {"calculation": "力学モデルで配置する", "display": "近さでつながりを示す"},
    {"calculation": "計算しない", "display": "円周上に並べる"},
]


def test_option_details_are_stored_and_replayed_to_the_model(db, chat):  # noqa: F811
    question = _question(option_details=DETAILS)
    request = inputs.present_question(chat.id, db, question, {})["input_request"]
    assert request["fields"][0]["option_details"] == DETAILS

    # The answer stays the option's own text.
    text = inputs.accept_answer(chat, db, request["id"], None, "2")
    assert text.endswith("レイアウト: 円形に並べる")

    # The next turn still sees what each option meant: the call is replayed.
    message = models.ChatMessage(chat_id=chat.id, role="model", content="選んでください")
    message.tool_executions.append(
        models.ToolExecution(
            tool_name="ask_user",
            arguments=question,
            status="completed",
            result={"input_request": request},
        )
    )
    db.add(message)
    db.commit()
    calls = [
        part
        for entry in build_history(chat.id, text, db)
        for part in entry.parts
        if isinstance(part, LLMFunctionCallPart)
    ]
    assert calls[0].args["fields"][0]["option_details"] == DETAILS


def test_option_details_are_optional():
    form = inputs.InputForm.model_validate(_question())
    assert form.fields[0].option_details is None


@pytest.mark.parametrize(
    "field, message",
    [
        ({"option_details": DETAILS[:1]}, "one entry per option"),
        (
            {"option_details": [DETAILS[0], {"calculation": " ", "display": "色"}]},
            "calculation",
        ),
        (
            {"kind": "text", "options": [], "option_details": DETAILS},
            "Only selection controls",
        ),
    ],
)
def test_option_details_are_validated(field, message):
    with pytest.raises(ValueError, match=message):
        inputs.InputForm.model_validate(_question(**field))


def test_option_details_survive_merging_split_selects():
    fields = [
        {
            "id": f"goal_{i}",
            "label": "目的",
            "kind": "select",
            "options": [option],
            "option_details": [detail],
        }
        for i, (option, detail) in enumerate(zip(["A", "B"], DETAILS), 1)
    ]
    form = inputs.InputForm.model_validate({"question": "どれ？", "fields": fields})
    assert [d.model_dump() for d in form.fields[0].option_details] == DETAILS
    del fields[1]["option_details"]
    form = inputs.InputForm.model_validate({"question": "どれ？", "fields": fields})
    assert form.fields[0].option_details is None
