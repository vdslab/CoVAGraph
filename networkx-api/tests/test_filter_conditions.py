"""A filter condition that cannot be read is an error, never "everything" (ADR 0080)."""

import pytest
from pydantic import ValidationError

from app.logic.filter import list_nodes
from app.mcp.tools.node.operations import node_filter
from app.schemas.filter import AttributeCondition
from common import models


@pytest.fixture
def network(db):
    net = models.Network(name="Filter")
    db.add(net)
    db.commit()
    attribute = models.NodeAttribute(network_id=net.id, attribute_name="kind")
    db.add(attribute)
    db.commit()
    for index, kind in enumerate(["x", "x", "y"]):
        node = models.Node(network_id=net.id, node_id=str(index), label=str(index))
        db.add(node)
        db.commit()
        value = models.NodeAttributeValue(node_id=node.id, attribute_id=attribute.id)
        value.text_value = models.NodeTextAttributeValue(text_value=kind)
        db.add(value)
    db.commit()
    return net.id


@pytest.mark.parametrize(
    "condition",
    [
        {"attribute_name": "kind", "operator": "==", "value": "x"},
        {"attribute_name": "kind", "numeric_ranges": [{"min": 1}]},
        {"attribute_name": "kind", "ranges": [{"gte": 1}]},
        {"attribute_name": "kind", "ranges": [{}]},
        {"attribute_name": "kind"},
        {"attribute_name": "kind", "categories": []},
    ],
)
def test_unreadable_conditions_are_refused_with_the_right_form(condition):
    with pytest.raises(ValidationError, match="Write a condition as"):
        AttributeCondition(**condition)


def _kind(value):
    return [AttributeCondition(attribute_name="kind", categories=[value])]


def test_a_matching_condition_selects_only_its_nodes(db, network):
    result = list_nodes(network, _kind("x"), db)

    assert result["count"] == 2
    assert "note" not in result


def test_an_unknown_attribute_names_the_real_ones(db, network):
    condition = AttributeCondition(attribute_name="Kind", categories=["x"])

    with pytest.raises(ValueError, match="Did you mean 'kind'.*Available: kind"):
        list_nodes(network, [condition], db)


def test_an_empty_result_says_when_the_value_does_not_exist(db, network):
    result = list_nodes(network, _kind("X"), db)

    assert result["count"] == 0
    assert "no value X" in result["note"]
    assert "x, y" in result["note"]


def test_the_schema_the_model_sees_describes_every_key():
    from pydantic import TypeAdapter

    assert node_filter is not None
    schema = TypeAdapter(AttributeCondition).json_schema()
    for definition in (schema, schema["$defs"]["Range"]):
        for prop in definition["properties"].values():
            assert prop["description"]
