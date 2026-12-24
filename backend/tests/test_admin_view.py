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
    "path",
    [
        "/admin/chats",
        "/admin/chats/{id}",
        "/admin/chats/{id}/export",
        "/admin/chats/{id}/view-versions/1/image",
        "/admin/chats/{id}/view-versions/1/thumbnail",
        "/admin/users",
        "/admin/users/1",
        "/admin/usage",
    ],
)
async def test_a_participant_is_refused(async_client, people, path):
    _, participant, chat = people
    app.dependency_overrides[get_current_user] = lambda: participant
    response = await async_client.get(path.format(id=chat.id))
    assert response.status_code == 403
    if path == "/admin/users":
        created = await async_client.post(
            "/admin/users", json={"username": "blocked_u", "password": "password123"}
        )
        assert created.status_code == 403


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
    assert detail["usage"]["estimated_cost_usd"] == 0.002
    (turn,) = detail["record"]["turns"]
    assert turn["user_message"] == "色分けして" and turn["reply"] == "分けました"

    export = await async_client.get(f"/admin/chats/{chat.id}/export")
    assert "attachment" in export.headers["content-disposition"]
    assert export.json()["chat_id"] == chat.id

    missing = await async_client.get("/admin/chats/999999")
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_an_admin_reads_view_version_images_and_thumbnails(
    async_client, people, db
):
    researcher, _, chat = people
    png_bytes = b"\x89PNG\r\n\x1a\nfake-image"
    db.add(
        models.ViewVersion(
            chat_id=chat.id,
            network_id=chat.network_id,
            number=1,
            source="initial",
            snapshot={"layout_name": "forceatlas2", "styles": {"node_color": {"a": 1}}},
            thumbnail={
                "nodes": [[0, 0, "#123456", False]],
                "edges": [],
                "total_nodes": 1,
            },
            image=png_bytes,
            image_type="image/png",
            content_hash="hash-1",
        )
    )
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: researcher
    detail = (await async_client.get(f"/admin/chats/{chat.id}")).json()
    assert len(detail["record"]["view_versions"]) == 1
    assert detail["record"]["view_versions"][0]["has_image"] is True

    export = (await async_client.get(f"/admin/chats/{chat.id}/export")).json()
    assert len(export["view_versions"]) == 1

    image = await async_client.get(f"/admin/chats/{chat.id}/view-versions/1/image")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content == png_bytes

    thumb = await async_client.get(f"/admin/chats/{chat.id}/view-versions/1/thumbnail")
    assert thumb.status_code == 200
    assert thumb.json()["thumbnail"]["total_nodes"] == 1
    assert thumb.json()["layout"] == "forceatlas2"

    missing_img = await async_client.get(
        f"/admin/chats/{chat.id}/view-versions/9/image"
    )
    assert missing_img.status_code == 404


@pytest.mark.asyncio
async def test_admin_lists_and_creates_users_even_when_registration_disabled(
    async_client, people, monkeypatch
):
    researcher, participant, _ = people
    monkeypatch.setenv("ALLOW_REGISTRATION", "false")
    app.dependency_overrides[get_current_user] = lambda: researcher

    listing = await async_client.get("/admin/users")
    assert listing.status_code == 200
    by_name = {u["username"]: u for u in listing.json()}
    assert by_name["researcher"]["is_admin"] is True
    assert by_name["researcher"]["chat_count"] == 0
    assert by_name["participant"]["is_admin"] is False
    assert by_name["participant"]["chat_count"] == 1

    short_pw = await async_client.post(
        "/admin/users", json={"username": "new_study_user", "password": "short"}
    )
    assert short_pw.status_code == 422

    created = await async_client.post(
        "/admin/users", json={"username": "new_study_user", "password": "password123"}
    )
    assert created.status_code == 201
    assert created.json()["username"] == "new_study_user"
    assert created.json()["is_admin"] is False
    assert created.json()["chat_count"] == 0

    dup = await async_client.post(
        "/admin/users", json={"username": "new_study_user", "password": "password123"}
    )
    assert dup.status_code == 409

    # Created user can sign in with the issued credentials.
    login = await async_client.post(
        "/auth/token", data={"username": "new_study_user", "password": "password123"}
    )
    assert login.status_code == 200
    assert login.json()["token_type"] == "bearer"
    assert participant.username == "participant"


@pytest.mark.asyncio
async def test_model_policy(async_client, people, monkeypatch, db):
    from app.services.llm import catalog, engine
    from app.services.llm.providers import factory

    monkeypatch.setattr(catalog, "list_lmstudio_model_ids", lambda: [])
    monkeypatch.setenv("LLM_ALLOWED_MODELS", "gemini-helium")
    researcher, participant, chat = people
    app.dependency_overrides[get_current_user] = lambda: participant
    opus = ["anthropic", "claude-opus-5-5"]
    body = {"allowed": [opus], "default": opus}
    assert (await async_client.put("/admin/models", json=body)).status_code == 403
    assert (await async_client.get("/admin/models")).status_code == 403
    app.dependency_overrides[get_current_user] = lambda: researcher
    assert (await async_client.get("/admin/models")).json()["source"] == "environment"
    for bad in (dict(body, allowed=[]), dict(body, allowed=[opus, ["x", "y"]])):
        assert (await async_client.put("/admin/models", json=bad)).status_code == 422
    assert (await async_client.put("/admin/models", json=body)).status_code == 200
    assert (await async_client.get("/admin/models")).json()["source"] == "database"
    app.dependency_overrides[get_current_user] = lambda: participant
    (provider,) = (await async_client.get("/chat/providers")).json()
    (model,) = provider["models"]
    assert model["id"] == opus[1] and model["default"]
    blocked = {"provider": "google", "model": "gemini-helium"}
    assert (
        await async_client.patch(f"/chat/{chat.id}", json=blocked)
    ).status_code == 422
    from unittest.mock import Mock

    constructor = Mock()
    monkeypatch.setattr(factory, "instantiate", constructor)
    engine.CoVAGraphAgent(db)
    constructor.assert_called_once_with(*opus)
    with pytest.raises(ValueError, match="unavailable"):
        engine.CoVAGraphAgent(db, "google", "gemini-helium")


@pytest.mark.asyncio
async def test_diagnostics_require_admin_and_never_enable_models(
    async_client, db, people, monkeypatch
):
    from unittest.mock import AsyncMock

    from app.services.llm import model_admin
    from app.services.llm.providers.types import UsageData

    researcher, participant, _ = people
    monkeypatch.setenv("LLM_ALLOWED_MODELS", "")
    probe = AsyncMock(return_value=UsageData(input_tokens=8, output_tokens=2))
    monkeypatch.setattr(model_admin, "probe", probe)
    monkeypatch.setattr(model_admin, "discover", AsyncMock(return_value=["new"]))
    body = {"provider": "anthropic", "model": "claude-opus-5-5"}
    app.dependency_overrides[get_current_user] = lambda: participant
    url = "/admin/models/test"
    assert (await async_client.post(url, json=body)).status_code == 403
    app.dependency_overrides[get_current_user] = lambda: researcher
    unknown = dict(body, model="new")
    assert (await async_client.post(url, json=unknown)).status_code == 422
    probe.assert_not_called()
    response = await async_client.post("/admin/models/discover", json=body)
    assert response.json() == ["new"]
    assert (await async_client.post(url, json=body)).status_code == 200
    probe.assert_awaited_once_with("anthropic", "claude-opus-5-5")
    # The test call is billed, so it is in the administrator's usage.
    tested = db.query(models.LlmUsage).filter_by(purpose="model_test").one()
    assert tested.user_id == researcher.id and tested.input_tokens == 8
    assert (await async_client.get("/chat/providers")).json() == []


def test_vertex_catalog_paging_and_quota_project(monkeypatch):
    from unittest.mock import Mock, patch

    from app.services.llm.model_admin import _vertex_models

    monkeypatch.setenv("VERTEX_PROJECT_ID", "project")
    with (
        patch("google.auth.default", return_value=(Mock(), None)) as auth,
        patch("google.auth.transport.requests.AuthorizedSession") as session,
    ):
        get = session.return_value.__enter__.return_value.get
        response = get.return_value
        response.status_code = 200
        response.json.side_effect = [
            {"nextPageToken": "page2"},
            {"publisherModels": [{"name": "publishers/anthropic/models/opus"}]},
        ]
        assert _vertex_models("anthropic") == ["opus"]
        assert auth.call_args.kwargs["quota_project_id"] == "project"
        assert "/v1beta1/publishers/anthropic/models" in get.call_args.args[0]
        assert get.call_args.kwargs["params"]["pageToken"] == "page2"
        response.status_code = 403
        with pytest.raises(PermissionError):
            _vertex_models("anthropic")
