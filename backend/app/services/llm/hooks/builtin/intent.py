"""NO_TOOL_CALLS hooks: recover from a turn that stopped short.

Two failure modes end a turn without finishing the work:

1. The model *says* it is about to do something and then stops, having called
   nothing ("次にコミュニティを計算します。" and then silence).
2. Tools ran but the model produced no closing text, so the user sees actions
   with no explanation.

Both were previously hardcoded in `_execute_tool_loop`. Case 1's detection was
English-only (`"will"` / `"let me"`), which never matched Japanese — the primary
UX language of this app, and the very case `prompts.py` calls out.

This remains a heuristic. It cannot be otherwise: distinguishing "I will now
compute X" from "I could compute X, shall I?" is a judgement about intent, and
the cost of a false positive (forcing an action the user did not approve, which
`conversation-flow` explicitly forbids) is higher than the cost of a false
negative (the user says "go ahead"). The suppression list below is therefore
deliberately broad, and only one nudge is granted per turn.
"""

import re

from app.core.logging import get_logger
from app.core.ui_text import say

from ... import markup
from ...tool_catalog import requests_group_count
from ..registry import hook
from ..types import HookContext, HookEvent

logger = get_logger(__name__)


# Phrases that state an intention to act. Matching is case-insensitive for the
# Latin patterns; Japanese has no case so those are literal.
_INTENT_PATTERNS = (
    # English
    r"\bi\s+will\b",
    r"\bi'?ll\b",
    r"\blet\s+me\b",
    r"\bi'?m\s+going\s+to\b",
    r"\bi\s+am\s+going\s+to\b",
    r"\bnow\s+i\b",
    r"\bnext,?\s+i\b",
    # A polite ending alone also matches feedback such as "使い勝手が向上します".
    # Require an executable operation immediately before "します".
    r"(?:計算|適用|色分け|可視化|描画|更新|変更|検出|抽出|作成|切り替え|実行|調整|配置)"
    r"します(?:ね)?[。\.]",
    r"していきます",
    r"してみます",
    r"いたします",
    r"進めます",
    r"次に",
    r"まず(?:は)?、",
)

# An action must be named too, so "I will explain the difference" does not fire.
_ACTION_PATTERNS = (
    # English
    r"visuali[sz]",
    r"calculat",
    r"comput",
    r"import",
    r"updat",
    r"chang",
    r"appl(?:y|ie)",
    r"colou?r",
    r"\bsize\b",
    r"layout",
    r"detect",
    r"extract",
    r"filter",
    r"creat",
    r"switch",
    r"render",
    # Japanese
    r"可視化",
    r"計算",
    r"適用",
    r"色分け",
    r"レイアウト",
    r"検出",
    r"抽出",
    r"フィルタ",
    r"作成",
    r"切り替",
    r"描画",
    r"更新",
    r"変更",
    r"サイズ",
    r"実行",
)

# If any of these appear, the model is asking the user rather than stalling.
# `conversation-flow` requires proposing options and waiting for approval, so
# these are frequent, legitimate turn endings and must never be overridden.
_QUESTION_PATTERNS = (
    r"[?？]",
    r"ますか",
    r"ですか",
    r"でしょうか",
    r"どちら",
    r"いずれ",
    r"よろしい",
    r"いかがで",
    r"教えてください",
    r"お知らせください",
    r"\bshall\s+i\b",
    r"\bwould\s+you\s+(?:like|prefer)\b",
    r"\bdo\s+you\s+want\b",
    r"\bwhich\b",
    r"\blet\s+me\s+know\b",
    r"\bplease\s+(?:tell|confirm|choose|specify)\b",
)


def _matches_any(text: str, patterns: tuple) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def detect_stalled_intent(text: str) -> bool:
    """True when `text` announces an action without asking anything."""
    if not text or not text.strip():
        return False
    if _matches_any(text, _QUESTION_PATTERNS):
        return False
    return _matches_any(text, _INTENT_PATTERNS) and _matches_any(text, _ACTION_PATTERNS)


MAX_CONTINUATIONS = 1


def _continuations_spent(ctx: HookContext) -> bool:
    """Whether this turn has already had its one extra round."""
    return ctx.turn_state.get("continuations_granted", 0) >= MAX_CONTINUATIONS


# A numbered or bulleted candidate at the start of a line: "1. ", "- ", "* ", "・".
_NUMBERED_CANDIDATE = re.compile(r"(?m)^\s*(?:\*\*)?(?:\d+[.)．、]|[-*・])\s*\S")
# An explicit invitation to pick one of them.
_CHOICE_INVITATION = re.compile(
    r"選んで|選べます|選択してください|教えてください|"
    r"(?:どれ|どちら)[^。！？\n?]{0,80}(?:[?？]|(?:ます|です|でしょう)か)|"
    r"\bchoose\b|\b(?:would|do)\s+you\s+prefer\b|"
    r"\bwhich\b[^.?!\n]{0,80}\?|\blet\s+me\s+know\s+which\b",
    re.IGNORECASE,
)


def _offers_a_choice(text: str) -> bool:
    """Two or more numbered candidates and an invitation to choose."""
    candidates = _NUMBERED_CANDIDATE.findall(text)
    return len(candidates) >= 2 and _CHOICE_INVITATION.search(text) is not None


# A decision only the user can make, named by what is being decided. An open
# question ("which course interests you?") has no fixed options and must not match.
_CRITERION = r"(?:基準|観点|方法|指標|定義|尺度|意味|見方|捉え方)"
_CRITERION_QUESTION = re.compile(
    rf"(?:どの|どちらの|どのような|いずれかの){_CRITERION}[^。！？?\n]{{0,80}}"
    r"(?:選んで|お選び|選択して|教えて|お知らせ|指定して|しますか|選びますか|ですか)|"
    r"\bwhich\s+(?:\w+\s+)?(?:criterion|criteria|measure|metric|method|approach|"
    r"definition)\b[^.!\n]{0,80}(?:\?|\b(?:choose|select|pick|prefer)\b)",
    re.IGNORECASE,
)
# Refers to an answer nobody was asked for ("選んだ基準で上位 3 件を…").
_UNASKED_ANSWER = re.compile(
    rf"(?:選んだ|選ばれた|お選びいただいた|選択した|選択された){_CRITERION}|"
    r"\b(?:the|your)\s+(?:chosen|selected)\s+"
    r"(?:criterion|measure|metric|method|approach|definition)\b",
    re.IGNORECASE,
)


def _asks_without_options(text: str, state: dict) -> bool:
    """The reply leaves a choice to the user but never says what the choices are."""
    if len(_NUMBERED_CANDIDATE.findall(text)) >= 2:
        return False  # the options are there; `_offers_a_choice` judges those
    if any(
        c["name"] in ("offer_parameter_tuning", "ask_user")
        and c["status"] == "completed"
        for c in state.get("executed_calls") or []
    ):
        return False
    if _CRITERION_QUESTION.search(text):
        return True
    # After an answer, or once an analysis ran, "the chosen criterion" is a report.
    return (
        not state.get("resumed_from_input")
        and state.get("tools_run", 0) <= 0
        and _UNASKED_ANSWER.search(text) is not None
    )


@hook(HookEvent.NO_TOOL_CALLS, priority=10, name="nudge_stalled_intent")
def nudge_stalled_intent(ctx: HookContext) -> None:
    """The model announced an action but called no tool: ask it to follow through."""
    if ctx.turn_state.get("tools_run", 0) > 0:
        return
    if _continuations_spent(ctx):
        return
    if not detect_stalled_intent(ctx.assistant_text):
        return

    logger.info(
        f"Stalled intent detected: '{ctx.assistant_text.strip()[:80]}...' — "
        f"requesting continuation"
    )
    ctx.request_continuation(
        prompt=(
            "You described an action but did not call the corresponding tool. "
            "Carry out that action now by calling the tool, in this same response."
        ),
        model_text=ctx.assistant_text or "I will now proceed.",
    )


@hook(HookEvent.NO_TOOL_CALLS, priority=20, name="force_final_summary")
def force_final_summary(ctx: HookContext) -> None:
    """Tools ran but the model said nothing: make it report before the turn ends."""
    if _continuations_spent(ctx):
        return
    if ctx.turn_state.get("tools_run", 0) <= 0:
        return
    if ctx.assistant_text.strip():
        return

    logger.info("Tools executed but no final text produced — requesting summary")
    ctx.request_continuation(
        prompt=(
            "The actions have been completed. Please provide a concise final report "
            "summarizing what was done (e.g., 'Layout updated', 'Metrics calculated') "
            "and any relevant findings."
        ),
        model_text=(
            markup.thought_block(ctx.thought_text)
            if ctx.thought_text
            else "I have executed the tools."
        ),
    )


_MISSING_OPTIONS_PROMPT = (
    "You left a decision to the user but never said what they can choose from, and "
    "no question was recorded. The user already sees your explanation: do not "
    "repeat it. Write one short sentence introducing the options, and in this same "
    "response call ask_user with the concrete candidates in a select field, with "
    "what each would calculate and show in option_details. Other/free-text is "
    "added automatically. Do not execute any of the analyses. Write the question, "
    "labels, and options in the actual user request's language. Wait for the "
    "user's answer."
)


@hook(HookEvent.NO_TOOL_CALLS, priority=5, name="nudge_choice_ui")
def nudge_choice_ui(ctx: HookContext) -> None:
    """Repair a prose-only menu asking for a decision, never execute its options.

    Conservative heuristic: require multiple numbered candidates plus an explicit
    invitation to choose. A procedure or ordinary explanation must not trigger it,
    and neither does a single question asked in prose — the form is for a fork with
    distinct alternatives, not for every sentence ending in a question mark.

    The continuation deliberately asks the model to *keep* its explanation: an
    earlier version said not to repeat it, which produced turns whose entire
    content was a form.

    A reply that asks for a criterion without naming any candidate gets the same
    one repair: the user would otherwise have nothing to choose from.
    """
    if ctx.turn_state.get("input_request"):
        return
    if ctx.turn_state.get("choice_ui_nudged"):
        return
    granted = ctx.turn_state.get("continuations_granted", 0)
    allow_layout_repair = (
        ctx.turn_state.get("layout_choice_nudged") and granted <= MAX_CONTINUATIONS
    )
    if _continuations_spent(ctx) and not allow_layout_repair:
        return
    text = ctx.assistant_text or ""
    if not _offers_a_choice(text):
        if _asks_without_options(text, ctx.turn_state):
            ctx.turn_state["choice_ui_nudged"] = True
            logger.info("Choice left to the user without options — requesting them")
            ctx.request_continuation(prompt=_MISSING_OPTIONS_PROMPT, model_text=text)
        return
    ctx.turn_state["choice_ui_nudged"] = True
    ctx.request_continuation(
        prompt=(
            "You offered alternatives and invited the user to choose, but no question "
            "was recorded. Keep a short version of your explanation as ordinary "
            "text — a response containing only a form leaves the user nothing to "
            "judge the options by — and call ask_user in that same response with "
            "the concrete candidates in a select field, with what each would "
            "calculate and show in option_details. Other/free-text is added "
            "automatically. Do not execute any proposed analysis. "
            "Write the question, labels, and options in the actual user request's "
            "language. Do not copy a previous form in a different language. "
            "Wait for the user's answer."
        ),
        model_text=text,
    )


@hook(HookEvent.NO_TOOL_CALLS, priority=0, name="nudge_textual_tool_calls")
def nudge_textual_tool_calls(ctx: HookContext) -> None:
    """The model wrote tool calls as text: say that text never runs.

    Gemini 2.5 Flash does this (`print(default_api.f(...))` under `tool_code`),
    usually echoing calls it has just made instead of reporting on them, so the
    text was already stripped from the reply. Runs before `retry_empty_response`,
    whose "your response was empty" would be wrong here. The model, not this
    hook, decides whether a call still needs to run: the function results above
    say which did.
    """
    names = ctx.turn_state.get("textual_tool_calls") or []
    if not names:
        return
    if _continuations_spent(ctx):
        return
    listed = ", ".join(dict.fromkeys(names))
    logger.info(f"Tool calls written as text ({listed}) — requesting continuation")
    ctx.request_continuation(
        prompt=(
            f"Your last response wrote tool calls as text ({listed}). Text is "
            "never executed, and the user does not see it. Check the function "
            "results above: do not repeat a call that already ran. If a call "
            "still needs to run, make it as a real function call now. Otherwise "
            "answer the user in prose, reporting what was done."
        ),
        model_text=ctx.assistant_text.strip() or "I wrote tool calls as text.",
    )


@hook(HookEvent.NO_TOOL_CALLS, priority=1, name="retry_empty_response")
def retry_empty_response(ctx: HookContext) -> None:
    """Retry once when a provider returns neither text nor tool calls.

    This is especially visible after a structured answer: the answer is saved,
    but a transient empty model response used to become the misleading fallback
    "I have processed your request." without doing anything.
    """
    if ctx.assistant_text.strip() or ctx.thought_text.strip():
        return
    if _continuations_spent(ctx):
        return
    ctx.request_continuation(
        prompt=(
            "Your previous response was empty. Continue from the user's latest "
            "instruction now. If it requests an action, call the necessary tools; "
            "otherwise answer it directly. Do not claim completion without results."
        ),
        model_text="I need to respond to the user's latest instruction.",
    )


def missing_group_count(state: dict) -> bool:
    """A style change or a failed call cannot substantiate a count."""
    if not requests_group_count(state.get("user_text") or ""):
        return False
    return not any(
        call["name"] == "analysis_group_connectivity"
        and call["status"] == "completed"
        and call["args"].get("network_id", state.get("network_id"))
        == state.get("network_id")
        for call in state.get("executed_calls", [])
    )


@hook(HookEvent.NO_TOOL_CALLS, priority=1, name="nudge_group_count")
def nudge_group_count(ctx: HookContext) -> None:
    if _continuations_spent(ctx) or not missing_group_count(ctx.turn_state):
        return
    catalog = ctx.turn_state.get("tool_catalog")
    if catalog and catalog.get("analysis_group_connectivity"):
        ctx.request_continuation(
            "The requested edge count is missing. Call analysis_group_connectivity "
            "on the grouping attribute. Report edges_between out of edges_within "
            "+ edges_between + edges_without_group. Do not estimate.",
            model_text="I still need to verify the edge count.",
        )


def missing_count_message(state: dict) -> str:
    return say(
        state.get("language", "en"),
        "I could not verify the number of edges between groups.",
    )
