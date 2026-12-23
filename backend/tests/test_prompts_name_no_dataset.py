"""What the model reads names no particular dataset (ADR 0080).

An example taken from one network biases the agent on every other one, and makes
an evaluation on that network meaningless.
"""

import json
import re

import pytest

from app.services.llm import local_tools, prompts
from app.services.llm.skills import registry

# Names, attributes and values of the bundled samples and study data.
DATASET_WORDS = (
    "karate|zachary|mr. hi|officer|club|florentine|medici|miserables|valjean|"
    "southern women|theorem|lemma|mathlib|lean|syllab(?:us|i)|courses?|teacher|"
    "country|prefectures?|departments?|semesters?|genre|papers|attendance|headcount"
)
PATTERN = re.compile(rf"\b(?:{DATASET_WORDS})\b", re.IGNORECASE)
JAPANESE_DATASET_PATTERN = re.compile(r"シラバス|科目群?|開講学科|専攻|学期")


def _surfaces():
    for native in (True, False):
        yield f"system-{native}", prompts.build_system_instruction(native)
    for skill in registry.all():
        yield skill.name, f"{skill.description}\n{skill.body}"
    for tool in local_tools.get_local_tools():
        yield tool.name, tool.description + json.dumps(tool.parameters)


@pytest.mark.parametrize("name, text", list(_surfaces()))
def test_prompt_surface_names_no_dataset(name, text):
    assert PATTERN.findall(text) == []
    assert JAPANESE_DATASET_PATTERN.findall(text) == []
