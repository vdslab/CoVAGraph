"""Finding what to do next: stored skills and the rest of the tool catalogue."""

from app.core.logging import get_logger

from ..skills import registry as skill_registry
from .base import LocalTool, LocalToolContext

logger = get_logger(__name__)

# What "activated" actually means, in the one place both tools read it from.
# `activated_tools` lists only the NEW names, so a second skill_load over an
# overlapping skill returns an empty list while those tools are in fact usable —
# `active_tools` is the key to read for "what can I call now".
ACTIVATION_NOTE = (
    "Activated tools stay callable for the rest of this turn and after ask_user "
    "answers."
)
NO_MATCH_NOTE = (
    "No tool matched this query, which does not mean the capability is missing: "
    "a guessed tool name usually does not exist. Before telling the user something "
    "cannot be done, search again by domain prefix (network_, node_, analysis_, "
    "subgraph_, layout_, visualization_) or by a plain capability word, and check "
    "similar_names."
)

SEARCH_LIMIT_DEFAULT = 5
SEARCH_LIMIT_MAX = 10


async def skill_load(name: str, turn_state: dict) -> dict:
    """Load the full text of a skill (a stored procedure for one kind of task).

    The system prompt lists only skill names and one-line descriptions; the
    procedures themselves are fetched through this tool so a turn only pays for
    what it actually needs.
    """
    skill = skill_registry.get(name)
    if not skill:
        available = ", ".join(skill_registry.names()) or "(none)"
        return {"error": f"No skill named '{name}'. Available skills: {available}."}

    loaded = turn_state.setdefault("skills_loaded", [])
    if skill.name not in loaded:
        loaded.append(skill.name)

    catalog = turn_state.get("tool_catalog")
    activated, missing = (
        catalog.activate(skill.related_tools, turn_state)
        if catalog is not None
        else ([], list(skill.related_tools))
    )

    logger.info("Skill loaded: %s", skill.name)
    return {
        "skill": skill.name,
        "description": skill.description,
        "related_tools": skill.related_tools,
        "activated_tools": activated,
        "active_tools": catalog.active_names(turn_state) if catalog else [],
        "missing_tools": missing,
        "activation_note": ACTIVATION_NOTE,
        "content": skill.body,
    }


async def tool_search(query: str, limit: int, offset: int, turn_state: dict) -> dict:
    """Find and activate tool definitions from the per-turn catalogue."""
    query = str(query).strip()
    if not query:
        return {"error": "query must not be empty"}
    try:
        limit = min(max(int(limit), 1), SEARCH_LIMIT_MAX)
        offset = max(int(offset), 0)
    except (TypeError, ValueError):
        return {"error": "limit and offset must be integers"}
    catalog = turn_state.get("tool_catalog")
    if catalog is None:
        return {"error": "The tool catalogue is not available for this turn."}

    matches = catalog.search(query)
    page = matches[offset : offset + limit]
    activated, _missing = catalog.activate((tool.name for tool in page), turn_state)
    turn_state["tool_searches"] = turn_state.get("tool_searches", 0) + 1
    result = {
        "query": query,
        "results": [
            {"name": tool.name, "description": _short_description(tool.description)}
            for tool in page
        ],
        "activated_tools": activated,
        "active_tools": catalog.active_names(turn_state),
        "total": len(matches),
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(page) < len(matches),
        "activation_note": ACTIVATION_NOTE,
    }
    if page and not activated:
        result["note"] = (
            "All matches on this page are already active. Call the matching "
            "tool directly in the next response instead of searching again."
        )
    if not matches:
        result["similar_names"] = catalog.similar_names(query)
        result["note"] = NO_MATCH_NOTE
    return result


def _short_description(description: str, limit: int = 220) -> str:
    first = " ".join(description.strip().splitlines()).strip()
    if len(first) <= limit:
        return first
    return first[: limit - 1].rstrip() + "…"


def _skill_load_description() -> str:
    # Enumerating the skills here means the model sees valid values in the
    # schema itself, not only in the prompt's index block.
    listed = ", ".join(skill_registry.names()) or "none loaded"
    return (
        "Load the full procedure for a stored skill before carrying out that kind of "
        "task. Returns Markdown instructions you must then follow and activates the "
        "skill's related tool definitions for the rest of this turn — from your next "
        "response onward, and still after an ask_user answer. "
        f"Available skills: {listed}."
    )


def _skill_load_parameters() -> dict:
    names = skill_registry.names()
    return {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "The skill name, exactly as listed in the Skills index.",
                **({"enum": names} if names else {}),
            }
        },
        "required": ["name"],
    }


def _tool_search_parameters() -> dict:
    return {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Non-empty capability, domain prefix, or exact tool name.",
            },
            "limit": {
                "type": "integer",
                "description": (
                    f"Number of results to activate, from 1 to {SEARCH_LIMIT_MAX}. "
                    f"Defaults to {SEARCH_LIMIT_DEFAULT}."
                ),
                "minimum": 1,
                "maximum": SEARCH_LIMIT_MAX,
                "default": SEARCH_LIMIT_DEFAULT,
            },
            "offset": {
                "type": "integer",
                "description": "Zero-based result offset for pagination. Defaults to 0.",
                "minimum": 0,
                "default": 0,
            },
        },
        "required": ["query"],
    }


async def _handle_skill_load(args: dict, ctx: LocalToolContext) -> dict:
    return await skill_load(args.get("name", ""), ctx.turn_state)


async def _handle_tool_search(args: dict, ctx: LocalToolContext) -> dict:
    return await tool_search(
        args.get("query", ""),
        args.get("limit", SEARCH_LIMIT_DEFAULT),
        args.get("offset", 0),
        ctx.turn_state,
    )


TOOLS = [
    LocalTool(
        name="skill_load",
        description=_skill_load_description,
        arguments=_skill_load_parameters,
        handler=_handle_skill_load,
    ),
    LocalTool(
        name="tool_search",
        description=(
            "Search the full tool catalogue and activate matching tool definitions for "
            "the rest of this turn, starting with your next response. Use this when no "
            "skill covers the operation, a needed "
            "tool is not currently visible, or a tool name from history must be loaded "
            "again. Search by capability, domain prefix, or exact tool name. Results "
            "contain short summaries rather than full schemas."
        ),
        arguments=_tool_search_parameters,
        handler=_handle_tool_search,
    ),
]
