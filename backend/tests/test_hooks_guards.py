"""Tests for the safety guards, normalizers, and intent detection.

These cover the behaviour that used to live only as prose in the system prompt.
The point of moving it into hooks is that a model cannot skip it, so the tests
assert on refusal, not on advice.
"""

import pytest

from app.services.llm import markup
from app.services.llm.hooks.builtin import guards, intent, normalize
from app.services.llm.hooks.types import HookContext, HookEvent, new_turn_state
from app.services.llm.providers.types import ToolDefinition
from app.services.llm.tool_catalog import ToolCatalog


class FakeDB:
    """Minimal stand-in for the read-only lookups `dbinfo` performs.

    The guards only ever read attribute names and node/edge counts, so the tests
    inject those directly through `turn_state` memo keys rather than building a
    SQLAlchemy session.
    """


def ctx(
    tool_name,
    args=None,
    *,
    node_attrs=None,
    edge_attrs=None,
    size=None,
    network_id=7,
    turn_state=None,
    event=HookEvent.PRE_TOOL,
    **kw,
):
    state = turn_state if turn_state is not None else new_turn_state(10)
    state["network_id"] = network_id
    if node_attrs is not None:
        state[f"_attrs_node_{network_id}"] = node_attrs
    if edge_attrs is not None:
        state[f"_attrs_edge_{network_id}"] = edge_attrs
    if size is not None:
        state[f"_size_{network_id}"] = size
    return HookContext(
        event=event,
        chat_id=1,
        network_id=network_id,
        turn_state=state,
        db=FakeDB(),
        tool_name=tool_name,
        args=dict(args or {}),
        **kw,
    )


# --------------------------------------------------------------------------
# normalize_network_id
# --------------------------------------------------------------------------


class TestNormalizeNetworkId:
    def test_injects_missing_network_id(self):
        c = ctx("layout_spring", {})
        decision = normalize.normalize_network_id(c)
        assert decision.action == "modify"
        assert decision.args["network_id"] == 7

    def test_leaves_explicit_network_id_alone(self):
        c = ctx("layout_spring", {"network_id": 99})
        assert normalize.normalize_network_id(c) is None

    def test_injection_is_silent(self):
        """Plumbing, not a correction — reporting it on every call is noise."""
        assert normalize.normalize_network_id(ctx("layout_spring", {})).reason is None

    def test_no_op_without_a_network(self):
        c = ctx("layout_spring", {}, network_id=0)
        c.turn_state["network_id"] = None
        c.network_id = 0
        assert normalize.normalize_network_id(c) is None


# --------------------------------------------------------------------------
# normalize_attribute_case
# --------------------------------------------------------------------------


class TestNormalizeAttributeCase:
    def test_corrects_case_only_difference(self):
        c = ctx(
            "visualization_set_node_color",
            {"attribute": "Club"},
            node_attrs=["club", "degree_centrality"],
        )
        decision = normalize.normalize_attribute_case(c)
        assert decision.action == "modify"
        assert decision.args["attribute"] == "club"
        assert "club" in decision.reason

    def test_exact_match_is_untouched(self):
        c = ctx(
            "visualization_set_node_color",
            {"attribute": "club"},
            node_attrs=["club"],
        )
        assert normalize.normalize_attribute_case(c) is None

    def test_does_not_guess_at_a_different_word(self):
        """'Nationality' -> 'citizenship' is not a correction anyone can infer."""
        c = ctx(
            "visualization_set_node_color",
            {"attribute": "Nationality"},
            node_attrs=["citizenship"],
        )
        assert normalize.normalize_attribute_case(c) is None

    def test_ambiguous_case_match_is_left_for_the_guard(self):
        c = ctx(
            "visualization_set_node_color",
            {"attribute": "type"},
            node_attrs=["Type", "TYPE"],
        )
        assert normalize.normalize_attribute_case(c) is None

    def test_edge_tools_check_edge_attributes(self):
        c = ctx(
            "visualization_set_edge_color",
            {"attribute": "Weight"},
            node_attrs=["club"],
            edge_attrs=["weight"],
        )
        decision = normalize.normalize_attribute_case(c)
        assert decision.args["attribute"] == "weight"

    def test_tools_without_an_attribute_argument_are_ignored(self):
        c = ctx("layout_spring", {"k": 1.0}, node_attrs=["club"])
        assert normalize.normalize_attribute_case(c) is None

    def test_no_known_attributes_means_no_opinion(self):
        """Missing information is not evidence the attribute is wrong."""
        c = ctx("visualization_set_node_color", {"attribute": "club"}, node_attrs=[])
        assert normalize.normalize_attribute_case(c) is None


# --------------------------------------------------------------------------
# normalize_numeric_params
# --------------------------------------------------------------------------


class TestNormalizeNumericParams:
    @pytest.mark.parametrize(
        "tool,args",
        [
            ("layout_spring", {"iterations": -5}),
            ("analysis_pagerank", {"damping_factor": 1.5}),
            ("layout_forceatlas2", {"max_iter": 10**9}),
            ("analysis_betweenness_centrality", {"k": 0.5}),
            ("analysis_louvain_communities", {"threshold": 0}),
        ],
    )
    def test_scientific_values_are_validated_by_the_tool_not_rewritten(
        self, tool, args
    ):
        assert normalize.normalize_numeric_params(ctx(tool, args)) is None

    def test_presentation_values_still_clamp(self):
        decision = normalize.normalize_numeric_params(
            ctx("visualization_set_node_size", {"min_size": -5})
        )
        assert decision.args["min_size"] == 0

    def test_booleans_are_not_treated_as_numbers(self):
        assert (
            normalize.normalize_numeric_params(
                ctx("layout_forceatlas2", {"linlog": True})
            )
            is None
        )

    def test_unknown_params_are_ignored(self):
        assert (
            normalize.normalize_numeric_params(
                ctx("layout_spring", {"something_else": -999})
            )
            is None
        )


# --------------------------------------------------------------------------
# guard_attribute_exists
# --------------------------------------------------------------------------


class TestGuardAttributeExists:
    def test_denies_unknown_attribute_and_lists_the_real_ones(self):
        c = ctx(
            "visualization_set_node_color",
            {"attribute": "nonexistent"},
            node_attrs=["club", "degree_centrality"],
        )
        decision = guards.guard_attribute_exists(c)
        assert decision.action == "deny"
        assert "club" in decision.reason
        assert "degree_centrality" in decision.reason

    def test_allows_a_known_attribute(self):
        c = ctx(
            "visualization_set_node_color",
            {"attribute": "club"},
            node_attrs=["club"],
        )
        assert guards.guard_attribute_exists(c) is None

    def test_denies_ambiguous_case_match_and_says_to_ask(self):
        c = ctx(
            "visualization_set_node_color",
            {"attribute": "type"},
            node_attrs=["Type", "TYPE"],
        )
        decision = guards.guard_attribute_exists(c)
        assert decision.action == "deny"
        assert "more than one" in decision.reason
        assert "Ask the user" in decision.reason

    def test_metric_argument_gets_a_compute_first_hint(self):
        c = ctx(
            "node_get_top_ranked",
            {"metric": "pagerank"},
            node_attrs=["club"],
        )
        decision = guards.guard_attribute_exists(c)
        assert decision.action == "defer"
        assert "analysis_" in decision.reason

    def test_candidate_list_is_truncated(self):
        c = ctx(
            "visualization_set_node_color",
            {"attribute": "zzz"},
            node_attrs=[f"attr_{i:03d}" for i in range(100)],
        )
        decision = guards.guard_attribute_exists(c)
        assert "more)" in decision.reason

    def test_no_attributes_known_means_no_block(self):
        c = ctx("visualization_set_node_color", {"attribute": "club"}, node_attrs=[])
        assert guards.guard_attribute_exists(c) is None


class TestGuardChannelOverwrite:
    def test_denies_repointing_one_channel_at_a_second_attribute(self):
        state = new_turn_state(10)
        state["styled_channels"] = {"visualization_set_node_color": "club"}
        state["tool_catalog"] = ToolCatalog(
            [ToolDefinition("visualization_set_node_size", "", {})]
        )
        state["tool_catalog"].initialize_turn(state)
        decision = guards.guard_channel_overwrite(
            ctx(
                "visualization_set_node_color",
                {"attribute": "betweenness_centrality"},
                turn_state=state,
            )
        )
        assert decision.action == "deny"
        assert "club" in decision.reason
        assert "visualization_set_node_size" in decision.reason
        # The correction must be callable on the next iteration.
        assert "visualization_set_node_size" in state["enabled_tool_names"]

    def test_allows_refining_the_same_attribute(self):
        state = new_turn_state(10)
        state["styled_channels"] = {"visualization_set_node_size": "pagerank"}
        assert (
            guards.guard_channel_overwrite(
                ctx(
                    "visualization_set_node_size",
                    {"attribute": "pagerank", "scaling_factor": 3},
                    turn_state=state,
                )
            )
            is None
        )

    def test_allows_a_different_channel(self):
        state = new_turn_state(10)
        state["styled_channels"] = {"visualization_set_node_color": "club"}
        assert (
            guards.guard_channel_overwrite(
                ctx(
                    "visualization_set_node_size",
                    {"attribute": "betweenness_centrality"},
                    turn_state=state,
                )
            )
            is None
        )

    def test_allows_the_first_call_of_a_turn(self):
        assert (
            guards.guard_channel_overwrite(
                ctx("visualization_set_node_color", {"attribute": "club"})
            )
            is None
        )


class TestGuardQuestionNeedsProse:
    def test_defers_a_form_sent_with_no_explanation(self):
        state = new_turn_state(10)
        decision = guards.guard_question_needs_prose(ctx("ask_user", turn_state=state))
        assert decision.action == "defer"
        assert "no explanation" in decision.reason

    def test_allows_a_form_that_comes_with_text(self):
        state = new_turn_state(10)
        state["assistant_text_so_far"] = "このデータには club 属性があります。"
        assert (
            guards.guard_question_needs_prose(ctx("ask_user", turn_state=state)) is None
        )

    def test_reasoning_does_not_count_as_an_explanation(self):
        """Textual-thinking providers put <thought> in the ordinary text channel.

        The engine stores only the visible remainder, so a turn made entirely of
        reasoning must still be treated as having said nothing to the user.
        """
        state = new_turn_state(10)
        state["assistant_text_so_far"] = markup.visible_text(
            "<thought>I will offer three goals.</thought>"
        )
        decision = guards.guard_question_needs_prose(ctx("ask_user", turn_state=state))
        assert decision.action == "defer"

    def test_defers_only_once_per_turn(self):
        """A second bare form is still better than looping on the same nudge."""
        state = new_turn_state(10)
        first = guards.guard_question_needs_prose(ctx("ask_user", turn_state=state))
        assert first.action == "defer"
        assert (
            guards.guard_question_needs_prose(ctx("ask_user", turn_state=state)) is None
        )


# --------------------------------------------------------------------------
# guard_expensive_computation
# --------------------------------------------------------------------------


class TestGuardExpensiveComputation:
    def test_denies_betweenness_on_a_large_graph(self):
        c = ctx("analysis_betweenness_centrality", {}, size=(50_000, 200_000))
        decision = guards.guard_expensive_computation(c)
        assert decision.action == "deny"
        assert "50000" in decision.reason
        assert "k=500" in decision.reason

    def test_mitigation_argument_lifts_the_block(self):
        c = ctx("analysis_betweenness_centrality", {"k": 500}, size=(50_000, 200_000))
        assert guards.guard_expensive_computation(c) is None

    def test_allows_small_graphs(self):
        c = ctx("analysis_betweenness_centrality", {}, size=(34, 78))
        assert guards.guard_expensive_computation(c) is None

    def test_denies_kamada_kawai_and_names_an_alternative(self):
        c = ctx("layout_kamada_kawai", {}, size=(20_000, 50_000))
        decision = guards.guard_expensive_computation(c)
        assert decision.action == "deny"
        assert "forceatlas2" in decision.reason

    def test_closeness_has_no_mitigation_so_k_does_not_help(self):
        c = ctx("analysis_closeness_centrality", {"k": 100}, size=(50_000, 200_000))
        assert guards.guard_expensive_computation(c).action == "deny"

    def test_cheap_tools_are_never_blocked(self):
        c = ctx("analysis_degree_centrality", {}, size=(1_000_000, 5_000_000))
        assert guards.guard_expensive_computation(c) is None

    def test_threshold_is_configurable(self, monkeypatch):
        monkeypatch.setenv("AGENT_EXPENSIVE_NODE_THRESHOLD", "100000")
        c = ctx("analysis_betweenness_centrality", {}, size=(50_000, 200_000))
        assert guards.guard_expensive_computation(c) is None

    def test_guard_can_be_disabled(self, monkeypatch):
        monkeypatch.setenv("AGENT_EXPENSIVE_GUARD_ENABLED", "0")
        c = ctx("analysis_betweenness_centrality", {}, size=(50_000, 200_000))
        assert guards.guard_expensive_computation(c) is None


# --------------------------------------------------------------------------
# guard_repeat_call
# --------------------------------------------------------------------------


class TestGuardRepeatCall:
    def test_render_can_repeat_after_a_successful_layout(self):
        from app.services.llm.hooks.builtin.audit import audit_tool_success

        state = new_turn_state(10)
        args = {"network_id": 7}
        for _ in range(guards.MAX_IDENTICAL_CALLS - 1):
            assert (
                guards.guard_repeat_call(
                    ctx("visualization_generate", args, turn_state=state)
                )
                is None
            )
        assert (
            guards.guard_repeat_call(
                ctx("visualization_generate", args, turn_state=state)
            ).action
            == "deny"
        )

        audit_tool_success(ctx("layout_bipartite", args, turn_state=state))
        assert (
            guards.guard_repeat_call(
                ctx("visualization_generate", args, turn_state=state)
            )
            is None
        )

    def test_readonly_layout_inspection_does_not_reset_render_limit(self):
        from app.services.llm.hooks.builtin.audit import audit_tool_success

        state = new_turn_state(10)
        args = {"network_id": 7}
        for _ in range(guards.MAX_IDENTICAL_CALLS - 1):
            guards.guard_repeat_call(
                ctx("visualization_generate", args, turn_state=state)
            )
        audit_tool_success(ctx("layout_profile", args, turn_state=state))
        audit_tool_success(ctx("layout_suggest_parameters", args, turn_state=state))
        assert (
            guards.guard_repeat_call(
                ctx("visualization_generate", args, turn_state=state)
            ).action
            == "deny"
        )

    @pytest.mark.parametrize(
        "receipt",
        [
            {"content": "Saved 'louvain_community'."},
            {"content": "PageRank calculated and saved as 'louvain_community'."},
            {"saved_attribute": "louvain_community"},
            {"saved_attributes": ["other", "louvain_community"]},
        ],
    )
    def test_reading_a_recomputed_attribute_is_not_a_repeat(self, receipt):
        from app.services.llm.hooks.builtin.audit import audit_tool_success

        state = new_turn_state(10)
        readers = {
            "visualization_set_node_color": {
                "network_id": 7,
                "attribute": "louvain_community",
            },
            "node_filter": {
                "network_id": 7,
                "conditions": [{"attribute": "louvain_community"}],
            },
        }
        for resolution in (0.4, 1.0, 2.0, 3.0):
            compute = ctx(
                "analysis_louvain_communities",
                {"network_id": 7, "resolution": resolution},
                turn_state=state,
                result=receipt,
            )
            assert guards.guard_repeat_call(compute) is None
            audit_tool_success(compute)
            for tool, args in readers.items():
                assert (
                    guards.guard_repeat_call(ctx(tool, args, turn_state=state)) is None
                )

    @pytest.mark.parametrize(
        "network_id, receipt",
        [
            (7, {"content": "Saved 'pagerank'."}),
            (8, {"content": "Saved 'louvain_community'."}),
            (7, {"attribute": "louvain_community", "distinct": 9}),
        ],
    )
    def test_other_results_do_not_reset_the_limit(self, network_id, receipt):
        from app.services.llm.hooks.builtin.audit import audit_tool_success

        state = new_turn_state(10)
        args = {"network_id": 7, "attribute": "louvain_community"}
        for _ in range(guards.MAX_IDENTICAL_CALLS - 1):
            guards.guard_repeat_call(
                ctx("visualization_set_node_color", args, turn_state=state)
            )
        audit_tool_success(
            ctx(
                "analysis_pagerank",
                {"network_id": network_id},
                turn_state=state,
                result=receipt,
            )
        )
        decision = guards.guard_repeat_call(
            ctx("visualization_set_node_color", args, turn_state=state)
        )
        assert decision.action == "deny"

    def test_third_identical_call_is_denied(self):
        state = new_turn_state(10)
        for _ in range(guards.MAX_IDENTICAL_CALLS - 1):
            assert (
                guards.guard_repeat_call(
                    ctx("layout_spring", {"k": 1.0}, turn_state=state)
                )
                is None
            )
        decision = guards.guard_repeat_call(
            ctx("layout_spring", {"k": 1.0}, turn_state=state)
        )
        assert decision.action == "deny"
        assert "already been called" in decision.reason

    def test_different_arguments_are_a_different_call(self):
        state = new_turn_state(10)
        for k in (1.0, 2.0, 3.0, 4.0):
            assert (
                guards.guard_repeat_call(
                    ctx("layout_spring", {"k": k}, turn_state=state)
                )
                is None
            )

    def test_argument_order_does_not_matter(self):
        state = new_turn_state(10)
        guards.guard_repeat_call(ctx("t", {"a": 1, "b": 2}, turn_state=state))
        guards.guard_repeat_call(ctx("t", {"b": 2, "a": 1}, turn_state=state))
        decision = guards.guard_repeat_call(
            ctx("t", {"a": 1, "b": 2}, turn_state=state)
        )
        assert decision.action == "deny"

    def test_different_tools_are_counted_separately(self):
        state = new_turn_state(10)
        for name in ("a", "b", "c", "d"):
            assert guards.guard_repeat_call(ctx(name, {}, turn_state=state)) is None


# --------------------------------------------------------------------------
# guard_consecutive_failures
# --------------------------------------------------------------------------


class TestGuardConsecutiveFailures:
    def test_aborts_after_the_limit(self):
        state = new_turn_state(10)
        for _ in range(guards.MAX_TOOL_FAILURES):
            guards.guard_consecutive_failures(
                ctx(
                    "layout_spring",
                    {},
                    turn_state=state,
                    event=HookEvent.TOOL_ERROR,
                    error="boom",
                )
            )
        assert state["should_abort"] is True
        assert "layout_spring" in state["abort_reason"]

    def test_does_not_abort_below_the_limit(self):
        state = new_turn_state(10)
        for _ in range(guards.MAX_TOOL_FAILURES - 1):
            guards.guard_consecutive_failures(
                ctx(
                    "layout_spring",
                    {},
                    turn_state=state,
                    event=HookEvent.TOOL_ERROR,
                    error="boom",
                )
            )
        assert state["should_abort"] is False

    def test_failures_of_different_tools_do_not_accumulate(self):
        state = new_turn_state(10)
        for name in ("a", "b", "c", "d"):
            guards.guard_consecutive_failures(
                ctx(
                    name, {}, turn_state=state, event=HookEvent.TOOL_ERROR, error="boom"
                )
            )
        assert state["should_abort"] is False

    def test_a_success_clears_the_streak(self):
        """Three failures across a turn that recovered should not abort it."""
        from app.services.llm.hooks.builtin import audit

        state = new_turn_state(10)
        for _ in range(guards.MAX_TOOL_FAILURES - 1):
            guards.guard_consecutive_failures(
                ctx(
                    "layout_spring",
                    {},
                    turn_state=state,
                    event=HookEvent.TOOL_ERROR,
                    error="boom",
                )
            )
        audit.audit_tool_success(
            ctx("layout_spring", {}, turn_state=state, event=HookEvent.POST_TOOL)
        )
        guards.guard_consecutive_failures(
            ctx(
                "layout_spring",
                {},
                turn_state=state,
                event=HookEvent.TOOL_ERROR,
                error="boom",
            )
        )
        assert state["should_abort"] is False


# --------------------------------------------------------------------------
# stalled-intent detection
# --------------------------------------------------------------------------


class TestDetectStalledIntent:
    @pytest.mark.parametrize(
        "text",
        [
            "I will now calculate the degree centrality.",
            "Let me apply a ForceAtlas2 layout.",
            "I'll color the nodes by community.",
            "次にコミュニティを検出します。",
            "まず、レイアウトを計算します。",
            "PageRank を計算していきます",
            "色分けを適用してみます",
        ],
    )
    def test_detects_announced_actions_in_both_languages(self, text):
        """English-only detection was the original bug; Japanese must fire too."""
        assert intent.detect_stalled_intent(text) is True

    @pytest.mark.parametrize(
        "text",
        [
            "Shall I size nodes by degree and color by community?",
            "Which would you prefer: community detection or centrality?",
            "コミュニティで色分けしますか？",
            "どちらの方法がよろしいでしょうか。",
            "色分けの方法を教えてください。",
            "Would you like me to calculate centrality?",
            "Let me know which layout you prefer.",
        ],
    )
    def test_does_not_fire_on_questions_to_the_user(self, text):
        """conversation-flow mandates propose-and-wait; that is a complete turn."""
        assert intent.detect_stalled_intent(text) is False

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "   ",
            "The network has 34 nodes and 78 edges.",
            "I will explain what betweenness centrality means.",
            "このネットワークは34ノードです。",
            "visualization_set_node_size はサイズの尺度を説明すると"
            "使い勝手が向上します。",
            "サイズの説明があると、ツールの用途が明確になります。",
        ],
    )
    def test_does_not_fire_without_an_announced_action(self, text):
        assert intent.detect_stalled_intent(text) is False


class TestIntentHooks:
    def test_nudge_requests_continuation(self):
        c = ctx(
            "x",
            event=HookEvent.NO_TOOL_CALLS,
            assistant_text="次にコミュニティを検出します。",
        )
        intent.nudge_stalled_intent(c)
        assert c.turn_state["continuation"]["prompt"].startswith(
            "You described an action"
        )

    def test_nudge_respects_the_continuation_budget(self):
        state = new_turn_state(10)
        state["continuations_granted"] = intent.MAX_CONTINUATIONS
        c = ctx(
            "x",
            turn_state=state,
            event=HookEvent.NO_TOOL_CALLS,
            assistant_text="次に計算します。",
        )
        intent.nudge_stalled_intent(c)
        assert c.turn_state["continuation"] is None

    def test_nudge_does_not_repeat_an_action_after_a_tool_succeeded(self):
        state = new_turn_state(10)
        state["tools_run"] = 1
        c = ctx(
            "x",
            turn_state=state,
            event=HookEvent.NO_TOOL_CALLS,
            assistant_text="I will now update the visualization.",
        )

        intent.nudge_stalled_intent(c)

        assert c.turn_state["continuation"] is None

    def test_forced_summary_fires_when_tools_ran_but_nothing_was_said(self):
        state = new_turn_state(10)
        state["tools_run"] = 2
        c = ctx(
            "x",
            turn_state=state,
            event=HookEvent.NO_TOOL_CALLS,
            assistant_text="",
            thought_text="did the work",
        )
        intent.force_final_summary(c)
        assert "final report" in c.turn_state["continuation"]["prompt"]
        assert "did the work" in c.turn_state["continuation"]["model_text"]

    def test_forced_summary_does_not_fire_when_text_exists(self):
        state = new_turn_state(10)
        state["tools_run"] = 2
        c = ctx(
            "x",
            turn_state=state,
            event=HookEvent.NO_TOOL_CALLS,
            assistant_text="Done: layout updated.",
        )
        intent.force_final_summary(c)
        assert c.turn_state["continuation"] is None

    def test_forced_summary_does_not_fire_when_no_tools_ran(self):
        c = ctx("x", event=HookEvent.NO_TOOL_CALLS, assistant_text="")
        intent.force_final_summary(c)
        assert c.turn_state["continuation"] is None


class TestCandidateListing:
    """The deny message is the model's only view of what it can use, so the
    list has to surface real attributes rather than internal storage.
    """

    def test_layout_coordinate_pairs_are_hidden(self):
        c = ctx(
            "visualization_set_node_color",
            {"attribute": "zzz"},
            node_attrs=[
                "club",
                "degree_centrality",
                "spring_x",
                "spring_y",
                "forceatlas2_x",
                "forceatlas2_y",
            ],
        )
        reason = guards.guard_attribute_exists(c).reason
        assert "club" in reason and "degree_centrality" in reason
        assert "spring_x" not in reason
        assert "forceatlas2_y" not in reason

    def test_an_unpaired_name_is_kept(self):
        """A user attribute called `pos_x` with no `pos_y` is real data."""
        assert guards._without_layout_coordinates(["pos_x", "club"]) == [
            "pos_x",
            "club",
        ]

    def test_a_paired_user_attribute_is_the_accepted_cost(self):
        """Genuine x/y pairs are indistinguishable from layout output; hiding
        them is the deliberate tradeoff.
        """
        assert guards._without_layout_coordinates(["pos_x", "pos_y", "club"]) == [
            "club"
        ]

    def test_all_hidden_reports_none(self):
        assert guards._format_candidates(["spring_x", "spring_y"]) == "(none)"

    def test_core_label_and_weight_are_not_rejected_as_missing_attributes(self, db):
        from app.services.llm.hooks import dbinfo
        from common import models

        db.add(models.Network(id=7, name="Core attributes"))
        db.commit()
        assert "label" in dbinfo.node_attribute_names(db, 7)
        assert "weight" in dbinfo.edge_attribute_names(db, 7)
        for tool, attribute in [
            ("visualization_set_node_labels", "label"),
            ("visualization_set_edge_color", "weight"),
        ]:
            c = ctx(tool, {"attribute": attribute})
            c.db = db
            assert guards.guard_attribute_exists(c) is None


def _unexposed_call(args, tool_name="analysis_pagerank"):
    from app.services.llm.hooks.builtin.guards import guard_tool_is_exposed
    from app.services.llm.hooks.types import HookContext, HookEvent

    schema = {
        "type": "object",
        "properties": {"network_id": {"type": "integer"}, "alpha": {"type": "number"}},
        "required": ["network_id"],
    }
    catalog = ToolCatalog(
        [
            ToolDefinition("skill_load", "", {}),
            ToolDefinition("analysis_pagerank", "", schema),
            ToolDefinition("network_initialize", "", {}),
        ]
    )
    state = {}
    catalog.initialize_turn(state)
    state["presented_tool_names"] = {"skill_load"}
    ctx = HookContext(
        event=HookEvent.PRE_TOOL,
        chat_id=1,
        network_id=1,
        turn_state=state,
        tool_name=tool_name,
        args=args,
    )
    return guard_tool_is_exposed(ctx), state


def test_unexposed_known_tool_with_a_valid_call_runs_and_stays_exposed():
    decision, state = _unexposed_call({"network_id": 1, "alpha": 0.85})
    assert decision is None
    assert "analysis_pagerank" in state["enabled_tool_names"]


def test_unexposed_known_tool_with_an_invalid_call_is_deferred():
    decision, state = _unexposed_call({"alpha": "high"})
    assert decision.action == "defer"
    assert "does not match its parameters" in decision.reason
    assert "analysis_pagerank" not in state["enabled_tool_names"]


def test_deprecated_tool_called_by_name_is_not_exposed():
    decision, state = _unexposed_call({}, tool_name="network_initialize")
    assert decision.action == "defer"
    assert "network_initialize" not in state["enabled_tool_names"]


def test_invented_tool_name_gets_similar_live_names():
    decision, state = _unexposed_call({"network_id": 1}, tool_name="analysis_page_rank")
    assert decision.action == "defer"
    assert "Similar live names: analysis_pagerank" in decision.reason
    assert "analysis_page_rank" not in state["enabled_tool_names"]


# --------------------------------------------------------------------------
# guard_network_ownership
# --------------------------------------------------------------------------


def _manifest():
    import json
    from pathlib import Path

    import common

    return json.loads((Path(common.__path__[0]) / "mcp_tools.json").read_text())


class TestGuardNetworkOwnership:
    """The model can be told any network ID; only the owner's tree may run."""

    @pytest.fixture
    def owned(self, db):
        from common import models

        db.add_all(
            [
                models.User(id=1, username="owner", hashed_password="pw"),
                models.User(id=2, username="victim", hashed_password="pw"),
                models.Network(id=10, name="Root"),
                models.Network(id=11, name="Sub", parent_network_id=10),
                models.Network(id=20, name="Victim root"),
                models.Chat(id=1, user_id=1, network_id=11, name="Mine"),
                models.Chat(id=2, user_id=2, network_id=20, name="Theirs"),
            ]
        )
        db.commit()
        return db

    def _ctx(self, db, tool, args):
        c = ctx(tool, args, network_id=11)
        c.db = db
        return c

    def test_allows_own_subgraph_and_root(self, owned):
        for network_id in (10, 11):
            c = self._ctx(
                owned, "visualization_switch_network", {"network_id": network_id}
            )
            assert guards.guard_network_ownership(c) is None

    def test_denies_another_users_network(self, owned):
        for tool in ("network_select", "visualization_switch_network", "layout_spring"):
            c = self._ctx(owned, tool, {"network_id": 20})
            decision = guards.guard_network_ownership(c)
            assert decision.action == "deny", tool

    def test_denies_any_network_id_argument(self, owned):
        c = self._ctx(
            owned, "subgraph_future", {"network_id": 11, "source_network_id": 20}
        )
        assert guards.guard_network_ownership(c).action == "deny"

    def test_denies_a_foreign_subgraph(self, owned):
        """`subgraph_id` names a network too, on `visualization_highlight`."""
        args = {"network_id": 11, "subgraph_id": 20}
        c = self._ctx(owned, "visualization_highlight", args)
        assert guards.guard_network_ownership(c).action == "deny"

    @pytest.mark.parametrize("value", [20, "20", " 20 ", 20.0, [20], {"id": 20}])
    async def test_no_tool_reaches_another_users_network(self, owned, value):
        """Every tool, through the real hook chain, however the ID is written."""
        from app.services.llm.hooks import load_builtin_hooks

        registry = load_builtin_hooks()
        for tool, parameters in _manifest().items():
            names = [
                p for p in parameters if p.endswith(guards.NETWORK_ARGUMENT_SUFFIXES)
            ]
            for name in names:
                c = self._ctx(owned, tool, {"network_id": 11, name: value})
                decision = await registry.run_pre_tool(c)
                assert decision.action in {"deny", "defer"}, (tool, name, value)

    def test_every_id_argument_is_known(self):
        """A new ID argument must be checked by the guard or be local to a network."""
        inside_a_network = {
            "node_id",
            "source_node_id",
            "target_node_id",
            "center_node_id",
            "community_id",
        }
        unknown = {
            (tool, p)
            for tool, parameters in _manifest().items()
            for p in parameters
            if p.endswith("_id")
            and not p.endswith(guards.NETWORK_ARGUMENT_SUFFIXES)
            and p not in inside_a_network
        }
        assert not unknown

    def test_fails_closed_on_malformed_arguments(self, owned):
        c = self._ctx(owned, "layout_spring", {})
        c.args = ["network_id", 20]
        assert guards.guard_network_ownership(c).action == "deny"

    def test_denies_missing_network(self, owned):
        c = self._ctx(owned, "layout_spring", {"network_id": 999})
        assert guards.guard_network_ownership(c).action == "deny"

    def test_denies_listing_every_network(self, owned):
        c = self._ctx(owned, "network_list_all", {})
        assert guards.guard_network_ownership(c).action == "deny"

    def test_fails_closed_when_the_check_errors(self):
        c = ctx("layout_spring", {"network_id": 7})  # FakeDB cannot query
        assert guards.guard_network_ownership(c).action == "deny"

    def test_local_tools_are_not_checked(self):
        c = ctx("switch_to_main_network", {})
        assert guards.guard_network_ownership(c) is None


# --------------------------------------------------------------------------
# guard_scope_is_shown_network (ADR 0053)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tool", ["analysis_pagerank", "layout_spring", "visualization_set_node_color"]
)
def test_scope_guard_refuses_work_on_a_network_not_on_screen(tool):
    decision = guards.guard_scope_is_shown_network(
        ctx(tool, {"network_id": 9}, network_id=7)
    )

    assert decision.action == "deny"
    assert "visualization_switch_network(network_id=9)" in decision.reason


@pytest.mark.parametrize(
    "tool, args",
    [
        ("analysis_pagerank", {"network_id": 7}),
        ("visualization_switch_network", {"network_id": 9}),
        # Creating and listing never change the screen, so any network is fine.
        ("subgraph_extract_filter", {"network_id": 9}),
        ("node_filter", {"network_id": 9}),
        ("network_list_node_attributes", {"network_id": 9}),
    ],
)
def test_scope_guard_allows_the_shown_network_and_unscoped_tools(tool, args):
    assert guards.guard_scope_is_shown_network(ctx(tool, args, network_id=7)) is None


def test_scope_guard_follows_a_switch_made_earlier_in_the_turn():
    state = new_turn_state(10)
    hook_ctx = ctx(
        "analysis_pagerank", {"network_id": 9}, network_id=7, turn_state=state
    )
    state["network_id"] = 9  # what on_view_switch records

    assert guards.guard_scope_is_shown_network(hook_ctx) is None


# --------------------------------------------------------------------------
# guard_unknown_arguments
# --------------------------------------------------------------------------


def _filter_call(args, schema=None):
    from app.services.llm.hooks.builtin.guards import guard_unknown_arguments
    from app.services.llm.hooks.types import HookContext, HookEvent

    schema = (
        schema
        if schema is not None
        else {
            "type": "object",
            "properties": {
                "network_id": {"type": "integer"},
                "conditions": {"type": "array"},
                "limit": {"type": "integer"},
            },
        }
    )
    state = {}
    ToolCatalog([ToolDefinition("node_filter", "", schema)]).initialize_turn(state)
    return guard_unknown_arguments(
        HookContext(
            event=HookEvent.PRE_TOOL,
            chat_id=1,
            network_id=1,
            turn_state=state,
            tool_name="node_filter",
            args=args,
        )
    )


def test_unknown_argument_is_denied_with_the_real_parameters():
    """Chat 311: `attribute`/`value` were dropped and every node matched."""
    decision = _filter_call(
        {"network_id": 1, "attribute": "科目群", "value": "情報科学科", "limitt": 5}
    )
    assert decision.action == "deny"
    assert "'attribute', 'limitt', 'value'" in decision.reason
    assert "conditions, limit, network_id" in decision.reason
    assert "'limitt' → 'limit'?" in decision.reason


def test_known_arguments_and_open_schemas_pass():
    assert _filter_call({"network_id": 1, "conditions": []}) is None
    open_schema = {"type": "object", "properties": {}, "additionalProperties": True}
    assert _filter_call({"anything": 1}, schema=open_schema) is None
    assert _filter_call({"anything": 1}, schema={}) is None


@pytest.mark.parametrize("args", [{"attribute": None}, {}, {"attribute": 7}])
def test_presented_group_call_checked_before_mcp(args):
    name = "analysis_group_connectivity"
    schema = {
        "type": "object",
        "properties": {"attribute": {"type": "string"}},
        "required": ["attribute"],
    }
    state = {}
    ToolCatalog([ToolDefinition(name, "", schema)]).initialize_turn(state)
    state["presented_tool_names"] = {name}
    call = ctx(name, args, turn_state=state)
    decision = guards.guard_tool_is_exposed(call)
    assert decision and decision.action == "deny"
    assert "attribute" in decision.reason
    call.args = {"attribute": "namespace"}
    assert guards.guard_tool_is_exposed(call) is None


def test_generate_color_mapping_offers_the_correct_live_tool():
    state = {}
    catalog = ToolCatalog(
        [
            ToolDefinition(
                "visualization_generate", "", {"properties": {"network_id": {}}}
            ),
            ToolDefinition("visualization_set_node_color", "", {}),
        ]
    )
    catalog.initialize_turn(state)
    call = ctx(
        "visualization_generate",
        {"network_id": 7, "color_mapping": {"node": {"attribute": "club"}}},
        turn_state=state,
    )
    decision = guards.guard_unknown_arguments(call)
    assert decision.action == "deny"
    assert "visualization_set_node_color" in decision.reason
    assert "scale_type" in decision.reason
    assert "visualization_set_node_color" in catalog.active_names(state)
    assert "color_mapping" in call.args


def test_highlight_invalid_color_gives_concrete_recovery():
    state = {}
    name = "visualization_highlight"
    schema = {
        "properties": {"color": {"anyOf": [{"type": "string"}, {"type": "null"}]}}
    }
    ToolCatalog([ToolDefinition(name, "", schema)]).initialize_turn(state)
    state["presented_tool_names"] = {name}
    call = ctx(name, {"node_ids": ["Valjean"], "color": {}}, turn_state=state)
    decision = guards.guard_tool_is_exposed(call)
    assert decision.action == "deny"
    assert "omit color" in decision.reason.lower()
    assert "#" in decision.reason


@pytest.mark.parametrize(
    "bad_args, target",
    [
        (
            {"color_mapping": {"edge": {"attribute": "category"}}},
            "visualization_set_edge_color",
        ),
        (
            {"size_mapping": {"attribute": "degree_centrality"}},
            "visualization_set_node_size",
        ),
    ],
)
def test_redraw_recovery_only_exposes_relevant_live_setter(
    monkeypatch, bad_args, target
):
    monkeypatch.setenv("TOOL_EXPOSURE_MODE", "progressive")
    name = "visualization_generate"
    state = {}
    redraw = ToolDefinition(name, "", {"properties": {"network_id": {}}})
    for live in (
        [],
        [
            ToolDefinition(target, "", {}),
            ToolDefinition("visualization_set_node_color", "", {}),
        ],
    ):
        catalog = ToolCatalog([redraw, *live])
        catalog.initialize_turn(state)
        call = ctx(name, bad_args, turn_state=state)
        decision = guards.guard_unknown_arguments(call)
        assert decision.action == "deny"
        assert call.args == bad_args
        assert catalog.active_names(state) == ([target] if live else [])
        assert (target in decision.reason) == bool(live)
