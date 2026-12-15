"""Which tools a tuning panel may re-run, and which of them draw."""

OFFER_TOOL = "offer_parameter_tuning"
APPLY_TOOL = "apply_parameter_tuning"

# Re-running these keeps the user looking at the same network. `subgraph_*`
# would create a new network on every change and a view switch changes what is
# being looked at, so neither is "the same result with different parameters".
TUNABLE_PREFIXES = ("analysis_", "layout_", "visualization_")
# The layout evaluation tools compute nothing that is drawn; re-running the
# parameter search on every panel change would only cost time (ADR 0017).
UNTUNABLE_TOOLS = frozenset(
    {
        "visualization_switch_network",
        "visualization_get_state",
        "layout_profile",
        "layout_suggest_parameters",
    }
)
# Changes shown on the panel and considered for the model; all are stored, as
# the record of a study (ADR 0072).
MAX_HISTORY = 10


def is_tunable_tool(name: str) -> bool:
    return name.startswith(TUNABLE_PREFIXES) and name not in UNTUNABLE_TOOLS


def is_rendering_tool(name: str) -> bool:
    """True only for visualization calls that update the drawing."""
    return name.startswith("visualization_set_") or name in {
        "visualization_generate",
        "visualization_apply_layout",  # retained for old conversations
        "visualization_reset_style",
    }
