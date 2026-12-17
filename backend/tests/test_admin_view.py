"""Read-only access to every chat for administrators (ADR 0075)."""

import pytest

from app import schemas
from app.api.v1.endpoints.auth import get_current_user
from app.core import admin
from app.main import app
from common import models


@pytest.fixture
def people(db, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAMES", " researcher , other-admin")
    researcher = models.User(username="researcher", hashed_password="x")
    participant = models.User(username="participant", hashed_password="x")
    network = models.Network(name="Syllabus")
    db.add_all([researcher, participant, network])
    db.flush()
    chat = models.Chat(name="Task 1", user_id=participant.id, network_id=network.id)
    db.add(chat)
    db.flush()
    db.add_all(
        [
            models.ChatMessage(chat_id=chat.id, role="user", content="色分けして"),
            models.ChatMessage(chat_id=chat.id, role="model", content="分けました"),
            models.LlmUsage(
                chat_id=chat.id,
                provider="google",
                model="m",
                input_tokens=120,
                output_tokens=30,
                estimated_cost_usd=0.002,
            ),
        ]
    )
    db.commit()
    yield researcher, participant, chat
    app.dependency_overrides.clear()


def test_admins_come_from_the_environment(people):
    assert admin.is_admin("researcher") and admin.is_admin("other-admin")
    assert not admin.is_admin("participant")
    researcher, participant, _ = people
    assert schemas.User.model_validate(researcher).is_admin is True
    assert schemas.User.model_validate(participant).is_admin is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path", ["/admin/chats", "/admin/chats/{id}", "/admin/chats/{id}/export"]
)
async def test_a_participant_is_refused(async_client, people, path):
    _, participant, chat = people
    app.dependency_overrides[get_current_user] = lambda: participant
    response = await async_client.get(path.format(id=chat.id))
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_an_admin_reads_another_users_chat(async_client, people):
    researcher, _, chat = people
    app.dependency_overrides[get_current_user] = lambda: researcher

    (row,) = (await async_client.get("/admin/chats")).json()
    assert row["id"] == chat.id and row["username"] == "participant"
    assert row["turns"] == 1 and row["input_tokens"] == 120
    assert row["network"] == "Syllabus"

    detail = (await async_client.get(f"/admin/chats/{chat.id}")).json()
    assert detail["chat"]["username"] == "participant"
    (turn,) = detail["record"]["turns"]
    assert turn["user_message"] == "色分けして" and turn["reply"] == "分けました"

    export = await async_client.get(f"/admin/chats/{chat.id}/export")
    assert "attachment" in export.headers["content-disposition"]
    assert export.json()["chat_id"] == chat.id

    missing = await async_client.get("/admin/chats/999999")
    assert missing.status_code == 404
