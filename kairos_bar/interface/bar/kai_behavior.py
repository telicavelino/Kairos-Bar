"""Compatibility import for the interface-independent Kai behavior model."""

from kairos_bar.core.kai_behavior import (
    MOTOR_EXPRESSIONS,
    NON_VISUAL_MOTORS,
    BehaviorResolution,
    KaiBehavior,
)

__all__ = [
    "BehaviorResolution",
    "KaiBehavior",
    "MOTOR_EXPRESSIONS",
    "NON_VISUAL_MOTORS",
]
