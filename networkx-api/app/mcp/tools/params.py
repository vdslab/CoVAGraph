"""Parameter types shared by many tools, so their descriptions stay identical.

A description is prompt surface: the model reads it verbatim. Declaring a
recurring parameter once keeps every tool saying the same thing about it.
Defaults stay at each use, where the signature shows them.
"""

from typing import Annotated, Optional

from pydantic import Field

NetworkId = Annotated[int, Field(description="The ID of the network.")]

# For an analysis whose result is cached per graph state and parameters.
AnalysisForceRecompute = Annotated[
    bool,
    Field(
        description="If True, bypasses the cache and always recomputes, even if a valid cached result exists for this exact graph state and parameters. Default False preserves current auto-caching behavior."
    ),
]

# For a layout, whose cache key includes every other parameter.
LayoutForceRecompute = Annotated[
    bool,
    Field(
        description=(
            "If True, bypasses the cache and always recomputes. The cache key already includes "
            "every parameter below, so changing a parameter recomputes on its own — set this only "
            "when the user explicitly wants the same computation redone."
        )
    ),
]

# For a layout whose nodes are pushed apart after it runs (ADR 0048).
NodeSpacing = Annotated[
    Optional[float],
    Field(
        ge=1,
        le=5,
        description=(
            "How far apart remove_overlap pushes nodes, as a multiple of just touching: "
            "1.05 (default) leaves a hairline between circles, 2 a gap as wide as a "
            "node. Raise it for more room around nodes or labels. It moves nodes only "
            "where they are closer than this, and on a crowded drawing the space may run "
            "out before every pair reaches it. No effect with remove_overlap=False."
        ),
    ),
]
