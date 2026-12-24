import base64
import json
import logging
import os
from dataclasses import replace
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from dotenv import load_dotenv

from app.core import database
from app.core.logging import get_logger
from app.core.ui_text import say

from . import (
    emitters,
    hooks,
    inputs,
    language,
    local_tools,
    markup,
    mcp_client,
    stale_drawing,
)
from .catalog import read_policy
from .hooks.builtin.intent import missing_count_message, missing_group_count
from .observations import truncate_tool_result
from .prompts import build_system_instruction
from .providers import factory as provider_factory
from .providers.types import (
    FunctionCallData,
    LLMFunctionCallPart,
    LLMFunctionResponsePart,
    LLMMessage,
    LLMTextPart,
    LLMThinkingPart,
    StreamChunk,
    ToolDefinition,
    TurnUsage,
    UsageData,
)
from .tool_catalog import ToolCatalog, exposure_mode, tool_definition_bytes
from .tool_executor import ToolExecutor, order_tool_calls
from .tool_schema import compact_schema
from .trace import NULL_TRACE, TurnTrace

logger = get_logger(__name__)
load_dotenv()


# Max working rounds per turn. A round that only loads skills or searches for
# tools, or whose every call was deferred, prepares work rather than doing it
# and does not count: in chat 280 seven of ten rounds went to preparation and
# the turn ended mid-task. HARD_ITERATION_FACTOR bounds the total anyway.
AGENT_MAX_ITERATIONS = int(os.getenv("AGENT_MAX_ITERATIONS") or 15)
HARD_ITERATION_FACTOR = 2
# With this many working rounds left, the tool results say so (ADR 0095).
BUDGET_NOTICE_ROUNDS = 2
PREPARATION_TOOLS = frozenset({"skill_load", "tool_search"})

# Sent when the budget runs out, so the turn still ends with a report instead
# of a row of tool cards and no words (chat 280).
BUDGET_EXHAUSTED_PROMPT = (
    "[System] This turn's tool budget is used up; tool calls are no longer "
    "executed. Without calling any tool, write the closing reply to the "
    "user: what was done, what the results show, and what is left "
    "undone, with the next step the user can ask for."
)

BUDGET_NOTICE = (
    f"{BUDGET_NOTICE_ROUNDS} tool-calling rounds are left in this turn. Stop "
    "exploring. If the display you will report is not the one on the canvas, "
    "compute and draw it now, in one response."
)


def _add_budget_notice(history: List[LLMMessage]) -> None:
    """Put the notice in the last tool result, where every provider accepts it."""
    part = history[-1].parts[-1] if history and history[-1].parts else None
    if isinstance(part, LLMFunctionResponsePart) and isinstance(part.response, dict):
        # A copy: the stored tool record keeps the result as the tool gave it.
        part.response = {**part.response, "turn_budget": BUDGET_NOTICE}


def _language(turn_state: Dict[str, Any]) -> str:
    return turn_state.get("language", "en")


def _is_preparation_step(step_log: Dict[str, Any]) -> bool:
    """A round of discovery or deferred calls only, which did no work."""
    calls = step_log.get("tool_calls") or []
    return bool(calls) and all(
        call.get("name") in PREPARATION_TOOLS or call.get("status") == "deferred"
        for call in calls
    )


# Register the builtin hooks once per process. Behaviour that used to be
# hardcoded in this module (auto-rendering, network switching, network_id
# injection, the stalled-intent nudge, the forced summary) now lives in
# hooks/builtin/ and is dispatched from the loop below.
hooks.load_builtin_hooks()


class CoVAGraphAgent:
    """Agent service for Graph Visualization (Single Agent Mode).

    Encapsulates the LLM interaction loop, tool execution, and state management.
    """

    def __init__(
        self,
        db: Any = None,
        provider_name: Optional[str] = None,
        model_name: Optional[str] = None,
    ):
        self.db = db
        # provider_name/model_name let a chat pin its own provider/model, overriding
        # the process-wide provider-specific model environment variable defaults.
        policy = read_policy(db)
        if policy and not provider_name:
            provider_name, model_name = policy.provider, policy.model
        self.provider_name = provider_factory.resolve_provider_name(provider_name)
        self.provider = provider_factory.build(
            self.provider_name, model_name, policy=policy
        )
        self.tools = ToolExecutor(db)
        self.turn_usage = TurnUsage()
        self.execution_log: List[Dict[str, Any]] = []
        # Replaced per turn by process_turn(); a no-op when the loop is driven
        # directly (tests).
        self.trace: TurnTrace = NULL_TRACE
        # Full system prompt for this turn. process_turn() appends the network
        # context summary so it is always present regardless of the user prompt.
        # The thinking protocol variant is chosen per the active provider/model's
        # native-thinking support (see LLMProvider.supports_native_thinking) so
        # providers with real thinking streams aren't also told to hand-write
        # <thought> tags in their text — see prompts.build_system_instruction.
        self.system_instruction = build_system_instruction(
            self.provider.supports_native_thinking
        )

    async def _consume_stream(
        self,
        stream: AsyncIterator[StreamChunk],
        queue: Any,
        *,
        stream_text: bool = True,
    ) -> Tuple[str, str, List[FunctionCallData], UsageData, List[LLMThinkingPart]]:
        """Consume a provider stream, emit SSE events, and collect results.

        The last element is the native reasoning blocks to replay with this
        response's tool calls (see LLMThinkingPart); empty for most providers.
        """
        text_content = ""
        thought_content = ""
        function_calls: List[FunctionCallData] = []
        usage = UsageData()
        thinking_parts: List[LLMThinkingPart] = []

        self.finish_reason = None  # read by the trace
        database.end_transaction(self.db)  # the model may take minutes
        try:
            async for chunk in stream:
                if chunk.finish_reason:
                    self.finish_reason = chunk.finish_reason
                if chunk.thought:
                    thought_content += chunk.thought
                    await self._emit_thinking_chunk(queue, chunk.thought)
                if chunk.text:
                    text_content += chunk.text
                    if stream_text:
                        await self._emit_message_chunk(queue, chunk.text)
                if chunk.function_calls:
                    function_calls.extend(chunk.function_calls)
                if chunk.thinking_part:
                    thinking_parts.append(chunk.thinking_part)
                if chunk.usage:
                    # A single generate() call typically yields usage once, at the end,
                    # but sum defensively in case a provider yields it more than once.
                    usage.add(chunk.usage)
        except Exception:
            # The caller never sees this response's usage, but it was billed.
            if not usage.is_empty:
                self.turn_usage.add_call(usage)
            raise

        return text_content, thought_content, function_calls, usage, thinking_parts

    async def process_turn(
        self,
        history: List[LLMMessage],
        queue: Any,
        chat_id: int,
        network_id: int,
        context_summary: str = "",
        user_text: str = "",
        resumed_from_input: bool = False,
        network_large: bool = False,
        presentation_mode: str = "ui",
        answer_channel: Optional[str] = None,
        trace: Optional[TurnTrace] = None,
        turn_language: str = "en",
    ) -> Tuple[str, List[Dict[str, Any]], UsageData]:
        """Run one agent turn: user input -> [thoughts/actions] -> final response.

        `trace` is the caller's, which stores it with the reply (ADR 0075); a
        trace of its own is made when none is given.

        Returns:
            final_text: The string response to the user.
            execution_log: A list of steps containing tool calls and results for
                persistence.
            total_usage: Token usage accumulated across every provider.generate() call
                this turn.
        """
        logger.info(
            f"Starting agent turn for Chat ID: {chat_id}, Network ID: {network_id}"
        )

        # Per-turn state shared by every hook in this turn (counters, abort flag,
        # the active network id). Created once here and threaded through.
        turn_state = hooks.new_turn_state(AGENT_MAX_ITERATIONS)
        turn_state["network_id"] = network_id
        turn_state["resumed_from_input"] = resumed_from_input
        turn_state["user_text"] = user_text
        turn_state["language"] = turn_language
        # From the context fetch; read by inject_skill_suggestions (ADR 0034).
        turn_state["network_large"] = network_large
        # How the chat panel shows questions and tuning panels (ADR 0069). For
        # the trace and the audit log only: nothing the model receives may
        # depend on it, so the study conditions differ only in presentation.
        turn_state["presentation_mode"] = presentation_mode
        turn_state["answer_channel"] = answer_channel

        # Fix the system prompt for this turn: the network context summary and
        # any hook-contributed blocks are appended once here so every generate()
        # call in the loop shares the exact same system instruction (keeps
        # provider prompt caching intact).
        base_instruction = build_system_instruction(
            self.provider.supports_native_thinking
        )

        start_ctx = hooks.build_context(
            hooks.HookEvent.TURN_START,
            chat_id=chat_id,
            network_id=network_id,
            turn_state=turn_state,
            db=self.db,
            queue=queue,
            user_text=user_text,
        )
        hook_blocks = await hooks.registry.run_turn_start(start_ctx)

        sections = [base_instruction]
        if context_summary:
            sections.append(context_summary)
        sections.extend(hook_blocks)
        # Last, after the English and dataset text above (ADR 0085).
        sections.append(language.directive(turn_language))
        self.system_instruction = "\n\n---\n\n".join(sections)

        if trace is None:
            trace = TurnTrace(chat_id=chat_id, network_id=network_id)
        else:
            trace.bind(chat_id, network_id)
        trace.system_prompt = self.system_instruction
        trace.provider = self.provider_name
        trace.model = self.provider.model_name
        self.trace = trace
        self.trace.emit(
            "turn_start",
            provider=self.provider_name,
            model=self.provider.model_name,
            user_text=user_text,
            language=turn_language,
            resumed_from_input=resumed_from_input,
            presentation_mode=presentation_mode,
            answer_channel=answer_channel,
            skills_suggested=list(turn_state.get("skills_suggested") or []),
            system_prompt_chars=len(self.system_instruction),
            hook_blocks=len(hook_blocks),
        )

        # TURN_END runs for a failed turn too, so its audit summary is never
        # missing; `error` tells the hooks the turn failed.
        turn_error: Optional[BaseException] = None
        try:
            # 1. Prepare Tools
            tool_catalog = ToolCatalog(await self._get_all_tools())
            # An answered question resumes the same task, so this turn starts from
            # the exposure the asking turn had earned rather than from the three
            # discovery tools. Every other turn starts fresh. See ADR 0014.
            restore = (
                inputs.restore_activation(self.db, chat_id, turn_state["network_id"])
                if resumed_from_input
                else set()
            )
            # Tuning is done in words on any turn: `inject_active_tuning` names the
            # tools that needs (ADR 0016).
            restore = restore | set(turn_state.get("tuning_tools") or ())
            tool_catalog.initialize_turn(turn_state, restore=restore)
            initial_tools = self._tools_for_generation(
                tool_catalog, turn_state, iteration=0
            )

            # Log what is being sent to the LLM
            self._log_history(history, iteration=0)

            # 2. Initial generation stream
            initial_stream = self.provider.generate(
                history, initial_tools, self.system_instruction
            )

            # 3. Enter Tool Execution Loop within Session Scope
            database.end_transaction(self.db)  # connecting may take seconds
            async with mcp_client.ResilientSession() as session:
                final_text, execution_log, total_usage = await self._execute_tool_loop(
                    initial_stream=initial_stream,
                    history=history,
                    all_tools=tool_catalog,
                    queue=queue,
                    chat_id=chat_id,
                    network_id=network_id,
                    session=session,
                    turn_state=turn_state,
                )
        except Exception as exc:
            turn_error = exc
            self._trace_turn_end(turn_state, self.turn_usage, error=str(exc))
            raise
        else:
            self._trace_turn_end(turn_state, total_usage, final_text=final_text)
        finally:
            await self._run_turn_end(chat_id, network_id, turn_state, queue, turn_error)

        return final_text, execution_log, total_usage

    async def _run_turn_end(
        self,
        chat_id: int,
        network_id: int,
        turn_state: Dict[str, Any],
        queue: Any,
        error: Optional[BaseException],
    ) -> None:
        """Dispatch TURN_END; never raises, so it cannot mask the turn's error."""
        try:
            end_ctx = hooks.build_context(
                hooks.HookEvent.TURN_END,
                chat_id=chat_id,
                network_id=turn_state.get("network_id") or network_id,
                turn_state=turn_state,
                db=self.db,
                queue=queue,
                error=f"{type(error).__name__}: {error}" if error else None,
            )
            await hooks.registry.run_turn_end(end_ctx)
        except Exception:
            logger.exception("TURN_END dispatch failed")

    async def _execute_tool_loop(
        self,
        initial_stream: AsyncIterator[StreamChunk],
        history: List[LLMMessage],
        all_tools: List[ToolDefinition] | ToolCatalog,
        queue: Any,
        chat_id: int,
        network_id: int,
        session: Any,
        turn_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, List[Dict[str, Any]], UsageData]:
        """Run the ReAct loop: consume -> execute -> observe -> generate again."""
        current_stream = initial_stream
        max_iterations = AGENT_MAX_ITERATIONS
        iteration = 0

        if turn_state is None:
            turn_state = hooks.new_turn_state(max_iterations)
            turn_state["network_id"] = network_id

        tool_catalog = (
            all_tools if isinstance(all_tools, ToolCatalog) else ToolCatalog(all_tools)
        )
        if "tool_catalog" not in turn_state:
            tool_catalog.initialize_turn(turn_state)

        full_transcript = ""
        # Kept on the agent too, so a turn that raises still stores the tools
        # that ran (ADR 0075).
        execution_log = self.execution_log = []
        tool_call_counter = 0
        # Kept on the agent too, so a turn that raises still reports what it
        # spent (see service.process_chat).
        total_usage = self.turn_usage = TurnUsage()
        provider_name = self.provider_name

        work_rounds = 0
        hard_cap = max_iterations * HARD_ITERATION_FACTOR
        while work_rounds < max_iterations and iteration < hard_cap:
            iteration += 1
            turn_state["iteration"] = iteration

            # Do not stream or persist a guessed count before its measurement.
            pending_count = missing_group_count(turn_state)
            # Step A: Consume Stream
            (
                chunk_text,
                chunk_thought,
                function_calls,
                iter_usage,
                thinking_parts,
            ) = await self._consume_stream(
                current_stream, queue, stream_text=not pending_count
            )
            # Calls written as text never run; nudge_textual_tool_calls reads this.
            _, textual_calls = markup.split_textual_tool_calls(chunk_text)
            turn_state["textual_tool_calls"] = textual_calls
            chunk_text = markup.sanitize_model_text(chunk_text)
            self.trace.emit(
                "model_response",
                iteration=iteration,
                text=markup.visible_text(chunk_text) if chunk_text else "",
                thought_chars=len(chunk_thought or ""),
                thought=chunk_thought or None,
                tool_calls=[call.name for call in function_calls],
                textual_tool_calls=textual_calls,
                finish_reason=self.finish_reason,
                input_tokens=iter_usage.input_tokens,
                output_tokens=iter_usage.output_tokens,
                cached_input_tokens=iter_usage.cached_input_tokens,
                cache_write_tokens=iter_usage.cache_write_tokens,
                reasoning_tokens=iter_usage.reasoning_tokens,
            )

            # Iterations are separate generate() calls, each billed for its own full
            # input context, so every count is SUMMED across iterations.
            if not iter_usage.is_empty:
                total_usage.add_call(iter_usage)
                await self._emit_usage_update(
                    queue, total_usage, provider_name, self.provider.model_name
                )

            if chunk_thought:
                full_transcript = markup.append_block(
                    full_transcript, markup.thought_block(chunk_thought)
                )
            if chunk_text and not pending_count:
                full_transcript += chunk_text

            # Step B: Check for Completion or Tool Calls
            if not function_calls:
                # The turn is about to end. Hooks get one chance to say it should
                # not: an announced-but-unexecuted action, or tool work with no
                # closing report. See hooks/builtin/intent.py.
                no_call_ctx = hooks.build_context(
                    hooks.HookEvent.NO_TOOL_CALLS,
                    chat_id=chat_id,
                    network_id=turn_state.get("network_id") or network_id,
                    turn_state=turn_state,
                    db=self.db,
                    queue=queue,
                    session=session,
                    # Completion heuristics judge what the user was told, not
                    # plans or questions inside textual reasoning blocks.
                    assistant_text=markup.visible_text(chunk_text),
                    thought_text=chunk_thought,
                )
                continuation = await hooks.registry.run_no_tool_calls(no_call_ctx)

                if continuation:
                    work_rounds += 1
                    turn_state["continuation"] = None
                    turn_state["continuations_granted"] = (
                        turn_state.get("continuations_granted", 0) + 1
                    )
                    logger.info(
                        "Continuation requested by "
                        f"{continuation.get('requested_by')}; regenerating"
                    )
                    prompt = continuation["prompt"] + language.reminder(
                        _language(turn_state)
                    )
                    self.trace.emit(
                        "continuation",
                        iteration=iteration,
                        requested_by=continuation.get("requested_by"),
                        prompt=prompt,
                    )
                    history.append(
                        LLMMessage(
                            role="model",
                            parts=[
                                LLMTextPart(
                                    text=continuation["model_text"]
                                    or "I will now proceed."
                                )
                            ],
                        )
                    )
                    history.append(
                        LLMMessage(
                            role="user",
                            parts=[LLMTextPart(text=prompt)],
                        )
                    )
                    tools = self._tools_for_generation(
                        tool_catalog, turn_state, iteration=iteration
                    )
                    current_stream = self.provider.generate(
                        history, tools, self.system_instruction
                    )
                    continue

                if pending_count:
                    note = missing_count_message(turn_state)
                    await self._emit_message_chunk(queue, note)
                    full_transcript = markup.append_block(full_transcript, note)
                result_text = markup.sanitize_model_output(full_transcript)
                if not result_text.strip():
                    return (
                        say(_language(turn_state), "I have processed your request."),
                        execution_log,
                        total_usage,
                    )
                return result_text, execution_log, total_usage

            # Step C: Execute tools, one at a time in dependency order
            step_log = await self._execute_tools_and_update_history(
                function_calls,
                chunk_text,
                chunk_thought,
                history,
                queue,
                chat_id,
                turn_state,
                session,
                thinking_parts=thinking_parts,
            )
            execution_log.append(step_log)
            if not _is_preparation_step(step_log):
                work_rounds += 1
            turn_state["work_rounds"] = work_rounds

            # Step D: Inject Tool Markers into Transcript and Emit
            if step_log.get("tool_calls"):
                for _ in step_log["tool_calls"]:
                    marker = (
                        f"\n\n{markup.tool_execution_marker(tool_call_counter)}\n\n"
                    )
                    full_transcript += marker
                    await self._emit_message_chunk(queue, marker)
                    tool_call_counter += 1

            if turn_state.get("input_request"):
                # The ask_user marker renders the persisted question itself.
                # Repeating it as prose adds a second, non-interactive question.
                return (
                    markup.sanitize_model_output(full_transcript),
                    execution_log,
                    total_usage,
                )

            # Step E: Honour an abort requested by a hook (e.g. repeated failures
            # of the same tool) before spending another generate() call.
            if turn_state.get("should_abort"):
                reason = turn_state.get("abort_reason") or "the agent stopped early"
                logger.warning(f"Turn aborted after iteration {iteration}: {reason}")
                abort_note = f"\n\nI stopped before completing the request: {reason}"
                await self._emit_message_chunk(queue, abort_note)
                return (
                    markup.sanitize_model_output(full_transcript + abort_note),
                    execution_log,
                    total_usage,
                )

            if work_rounds >= max_iterations or iteration >= hard_cap:
                break
            if (
                max_iterations - work_rounds == BUDGET_NOTICE_ROUNDS
                and not turn_state.get("budget_notice_sent")
            ):
                turn_state["budget_notice_sent"] = True
                _add_budget_notice(history)

            # Step F: Next Generation
            logger.info(f"--- LLM API Request (Iteration {iteration}) ---")
            self._log_history(history, iteration)
            tools = self._tools_for_generation(
                tool_catalog, turn_state, iteration=iteration
            )
            current_stream = self.provider.generate(
                history, tools, self.system_instruction
            )

        if missing_group_count(turn_state):
            note = missing_count_message(turn_state)
            await self._emit_message_chunk(queue, note)
            return (
                markup.sanitize_model_output(
                    markup.append_block(full_transcript, note)
                ),
                execution_log,
                total_usage,
            )

        # Step G: Budget exhausted with the last round's results still unread.
        # Draw what the last round computed, so the report and canvas agree.
        redrawn = await stale_drawing.refresh(self.db, chat_id, queue, turn_state)
        thought, text = await self._closing_report(
            history, tool_catalog, turn_state, queue, total_usage, iteration, redrawn
        )
        if thought:
            full_transcript = markup.append_block(
                full_transcript, markup.thought_block(thought)
            )
        if text:
            full_transcript = markup.append_block(full_transcript, text).rstrip("\n")
        if not markup.visible_text(full_transcript).strip():
            return (
                say(
                    _language(turn_state),
                    "I have completed the requested actions, but the process reached "
                    "its step limit before generating a final report.",
                ),
                execution_log,
                total_usage,
            )

        return markup.sanitize_model_output(full_transcript), execution_log, total_usage

    async def _closing_report(
        self,
        history: List[LLMMessage],
        tool_catalog: ToolCatalog,
        turn_state: Dict[str, Any],
        queue: Any,
        total_usage: TurnUsage,
        iteration: int,
        canvas_note: str = "",
    ) -> Tuple[str, str]:
        """One last generation that reports instead of acting: (thought, text).

        The tools stay declared (a history of tool calls with no tools declared
        is rejected by some providers); any call the model still makes is
        dropped, never executed.
        """
        logger.warning(
            "Tool budget exhausted after %s iterations; requesting a closing report",
            iteration,
        )
        self.trace.emit("budget_exhausted", iteration=iteration)
        history.append(
            LLMMessage(role="model", parts=[LLMTextPart(text="I will report now.")])
        )
        history.append(
            LLMMessage(
                role="user",
                parts=[
                    LLMTextPart(
                        text=BUDGET_EXHAUSTED_PROMPT
                        + canvas_note
                        + language.reminder(_language(turn_state))
                    )
                ],
            )
        )
        tools = self._tools_for_generation(
            tool_catalog, turn_state, iteration=iteration
        )
        try:
            text, thought, dropped_calls, usage, _ = await self._consume_stream(
                self.provider.generate(history, tools, self.system_instruction), queue
            )
        except Exception:
            logger.exception("Closing report generation failed")
            return "", ""
        if not usage.is_empty:
            total_usage.add_call(usage)
            await self._emit_usage_update(
                queue, total_usage, self.provider_name, self.provider.model_name
            )
        if dropped_calls:
            logger.info(
                "Dropped %s tool call(s) from the closing report: %s",
                len(dropped_calls),
                [call.name for call in dropped_calls],
            )
        return thought, markup.sanitize_model_text(text)

    async def _execute_tools_and_update_history(
        self,
        function_calls: List[FunctionCallData],
        text_content: str,
        thought_content: str,
        history: List[LLMMessage],
        queue: Any,
        chat_id: int,
        turn_state: Dict[str, Any],
        session: Any,
        thinking_parts: Optional[List[LLMThinkingPart]] = None,
    ) -> Dict[str, Any]:
        """Execute tools in dependency-safe order and return a step log.

        `thinking_parts` are the response's native reasoning blocks; they lead
        the model turn in history so the provider can verify them.
        """
        # Visible prose produced so far in this turn, for PRE_TOOL hooks that
        # care whether the model has said anything to the user yet (see
        # `guard_question_needs_prose`). Thought blocks are excluded: they are
        # reasoning, not an explanation addressed to the user.
        visible = markup.visible_text(text_content) if text_content else ""
        if visible:
            turn_state["assistant_text_so_far"] = (
                turn_state.get("assistant_text_so_far", "") + visible
            )

        # A question is an execution barrier: no co-batched operation may run
        # before the user has answered, regardless of the model's call order.
        questions = [call for call in function_calls if call.name == "ask_user"]
        if questions:
            model_function_calls = questions[:1]
        else:
            model_function_calls = list(function_calls)
        execution_function_calls = order_tool_calls(model_function_calls)

        # Model turn parts: native reasoning blocks, then text, then the calls.
        # A provider with native thinking gets its reasoning back as those
        # blocks; only the others see it as an in-band thought block.
        model_parts: List[Any] = list(thinking_parts or [])
        model_response_text = ""
        if thought_content and not self.provider.supports_native_thinking:
            model_response_text += f"{markup.thought_block(thought_content)}\n\n"
        if text_content:
            model_response_text += text_content
        if model_response_text:
            model_parts.append(LLMTextPart(text=model_response_text))

        log_thought = thought_content if thought_content else text_content
        step_record: Dict[str, Any] = {
            "step_type": "tool_execution",
            "thought": log_thought,
            "tool_calls": [],
        }

        # Preserve the model's exact call order and signatures in history. Tools
        # may execute in dependency order, but Gemini requires the subsequent
        # responses to match the original function-call sequence.
        for fc in model_function_calls:
            model_parts.append(
                LLMFunctionCallPart(
                    name=fc.name,
                    args=fc.args,
                    call_id=fc.call_id,
                    thought_signature=fc.thought_signature,
                )
            )

        # Execute and dispatch hooks one at a time. Later calls may depend on a
        # derived attribute, active-network switch, or layout written by an
        # earlier call in the same model response.
        tool_parts_by_call = {}
        for call in execution_function_calls:
            call_record = {
                "name": call.name,
                "args": call.args,
                "call_id": call.call_id,
                "thought_signature": (
                    base64.b64encode(call.thought_signature).decode("ascii")
                    if call.thought_signature
                    else None
                ),
            }
            step_record["tool_calls"].append(call_record)
            outcome = await self.tools.run_with_events(
                call.name,
                call.args,
                chat_id=chat_id,
                session=session,
                queue=queue,
                turn_state=turn_state,
                args_error=call.args_error,
            )

            if outcome.status in {"completed", "failed"}:
                event = (
                    hooks.HookEvent.POST_TOOL
                    if outcome.status == "completed"
                    else hooks.HookEvent.TOOL_ERROR
                )
                await self.tools.dispatch_hooks(
                    event,
                    tool_name=outcome.name,
                    args=call.args,
                    result=outcome.result,
                    error=outcome.error,
                    chat_id=chat_id,
                    session=session,
                    queue=queue,
                    turn_state=turn_state,
                )

            truncated_result = truncate_tool_result(outcome.result)

            tool_parts_by_call[id(call)] = LLMFunctionResponsePart(
                name=outcome.name,
                response=truncated_result,
                call_id=call.call_id,
            )

            call_record["result"] = truncated_result
            call_record["status"] = outcome.status
            call_record["error"] = outcome.error
            call_record["started_at"] = outcome.started_at
            call_record["completed_at"] = outcome.completed_at
            decision = outcome.decision
            self.trace.emit(
                "tool",
                iteration=turn_state.get("iteration"),
                name=outcome.name,
                args=call.args,
                effective_args=decision.get("effective_args"),
                status=outcome.status,
                decision=decision.get("action", "allow"),
                decided_by=decision.get("hook_name"),
                reason=decision.get("reason"),
                error=outcome.error,
                duration_ms=int(
                    (outcome.completed_at - outcome.started_at).total_seconds() * 1000
                ),
                # What the model saw; the whole result too when it was cut.
                result=truncated_result,
                raw_result=(
                    outcome.result if outcome.result != truncated_result else None
                ),
            )

        tool_parts = [tool_parts_by_call[id(call)] for call in model_function_calls]

        history.append(LLMMessage(role="model", parts=model_parts))
        history.append(LLMMessage(role="tool", parts=tool_parts))

        return step_record

    async def _get_all_tools(self) -> List[ToolDefinition]:
        mcp_tools = await mcp_client.get_tools()
        local_tool_defs = local_tools.get_local_tools()
        return mcp_tools + local_tool_defs

    def _tools_for_generation(
        self, catalog: ToolCatalog, turn_state: Dict[str, Any], iteration: int
    ) -> List[ToolDefinition]:
        tools = [
            replace(tool, parameters=compact_schema(tool.parameters))
            for tool in catalog.active_tools(turn_state)
        ]
        turn_state["presented_tool_names"] = {tool.name for tool in tools}
        definition_bytes = tool_definition_bytes(tools)
        turn_state["last_tool_definition_bytes"] = definition_bytes
        turn_state["max_tool_definition_bytes"] = max(
            definition_bytes, turn_state.get("max_tool_definition_bytes", 0)
        )
        logger.info(
            "Tool exposure (iteration=%s): mode=%s tools=%s definition_bytes=%s "
            "searches=%s",
            iteration,
            exposure_mode(),
            len(tools),
            definition_bytes,
            turn_state.get("tool_searches", 0),
        )
        self.trace.emit(
            "generation",
            iteration=iteration,
            exposure_mode=exposure_mode(),
            tools=sorted(tool.name for tool in tools),
            definition_bytes=definition_bytes,
        )
        return tools

    def _trace_turn_end(
        self,
        turn_state: Dict[str, Any],
        usage: UsageData,
        final_text: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        keys = (
            "iteration",
            "max_iterations",
            "tools_run",
            "preparation_tools_run",
            "tool_searches",
            "tools_blocked",
            "tools_deferred",
            "tools_modified",
            "tools_failed",
            "hook_errors",
            "continuations_granted",
            "should_abort",
            "abort_reason",
        )
        self.trace.emit(
            "turn_end",
            **{key: turn_state.get(key) for key in keys},
            skills_suggested=list(turn_state.get("skills_suggested") or []),
            skills_loaded=list(turn_state.get("skills_loaded") or []),
            asked_user=bool(turn_state.get("input_request")),
            presentation_mode=turn_state.get("presentation_mode"),
            tuning_offered=turn_state.get("tuning_offered", 0),
            tuning_applied=turn_state.get("tuning_applied", 0),
            final_network_id=turn_state.get("network_id"),
            final_text=markup.visible_text(final_text) if final_text else None,
            error=error,
            usage={
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cached_input_tokens": usage.cached_input_tokens,
                "cache_write_tokens": usage.cache_write_tokens,
                "reasoning_tokens": usage.reasoning_tokens,
            },
        )

    # Emission is shared with the hooks (which have a queue but no agent
    # instance), so the event shapes live in emitters.py. These stay as methods
    # because the loop reads more clearly with them.

    async def _emit_message_chunk(self, queue: Any, text: str):
        await emitters.emit_message_chunk(queue, text)

    async def _emit_thinking_chunk(self, queue: Any, text: str):
        await emitters.emit_thinking_chunk(queue, text)

    async def _emit_render_update(self, queue: Any, vis_data: Dict):
        await emitters.emit_render_update(queue, vis_data)

    async def _emit_usage_update(
        self, queue: Any, usage: UsageData, provider_name: str, model_name: str
    ):
        await emitters.emit_usage_update(queue, usage, provider_name, model_name)

    def _log_history(self, history: List[LLMMessage], iteration: int):
        """Helper to log the exact data being sent to the LLM context.

        Message contents (user text, tool args/results) are user data, so the
        full dump is DEBUG-only; INFO gets just the size summary.
        """
        logger.info(
            f"Context sent to LLM (iteration {iteration}): {len(history)} history "
            "messages"
        )
        if not logger.isEnabledFor(logging.DEBUG):
            return
        for i, msg in enumerate(history):
            logger.debug(f"  [{i}] Role: {msg.role}")
            for part in msg.parts:
                if isinstance(part, LLMTextPart):
                    logger.debug(
                        f"      TextPart: {part.text[:200].replace(chr(10), ' ')}..."
                    )
                elif isinstance(part, LLMFunctionCallPart):
                    logger.debug(f"      ToolCallPart: {part.name}({part.args})")
                elif isinstance(part, LLMFunctionResponsePart):
                    resp_str = json.dumps(part.response, ensure_ascii=False)
                    # Limit log output to avoid console spam, but show structure
                    logger.debug(
                        f"      ToolResponsePart: {part.name} -> {resp_str[:300]}..."
                    )
        logger.debug("-" * 50)
