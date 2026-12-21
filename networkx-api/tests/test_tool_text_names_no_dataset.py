"""Tool descriptions name no particular dataset (ADR 0080)."""

import asyncio
import json
import re

from app.core.mcp import mcp

# Mirrors backend/tests/test_prompts_name_no_dataset.py; the services share no code.
DATASET_WORDS = (
    "karate|zachary|mr. hi|officer|club|florentine|medici|miserables|valjean|"
    "southern women|theorem|lemma|mathlib|lean|syllabus|course|teacher|"
    "country|prefectures?|department|genre|papers|attendance|headcount"
)
PATTERN = re.compile(rf"\b(?:{DATASET_WORDS})\b", re.IGNORECASE)


def test_no_tool_names_a_dataset():
    import app.mcp.tools  # noqa: F401  registers every tool

    tools = asyncio.run(mcp.list_tools())
    assert tools
    found = {
        tool.name: words
        for tool in tools
        if (
            words := PATTERN.findall(
                (tool.description or "") + json.dumps(tool.input_schema)
            )
        )
    }
    assert found == {}
