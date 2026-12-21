from app.services.llm import markup


def test_persistent_blocks_use_markdown_directives():
    assert markup.steps_block(["Importing", "Rendering"]) == (
        ":::steps\nImporting\nRendering\n:::"
    )
    assert markup.collapsible("Details", "**Body**", open=True) == (
        ':::collapsible{title="Details" open="true"}\n**Body**\n:::'
    )
    assert markup.thought_block("Plan") == ":::thought\nPlan\n:::"
    assert markup.tool_execution_marker(3) == '::tool-execution{index="3"}'


def test_container_fence_cannot_be_closed_by_its_body():
    block = markup.thought_block("before\n:::\nafter")

    assert block.startswith("::::thought\n")
    assert block.endswith("\n::::")


def test_sanitize_model_output_removes_only_invented_visualization_markers():
    text = (
        'Done. <visualization_output network_id="42" type="full"/>\n'
        "`<div>` is still documentation."
    )

    assert markup.sanitize_model_output(text) == (
        "Done. \n`<div>` is still documentation."
    )
    assert (
        markup.sanitize_model_output(
            '&lt;visualization-output network_id="42"/&gt;Ready'
        )
        == "Ready"
    )


def test_sanitize_model_output_canonicalizes_textual_thinking_protocol():
    text = "<thought>\nPlan **carefully**\n</thought>\n\nDone."

    assert markup.sanitize_model_output(text) == (
        ":::thought\nPlan **carefully**\n:::\n\nDone."
    )


def test_sanitize_model_text_removes_engine_owned_markers_copied_by_model():
    text = (
        '::tool-execution{index="0"}\n'
        '<visualization_output network_id="42"/>\n'
        "<thought>Keep the supported thinking protocol.</thought>"
    )

    assert markup.sanitize_model_text(text) == (
        "\n<thought>Keep the supported thinking protocol.</thought>"
    )


def test_append_block_starts_a_directive_on_its_own_line():
    block = markup.thought_block("Plan.")
    assert markup.append_block("", block) == ":::thought\nPlan.\n:::\n\n"
    assert markup.append_block("Done.", block).startswith("Done.\n\n:::thought")
    assert markup.append_block("Done.\n", block).startswith("Done.\n\n:::thought")
    assert markup.append_block("Done.\n\n", block).startswith("Done.\n\n:::thought")


def test_sanitize_model_text_drops_thought_directives_the_model_wrote():
    text = (
        "Applied.:::thought\n**Copied**\n\nreasoning\n:::\n\nReport.\n\n"
        ":::thought\nAnother copy\n:::\n"
    )
    assert markup.sanitize_model_text(text) == "Applied.\n\nReport.\n\n"


def test_sanitize_model_text_keeps_the_textual_thinking_protocol():
    text = "<thought>Plan.</thought>Answer."
    assert markup.sanitize_model_text(text) == text


def test_history_text_drops_past_reasoning():
    stored = (
        ":::thought\nPlan.\n:::\n\n"
        '::tool-execution{index="0"}\n\n'
        "Laid out.:::thought\nGlued.\n:::\n\n"
        "<thought>Legacy.</thought>Final."
    )
    assert markup.history_text(stored) == "Laid out.\n\nFinal."


def test_tool_report_is_visible_when_thought_tags_touch_the_answer():
    marker = markup.tool_execution_marker(0)
    answer = "所属が異なるメンバー間の辺は11本です。"
    raw = marker + "\n\n<thought>Plan.</thought>" + answer
    stored = markup.sanitize_model_output(raw)
    assert markup.visible_text(stored) == answer
    assert markup.history_text(stored) == answer
    assert marker in stored


def test_adjacent_text_and_escaped_thought_blocks_keep_both_answers():
    raw = "先頭&lt;thought&gt;A&lt;/thought&gt;<thought>B</thought>末尾"
    stored = markup.sanitize_model_output(raw)
    assert markup.history_text(stored) == "先頭\n\n末尾"
    assert markup.visible_text(stored).split() == ["先頭", "末尾"]
