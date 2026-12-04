"""Compatibility import for Kai's interface-independent movement model."""

from kairos_bar.core.kai_movement import (
    FreeSegment,
    KaiIdleMovementPolicy,
    KaiMovement,
    calculate_free_segments,
)

__all__ = [
    "FreeSegment",
    "KaiIdleMovementPolicy",
    "KaiMovement",
    "calculate_free_segments",
]
