"""Per-turn progressive disclosure for provider tool definitions."""

import difflib
import json
import os
import re
from dataclasses import dataclass
from typing import Iterable

from .providers.types import ToolDefinition
from .skills import registry

INITIAL_TOOL_NAMES = ("skill_load", "tool_search", "ask_user")
# Kept so old conversations still replay; hidden from tool_search and never
# exposed by name. Replacements: ADR 0053 for the subgraph, view and ranking
# tools.
DEPRECATED_TOOL_NAMES = frozenset(
    {
        "network_initialize",
        "visualization_apply_layout",
        "analysis_detect_communities",
        # Created and switched in one call; use subgraph_extract_* and
        # visualization_switch_network.
        "subgraph_create_from_nodes",
        "subgraph_create_by_filter",
        "subgraph_ego_network",
        "subgraph_community",
        "subgraph_k_core",
        "subgraph_largest_component",
        "subgraph_high_degree_nodes",
        # Changed the analysis scope or view apart from visualization_switch_network.
        "network_select",
        "switch_to_main_network",
        "switch_to_parent_network",
        # node_filter with rank_by.
        "node_get_top_ranked",
    }
)


def requests_group_count(text: str) -> bool:
    """Only explicit cross-group edge counts require a fresh measurement."""
    if re.search(r"方法|やり方|数えない|計算しない|how to|do not count", text, re.I):
        return False
    return bool(
        re.search(
            r"(?:が異なる|が違う|異なる(?:グループ|属性|分類)|グループ間|コミュニティ間|派閥間)"
            r"[^。！？\n]{0,30}(?:辺|エッジ|リンク)[^。！？\n]{0,25}(?:何本|いくつ|数え|本数|集計)"
            r"|(?:how many|count) (?:edges|links) between "
            r"(?:different )?(?:groups|communities)",
            text,
            re.I,
        )
    )


def _requested_tools(text: str) -> set[str]:
    """Expose narrow capabilities in compound requests, without invoking them.

    Skills remain optional. A search about the metric can otherwise leave the
    model with only highlight/redraw for the visual part of the same request.
    """
    requested = set()
    if re.search(
        r"(?<!辺を)(?<!エッジを)色分け|ノード(?:を|の|に)?色|"
        r"colou?r(?: the)? nodes?\b|node colou?r",
        text,
    ):
        requested.add("visualization_set_node_color")
    if re.search(r"ノードの?(?:大きさ|サイズ)|size(?: the)? nodes?\b|node size", text):
        requested.add("visualization_set_node_size")
    if requests_group_count(text) or re.search(
        r"所属が異なる|(?:グループ|派閥|コミュニティ)間|"
        r"between (?:groups|clubs|communities)",
        text,
    ):
        requested.add("analysis_group_connectivity")
    if re.search(
        r"(?<![入出])次数(?:中心性|でノード|に応じ|に比例)|"
        r"(?<!in-)(?<!out-)(?<!in )(?<!out )degree centrality",
        text,
    ):
        requested.add("analysis_degree_centrality")
    if re.search(r"人数|何人|参加者が最も多い|how many (?:people|participants)", text):
        requested.add("node_get_neighbors")
    if re.search(r"二部グラフ|bipartite layout", text):
        requested.update(("layout_bipartite", "visualization_generate"))
    return requested


def exposure_mode() -> str:
    value = (os.getenv("TOOL_EXPOSURE_MODE") or "progressive").strip().lower()
    return value if value in {"progressive", "all"} else "progressive"


@dataclass(frozen=True)
class SearchResult:
    tool: ToolDefinition
    score: tuple[int, int, str]


class ToolCatalog:
    """Immutable full catalogue plus operations on per-turn enabled names."""

    def __init__(self, tools: Iterable[ToolDefinition]) -> None:
        self._tools = tuple(tools)
        self._by_name = {tool.name: tool for tool in self._tools}

    @property
    def names(self) -> frozenset[str]:
        return frozenset(self._by_name)

    def initialize_turn(
        self, turn_state: dict, restore: Iterable[str] | None = None
    ) -> None:
        """Seed this turn's exposure set.

        `restore` carries an earlier turn's exposure across an `ask_user`
        answer, which resumes the same task (ADR 0014). Names that no longer
        exist in the catalogue are dropped, so a renamed tool degrades to
        "load it again" rather than to a call that cannot be executed.
        """
        turn_state["tool_catalog"] = self
        if exposure_mode() == "all":
            enabled = set(self._by_name)
        else:
            enabled = {name for name in INITIAL_TOOL_NAMES if name in self._by_name}
            # Explicit requests can use Japanese particles next to a tool name.
            # Only expose live, exact names; this never invokes the tool.
            words = re.findall(r"[A-Za-z0-9_]+", turn_state.get("user_text") or "")
            named = dict.fromkeys(
                word
                for word in words
                if word in self._by_name and word not in DEPRECATED_TOOL_NAMES
            )
            enabled.update(list(named)[:5])
            requested = _requested_tools((turn_state.get("user_text") or "").lower())
            enabled.update(requested.intersection(self._by_name))
        restored = {name for name in (restore or ()) if name in self._by_name}
        enabled |= restored
        turn_state["enabled_tool_names"] = enabled
        turn_state["restored_tool_names"] = restored
        turn_state["presented_tool_names"] = set()

    def get(self, name: str) -> ToolDefinition | None:
        return self._by_name.get(name)

    def active_names(self, turn_state: dict) -> list[str]:
        """Every name currently exposed, not just the most recent addition."""
        enabled = turn_state.get("enabled_tool_names", set())
        return sorted(name for name in enabled if name in self._by_name)

    def active_tools(self, turn_state: dict) -> list[ToolDefinition]:
        enabled = turn_state.get("enabled_tool_names", set())
        return [tool for tool in self._tools if tool.name in enabled]

    def activate(
        self, names: Iterable[str], turn_state: dict
    ) -> tuple[list[str], list[str]]:
        enabled = turn_state.setdefault("enabled_tool_names", set())
        activated: list[str] = []
        missing: list[str] = []
        for name in names:
            if name not in self._by_name:
                missing.append(name)
            elif name not in enabled:
                enabled.add(name)
                activated.append(name)
        return activated, missing

    def search(self, query: str) -> list[ToolDefinition]:
        normalized = query.strip().lower().replace("-", "_")
        if not normalized:
            return []
        terms = [term for term in re.split(r"[\s,、]+", normalized) if term]
        matches = self._rank(normalized, terms)
        if not matches and "_" in normalized:
            # A guessed tool name ("node_list_attributes") is one term that no
            # real name contains. Its words still point at the right tools
            # (network_list_node_attributes), so retry on them rather than
            # report a capability as missing.
            words = [word for word in re.split(r"[\s,、_]+", normalized) if word]
            if len(words) > 1:
                matches = self._rank(normalized, words)
        return matches

    def similar_names(self, query: str, limit: int = 5) -> list[str]:
        """Closest real tool names to `query`, for a search that found nothing."""
        normalized = query.strip().lower().replace("-", "_").replace(" ", "_")
        candidates = [
            name for name in self._by_name if name not in DEPRECATED_TOOL_NAMES
        ]
        return difflib.get_close_matches(normalized, candidates, n=limit, cutoff=0.5)

    def _rank(self, normalized: str, terms: list[str]) -> list[ToolDefinition]:
        skill_text = self._skill_search_text()
        matches: list[SearchResult] = []

        for tool in self._tools:
            name = tool.name.lower()
            exact = normalized == name
            if tool.name in DEPRECATED_TOOL_NAMES and not exact:
                continue
            description = tool.description.lower()
            related = skill_text.get(tool.name, "")
            if exact:
                score = (0, 0, name)
            elif name.startswith(normalized):
                score = (1, 0, name)
            elif all(term in name for term in terms):
                score = (2, len(name), name)
            elif all(term in description for term in terms):
                score = (3, len(description), name)
            elif all(term in related for term in terms):
                score = (4, len(related), name)
            elif len(terms) > 1 and (
                matched := _terms_matched(terms, name, description, related)
            ):
                # A query that names a real tool plus extra words ("node_size
                # scaling factor") matches every field partially and none of them
                # wholly. Returning nothing there sends the model into a retry
                # loop against a tool that exists, so rank partial hits last
                # rather than dropping them. Single-term queries cannot reach
                # this branch, so strict behaviour is unchanged for them.
                score = (5, -matched, name)
            else:
                continue
            matches.append(SearchResult(tool, score))

        matches.sort(key=lambda match: match.score)
        return [match.tool for match in matches]

    @staticmethod
    def _skill_search_text() -> dict[str, str]:

        text: dict[str, list[str]] = {}
        for skill in registry.all():
            searchable = " ".join(
                [skill.name, skill.description, *skill.triggers]
            ).lower()
            for tool_name in skill.related_tools:
                text.setdefault(tool_name, []).append(searchable)
        return {name: " ".join(parts) for name, parts in text.items()}


def tool_definition_bytes(tools: Iterable[ToolDefinition]) -> int:
    """Return serialized definition size for observability; this is not tokens."""
    return len(
        json.dumps(
            [tool.__dict__ for tool in tools], ensure_ascii=False, sort_keys=True
        ).encode("utf-8")
    )


def _terms_matched(terms: list[str], *fields: str) -> int:
    """How many of `terms` appear in any of `fields`."""
    return sum(any(term in field for field in fields) for term in terms)
