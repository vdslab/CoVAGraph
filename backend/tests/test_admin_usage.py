"""What administrators see of spending: periods, users and tags (ADR 0093)."""

from datetime import datetime, timezone

import pytest

from app.api.v1.endpoints.auth import get_current_user
from app.main import app
from common import models


def _at(day, hour=0):
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc)


@pytest.fixture
def spending(db, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAMES", "boss")
    boss = models.User(username="boss", hashed_password="x")
    ann = models.User(username="ann", hashed_password="x")
    db.add_all([boss, ann])
    db.flush()
    for user_id, when, cost in (
        (ann.id, _at(1), 1.0),
        (ann.id, _at(10, 16), 2.0),  # the 11th in Tokyo
        (boss.id, _at(12), 4.0),
        (None, _at(20), None),  # deleted account, unpriced model
    ):
        db.add(
            models.LlmUsage(
                user_id=user_id,
                provider="google",
                model="m",
                input_tokens=100,
                output_tokens=10,
                estimated_cost_usd=cost,
                created_at=when,
            )
        )
    db.commit()
    app.dependency_overrides[get_current_user] = lambda: boss
    yield boss, ann
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_period_is_split_by_user_and_local_day(async_client, spending):
    _, ann = spending
    params = {
        "since": "2026-12-10T00:00:00Z",
        "until": "2026-12-20T00:00:00Z",
        "tz": "Asia/Tokyo",
    }
    report = (await async_client.get("/admin/usage", params=params)).json()
    assert report["totals"]["estimated_cost_usd"] == 6.0
    assert [(u["username"], u["input_tokens"]) for u in report["by_user"]] == [
        ("boss", 100),
        ("ann", 100),
    ]
    assert [day["date"] for day in report["by_day"]] == ["2026-12-11", "2026-12-12"]

    params["user_id"] = ann.id
    report = (await async_client.get("/admin/usage", params=params)).json()
    assert report["totals"]["estimated_cost_usd"] == 2.0


@pytest.mark.asyncio
async def test_unpriced_and_deleted_accounts_stay_visible(async_client, spending):
    report = (await async_client.get("/admin/usage")).json()
    assert report["totals"]["estimated_cost_usd"] == 7.0
    assert report["totals"]["unpriced_count"] == 1
    assert report["by_user"][-1]["username"] is None


@pytest.mark.asyncio
async def test_tags_split_spending_at_their_start(async_client, spending):
    _, ann = spending
    url = "/admin/usage/tags"
    main = {"name": "Main study", "starts_at": "2026-12-12T09:00:00+09:00"}
    pilot = {"name": " Pilot ", "starts_at": "2026-12-05T00:00:00Z"}
    main_id = (await async_client.post(url, json=main)).json()["id"]
    assert (await async_client.post(url, json=pilot)).status_code == 201

    async def tags(**params):
        report = (await async_client.get("/admin/usage", params=params)).json()
        return [
            (
                tag["name"],
                tag["section"]["estimated_cost_usd"],
                tag["to_date"]["estimated_cost_usd"],
            )
            for tag in report["tags"]
        ]

    # Usage at the very moment a tag starts belongs to that tag.
    assert await tags() == [("Pilot", 2.0, 6.0), ("Main study", 4.0, 4.0)]
    assert await tags(user_id=ann.id) == [("Pilot", 2.0, 2.0), ("Main study", 0, 0)]

    moved = dict(main, starts_at="2026-12-13T00:00:00Z")
    assert (await async_client.put(f"{url}/{main_id}", json=moved)).status_code == 200
    assert await tags() == [("Pilot", 6.0, 6.0), ("Main study", 0, 0)]

    assert (await async_client.delete(f"{url}/{main_id}")).status_code == 204
    assert await tags() == [("Pilot", 6.0, 6.0)]
    assert (await async_client.delete(f"{url}/{main_id}")).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"name": " ", "starts_at": "2026-12-05T00:00:00Z"},
        {"name": "No zone", "starts_at": "2026-12-05T00:00:00"},
    ],
)
async def test_incomplete_tags_are_refused(async_client, spending, body):
    assert (await async_client.post("/admin/usage/tags", json=body)).status_code == 422


@pytest.mark.asyncio
async def test_participants_cannot_change_tags(async_client, spending):
    _, ann = spending
    app.dependency_overrides[get_current_user] = lambda: ann
    body = {"name": "x", "starts_at": "2026-12-05T00:00:00Z"}
    assert (await async_client.post("/admin/usage/tags", json=body)).status_code == 403
    assert (await async_client.put("/admin/usage/tags/1", json=body)).status_code == 403
    assert (await async_client.delete("/admin/usage/tags/1")).status_code == 403


@pytest.mark.asyncio
async def test_one_users_page(async_client, db, spending):
    boss, ann = spending
    for name, owner in (("Hers", ann), ("Other", boss)):
        network = models.Network(name=name)
        db.add(network)
        db.flush()
        db.add(models.Chat(name=name, user_id=owner.id, network_id=network.id))
    db.flush()
    chat = db.query(models.Chat).filter_by(name="Hers").one()
    db.query(models.LlmUsage).filter_by(user_id=ann.id).update({"chat_id": chat.id})
    db.commit()
    report = (await async_client.get("/admin/usage")).json()
    (row,) = report["by_chat"]
    assert (row["chat_name"], row["username"]) == ("Hers", "ann")
    assert row["estimated_cost_usd"] == 3.0 and row["input_tokens"] == 200
    user = (await async_client.get(f"/admin/users/{ann.id}")).json()
    assert user["username"] == "ann" and user["chat_count"] == 1
    chats = (await async_client.get("/admin/chats", params={"user_id": ann.id})).json()
    assert [chat["name"] for chat in chats] == ["Hers"]
    assert (await async_client.get("/admin/users/99999")).status_code == 404


@pytest.mark.asyncio
async def test_admin_sets_a_users_default_model(
    async_client, db, spending, monkeypatch
):
    from app.services import user_settings

    _, ann = spending
    catalog = [{"id": "google", "models": [{"id": "gemini-helium"}]}]
    monkeypatch.setattr(
        user_settings, "get_available_provider_catalog", lambda *_: catalog
    )
    url = f"/admin/users/{ann.id}"
    chosen = {"default_provider": "google", "default_model": "gemini-helium"}
    row = (await async_client.patch(url, json=chosen)).json()
    assert row["default_model"] == "gemini-helium" and row["language"] == "ja"

    # A language change leaves the model alone.
    row = (await async_client.patch(url, json={"language": "en"})).json()
    assert row["default_model"] == "gemini-helium" and row["language"] == "en"

    refused = dict(chosen, default_model="not-offered")
    assert (await async_client.patch(url, json=refused)).status_code == 422
    server = {"default_provider": None, "default_model": None}
    assert (await async_client.patch(url, json=server)).json()["default_model"] is None
