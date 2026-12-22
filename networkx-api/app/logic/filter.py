import difflib
from typing import Any, Dict, Iterable, List, Optional, Set

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.logic.attributes import load_node_attribute_values
from app.logic.subgraph import create_subgraph_from_nodes
from app.schemas.filter import AttributeCondition
from common import models

logger = get_logger(__name__)

# How many existing values an empty result lists.
NO_MATCH_VALUES_SHOWN = 10


def create_subgraph_by_filter(
    network_id: int,
    conditions: List[AttributeCondition],
    suffix: str,
    db: Session,
    preserve_layout: bool = False,
    description: str = None,
):
    """Creates a subgraph based on a list of attribute conditions.

    Conditions are combined with AND logic.
    Within a condition, ranges and categories are combined with OR logic.
    """
    logger.info(
        f"Filtering nodes in network {network_id} with {len(conditions)} conditions "
        f"(preserve_layout={preserve_layout})"
    )

    # Start with all node IDs in the network
    all_query = db.query(models.Node.node_id).filter(
        models.Node.network_id == network_id
    )
    candidate_node_ids = set([res[0] for res in all_query.all()])

    if not candidate_node_ids:
        logger.warning(f"Network {network_id} has no nodes.")
        raise ValueError("Network has no nodes.")

    # Iterate through each condition and intersect the results (AND logic)
    for condition in conditions:
        matched_ids = _get_nodes_matching_condition(network_id, condition, db)
        candidate_node_ids &= matched_ids

        if not candidate_node_ids:
            logger.info("Filter resulted in 0 nodes.")
            break

    if not candidate_node_ids:
        raise ValueError("No nodes match the specified filter criteria.")

    if description is None:
        description = _generate_filter_description(conditions)

    return create_subgraph_from_nodes(
        network_id,
        list(candidate_node_ids),
        db,
        suffix=suffix,
        preserve_layout=preserve_layout,
        description=description,
    )


def _generate_filter_description(conditions: List[AttributeCondition]) -> str:
    """Generates a human-readable description from filter conditions."""
    desc_parts = []
    for cond in conditions:
        cond_parts = []
        if cond.categories:
            cats = ", ".join([f"'{c}'" for c in cond.categories])
            cond_parts.append(f"IN [{cats}]")

        if cond.ranges:
            for rng in cond.ranges:
                if rng.min is not None and rng.max is not None:
                    cond_parts.append(f"{rng.min} <= x <= {rng.max}")
                elif rng.min is not None:
                    cond_parts.append(f"x >= {rng.min}")
                elif rng.max is not None:
                    cond_parts.append(f"x <= {rng.max}")

        cond_str = " OR ".join(cond_parts)
        desc_parts.append(f"attribute '{cond.attribute_name}' ({cond_str})")

    return "Filtered by: " + " AND ".join(desc_parts)


def _unknown_attribute_message(network_id: int, name: str, db: Session) -> str:
    """Why a condition cannot run, with the names it could have used (ADR 0080)."""
    known = sorted(
        row[0]
        for row in db.query(models.NodeAttribute.attribute_name).filter(
            models.NodeAttribute.network_id == network_id
        )
    )
    by_lower = {candidate.lower(): candidate for candidate in known}
    close = difflib.get_close_matches(name.lower(), list(by_lower), n=1)
    hint = f" Did you mean '{by_lower[close[0]]}'?" if close else ""
    return (
        f"Node attribute '{name}' does not exist in network {network_id}.{hint} "
        f"Available: {', '.join(known) or '(none)'}."
    )


def _no_match_note(
    network_id: int, conditions: List[AttributeCondition], db: Session
) -> Optional[str]:
    """For an empty result, the requested values that the data does not hold.

    "Nobody matches" and "that value does not exist" look alike as a count of 0,
    and only the second is a mistake to correct.
    """
    notes = []
    for condition in conditions:
        if not condition.categories:
            continue
        values = load_node_attribute_values(network_id, condition.attribute_name, db)
        held = sorted({str(value) for value in values.values()})
        numbers = {
            float(value) for value in values.values() if isinstance(value, (int, float))
        }

        def exists(category) -> bool:
            if str(category) in held:
                return True
            try:
                return float(category) in numbers
            except ValueError:
                return False

        missing = [str(c) for c in condition.categories if not exists(c)]
        if missing:
            shown = ", ".join(held[:NO_MATCH_VALUES_SHOWN])
            more = len(held) - NO_MATCH_VALUES_SHOWN
            notes.append(
                f"'{condition.attribute_name}' has no value {', '.join(missing)}. "
                f"Its values are: {shown}{f' and {more} more' if more > 0 else ''}."
            )
    return " ".join(notes) or None


def _get_nodes_matching_condition(
    network_id: int, condition: AttributeCondition, db: Session
) -> Set[str]:
    """Finds node IDs that match a single attribute condition."""
    attr_name = condition.attribute_name

    # 1. Find the Attribute ID
    attr_record = (
        db.query(models.NodeAttribute)
        .filter(
            models.NodeAttribute.network_id == network_id,
            models.NodeAttribute.attribute_name == attr_name,
        )
        .first()
    )

    if not attr_record:
        raise ValueError(_unknown_attribute_message(network_id, attr_name, db))

    attr_id = attr_record.id

    # 2. Build Query for Values
    # We join NodeAttributeValue with NodeTextAttributeValue and NodeFloatAttributeValue
    query = (
        db.query(models.Node.node_id)
        .join(
            models.NodeAttributeValue,
            models.Node.id == models.NodeAttributeValue.node_id,
        )
        .filter(models.NodeAttributeValue.attribute_id == attr_id)
    )

    # Collect filters for OR logic
    filters = []

    # Categories (Exact match)
    if condition.categories:
        for cat in condition.categories:
            if isinstance(cat, str):
                filters.append(
                    models.NodeAttributeValue.text_value.has(
                        models.NodeTextAttributeValue.text_value == cat
                    )
                )
                # "3" also matches a number: a community label is stored as
                # text, a year or a code as a float.
                try:
                    number = float(cat)
                except ValueError:
                    continue
                filters.append(
                    models.NodeAttributeValue.float_value.has(
                        models.NodeFloatAttributeValue.float_value == number
                    )
                )
            else:
                # Numeric categories (treat as float exact match)
                filters.append(
                    models.NodeAttributeValue.float_value.has(
                        models.NodeFloatAttributeValue.float_value == float(cat)
                    )
                )

    # Ranges (Numeric range)
    if condition.ranges:
        for rng in condition.ranges:
            range_filter = []
            if rng.min is not None:
                range_filter.append(
                    models.NodeFloatAttributeValue.float_value >= rng.min
                )
            if rng.max is not None:
                range_filter.append(
                    models.NodeFloatAttributeValue.float_value <= rng.max
                )

            if range_filter:
                filters.append(
                    models.NodeAttributeValue.float_value.has(and_(*range_filter))
                )

    # AttributeCondition guarantees at least one category or range.
    results = query.filter(or_(*filters)).all()
    return set([res[0] for res in results])


def get_nodes_by_filter(
    network_id: int, conditions: List[AttributeCondition], db: Session
) -> List[dict]:
    """Returns a list of node details (id, label) that match the conditions.

    Does NOT create a subgraph, just lists them.
    """
    # Start with all node IDs in the network
    all_query = db.query(models.Node).filter(models.Node.network_id == network_id)

    # Use sets for intersection
    candidate_node_ids = set([node.node_id for node in all_query.all()])

    if not candidate_node_ids:
        return []

    for condition in conditions:
        matched_ids = _get_nodes_matching_condition(network_id, condition, db)
        candidate_node_ids &= matched_ids

        if not candidate_node_ids:
            return []

    # Fetch details for the remaining nodes
    final_nodes = (
        db.query(models.Node)
        .filter(
            models.Node.network_id == network_id,
            models.Node.node_id.in_(candidate_node_ids),
        )
        .all()
    )

    return [{"id": node.node_id, "label": node.label} for node in final_nodes]


def _numeric_values(network_id: int, rank_by: str, db: Session) -> Dict[str, float]:
    values = load_node_attribute_values(network_id, rank_by, db)
    if not values:
        raise ValueError(
            f"Node attribute '{rank_by}' does not exist or has no values in "
            f"network {network_id}. Compute it first (for example "
            "analysis_degree_centrality saves 'degree_centrality') and pass "
            "the saved attribute name."
        )
    numeric = {
        node: value
        for node, value in values.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    if not numeric:
        raise ValueError(
            f"Node attribute '{rank_by}' is not numeric, so it cannot rank "
            "nodes. Use `conditions` with `categories` to select by its values."
        )
    return numeric


def _ranked(node_ids: Iterable[str], numeric: Dict[str, float], order: str):
    if order not in ("desc", "asc"):
        raise ValueError(f"order must be 'desc' or 'asc', got {order!r}.")
    sign = -1 if order == "desc" else 1
    ranked = [node for node in node_ids if node in numeric]
    # Ties by node ID, so a rerun picks the same nodes.
    ranked.sort(key=lambda node: (sign * numeric[node], node))
    return ranked


def top_ranked_node_ids(
    network_id: int, node_ids: Iterable[str], rank_by: str, top_n: int, db: Session
) -> List[str]:
    """The `top_n` of `node_ids` with the highest numeric `rank_by` value.

    Ties are broken by node ID so a rerun picks the same nodes. Nodes without a
    numeric value are not ranked. The rank itself is never stored (ADR 0052):
    it would go stale when the metric is recomputed.
    """
    return _ranked(node_ids, _numeric_values(network_id, rank_by, db), "desc")[:top_n]


def list_nodes(
    network_id: int,
    conditions: List[AttributeCondition],
    db: Session,
    rank_by: Optional[str] = None,
    order: str = "desc",
    limit: int = 20,
) -> Dict[str, Any]:
    """Nodes matching `conditions`, ranked by `rank_by` when given (ADR 0053).

    The same selection language as `subgraph_extract_filter`, so a listing can
    be checked and then extracted with the same arguments. Without `rank_by`
    nodes are listed by ID.

    Returns:
        {"nodes": [{"id", "label"[, "value"]}], "count": matches, "omitted":
        matches not listed, plus `rank_by`, `order` and `unranked` (matches
        without a numeric value) when ranking}.
    """
    matches = get_nodes_by_filter(network_id, conditions, db)
    labels = {row["id"]: row["label"] for row in matches}
    result: Dict[str, Any] = {"count": len(matches)}
    if rank_by:
        numeric = _numeric_values(network_id, rank_by, db)
        ranked = _ranked(labels, numeric, order)
        shown = [
            {"id": node, "label": labels[node], "value": numeric[node]}
            for node in ranked[:limit]
        ]
        result.update(rank_by=rank_by, order=order, unranked=len(labels) - len(ranked))
    else:
        shown = [{"id": node, "label": labels[node]} for node in sorted(labels)[:limit]]
    result["nodes"] = shown
    result["omitted"] = len(matches) - len(shown)
    if not matches and (note := _no_match_note(network_id, conditions, db)):
        result["note"] = note
    return result
