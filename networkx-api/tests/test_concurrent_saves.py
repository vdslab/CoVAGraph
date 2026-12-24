"""Two saves of the same attribute at once, against a real Postgres.

A save deletes the attribute's values and inserts new ones. Without a lock the
second save failed on the rows (or the definition) the first had just written:
two of four simultaneous layouts of one network ended in an IntegrityError.

SQLite has no such lock, so this runs only with TEST_POSTGRES_URL set to a
disposable database (QUICKSTART.md).
"""

import os
import threading

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.logic.attributes import (
    bulk_save_node_attributes,
    get_cached_attribute,
    load_node_attribute_values,
    update_attribute_cache_metadata,
)
from app.logic.centrality import calculate_centrality
from app.logic.layout import calculate_layout
from common import models
from common.models import Base

POSTGRES_URL = os.getenv("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(
    not POSTGRES_URL, reason="needs TEST_POSTGRES_URL (the lock needs Postgres)"
)

NODES = 12


@pytest.fixture
def sessions():
    database = make_url(POSTGRES_URL).database or ""
    if not (database.endswith("_test") or database.startswith("test_")):
        pytest.fail(
            "TEST_POSTGRES_URL must name a disposable *_test or test_* database"
        )
    engine = create_engine(POSTGRES_URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False)
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def network(sessions):
    """(network id, database ids of its nodes): a ring."""
    with sessions() as db:
        row = models.Network(name="ring")
        db.add(row)
        db.flush()
        nodes = [models.Node(network_id=row.id, node_id=f"n{i}") for i in range(NODES)]
        db.add_all(nodes)
        db.flush()
        db.add_all(
            models.Edge(
                network_id=row.id,
                edge_id=f"e{i}",
                source_node_id=node.id,
                target_node_id=nodes[(i + 1) % NODES].id,
            )
            for i, node in enumerate(nodes)
        )
        db.commit()
        return row.id, [node.id for node in nodes]


def _save(db, network, value, commit=True):
    network_id, node_ids = network
    bulk_save_node_attributes(
        network_id, "score", "float", dict.fromkeys(node_ids, value), db, commit=False
    )
    update_attribute_cache_metadata(
        network_id,
        "score",
        models.NodeAttribute,
        db,
        graph_state_hash="h",
        computation_params={"value": value},
        commit=commit,
    )


def _state(sessions, network_id, name="score"):
    with sessions() as db:
        stamp = get_cached_attribute(network_id, name, models.NodeAttribute, db)
        values = load_node_attribute_values(network_id, name, db)
        return set(values.values()), len(values), stamp.computation_params


def _run_together(count, work):
    """Run `work(i)` in `count` threads released at once; return the errors."""
    start, errors = threading.Barrier(count), []

    def run(i):
        start.wait(10)
        try:
            work(i)
        except Exception as error:  # noqa: BLE001 - reported by the assertion
            errors.append(repr(error)[:300])

    threads = [
        threading.Thread(target=run, args=(i,), daemon=True) for i in range(count)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not any(thread.is_alive() for thread in threads), "a save never finished"
    return errors


@pytest.mark.parametrize("existing", [False, True], ids=["new", "existing"])
def test_a_save_waits_for_the_one_in_progress(sessions, network, existing):
    network_id, _ = network
    if existing:
        with sessions() as db:
            _save(db, network, 2.0)

    errors = []

    def second_save():
        with sessions() as db:
            # Read before the first save commits, as a layout's cache check does.
            get_cached_attribute(network_id, "score", models.NodeAttribute, db)
            loaded.set()
            try:
                _save(db, network, 2.0)
            except Exception as error:  # noqa: BLE001 - reported below
                errors.append(repr(error)[:300])

    loaded = threading.Event()
    second = threading.Thread(target=second_save, daemon=True)
    with sessions() as first:
        _save(first, network, 1.0, commit=False)
        second.start()
        assert loaded.wait(10)
        second.join(0.5)
        assert second.is_alive(), "the second save did not wait"
        first.commit()
        second.join(10)

    assert not second.is_alive()
    assert errors == []
    # The later save wins whole: its values, and the stamp that describes them.
    assert _state(sessions, network_id) == ({2.0}, NODES, {"value": 2.0})


def test_simultaneous_layouts_of_one_network_all_succeed(sessions, network):
    network_id, _ = network

    def layout(i):
        with sessions() as db:
            calculate_layout(network_id, "spring", db, {"seed": i})

    assert _run_together(6, layout) == []
    _, x_count, x_stamp = _state(sessions, network_id, "spring_x")
    _, y_count, y_stamp = _state(sessions, network_id, "spring_y")
    assert x_count == y_count == NODES
    assert x_stamp["seed"] == y_stamp["seed"]


def test_centrality_values_match_their_stamp(sessions, network):
    """Values and stamp are one commit, so two runs cannot mix them."""
    network_id, _ = network

    def centrality(i):
        with sessions() as db:
            calculate_centrality(
                network_id, "degree", db, force=True, normalized=i % 2 == 0
            )

    assert _run_together(6, centrality) == []
    values, count, stamp = _state(sessions, network_id, "degree_centrality")
    assert count == NODES
    # Every node of a ring has two neighbours.
    expected = 2 / (NODES - 1) if stamp["normalized"] else 2.0
    assert sorted(values) == pytest.approx([expected])
