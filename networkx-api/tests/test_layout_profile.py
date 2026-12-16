"""Graph profiles, profile-driven tuning and knob declarations (ADR 0017)."""

import networkx as nx
import pytest
from tests.test_layout_parameters import setup_graph

from app.logic.layout import calculate_layout, format_layout_result
from app.logic.layouts import SPECS, get_spec
from app.logic.layouts.base import Knob
from app.logic.layouts.profile import (
    profile_graph,
    recommend_layouts,
    unsuitable_layouts,
)


def _fragmented():
    G = nx.disjoint_union_all([nx.path_graph(5) for _ in range(8)])
    G.add_nodes_from(["iso1", "iso2"])
    return G


class TestProfile:
    def test_counts_components_and_isolates(self):
        p = profile_graph(_fragmented())
        assert p.components == 10
        assert p.isolates == 2
        assert p.fragmented
        assert p.is_forest

    def test_weighted_strength(self):
        G = nx.path_graph(3)
        nx.set_edge_attributes(G, {(0, 1): 1.0, (1, 2): 3.0}, "w")
        p = profile_graph(G, "w")
        assert p.weighted and p.weight_ratio == 3.0
        assert p.avg_strength == pytest.approx(8 / 3)
        assert profile_graph(G).weighted is False

    def test_structure_flags(self):
        p = profile_graph(nx.complete_graph(5))
        assert p.is_planar is False and p.is_bipartite is False
        assert profile_graph(nx.cycle_graph(6)).is_bipartite is True


class TestRecommendations:
    def test_tree_suggests_bfs_first(self):
        recs = recommend_layouts(profile_graph(nx.balanced_tree(2, 4)))
        assert recs[0]["layout"] == "bfs"

    def test_planar_graph_offers_planar(self):
        names = [
            r["layout"]
            for r in recommend_layouts(profile_graph(nx.grid_2d_graph(4, 4)))
        ]
        assert "planar" in names

    def test_spring_comes_first_where_forceatlas2_is_cut_short(self):
        """A 3383-node backbone drew as an even disc under 50 FA2 iterations."""
        small = recommend_layouts(profile_graph(nx.cycle_graph(50)))
        assert small[0]["layout"] == "forceatlas2"
        big = recommend_layouts(profile_graph(nx.cycle_graph(2500)))
        assert [r["layout"] for r in big[:2]] == ["spring", "forceatlas2"]
        assert "stop early" in big[0]["reason"]

    def test_large_or_split_graph_rules_out_kamada_kawai(self):
        big = profile_graph(nx.barabasi_albert_graph(400, 2, seed=0))
        assert "kamada_kawai" not in [r["layout"] for r in recommend_layouts(big)]
        assert "kamada_kawai" in [r["layout"] for r in unsuitable_layouts(big)]
        split = profile_graph(_fragmented())
        assert "kamada_kawai" in [r["layout"] for r in unsuitable_layouts(split)]


class TestTuning:
    def test_fragmented_graph_packs_forceatlas2_by_part(self):
        """ADR 0073: packing replaces raised gravity."""
        params, notes = get_spec("forceatlas2").tuned(
            _fragmented(), profile_graph(_fragmented())
        )
        assert params["pack_components"] is True and params["gravity"] == 1.0
        assert any("`pack_components`" in n for n in notes)

    def test_connected_graph_keeps_plain_defaults(self):
        G = nx.karate_club_graph()
        params, notes = get_spec("forceatlas2").tuned(G, profile_graph(G))
        assert params["gravity"] == 1.0 and notes == []

    def test_forceatlas2_iterations_follow_the_size_rule_on_small_graphs(self):
        from app.logic.layouts.force_directed import fa2_iterations

        assert fa2_iterations(34) == (200, False)
        assert fa2_iterations(500) == (500, False)

    def test_forceatlas2_iterations_shrink_to_the_budget_on_large_graphs(self):
        """2000 iterations on 3393 nodes took about twenty minutes (ADR 0033)."""
        from app.logic.layouts.force_directed import (
            _FA2_ITERATION_BUDGET,
            _FA2_MIN_ITER,
            fa2_budget_floor_nodes,
            fa2_iterations,
        )

        iters, budgeted = fa2_iterations(1500)
        assert budgeted and iters < 1500
        assert iters * 1500 * 1500 <= _FA2_ITERATION_BUDGET
        assert fa2_iterations(20_000) == (_FA2_MIN_ITER, True)

        floor = fa2_budget_floor_nodes()
        assert (floor - 1) ** 2 * _FA2_MIN_ITER <= _FA2_ITERATION_BUDGET
        assert floor**2 * _FA2_MIN_ITER > _FA2_ITERATION_BUDGET

    def test_forceatlas2_settles_until_the_budget_leaves_too_few_iterations(self):
        """A 1144-node graph drew alike under both; 2378 nodes did not (ADR 0047)."""
        from app.logic.layouts.force_directed import fa2_settles

        assert fa2_settles(50) and fa2_settles(1144)
        assert not fa2_settles(2378) and not fa2_settles(3383)

    def test_initial_layout_is_spring_where_forceatlas2_would_not_settle(self):
        from app.logic.layout import initial_layout_name

        assert initial_layout_name(1144) == "forceatlas2"
        assert initial_layout_name(3383) == "spring"

    def test_unsettled_forceatlas2_points_to_spring(self):
        G = nx.barabasi_albert_graph(2500, 2, seed=0)
        _params, notes = get_spec("forceatlas2").tuned(G, profile_graph(G))
        assert any("`layout_spring`" in n for n in notes)

    def test_budgeted_iterations_are_explained(self):
        G = nx.barabasi_albert_graph(1500, 2, seed=0)
        params, notes = get_spec("forceatlas2").tuned(G, profile_graph(G))
        assert params["max_iter"] < 1500
        assert any("`max_iter`" in n for n in notes)

    def test_fragmented_graph_packs_spring_by_part(self):
        """ADR 0041: packing replaces the energy method with gravity."""
        params, notes = get_spec("spring").tuned(
            _fragmented(), profile_graph(_fragmented())
        )
        assert params["pack_components"] is True
        assert "method" not in params and "gravity" not in params
        assert any("`pack_components`" in n for n in notes)

    def test_connected_graph_is_not_packed(self):
        G = nx.karate_club_graph()
        params, _notes = get_spec("spring").tuned(G, profile_graph(G))
        assert "pack_components" not in params

    def test_packed_iterations_follow_the_largest_part(self):
        """Each part is solved alone, so the largest part is the work."""
        from app.logic.layouts.force_directed import _SPRING_PART_ITERATION_BUDGET

        G = nx.disjoint_union(
            nx.barabasi_albert_graph(1500, 2, seed=0), nx.path_graph(5)
        )
        params, notes = get_spec("spring").tuned(G, profile_graph(G))
        assert params["iterations"] * 1500 * 1500 <= _SPRING_PART_ITERATION_BUDGET
        assert any("largest part has 1500 nodes" in n for n in notes)
        assert any("upper bound" in n for n in notes)

    def test_notes_reach_the_tool_message(self, db):
        setup_graph(db, n=6)
        from common import models

        db.add(models.Node(network_id=1, node_id="lonely"))
        db.commit()
        info = calculate_layout(1, "forceatlas2", db)
        assert "Auto-tuned:" in format_layout_result(info, "done.")

    def test_notes_are_dropped_for_overridden_parameters(self, db):
        setup_graph(db, n=6)
        from common import models

        db.add(models.Node(network_id=1, node_id="lonely"))
        db.commit()
        overrides = {"pack_components": False}
        info = calculate_layout(1, "forceatlas2", db, overrides=overrides)
        assert info["tuning_notes"] == []

    def test_tree_gets_few_spring_iterations(self):
        G = nx.random_labeled_tree(100, seed=1)
        params, notes = get_spec("spring").tuned(G, profile_graph(G))
        assert (
            params["iterations"]
            < get_spec("spring").tuned(
                nx.karate_club_graph(), profile_graph(nx.karate_club_graph())
            )[0]["iterations"]
        )
        assert any("`iterations`" in n for n in notes)


class TestKnobs:
    @pytest.mark.parametrize("name", ["forceatlas2", "spring", "arf"])
    def test_force_layouts_are_tunable(self, name):
        assert SPECS[name].knobs

    def test_every_knob_is_an_accepted_parameter(self):
        for spec in SPECS.values():
            for knob in spec.knobs:
                assert knob.param in spec.params
                for required in knob.requires:
                    assert required in spec.params

    def test_knobs_name_real_issue_labels(self):
        from app.logic.layout_quality import THRESHOLDS

        for spec in SPECS.values():
            for knob in spec.knobs:
                assert set(knob.fixes) <= set(THRESHOLDS), (spec.name, knob.param)

    def test_register_rejects_a_knob_it_does_not_accept(self):
        from app.logic.layouts.base import register

        with pytest.raises(ValueError, match="does not accept"):
            register("bogus", params={"a"}, knobs=(Knob("b"),))(lambda G, p: {})

    def test_relative_range_scales_with_the_tuned_value(self):
        knob = Knob("k", 0.25, 4.0, relative=True)
        assert knob.bounds(0.2) == pytest.approx((0.05, 0.8))
        assert knob.describe(0.2)["range"] == [0.05, 0.8]
