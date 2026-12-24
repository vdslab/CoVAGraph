"""Which language a turn is written in: Japanese or English (ADR 0085).

Decided here from what the user typed, not left to the model: automatic
continuation prompts are English and sit in the history as user messages, and a
model that took one for the user's request switched the conversation to English.
"""

import re
from typing import Any, Iterable, Optional

from sqlalchemy.orm import Session

from common import models

NAMES = {"ja": "Japanese", "en": "English"}

_JAPANESE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
# The node reference the chat panel appends to a message.
_CONTEXT_SUFFIX = re.compile(r"\n\n\[Context: .*\]\s*$", re.DOTALL)
# Plain words only: `layout_spring` or `v2` says nothing about the language.
_WORD = re.compile(r"(?<![\w'])[A-Za-z][a-z']*(?![\w])")
# One of these makes a short message English; "betweenness centrality" alone may
# be a term typed in either conversation.
_ENGLISH_WORDS = frozenset(
    "a an and are by can continue do for from go how i in is it make me my no of on "
    "please show sure thanks that the them these this to use what which why with yes "
    "you".split()
)
_CLEAR_WORD_COUNT = 3

# How a click, rather than typing, sends a message. The words are then the app's
# or the model's, so they say nothing about the user's language.
_CLICKED_CHANNELS = frozenset({"card", "typed_number"})
TUNING_CONFIRMED = "tuning_confirmed"


def has_japanese(text: str) -> bool:
    return _JAPANESE.search(text) is not None


def detect(text: str) -> Optional[str]:
    """`ja` or `en`, or None when the text does not show it (a number, a name)."""
    text = _CONTEXT_SUFFIX.sub("", text or "")
    japanese = len(_JAPANESE.findall(text))
    words = [word.lower() for word in _WORD.findall(text)]
    english = len(words) >= _CLEAR_WORD_COUNT or any(
        word in _ENGLISH_WORDS for word in words
    )
    # An English question may quote a Japanese name, and the reverse.
    if japanese and not (english and len(words) > japanese):
        return "ja"
    return "en" if english else None


def was_typed(meta_data: Any) -> bool:
    """Whether the user typed a stored message, rather than clicked it."""
    meta = meta_data if isinstance(meta_data, dict) else {}
    return (
        meta.get("answer_channel") not in _CLICKED_CHANNELS
        and TUNING_CONFIRMED not in meta
    )


def first_clear(texts: Iterable[str], fallback: str) -> str:
    """The language of the first text that shows one."""
    return next((found for text in texts if (found := detect(text))), fallback)


def of_turn(db: Session, chat: models.Chat) -> str:
    """The language of the chat's latest typed message that shows one.

    The message the turn answers is already stored, so it is looked at first.
    Falls back to the language of the user's account.
    """
    rows = (
        db.query(models.ChatMessage.content, models.ChatMessage.meta_data)
        .filter_by(chat_id=chat.id, role="user")
        .order_by(models.ChatMessage.id.desc())
    )
    typed = (content for content, meta in rows if was_typed(meta))
    return first_clear(typed, fallback=chat.user.language)


def directive(language: str) -> str:
    """The system-prompt block that states the turn's language."""
    name = NAMES[language]
    return (
        "# Language of this turn\n"
        f"The user is writing in {name}. Write everything the user reads in "
        f"{name}: the reply, and every question, label, option, explanation and "
        "rationale passed to a tool. The only exceptions are a user who asked for "
        "another language, or whose own messages are in a third one."
    )


def reminder(language: str) -> str:
    """Appended to each automatic prompt, which is English itself."""
    return (
        "\n\n[System] The user did not write this message. Keep writing everything "
        f"the user reads in {NAMES[language]}, including text passed to a tool."
    )
