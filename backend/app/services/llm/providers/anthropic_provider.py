import os
from typing import Any, AsyncIterator, List, Optional

from app.core.logging import get_logger

from ..observations import serialize_observation
from .base import (
    LLMProvider,
    new_tool_call_id,
    parse_tool_arguments,
    resolve_call_ids,
)
from .defaults import DEFAULT_CLAUDE_MODEL
from .types import (
    FunctionCallData,
    LLMFunctionCallPart,
    LLMFunctionResponsePart,
    LLMMessage,
    LLMTextPart,
    LLMThinkingPart,
    StreamChunk,
    ToolDefinition,
    UsageData,
)

logger = get_logger(__name__)


DEFAULT_ANTHROPIC_VERTEX_REGION = "global"
DEFAULT_MAX_TOKENS = 64000
# Thinking budget for the models that predate adaptive thinking (ADR 0043).
DEFAULT_THINKING_BUDGET = 8000
SUPPORTED_EFFORTS = {"low", "medium", "high", "xhigh", "max"}

# Models that take a fixed thinking budget instead of adaptive thinking. Newer
# models are assumed to be adaptive, so only the older generation is listed.
BUDGET_THINKING_MODELS = ("claude-haiku-4-5", "claude-sonnet-4-5", "claude-opus-4-5")

# Models that reject a replayed thinking block when the tools, system prompt or
# messages before it have changed. skill_load adds tools inside a turn, so for
# these the API is asked to drop such blocks instead (ADR 0082, 0087).
PREFIX_CHECKED_MODELS = (
    "claude-fable-5-2",
    "claude-opus-5-6",
    "claude-sonnet-5-6",
)
THINKING_BINDING_BETA = "thinking-binding-controls-2026-08-01"


def _uses_budget_thinking(model_name: str) -> bool:
    return model_name.startswith(BUDGET_THINKING_MODELS)


def _checks_thinking_prefix(model_name: str) -> bool:
    return model_name.startswith(PREFIX_CHECKED_MODELS)


class ClaudeRefusalError(RuntimeError):
    """Claude stopped the response with `stop_reason: "refusal"`."""


class AnthropicProvider(LLMProvider):
    def __init__(self, model_name: Optional[str] = None):
        self.client = self._initialize_client()
        # `or` chains (instead of os.getenv defaults) so that empty-string values —
        # e.g. docker-compose passing through an unset host variable — still fall back.
        self.model_name = (
            model_name or os.getenv("CLAUDE_MODEL") or DEFAULT_CLAUDE_MODEL
        )
        self.max_tokens = int(os.getenv("ANTHROPIC_MAX_TOKENS") or DEFAULT_MAX_TOKENS)
        self.effort = (os.getenv("ANTHROPIC_EFFORT") or "").strip().lower() or None
        if self.effort is not None and self.effort not in SUPPORTED_EFFORTS:
            choices = ", ".join(sorted(SUPPORTED_EFFORTS))
            raise ValueError(f"ANTHROPIC_EFFORT must be one of: {choices}")

    @property
    def supports_native_thinking(self) -> bool:
        # `_thinking_config` requests thinking on every model, with a readable
        # summary, so every Claude call yields real thinking_delta chunks.
        return True

    def _thinking_config(self) -> dict:
        """Thinking for this model's generation (ADR 0043).

        Claude Opus 4.7 and later omit the thinking text unless asked, which
        would stream empty thinking to the chat panel; `summarized` asks for it.
        """
        if _uses_budget_thinking(self.model_name):
            budget = min(DEFAULT_THINKING_BUDGET, self.max_tokens - 1)
            return {"type": "enabled", "budget_tokens": budget}
        config: dict = {"type": "adaptive", "display": "summarized"}
        if _checks_thinking_prefix(self.model_name):
            config["block_binding"] = {"prefix_mismatch_behavior": "drop_block"}
        return config

    def _initialize_client(self):
        import anthropic

        project_id = os.getenv("VERTEX_PROJECT_ID")
        if project_id:
            # Anthropic on Vertex AI — uses Google Cloud ADC, no ANTHROPIC_API_KEY
            # needed.
            # Vertex regions for Claude differ from Google's own services.
            region = (
                os.getenv("ANTHROPIC_VERTEX_REGION")
                or os.getenv("VERTEX_LOCATION")
                or DEFAULT_ANTHROPIC_VERTEX_REGION
            )
            logger.info(
                f"Using Anthropic on Vertex AI (Project: {project_id}, Region: "
                f"{region})"
            )
            return anthropic.AsyncAnthropicVertex(
                project_id=project_id, region=region, max_retries=5
            )
        else:
            logger.info("Using Anthropic API (direct)")
            return anthropic.AsyncAnthropic(max_retries=5)

    def _to_anthropic_messages(self, history: List[LLMMessage]) -> List[dict]:
        """Convert LLMMessage list to Anthropic messages format.

        Role mapping:
          "user"  -> "user" with text content blocks
          "model" -> "assistant" with thinking, text and/or tool_use blocks
          "tool"  -> merged into the preceding "user" turn as tool_result blocks
        """
        messages = []
        call_ids = resolve_call_ids(history, prefix="toolu")
        for msg in history:
            if msg.role == "model":
                content = []
                for part in msg.parts:
                    if isinstance(part, LLMThinkingPart):
                        block = self._thinking_block(part)
                        if block:
                            content.append(block)
                    elif isinstance(part, LLMTextPart) and part.text:
                        content.append({"type": "text", "text": part.text})
                    elif isinstance(part, LLMFunctionCallPart):
                        content.append(
                            {
                                "type": "tool_use",
                                "id": call_ids[id(part)],
                                "name": part.name,
                                "input": part.args,
                            }
                        )
                if content:
                    messages.append({"role": "assistant", "content": content})

            elif msg.role == "tool":
                content = []
                for part in msg.parts:
                    if isinstance(part, LLMFunctionResponsePart):
                        resp = serialize_observation(part.response)
                        content.append(
                            {
                                "type": "tool_result",
                                "tool_use_id": call_ids[id(part)],
                                "content": resp,
                            }
                        )
                if content:
                    if messages and messages[-1]["role"] == "user":
                        prev = messages[-1]["content"]
                        if isinstance(prev, list):
                            prev.extend(content)
                        else:
                            messages[-1]["content"] = [
                                {"type": "text", "text": prev}
                            ] + content
                    else:
                        messages.append({"role": "user", "content": content})

            else:  # "user"
                content = []
                for part in msg.parts:
                    if isinstance(part, LLMTextPart):
                        content.append({"type": "text", "text": part.text})
                if content:
                    # Use plain string for single text-only user messages
                    if len(content) == 1:
                        messages.append({"role": "user", "content": content[0]["text"]})
                    else:
                        messages.append({"role": "user", "content": content})
        return messages

    @staticmethod
    def _thinking_block(part: LLMThinkingPart) -> Optional[dict]:
        """The thinking block as the API returned it; None if it cannot be replayed.

        A thinking block without its signature is rejected, so one that never
        received a signature is dropped rather than sent.
        """
        if part.redacted_data:
            return {"type": "redacted_thinking", "data": part.redacted_data}
        if part.signature:
            return {
                "type": "thinking",
                "thinking": part.thinking,
                "signature": part.signature,
            }
        return None

    def _to_anthropic_tools(self, tools: List[ToolDefinition]) -> List[dict]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.parameters or {"type": "object", "properties": {}},
            }
            for t in tools
        ]

    def generate(
        self,
        history: List[LLMMessage],
        tools: List[ToolDefinition],
        system_instruction: str,
    ) -> AsyncIterator[StreamChunk]:
        return self._stream(history, tools, system_instruction)

    async def _stream(
        self,
        history: List[LLMMessage],
        tools: List[ToolDefinition],
        system_instruction: str,
    ):
        messages = self._to_anthropic_messages(history)
        anthropic_tools = self._to_anthropic_tools(tools)
        if anthropic_tools:
            anthropic_tools[-1]["cache_control"] = {"type": "ephemeral"}

        system_payload: Any = (
            [
                {
                    "type": "text",
                    "text": system_instruction,
                    "cache_control": {"type": "ephemeral"},
                }
            ]
            if system_instruction
            else ""
        )

        # Accumulate partial tool-call inputs, keyed by content block index
        pending_tools: dict = {}
        # Thinking blocks are replayed verbatim with their signature, so their
        # text and signature deltas are accumulated per block too.
        pending_thinking: dict = {}

        # Usage accounting: input/cached tokens arrive once at message_start;
        # output_tokens arrives on message_delta as a running total for this stream,
        # so we simply overwrite usage_output rather than summing deltas.
        usage_input = 0
        usage_cached = 0
        usage_cache_write = 0
        usage_output = 0
        stop_reason = None

        request: dict = {
            "model": self.model_name,
            "max_tokens": self.max_tokens,
            "system": system_payload,
            "messages": messages,
            "tools": anthropic_tools,
            "thinking": self._thinking_config(),
        }
        if self.effort and not _uses_budget_thinking(self.model_name):
            request["output_config"] = {"effort": self.effort}
        if _checks_thinking_prefix(self.model_name):
            # `block_binding` is accepted only with this beta header.
            request["extra_headers"] = {"anthropic-beta": THINKING_BINDING_BETA}

        usage_reported = False

        def usage_so_far() -> UsageData:
            return UsageData(
                input_tokens=usage_input,
                output_tokens=usage_output,
                cached_input_tokens=usage_cached,
                cache_write_tokens=usage_cache_write,
            )

        try:
            async with self.client.messages.stream(**request) as stream:
                async for event in stream:
                    etype = event.type

                    if etype == "content_block_start":
                        cb = event.content_block
                        if cb.type == "thinking":
                            pending_thinking[event.index] = LLMThinkingPart(
                                thinking=getattr(cb, "thinking", "") or "",
                                signature=getattr(cb, "signature", None) or None,
                            )
                        elif cb.type == "redacted_thinking":
                            pending_thinking[event.index] = LLMThinkingPart(
                                redacted_data=getattr(cb, "data", None)
                            )
                        elif cb.type == "tool_use":
                            pending_tools[event.index] = {
                                "id": getattr(cb, "id", None)
                                or new_tool_call_id("toolu"),
                                "name": cb.name,
                                "input_str": "",
                            }

                    elif etype == "content_block_delta":
                        delta = event.delta
                        if delta.type == "thinking_delta":
                            if event.index in pending_thinking:
                                pending_thinking[event.index].thinking += delta.thinking
                            yield StreamChunk(thought=delta.thinking)
                        elif delta.type == "signature_delta":
                            if event.index in pending_thinking:
                                pending_thinking[event.index].signature = (
                                    pending_thinking[event.index].signature or ""
                                ) + delta.signature
                        elif delta.type == "text_delta":
                            yield StreamChunk(text=delta.text)
                        elif delta.type == "input_json_delta":
                            idx = event.index
                            if idx in pending_tools:
                                pending_tools[idx]["input_str"] += delta.partial_json

                    elif etype == "content_block_stop":
                        idx = event.index
                        if idx in pending_thinking:
                            yield StreamChunk(thinking_part=pending_thinking.pop(idx))
                        elif idx in pending_tools:
                            tc = pending_tools.pop(idx)
                            args, args_error = parse_tool_arguments(tc["input_str"])
                            if args_error:
                                logger.warning(
                                    "Claude returned invalid tool arguments for %s: %s",
                                    tc["name"],
                                    args_error,
                                )
                            yield StreamChunk(
                                function_calls=[
                                    FunctionCallData(
                                        name=tc["name"],
                                        args=args,
                                        call_id=tc["id"],
                                        args_error=args_error,
                                    )
                                ]
                            )

                    elif etype == "message_start":
                        u = getattr(event.message, "usage", None)
                        if u is not None:
                            # Anthropic's input_tokens counts only the uncached
                            # part; cache reads and writes are reported beside it.
                            usage_cached = getattr(u, "cache_read_input_tokens", 0) or 0
                            usage_cache_write = (
                                getattr(u, "cache_creation_input_tokens", 0) or 0
                            )
                            usage_input = (
                                (getattr(u, "input_tokens", 0) or 0)
                                + usage_cached
                                + usage_cache_write
                            )

                    elif etype == "message_delta":
                        stop_reason = (
                            getattr(getattr(event, "delta", None), "stop_reason", None)
                            or stop_reason
                        )
                        u = getattr(event, "usage", None)
                        if u is not None:
                            # message_delta.usage.output_tokens is a running total
                            # for this stream, not a delta: overwrite it.
                            output_tokens = getattr(u, "output_tokens", None)
                            if output_tokens is not None:
                                usage_output = output_tokens

                    elif etype == "message_stop":
                        usage_reported = True
                        yield StreamChunk(
                            usage=usage_so_far(), finish_reason=stop_reason
                        )
                        if stop_reason == "refusal":
                            # Usage goes first: a refused response is still billed.
                            raise ClaudeRefusalError(
                                "Claude declined to continue this response."
                            )
        except Exception:
            # A stream that breaks off is billed for what it had produced.
            if not usage_reported:
                yield StreamChunk(usage=usage_so_far())
            raise
