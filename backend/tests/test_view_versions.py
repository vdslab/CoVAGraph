"""Recording and restoring the displays a chat showed (ADR 0028)."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from test_parameter_tuning import chat  # noqa: F401

from app.api.v1.endpoints.auth import get_current_user
from app.main import app
from app.services import view_versions
from app.services.llm import local_tools
from app.services.llm.local_tools import LocalToolContext
from common import models

DRAWING = {
    "nodes": [
        {"id": "a", "x": 1, "y": 2, "size": 5, "color": "#111111", "opacity": 1},
        {"id": "b", "x": 3, "y": 4, "size": 9, "color": "#222222", "opacity": 0.2},
    ],
    "links": [{"source": "a", "target": "b"}],
}


def _snapshot(color=None):
    return {
        "network_id": 1,
        "layout_name": "spring",
        "styles": {"node_color": color},
        "positions": {"a": [1, 2]},
        "layout_cache": None,
    }


def test_drew_something_only_for_completed_drawing_calls():
    assert view_versions.drew_something(
        [{"name": "visualization_set_node_color", "status": "completed"}]
    )
    assert view_versions.drew_something(
        [{"name": "view_restore", "status": "completed"}]
    )
    assert not view_versions.drew_something(
        [
            {"name": "layout_spring", "status": "completed"},
            {"name": "visualization_generate", "status": "failed"},
        ]
    )


def test_thumbnail_keeps_largest_nodes_colors_and_dimmed_state(monkeypatch):
    monkeypatch.setattr(view_versions, "THUMBNAIL_NODES", 1)
    thumb = view_versions.thumbnail(DRAWING)
    assert thumb["nodes"] == [[3.0, 4.0, "#222222", 1]]
    assert thumb["edges"] == [] and thumb["total_nodes"] == 2
    assert view_versions.thumbnail(None) is None


@pytest.mark.asyncio
async def test_record_numbers_versions_and_skips_unchanged_displays(db, chat):  # noqa: F811
    chat.visualization_state = DRAWING
    db.commit()
    snapshots = [_snapshot(), _snapshot(), _snapshot({"attribute": "group"})]
    with patch.object(
        view_versions.network_service, "view_snapshot", AsyncMock(side_effect=snapshots)
    ):
        first = await view_versions.record(db, chat.id, "turn")
        same = await view_versions.record(db, chat.id, "turn")
        second = await view_versions.record(db, chat.id, "panel")

    assert first.number == 1 and same is None and second.number == 2
    assert first.thumbnail["total_nodes"] == 2
    listed = view_versions.list_versions(db, chat.id)
    assert [v["number"] for v in listed] == [1, 2]
    assert listed[1]["styles"] == ["node_color"] and listed[1]["made_by"] == (
        "tuning panel applied"
    )


@pytest.mark.asyncio
async def test_record_failure_is_logged_not_raised(db, chat):  # noqa: F811
    failing = AsyncMock(
        side_effect=view_versions.network_service.NetworkPipelineError("x")
    )
    with patch.object(view_versions.network_service, "view_snapshot", failing):
        assert await view_versions.record(db, chat.id, "turn") is None


@pytest.mark.asyncio
async def test_restore_tool_writes_back_draws_and_records_a_new_version(db, chat):  # noqa: F811
    with patch.object(
        view_versions.network_service,
        "view_snapshot",
        AsyncMock(
            side_effect=[_snapshot(), _snapshot({"attribute": "g"}), _snapshot()]
        ),
    ):
        await view_versions.record(db, chat.id, "turn")
        await view_versions.record(db, chat.id, "turn")
        restore = AsyncMock(return_value={"nodes": 1})
        queue = AsyncMock()
        with (
            patch.object(
                view_versions.network_service, "restore_view_snapshot", restore
            ),
            patch.object(
                view_versions.drawing, "fetch", AsyncMock(return_value=DRAWING)
            ),
            patch(
                "app.services.llm.emitters.emit_render_update", AsyncMock()
            ) as emitted,
        ):
            ctx = LocalToolContext(chat_id=chat.id, db=db, turn_state={}, queue=queue)
            result = await local_tools.execute_local_tool(
                "view_restore", {"version": 1}, ctx
            )

    assert result["restored"] == 1 and result["current"] == 3
    restore.assert_awaited_once_with(chat.network_id, _snapshot())
    emitted.assert_awaited_once()
    newest = view_versions.latest(db, chat.id)
    assert newest.source == "restore" and newest.restored_from == 1
    assert db.get(models.Chat, chat.id).visualization_state == DRAWING
    missing = await local_tools.execute_local_tool("view_restore", {"version": 9}, ctx)
    assert "does not exist" in missing["error"]


WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"\x00" * 8
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8


def _version(db, chat, number):  # noqa: F811
    version = models.ViewVersion(
        chat_id=chat.id,
        network_id=chat.network_id,
        number=number,
        source="turn",
        snapshot=_snapshot(),
        content_hash=str(number),
    )
    db.add(version)
    db.commit()
    return version


def test_save_image_stores_a_picture_of_the_latest_version_once(db, chat):  # noqa: F811
    _version(db, chat, 1)
    _version(db, chat, 2)
    # A newer version was recorded while the picture was on its way: dropped.
    older = view_versions.save_image(db, chat.id, 1, WEBP, "image/webp")
    db.refresh(older)
    assert older.number == 1
    assert older.image is None and older.image_type is None

    saved = view_versions.save_image(db, chat.id, 2, WEBP, "image/webp")
    assert saved.image == WEBP and saved.image_type == "image/webp"
    assert view_versions.describe(db, saved)["has_image"] is True

    # A reloaded page captures the same display again: accepted, first kept.
    again = view_versions.save_image(db, chat.id, 2, PNG, "image/png")
    assert again.image == WEBP and again.image_type == "image/webp"


@pytest.mark.parametrize(
    "data, content_type, status",
    [
        (WEBP, "image/gif", 415),
        (b"", "image/png", 413),
        (PNG, "image/webp", 422),
        (WEBP, "image/webp", 404),
    ],
)
def test_save_image_rejects_what_it_cannot_store(db, chat, data, content_type, status):  # noqa: F811
    if status != 404:
        _version(db, chat, 1)
    with pytest.raises(view_versions.ImageError) as error:
        view_versions.save_image(db, chat.id, 1, data, content_type)
    assert error.value.status == status


@pytest.mark.asyncio
async def test_put_image_answers_whether_the_version_has_a_picture(
    async_client,
    db,
    chat,  # noqa: F811
):
    user = db.get(models.User, chat.user_id)
    app.dependency_overrides[get_current_user] = lambda: user
    _version(db, chat, 1)
    _version(db, chat, 2)

    async def put(number):
        return await async_client.put(
            f"/chat/{chat.id}/view-versions/{number}/image",
            content=WEBP,
            headers={"Content-Type": "image/webp"},
        )

    overtaken = await put(1)
    assert (overtaken.status_code, overtaken.json()) == (200, {"has_image": False})
    stored = await put(2)
    assert (stored.status_code, stored.json()) == (200, {"has_image": True})
    missing = await put(3)
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_restore_takes_the_tuning_values_back_and_tells_the_agent(db, chat):  # noqa: F811
    """9 groups, then 6, back to 9: "a bit finer" must start from the 9."""
    from app.services.llm import tuning

    louvain = "analysis_louvain_communities"
    param = f"{louvain}.resolution"
    row = models.ParameterTuning(
        id="t1",
        chat_id=chat.id,
        network_id=chat.network_id,
        specification={"question": "", "fields": [{"id": param, "kind": "number"}]},
        steps=[{"tool": louvain, "arguments": {"resolution": 1.0}}],
        values={param: 1.0},
        initial_values={param: 1.0},
        suggested_values={param: 1.0},
        history=[],
    )
    db.add(row)
    first = _version(db, chat, 1)
    first.created_at = first.created_at - timedelta(minutes=10)
    db.commit()
    start = first.created_at

    def change(before, after, minutes):
        row.history = [
            *row.history,
            {
                "changes": [{"param": param, "before": before, "after": after}],
                "source": "agent",
                "summary": "",
                "at": (start + timedelta(minutes=minutes)).isoformat(),
            },
        ]
        row.values = {param: after}
        row.steps = [{"tool": louvain, "arguments": {"resolution": after}}]
        db.commit()

    change(1.0, 0.6, 1)
    change(0.6, 0.4, 2)
    restored = {
        **_snapshot({"attribute": "louvain_community"}),
        "attributes": {
            "node": {
                "louvain_community": {
                    "values": {},
                    "cache": {"computation_params": {"resolution": 1.0}},
                }
            }
        },
    }
    with (
        patch.object(
            view_versions.network_service, "restore_view_snapshot", AsyncMock()
        ),
        patch.object(view_versions.drawing, "fetch", AsyncMock(return_value=DRAWING)),
        patch.object(
            view_versions.network_service,
            "view_snapshot",
            AsyncMock(return_value=restored),
        ),
    ):
        await view_versions.restore(db, chat.id, 1)

    db.refresh(row)
    assert row.values == {param: 1.0}
    assert row.steps[0]["arguments"] == {"resolution": 1.0}
    assert row.history[-1]["source"] == "restore"
    assert row.history[-1]["changes"] == [{"param": param, "before": 0.4, "after": 1.0}]
    # Going forward again undoes the restore itself.
    assert tuning.rewind(db, chat.id, chat.network_id, start + timedelta(minutes=2))

    block = view_versions.restored_block(db, chat.id, chat.network_id)
    assert "display v1" in block and '"resolution": 1.0' in block
    view_versions.latest(db, chat.id).message_id = _message(db, chat).id
    db.commit()
    assert view_versions.restored_block(db, chat.id, chat.network_id) is None


def _message(db, chat):  # noqa: F811
    message = models.ChatMessage(chat_id=chat.id, role="model", content="x")
    db.add(message)
    db.commit()
    return message
