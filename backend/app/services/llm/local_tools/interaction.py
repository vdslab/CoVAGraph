"""Tools that put a control in front of the user: a question, a tuning panel.

Their argument schemas come from the Pydantic models that validate them, so
what the model is shown and what is accepted are the same definition.
"""

from .. import inputs, tuning
from .base import LocalTool, LocalToolContext

ASK_USER_DESCRIPTION = (
    "REQUIRED when asking the user to choose among distinct alternatives (e.g. 'what analyses are possible?'). "
    "Always pass both top-level arguments: question (the question text) and fields (the control array). "
    "A field's label does not replace question. "
    "Options listed only in plain text are not recorded as a question. The parameter schema defines the shape of "
    "`fields`; these are the rules the schema cannot state.\n\n"
    "1. Explain each option in the form: when the options are alternative analyses or views, give "
    "`option_details` with what each would calculate and which visual channels it assigns. In the SAME response "
    "write one or two sentences of ordinary text on what the data supports and what the choice decides; do not "
    "repeat the per-option details there. Never send this form with no text.\n"
    "2. One question, one field: alternative views or goals go in a single select field with 2–4 options, never "
    "one field per candidate and never split across categories. Do not add a separate free-text field — "
    "selection fields get Other/free-text automatically.\n"
    "3. Language: Use the conversation language (e.g. Japanese) for question, labels, and options. Keep technical "
    "IDs and values unchanged.\n"
    "4. Turn boundary: This ends the turn and waits for an answer. Call it alone: other calls in the same batch are "
    "deferred. The tools you have activated stay available in the turn that handles the answer. Do not use for "
    "direct instructions, refinements of what is on screen, questions you can answer yourself, "
    "or things already specified. Free-text replies are accepted; treat partial answers ('any', 'you choose') as "
    "valid decisions rather than re-asking. No analysis or view change occurs.\n"
    "5. Parameters are not questions: adjust them from the user's words (apply_parameter_tuning, or re-run "
    "the tool) and make them adjustable with offer_parameter_tuning, never with an ask_user number field.\n"
    "6. You do not know how the question is displayed: never name an on-screen control or its position, or "
    "tell the user how to operate one. Ask the question itself."
)

OFFER_TUNING_DESCRIPTION = (
    "Attach adjustable fields to a result whose look depends strongly on a few parameters "
    "(community resolution, force-layout spread, size ranges, a filter threshold). They are for "
    "every user: each field shows your plain `label` with the real parameter name beside it, "
    "the range and your explanation. Words remain the main way to tune.\n\n"
    "1. Run first: every tool in `tools` must already have succeeded on the current view (this or an "
    "earlier turn); its latest arguments are reused, so list only names.\n"
    "2. Pick 1-4 fields that matter most for this data, give each a plain-language `label`, a range "
    "worth exploring, "
    "`low_label`/`high_label` in the conversation language, and a `suggested` value with a one-sentence "
    "`rationale` when you have a data-grounded recommendation. Suggestions are shown, not applied: if you "
    "are confident a value is better, run the tool with it before offering the fields.\n"
    "3. Not a question: this does not end the turn. In your text, say what the fields change and that the "
    "user can ask for a value or a direction in words. You do not know how the fields are displayed: never "
    "name an on-screen control or its position, or tell the user how to operate one. "
    "Never mention any visual widget or interface element in your reply — refer only to "
    "the parameter name, value, range, and natural-language requests.\n"
    "4. One set of fields per view; a new one replaces the previous. After this call, "
    "apply_parameter_tuning is available."
)

APPLY_TUNING_DESCRIPTION = (
    "Change parameters of the active adjustable fields' pipeline and redraw, in one call. This is how "
    "tuning requests in words are carried out while adjustable fields are active ('a bit finer', 'spread it out "
    "and use seed 7', 'resolution 1.3', 'the previous one was better').\n\n"
    "Convert relative requests to absolute values from the current value, range, low/high meaning and "
    "history given in the Active Parameter Tuning context: 'a bit' is 1-2 steps (about 10% of the range), "
    "'much/more' about 30%, 'max/min' the range ends, 'previous' the before-value of the latest change. "
    "Arguments that are not offered fields can be changed too (any argument of a pipeline tool). When a "
    "request is ambiguous, apply your best reading and say so; do not ask. "
    "Never mention any visual widget or interface element in your reply — refer only to "
    "the parameter name, value, range, and natural-language requests. Report the returned "
    "`changes` as parameter before → after, with what visibly changed."
)


async def _ask_user(args: dict, ctx: LocalToolContext) -> dict:
    return inputs.present_question(ctx.chat_id, ctx.db, args, ctx.turn_state)


async def _offer_tuning(args: dict, ctx: LocalToolContext) -> dict:
    return tuning.present_tuning(ctx.chat_id, ctx.db, args, ctx.turn_state)


async def _apply_tuning(args: dict, ctx: LocalToolContext) -> dict:
    return await tuning.apply_from_agent(
        ctx.chat_id, ctx.db, args, ctx.turn_state, queue=ctx.queue, session=ctx.session
    )


# The schemas go through the same cleaner as an MCP tool's: a Pydantic
# rendering carries `$defs`, `title` keys and `exclusiveMinimum`, and
# `google.genai.types.Schema` rejects the last of those outright — which failed
# the whole request, not just this tool, because `ask_user` is in the initial
# exposure set.
TOOLS = [
    LocalTool(
        name="ask_user",
        description=ASK_USER_DESCRIPTION,
        arguments=inputs.InputForm,
        handler=_ask_user,
    ),
    LocalTool(
        name="offer_parameter_tuning",
        description=OFFER_TUNING_DESCRIPTION,
        arguments=tuning.TuningForm,
        handler=_offer_tuning,
    ),
    LocalTool(
        name="apply_parameter_tuning",
        description=APPLY_TUNING_DESCRIPTION,
        arguments=tuning.ApplyRequest,
        handler=_apply_tuning,
    ),
]
