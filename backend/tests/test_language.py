"""Accounts have a language, and a turn keeps the user's (ADR 0085)."""

import pytest

from app.core import ui_text
from app.services import chat_service
from app.services.llm import language
from common import models


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ノードを大きくして", "ja"),
        ("部門別", "ja"),
        ("layout_forceatlas2 の scaling を上げて", "ja"),
        ("Pokemon の type で色分けして、size は degree centrality に", "ja"),
        ("Color the nodes by club", "en"),
        ("What does 部門 mean in this network?", "en"),
        ("yes please", "en"),
        ("", None),
        ("3", None),
        ("birthYear", None),
        ("betweenness centrality", None),
        ("layout_spring", None),
        ("この点は？\n\n[Context: User selected node ID: '1', Label: 'Mr. Hi']", "ja"),
        ("3\n\n[Context: User selected node ID: '1', Label: 'Mr. Hi']", None),
    ],
)
def test_detects_the_language_of_a_message(text, expected):
    assert language.detect(text) == expected


@pytest.fixture
def chat(db):
    user = models.User(username="u", hashed_password="x", language="ja")
    network = models.Network(name="n")
    db.add_all([user, network])
    db.flush()
    row = models.Chat(name="c", user_id=user.id, network_id=network.id)
    db.add(row)
    db.commit()
    return row


def _say(db, chat, *messages):
    for content, meta in messages:
        db.add(
            models.ChatMessage(
                chat_id=chat.id, role="user", content=content, meta_data=meta
            )
        )
    db.commit()


def test_an_unclear_message_keeps_the_conversations_language(db, chat):
    _say(db, chat, ("Show the main groups", None), ("3", None))
    assert language.of_turn(db, chat) == "en"


def test_the_account_decides_when_nothing_typed_is_clear(db, chat):
    assert language.of_turn(db, chat) == "ja"
    _say(db, chat, ("birthYear", None))
    assert language.of_turn(db, chat) == "ja"


def test_a_click_is_not_the_users_language(db, chat):
    """An English card or panel must not pull a Japanese conversation along."""
    _say(
        db,
        chat,
        ("見やすくして", None),
        ("How should I adjust it?\nAdjust: Tune it", {"answer_channel": "card"}),
        ("Use these values", {language.TUNING_CONFIRMED: "t1"}),
    )
    assert language.of_turn(db, chat) == "ja"


def test_confirming_a_panel_is_recorded_as_a_click(db, chat, monkeypatch):
    monkeypatch.setattr(chat_service.tuning, "confirm", lambda *a: "Use these values")
    request = chat_service.schemas.ChatProcessRequest(
        message={"role": "user", "content": "Use these values"},
        parameter_tuning_id="t1",
    )
    chat_service.accept_message(db, chat.id, request)
    assert language.of_turn(db, chat) == "ja"


def test_every_translation_keeps_its_placeholders():
    import string

    def fields(text):
        return {name for _, name, _, _ in string.Formatter().parse(text) if name}

    for english, japanese in ui_text.JAPANESE.items():
        assert fields(english) == fields(japanese), english


async def _register(client, username, **extra):
    response = await client.post(
        "/auth/register",
        json={"username": username, "password": "password-1", **extra},
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_a_user_changes_their_language_and_keeps_their_model(async_client, db):
    await _register(async_client, "alice", language="en")
    assert (await async_client.get("/auth/session")).json()["language"] == "en"
    user = db.query(models.User).filter_by(username="alice").one()
    user.default_provider, user.default_model = "google", "some-model"
    db.commit()

    body = (
        await async_client.patch("/users/me/settings", json={"language": "ja"})
    ).json()
    assert body["language"] == "ja"
    assert body["default_model"] == "some-model"

    # The reverse: clearing the model leaves the language.
    await async_client.patch("/users/me/settings", json={"language": "en"})
    body = (
        await async_client.patch(
            "/users/me/settings", json={"default_provider": None, "default_model": None}
        )
    ).json()
    assert body["language"] == "en" and body["default_model"] is None

    refused = await async_client.patch("/users/me/settings", json={"language": "fr"})
    assert refused.status_code == 422


@pytest.mark.asyncio
async def test_an_admin_sees_and_changes_every_language(async_client, db, monkeypatch):
    await _register(async_client, "bob")
    bob = db.query(models.User).filter_by(username="bob").one().id
    refused = await async_client.patch(f"/admin/users/{bob}", json={"language": "en"})
    assert refused.status_code == 403

    monkeypatch.setenv("ADMIN_USERNAMES", "boss")
    await _register(async_client, "boss", language="en")
    rows = (await async_client.get("/admin/users")).json()
    assert {row["username"]: row["language"] for row in rows} == {
        "bob": "ja",
        "boss": "en",
    }
    changed = await async_client.patch(f"/admin/users/{bob}", json={"language": "en"})
    assert changed.json()["language"] == "en"
    assert db.get(models.User, bob).language == "en"

    created = await async_client.post(
        "/admin/users",
        json={"username": "carol", "password": "password-1", "language": "en"},
    )
    assert created.json()["language"] == "en"
    missing = await async_client.patch("/admin/users/9999", json={"language": "en"})
    assert missing.status_code == 404
