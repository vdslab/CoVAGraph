import xml.etree.ElementTree as ET
from unittest.mock import AsyncMock, patch

import pytest

from app.api.v1.endpoints.auth import get_current_user
from app.main import app
from app.services import sample_networks
from common import models

GRAPHML_NS = {"g": "http://graphml.graphdrawing.org/xmlns"}


def _create_chat(db):
    user = models.User(username="sample-user", hashed_password="not-used")
    network = models.Network(name="New Chat Network")
    db.add_all([user, network])
    db.flush()
    chat = models.Chat(name="New Chat", user_id=user.id, network_id=network.id)
    db.add(chat)
    db.commit()
    db.refresh(chat)
    app.dependency_overrides[get_current_user] = lambda: user
    return user, chat


def test_bundled_graphml_matches_catalog_metadata():
    for sample in sample_networks.SAMPLE_NETWORKS:
        graphml = sample_networks.load_graphml(sample)
        root = ET.fromstring(graphml)

        assert len(root.findall(".//g:node", GRAPHML_NS)) == sample.node_count
        assert len(root.findall(".//g:edge", GRAPHML_NS)) == sample.edge_count

        graph = root.find("g:graph", GRAPHML_NS)
        description = graph.findtext("g:desc", namespaces=GRAPHML_NS)
        assert description and sample.source_url in description
        for key in root.findall("g:key", GRAPHML_NS):
            assert key.findtext("g:desc", namespaces=GRAPHML_NS)


@pytest.mark.asyncio
async def test_list_samples_returns_public_catalog(async_client, db):
    _create_chat(db)

    response = await async_client.get("/chat/samples")

    assert response.status_code == 200
    samples = response.json()
    assert [sample["id"] for sample in samples] == [
        "syllabus-info-sci",
        "syllabus-bachelor-science",
        "syllabus-master-division",
        "karate-club",
        "les-miserables",
        "florentine-families",
        "davis-southern-women",
        "syllabus-info-sci-full",
        "syllabus-bachelor-science-full",
        "syllabus-master-division-full",
    ]
    assert [s["group"] for s in samples[:3]] == ["experiment"] * 3
    assert {s["group"] for s in samples[3:]} == {"more"}
    assert all(
        "asset_filename" not in s and "layout_filename" not in s for s in samples
    )


def test_science_samples_have_same_courses_in_six_departments():
    courses = []
    for key in ("syllabus-bachelor-science", "syllabus-bachelor-science-full"):
        sample = next(s for s in sample_networks.SAMPLE_NETWORKS if s.id == key)
        root = ET.fromstring(sample_networks.load_graphml(sample))
        groups = {
            node.get("id"): node.findtext(
                "g:data[@key='開講学科']", namespaces=GRAPHML_NS
            )
            for node in root.findall(".//g:node", GRAPHML_NS)
        }
        assert set(groups.values()) == {
            "地球科学科",
            "数学科",
            "情報科学科",
            "物理学科",
            "生命科学科",
            "化学科",
        }
        assert groups["98265"] == "生命科学科"
        courses.append(groups)
    assert courses[0] == courses[1]


def test_saved_layouts_cover_every_node_of_their_sample():
    """A position whose node id is not in the GraphML is skipped on restore,
    so a regenerated sample with a stale layout would load half-drawn."""
    with_layout = [s for s in sample_networks.SAMPLE_NETWORKS if s.layout_filename]
    assert {s.group for s in with_layout} == {"experiment"}
    for sample in with_layout:
        root = ET.fromstring(sample_networks.load_graphml(sample))
        node_ids = {n.get("id") for n in root.findall(".//g:node", GRAPHML_NS)}
        layout = sample_networks.load_saved_layout(sample)
        assert set(layout["positions"]) == node_ids
        assert layout["layout_name"]
        assert "layout_cache" not in layout


@pytest.mark.asyncio
async def test_select_sample_uses_the_upload_pipeline(async_client, db):
    _, chat = _create_chat(db)

    with patch(
        "app.services.upload_service.handle_upload_background",
        new_callable=AsyncMock,
    ) as handle_upload:
        response = await async_client.post(f"/chat/{chat.id}/samples/karate-club")

    assert response.status_code == 202
    graphml = sample_networks.load_graphml(sample_networks.get_sample("karate-club"))
    handle_upload.assert_awaited_once_with(
        chat.id,
        chat.network_id,
        graphml,
        "Zachary's Karate Club.graphml",
        saved_layout=None,
    )


@pytest.mark.asyncio
async def test_select_experiment_sample_passes_its_saved_layout(async_client, db):
    _, chat = _create_chat(db)

    with patch(
        "app.services.upload_service.handle_upload_background",
        new_callable=AsyncMock,
    ) as handle_upload:
        response = await async_client.post(f"/chat/{chat.id}/samples/syllabus-info-sci")

    assert response.status_code == 202
    sample = sample_networks.get_sample("syllabus-info-sci")
    saved_layout = handle_upload.await_args.kwargs["saved_layout"]
    assert saved_layout == sample_networks.load_saved_layout(sample)


@pytest.mark.asyncio
async def test_select_unknown_sample_returns_not_found(async_client, db):
    _, chat = _create_chat(db)

    response = await async_client.post(f"/chat/{chat.id}/samples/not-a-sample")

    assert response.status_code == 404
    assert response.json()["detail"] == "Sample network not found"
