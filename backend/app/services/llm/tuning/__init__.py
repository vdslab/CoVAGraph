"""Parameter tuning sessions: one re-runnable pipeline, adjusted by words or a panel.

A session is built from calls that already ran successfully in the current turn
(their effective, hook-normalized arguments), plus 1–4 fields the model picked.
The agent (`apply_parameter_tuning`) and the panel (`POST .../apply`) both go
through `apply()`, so they share one state. See ADR 0016.
"""

from .forms import (
    ApplyRequest,
    ParameterChange,
    TuningError,
    TuningExecutionError,
    TuningField,
    TuningForm,
    TuningInactive,
    coerce_value,
)
from .offer import (
    confirmed_block,
    context_block,
    offer_hint,
    offerable_pipeline,
    unreported_confirmation,
)
from .panel import (
    active_tuning,
    confirm,
    latest_confirmed,
    present_tuning,
    serialize_tuning,
)
from .pipeline import apply, apply_from_agent, rewind
from .scope import (
    APPLY_TOOL,
    OFFER_TOOL,
    is_rendering_tool,
    is_tunable_tool,
)

__all__ = [
    "APPLY_TOOL",
    "OFFER_TOOL",
    "ApplyRequest",
    "ParameterChange",
    "TuningError",
    "TuningExecutionError",
    "TuningField",
    "TuningForm",
    "TuningInactive",
    "active_tuning",
    "apply",
    "apply_from_agent",
    "coerce_value",
    "confirm",
    "confirmed_block",
    "context_block",
    "is_rendering_tool",
    "is_tunable_tool",
    "latest_confirmed",
    "offer_hint",
    "offerable_pipeline",
    "unreported_confirmation",
    "present_tuning",
    "rewind",
    "serialize_tuning",
]
