"""Packing a graph in several parts, part by part (ADR 0041)."""

import math

import networkx as nx
import numpy as np
import pytest
from tests.test_layout_parameters import setup_graph

from app.logic.layout import calculate_layout
from app.logic.layouts import components, force_directed, get_spec
from app.logic.layouts.components import (
    PART_GAP,
    connected_parts,
    layout_by_part,
)


def _split_graph():
    G = nx.disjoint_union_all(
        [nx.barabasi_albert_graph(80, 2, seed=1)]
        + [nx.cycle_graph(6) for _ in range(5)]
        + [nx.path_graph(3) for _ in range(8)]
    )
    G.add_nodes_from(f"iso{i}" for i in range(6))
    return G


def _spring(H):
    return nx.spring_layout(H, seed=42)


def _parts_of(G, pos):
    for nodes in connected_parts(G):
        yield nodes, np.array([pos[n] for n in nodes])


class TestPacking:
    def test_parts_keep_their_clearance(self):
        G = _split_graph()
        pos = layout_by_part(G, _spring)
        parts = list(_parts_of(G, pos))
        # Rounding to the grid can cost up to one cell of the clearance.
        tolerance = 2 * components._CELL
        for i, (_a, xy_a) in enumerate(parts):
            for _b, xy_b in parts[i + 1 :]:
                gaps = np.linalg.norm(xy_a[:, None] - xy_b[None], axis=2)
                assert gaps.min() >= PART_GAP - tolerance

    def test_largest_part_is_in_the_middle(self):
        G = _split_graph()
        pos = layout_by_part(G, _spring)
        centres = [np.linalg.norm(xy.mean(axis=0)) for _n, xy in _parts_of(G, pos)]
        assert centres[0] == pytest.approx(0.0, abs=1e-9)
        assert centres[0] == min(centres)

    def test_parts_are_drawn_at_one_edge_length(self):
        """A part's own layout scale must not decide how large it is drawn."""
        G = nx.disjoint_union(nx.cycle_graph(10), nx.cycle_graph(10))
        scales = iter([1.0, 50.0])

        def lay_out(H):
            factor = next(scales)
            return {n: factor * p for n, p in nx.circular_layout(H).items()}

        pos = layout_by_part(G, lay_out)
        lengths = (
            [math.dist(pos[u], pos[v]) for u, v in G.edges() if u < 10],
            [math.dist(pos[u], pos[v]) for u, v in G.edges() if u >= 10],
        )
        assert np.median(lengths[0]) == pytest.approx(1.0)
        assert np.median(lengths[1]) == pytest.approx(1.0)

    def test_isolates_alone_are_spread_out(self):
        G = nx.empty_graph(30)
        pos = layout_by_part(G, _spring)
        xy = np.array(list(pos.values()))
        gaps = np.linalg.norm(xy[:, None] - xy[None], axis=2)
        np.fill_diagonal(gaps, np.inf)
        assert gaps.min() >= PART_GAP - 2 * components._CELL

    def test_result_does_not_depend_on_set_order(self):
        """Parts are built in the graph's node order, not a set's."""
        G = _split_graph()
        first = layout_by_part(G, _spring)
        again = layout_by_part(nx.relabel_nodes(G, str), _spring)
        for node, point in first.items():
            assert np.allclose(again[str(node)], point)

    def test_directed_graph_is_split_by_weak_connectivity(self):
        D = nx.DiGraph([(0, 1), (2, 1), (3, 4)])
        assert [sorted(p) for p in connected_parts(D)] == [[0, 1, 2], [3, 4]]
        assert set(layout_by_part(D, _spring)) == set(D)


class TestSpring:
    def test_packed_spring_lays_out_every_node(self):
        G = _split_graph()
        params, _notes = get_spec("spring").tuned(G, _profile(G))
        pos = get_spec("spring").compute(G, params)
        assert set(pos) == set(G)
        assert all(np.isfinite(p).all() for p in pos.values())

    def test_starting_positions_turn_packing_off(self):
        G = _split_graph()
        start = nx.circular_layout(G)
        params = {"pack_components": True, "pos": start, "iterations": 5, "seed": 1}
        pos = get_spec("spring").compute(G, dict(params))
        plain = nx.spring_layout(G, pos=start, iterations=5, seed=1)
        assert all(np.allclose(pos[n], plain[n]) for n in G)

    def test_k_is_scaled_to_each_part(self, monkeypatch):
        seen = []
        real = nx.spring_layout

        def spy(H, **kw):
            seen.append((len(H), kw.get("k")))
            return real(H, **kw)

        monkeypatch.setattr(force_directed.nx, "spring_layout", spy)
        G = nx.disjoint_union(nx.cycle_graph(40), nx.cycle_graph(10))
        force_directed.spring(G, {"pack_components": True, "k": 0.1, "seed": 1})
        assert dict(seen) == pytest.approx(
            {40: 0.1 * math.sqrt(50 / 40), 10: 0.1 * math.sqrt(50 / 10)}
        )

    @pytest.mark.parametrize("prefer", ["short", "full"])
    def test_large_part_keeps_the_better_scored_run(self, monkeypatch, prefer):
        """Long strands want a short run, dense parts the full one (ADR 0041)."""
        runs = []
        real = nx.spring_layout

        def spy(H, **kw):
            pos = real(H, **kw)
            runs.append(pos)
            return pos

        class Report:
            def __init__(self, score):
                self.score = score

        def fake_evaluate(pos, edges, sizes):
            is_short = pos is runs[0]
            return Report(0.0 if is_short == (prefer == "short") else 1.0)

        monkeypatch.setattr(force_directed.nx, "spring_layout", spy)
        monkeypatch.setattr(force_directed, "evaluate", fake_evaluate)
        H = nx.cycle_graph(force_directed.SPRING_ENERGY_FROM)
        got = force_directed._spring_part(
            H, {"iterations": 60, "seed": 1}, H.number_of_nodes()
        )
        assert len(runs) == 2
        assert got is runs[0 if prefer == "short" else 1]

    def test_small_part_runs_once(self, monkeypatch):
        calls = []
        real = nx.spring_layout
        monkeypatch.setattr(
            force_directed.nx,
            "spring_layout",
            lambda H, **kw: calls.append(kw) or real(H, **kw),
        )
        force_directed._spring_part(nx.cycle_graph(30), {"iterations": 500}, 30)
        assert len(calls) == 1 and calls[0]["iterations"] == 500


class TestForceAtlas2:
    """ADR 0073."""

    @pytest.fixture
    def solved(self, monkeypatch):
        """Record (size, params) of every part handed to the solver."""
        calls = []
        real = force_directed._solve_forceatlas2

        def spy(part, params):
            calls.append((len(part), params))
            return real(part, params)

        monkeypatch.setattr(force_directed, "_solve_forceatlas2", spy)
        return calls

    def test_outliers_no_longer_shrink_the_largest_part(self):
        G = nx.disjoint_union(
            nx.barabasi_albert_graph(100, 2, seed=1), nx.path_graph(2)
        )
        G.add_nodes_from(["iso1", "iso2"])
        spec = get_spec("forceatlas2")

        def share(**options):
            pos = spec.compute(G, {"max_iter": 200, "seed": 1, **options})
            assert set(pos) == set(G)
            part = np.ptp([pos[n] for n in range(100)], axis=0).max()
            return part / np.ptp(list(pos.values()), axis=0).max()

        assert share(pack_components=True) > 1.5 * share()

    def test_smaller_parts_stop_at_their_own_default(self, solved):
        G = nx.disjoint_union(nx.cycle_graph(40), nx.cycle_graph(10))
        force_directed.forceatlas2(G, {"pack_components": True, "max_iter": 900})
        assert [(n, p["max_iter"]) for n, p in solved] == [(40, 900), (10, 200)]

    def test_per_node_parameters_are_split_by_part(self, solved):
        G = nx.disjoint_union(nx.cycle_graph(6), nx.cycle_graph(4))
        mass = {n: float(n + 1) for n in G}
        params = {"pack_components": True, "max_iter": 5, "node_mass": mass}
        force_directed.forceatlas2(G, params)
        assert [set(p["node_mass"]) for _, p in solved] == [
            set(range(6)),
            set(range(6, 10)),
        ]

    def test_drawn_radii_are_converted_by_the_packed_extent(self, solved):
        G = nx.disjoint_union(nx.cycle_graph(12), nx.cycle_graph(6))
        G.graph[force_directed.RENDERED_RADII] = True
        params = {"pack_components": True, "max_iter": 50, "seed": 1}
        pos = force_directed.forceatlas2(
            G, {**params, "node_size": dict.fromkeys(G, 20.0)}
        )
        assert set(pos) == set(G)
        assert [p["node_size"] is None for _, p in solved] == [True, True, False, False]
        assert all(r > 0 for r in solved[2][1]["node_size"].values())
        # A part is not drawn across the whole canvas, so its radii are larger
        # in its own units than its own extent alone would say.
        first = np.array(list(solved[3][1]["pos"].values()))
        radius = next(iter(solved[3][1]["node_size"].values()))
        assert radius > 20.0 * np.ptp(first, axis=0).max() / 2000.0

    def test_starting_positions_turn_packing_off(self, solved):
        G = _split_graph()
        start = {n: np.array(p) for n, p in nx.circular_layout(G).items()}
        params = {"pack_components": True, "pos": start, "max_iter": 5}
        force_directed.forceatlas2(G, params)
        assert [n for n, _ in solved] == [len(G)]


@pytest.mark.parametrize("name", ["forceatlas2", "spring"])
def test_part_gap_moves_parts_apart(name):
    G = nx.disjoint_union(nx.cycle_graph(8), nx.cycle_graph(8))

    def gap(value):
        params = {"pack_components": True, "part_gap": value, "seed": 1}
        pos = get_spec(name).compute(G, params)
        a, b = (np.array([pos[n] for n in r]) for r in (range(8), range(8, 16)))
        return np.linalg.norm(a[:, None] - b[None], axis=2).min()

    assert gap(0.0) < gap(2.0) < gap(8.0)


class TestThroughCalculateLayout:
    def _split_network(self, db):
        setup_graph(db, n=6)
        from common import models

        db.add(models.Node(network_id=1, node_id="lonely"))
        db.commit()

    def test_packing_is_part_of_the_effective_parameters(self, db):
        self._split_network(db)
        info = calculate_layout(1, "spring", db)
        assert info["parameters"]["pack_components"] is True

    def test_packing_can_be_turned_off(self, db):
        self._split_network(db)
        info = calculate_layout(1, "spring", db, overrides={"pack_components": False})
        assert info["parameters"]["pack_components"] is False
        assert not any("`pack_components`" in n for n in info["tuning_notes"])

    def test_other_layouts_reject_it(self, db):
        self._split_network(db)
        with pytest.raises(ValueError, match="Unsupported parameters"):
            calculate_layout(1, "circular", db, overrides={"pack_components": True})


def _profile(G):
    from app.logic.layouts.profile import profile_graph

    return profile_graph(G)
