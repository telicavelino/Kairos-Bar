"""Translate decoded neural motors into Kai's persistent emotional expressions.

This layer has no GTK, Cairo, NumPy, or neural-network dependency. The GTK
adapter calls it on the main thread after ``GLib.idle_add`` delivers a decoder
change. Unknown and physical-decision motors are deliberately suppressed.
"""

from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Callable


MOTOR_EXPRESSIONS: dict[str, str] = {
    "STARTLE": "surprised",
    "WATCH": "attentive",
    "CHEER": "happy",
    "SETTLE": "calm",
    "DROWSE": "sleepy",
    "ANGRY": "angry",
    "SAD": "melancholic",
}

# These are decision/body outputs in the original motor table. Kai has no
# equivalent physical actions, so they must never be translated into motion.
NON_VISUAL_MOTORS = frozenset(
    {"SENTAR", "FUGIR", "CARTAZ", "CANTO", "TRAVESSURA", "PAPEL", "ACEITAR"}
)


@dataclass(frozen=True)
class BehaviorResolution:
    """A decoded motor and its intentionally conservative visual result."""

    motor: str | None
    expression: str
    kind: str  # "emotion", "idle", "non_visual", or "unknown"


class KaiBehavior:
    """Map a decoder state to one expression without replaying duplicate states."""

    def __init__(self, apply_expression: Callable[[str], object]) -> None:
        self._apply_expression = apply_expression
        self._owner_thread = threading.get_ident()
        self._last_expression: str | None = None
        self.latest_resolution = BehaviorResolution(None, "neutral", "idle")

    @staticmethod
    def resolve_motor(motor: str | None) -> BehaviorResolution:
        if motor is None:
            return BehaviorResolution(None, "neutral", "idle")

        normalized = motor.strip().upper() if isinstance(motor, str) else ""
        expression = MOTOR_EXPRESSIONS.get(normalized)
        if expression is not None:
            return BehaviorResolution(normalized, expression, "emotion")
        if normalized == "WANDER" or normalized in NON_VISUAL_MOTORS:
            return BehaviorResolution(normalized, "neutral", "non_visual")
        return BehaviorResolution(normalized or None, "neutral", "unknown")

    def receive_motor(self, motor: str | None) -> BehaviorResolution:
        """Resolve a motor on the GTK owner thread and apply only real changes."""
        if threading.get_ident() != self._owner_thread:
            raise RuntimeError("Kai behavior mapping must run on the GTK thread")

        resolution = self.resolve_motor(motor)
        self.latest_resolution = resolution
        # Idle and non-visual outputs mean no new emotion. Keep the last
        # stimulus-driven mood until another emotional motor replaces it.
        if resolution.kind == "emotion" and resolution.expression != self._last_expression:
            self._apply_expression(resolution.expression)
            self._last_expression = resolution.expression
        return resolution

    def reset(self) -> None:
        """Return to neutral and forget the last visual state."""
        if threading.get_ident() != self._owner_thread:
            raise RuntimeError("Kai behavior mapping must run on the GTK thread")
        self.latest_resolution = BehaviorResolution(None, "neutral", "idle")
        if self._last_expression != "neutral":
            self._apply_expression("neutral")
        self._last_expression = "neutral"

    def invalidate_visual_state(self) -> None:
        """Allow the current neural state to be re-applied after a utility ends."""
        if threading.get_ident() != self._owner_thread:
            raise RuntimeError("Kai behavior mapping must run on the GTK thread")
        self._last_expression = None
