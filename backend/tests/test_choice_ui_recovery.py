from app.services.llm.hooks.builtin.intent import (
    nudge_choice_ui,
    retry_empty_response,
)
from app.services.llm.hooks.types import HookContext, HookEvent


def context(text, state=None):
    return HookContext(
        event=HookEvent.NO_TOOL_CALLS,
        chat_id=1,
        network_id=1,
        turn_state=state or {},
        assistant_text=text,
    )


def test_numbered_analysis_suggestions_request_ui_not_execution():
    ctx = context(
        "**1. 属性の比較**\n**2. 中心性**\n**3. コミュニティ**\n"
        "ご希望を教えてください。"
    )
    nudge_choice_ui(ctx)
    prompt = ctx.turn_state["continuation"]["prompt"]
    assert "ask_user" in prompt
    assert "do not execute" in prompt.lower()


def test_repair_keeps_the_explanation_instead_of_sending_a_bare_form():
    """A form with no prose leaves the user nothing to judge the options by."""
    ctx = context(
        "**1. 属性の比較**\n**2. 中心性**\n**3. コミュニティ**\n"
        "ご希望を教えてください。"
    )
    nudge_choice_ui(ctx)
    prompt = ctx.turn_state["continuation"]["prompt"]
    assert "Keep a short version of your explanation" in prompt
    assert "only a form" in prompt


def test_explanations_existing_forms_and_repeated_nudges_do_not_reprompt():
    for ctx in [
        context("1. ファイルを選びます。\n2. 読み込みを待ちます。"),
        context("どのような分析ができますか、というご質問に回答しました。"),
        context("1. A\n2. B\n選んでください", {"input_request": {"id": "q"}}),
        context("1. A\n2. B\n選んでください", {"continuations_granted": 1}),
    ]:
        nudge_choice_ui(ctx)
        assert not ctx.turn_state.get("continuation")


def test_completed_steps_with_generic_closing_invitation_are_not_a_choice_menu():
    ctx = context(
        "1. clubで色分けしました。\n2. 媒介中心性でサイズを設定しました。\n"
        "これで完了しました。他にどのような分析や変更をご希望ですか？"
    )
    nudge_choice_ui(ctx)
    assert not ctx.turn_state.get("continuation")


def test_feedback_about_which_side_is_unclear_is_not_a_choice_menu():
    ctx = context(
        "1. ツール名に問題はありません。\n"
        "2. partition_value が左右のどちらに割り当てられるか分かりにくいです。\n"
        "3. 左側に置く値だと説明してください。"
    )
    nudge_choice_ui(ctx)
    assert not ctx.turn_state.get("continuation")


def test_explicit_choice_questions_still_request_ui():
    for question in ("どちらを見たいですか？", "Which view would you prefer?"):
        ctx = context("1. 属性で色分け\n2. 中心性でサイズ変更\n" + question)
        nudge_choice_ui(ctx)
        assert ctx.turn_state.get("continuation")


def test_bullet_menu_with_erabemasu_triggers_choice_ui():
    ctx = context(
        "配置の調整方法について、次の3つから選べます。\n"
        "- おまかせで調整：自動で再配置します\n"
        "- 今の値から自分で調整：値を変更できます\n"
        "- このままでよい：現在の配置を確定します"
    )
    nudge_choice_ui(ctx)
    prompt = ctx.turn_state["continuation"]["prompt"]
    assert "ask_user" in prompt
    assert ctx.turn_state.get("choice_ui_nudged") is True


def test_layout_choice_prose_menu_gets_one_repair_after_first_continuation():
    state = {"layout_choice_nudged": True, "continuations_granted": 1}
    ctx = context(
        "次の3つの方法から選べます。\n"
        "- おまかせで調整\n"
        "- 今の値から自分で調整\n"
        "- このままでよい",
        state,
    )
    nudge_choice_ui(ctx)
    assert ctx.turn_state.get("continuation")
    assert ctx.turn_state.get("choice_ui_nudged") is True

    # Never repair a second time.
    state["continuation"] = None
    nudge_choice_ui(context("- A\n- B\n選べます", state))
    assert not ctx.turn_state.get("continuation")


def test_empty_provider_response_retries_once_without_claiming_success():
    ctx = context("")
    retry_empty_response(ctx)
    prompt = ctx.turn_state["continuation"]["prompt"]
    assert "latest instruction" in prompt
    assert "Do not claim completion" in prompt

    repeated = context("", {"continuations_granted": 1})
    retry_empty_response(repeated)
    assert not repeated.turn_state.get("continuation")


BARE_QUESTION = (
    "「重要な科目」の基準によって選ばれる 3 科目が変わるため、どの基準で上位 3 科目を"
    "選び、現在の色を保ったまま目立たせるか選んでください。"
)
UNASKED_ANSWER = (
    "「重要」の定義によって上位 3 科目が大きく変わります。色分けは維持したまま、"
    "選んだ基準で上位 3 科目を特定して図上で強調表示します。"
)


def test_a_question_without_any_option_asks_for_the_options():
    for text in (
        BARE_QUESTION,
        UNASKED_ANSWER,
        "The answer depends on the definition. Which metric would you prefer?",
    ):
        ctx = context(text)
        nudge_choice_ui(ctx)
        prompt = ctx.turn_state["continuation"]["prompt"]
        assert "ask_user" in prompt
        assert "Do not execute" in prompt
        assert ctx.turn_state["choice_ui_nudged"] is True


def test_reports_open_questions_and_recorded_questions_are_not_missing_options():
    done = {"name": "offer_parameter_tuning", "status": "completed", "args": {}}
    for ctx in [
        context(UNASKED_ANSWER, {"resumed_from_input": True}),
        context(UNASKED_ANSWER, {"tools_run": 2}),
        context(BARE_QUESTION, {"input_request": {"id": "q"}}),
        context(BARE_QUESTION, {"executed_calls": [done]}),
        context(BARE_QUESTION, {"continuations_granted": 1}),
        context("どの科目について詳しく知りたいか教えてください。"),
        context("次数中心性は、つながりの多さを表す指標です。"),
    ]:
        nudge_choice_ui(ctx)
        assert not ctx.turn_state.get("continuation")
