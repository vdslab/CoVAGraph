from typing import Any, List, Optional, Union

from pydantic import BaseModel, Field, model_validator

# Shown whenever a condition cannot be read, so the next call can copy it.
CONDITION_FORM = (
    'Write a condition as {"attribute_name": "<name>", "categories": ["<value>"]} '
    'for exact values, or {"attribute_name": "<name>", "ranges": [{"min": 0.5}]} '
    "for numbers (min and max are inclusive; give one or both)."
)


def _reject_unknown_keys(model: type[BaseModel], data: Any) -> Any:
    """Refuse keys the model does not have, which Pydantic would drop.

    A dropped key left the condition empty, and an empty condition matched
    every node: the wrong answer came back as a success (ADR 0080).
    """
    if isinstance(data, dict):
        unknown = sorted(str(key) for key in data if key not in model.model_fields)
        if unknown:
            raise ValueError(f"Unknown key(s) {', '.join(unknown)}. {CONDITION_FORM}")
    return data


class Range(BaseModel):
    """An inclusive numeric range; give `min`, `max` or both."""

    min: Optional[float] = Field(
        default=None, description="Smallest value kept (inclusive)."
    )
    max: Optional[float] = Field(
        default=None, description="Largest value kept (inclusive)."
    )

    @model_validator(mode="before")
    @classmethod
    def _known_keys(cls, data: Any) -> Any:
        return _reject_unknown_keys(cls, data)

    @model_validator(mode="after")
    def _bounded(self) -> "Range":
        if self.min is None and self.max is None:
            raise ValueError(f"A range needs min or max. {CONDITION_FORM}")
        return self


class AttributeCondition(BaseModel):
    """One attribute and the values to keep: `categories`, `ranges` or both."""

    attribute_name: str = Field(
        description="Exact, case-sensitive name of the node attribute."
    )
    ranges: Optional[List[Range]] = Field(
        default=None,
        description='Numeric ranges to keep, e.g. [{"min": 0.5}] for 0.5 or more.',
    )
    categories: Optional[List[Union[str, float, int]]] = Field(
        default=None,
        description="Exact values to keep, always as a list, even for one value.",
    )

    @model_validator(mode="before")
    @classmethod
    def _known_keys(cls, data: Any) -> Any:
        return _reject_unknown_keys(cls, data)

    @model_validator(mode="after")
    def _selects_something(self) -> "AttributeCondition":
        if not self.ranges and not self.categories:
            raise ValueError(
                f"The condition on '{self.attribute_name}' has neither categories "
                f"nor ranges, so it selects nothing in particular. {CONDITION_FORM}"
            )
        return self
