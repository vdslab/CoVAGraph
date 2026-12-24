import json
import os
from typing import AsyncIterator, List, Optional

from app.core.logging import get_logger

from ..observations import serialize_observation
from .base import (
    LLMProvider,
    new_tool_call_id,
    parse_tool_arguments,
    resolve_call_ids,
)
from .defaults import DEFAULT_OPENAI_MODEL
from .types import (
    FunctionCallData,
    LLMFunctionCallPart,
    LLMFunctionResponsePart,
    LLMMessage,
    LLMTextPart,
    StreamChunk,
    ToolDefinition,
    UsageData,
)

logger = get_logger(__name__)


def _take_tool_calls(pending_tools: dict) -> List[FunctionCallData]:
    """The accumulated tool-call deltas as calls, in index order; clears them."""
    calls = []
    for index in sorted(pending_tools):
        pending = pending_tools[index]
        args, args_error = parse_tool_arguments(pending["arguments"])
        if args_error:
            logger.warning(
                "OpenAI returned invalid tool arguments for %s: %s",
                pending["name"],
                args_error,
            )
        calls.append(
            FunctionCallData(
                name=pending["name"],
                args=args,
                # Some compatible servers (LM Studio) omit the id.
                call_id=pending["id"] or new_tool_call_id(),
                args_error=args_error,
            )
        )
    pending_tools.clear()
    return calls


class OpenAIProvider(LLMProvider):
    """OpenAI Chat Completions adapter for the provider-agnostic agent loop."""

    def __init__(self, model_name: Optional[str] = None):
        from openai import AsyncOpenAI

        self.client = AsyncOpenAI()
        self.model_name = (
            model_name or os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL
        )

    def _to_openai_messages(
        self, history: List[LLMMessage], system_instruction: str
    ) -> List[dict]:
        messages = [{"role": "system", "content": system_instruction}]
        call_ids = resolve_call_ids(history)

        for msg in history:
            if msg.role == "model":
                text = "".join(
                    part.text
                    for part in msg.parts
                    if isinstance(part, LLMTextPart) and part.text
                )
                tool_calls = [
                    {
                        "id": call_ids[id(part)],
                        "type": "function",
                        "function": {
                            "name": part.name,
                            "arguments": json.dumps(part.args),
                        },
                    }
                    for part in msg.parts
                    if isinstance(part, LLMFunctionCallPart)
                ]
                message = {"role": "assistant", "content": text or None}
                if tool_calls:
                    message["tool_calls"] = tool_calls
                if text or tool_calls:
                    messages.append(message)

            elif msg.role == "tool":
                for part in msg.parts:
                    if not isinstance(part, LLMFunctionResponsePart):
                        continue
                    response = serialize_observation(part.response)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_ids[id(part)],
                            "content": response,
                        }
                    )

            else:
                text = "".join(
                    part.text for part in msg.parts if isinstance(part, LLMTextPart)
                )
                if text:
                    messages.append({"role": "user", "content": text})

        return messages

    def _to_openai_tools(self, tools: List[ToolDefinition]) -> List[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters
                    or {"type": "object", "properties": {}},
                },
            }
            for tool in tools
        ]

    def _request_options(self, has_tools: bool) -> dict:
        """Extra `create()` arguments; compatible servers override this."""
        return {}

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
        messages = self._to_openai_messages(history, system_instruction)
        openai_tools = self._to_openai_tools(tools)
        pending_tools: dict[int, dict] = {}
        finish_reason = None

        stream = await self.client.chat.completions.create(
            model=self.model_name,
            messages=messages,
            tools=openai_tools or None,
            stream=True,
            stream_options={"include_usage": True},
            **self._request_options(bool(openai_tools)),
        )

        async for chunk in stream:
            usage = getattr(chunk, "usage", None)
            for choice in getattr(chunk, "choices", None) or []:
                finish_reason = getattr(choice, "finish_reason", None) or finish_reason
            if usage is not None:
                # prompt_tokens includes the cached part, and completion_tokens
                # includes reasoning — both already match UsageData's meaning.
                prompt_details = getattr(usage, "prompt_tokens_details", None)
                completion_details = getattr(usage, "completion_tokens_details", None)
                yield StreamChunk(
                    usage=UsageData(
                        input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                        output_tokens=getattr(usage, "completion_tokens", 0) or 0,
                        cached_input_tokens=(
                            getattr(prompt_details, "cached_tokens", 0) or 0
                        ),
                        reasoning_tokens=(
                            getattr(completion_details, "reasoning_tokens", 0) or 0
                        ),
                    ),
                    finish_reason=finish_reason,
                )

            choices = getattr(chunk, "choices", None) or []
            for choice in choices:
                delta = choice.delta
                # Compatible servers stream reasoning beside the answer.
                if getattr(delta, "reasoning_content", None):
                    yield StreamChunk(thought=delta.reasoning_content)
                if getattr(delta, "content", None):
                    yield StreamChunk(text=delta.content)

                for tool_call in getattr(delta, "tool_calls", None) or []:
                    pending = pending_tools.setdefault(
                        tool_call.index,
                        {"id": None, "name": "", "arguments": ""},
                    )
                    if getattr(tool_call, "id", None):
                        pending["id"] = tool_call.id
                    function = getattr(tool_call, "function", None)
                    if function is not None:
                        if getattr(function, "name", None):
                            pending["name"] = function.name
                        if getattr(function, "arguments", None):
                            pending["arguments"] += function.arguments

                # Any finish reason ends the choice: LM Studio and other
                # compatible servers may report "stop" after tool calls.
                if getattr(choice, "finish_reason", None):
                    for call in _take_tool_calls(pending_tools):
                        yield StreamChunk(function_calls=[call])

        # A stream may also end without any finish reason.
        for call in _take_tool_calls(pending_tools):
            yield StreamChunk(function_calls=[call])
