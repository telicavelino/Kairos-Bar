"""Continuous affect model for Kai, inspired by Pestinha's affect layer.

This module is deliberately independent from GTK and the neural worker. Neural
motors set an affective target; ``advance`` evolves valence/arousal smoothly and
classifies the resulting state for the visual controller.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable


# Audited motor vectors from the original Pestinha emotion model.
# Each pair is (valence, arousal), normalized to [-1, 1].
MOTOR_AFFECT_VECTORS: dict[str, tuple[float, float]] = {
    "CHEER": (0.9, 0.8),
    "ANGRY": (-0.9, 0.9),
    "SAD": (-0.9, -0.6),
    "SETTLE": (0.6, -0.45),
    "DROWSE": (0.0, -0.8),
    "WATCH": (0.0, 0.3),
    "WANDER": (0.25, 0.55),
}


@dataclass(frozen=True, slots=True)
class AffectSnapshot:
    valence: float
    arousal: float
    target_valence: float
    target_arousal: float
    expression: str
    motor: str | None
    changed_at: float


class KaiAffectEngine:
    """Smooth continuous affect and classify it with transition dwell.

    ``tau`` and ``dwell`` follow the audited Pestinha defaults (about 5 s and
    1.5 s). A caller may inject a clock for deterministic tests.
    """

    def __init__(
        self,
        *,
        tau: float = 5.0,
        dwell: float = 1.5,
        clock: Callable[[], float],
        initial_valence: float = 0.0,
        initial_arousal: float = 0.0,
    ) -> None:
        if not math.isfinite(tau) or tau <= 0:
            raise ValueError("tau must be positive and finite")
        if not math.isfinite(dwell) or dwell < 0:
            raise ValueError("dwell must be finite and non-negative")
        self.tau = float(tau)
        self.dwell = float(dwell)
        self._clock = clock
        now = float(clock())
        self.valence = self._clamp(initial_valence)
        self.arousal = self._clamp(initial_arousal)
        self.target_valence = self.valence
        self.target_arousal = self.arousal
        self.motor: str | None = None
        self.expression = self._classify(self.valence, self.arousal, None)
        self.changed_at = now
        self._last_advance = now
        self._candidate: str | None = None
        self._candidate_since = now

    @staticmethod
    def _clamp(value: float) -> float:
        value = float(value)
        if not math.isfinite(value):
            raise ValueError("affect values must be finite")
        return min(1.0, max(-1.0, value))

    @staticmethod
    def _classify(valence: float, arousal: float, motor: str | None) -> str:
        # Preserve two meaningful low-arousal motor identities without letting
        # an old motor permanently pin the mood after affect has moved away.
        if motor == "DROWSE" and arousal <= -0.45:
            return "sleepy"
        if valence >= 0.25:
            return "happy" if arousal >= 0.25 else "content"
        if valence <= -0.25:
            return "angry" if arousal >= 0.25 else "melancholic"
        if arousal >= 0.25:
            return "curious"
        return "calm"

    def receive_motor(self, motor: str | None, *, urgent: bool = False) -> AffectSnapshot:
        """Set the affect target from a decoded neural motor, then advance."""
        normalized = motor.strip().upper() if isinstance(motor, str) else None
        vector = MOTOR_AFFECT_VECTORS.get(normalized or "")
        if vector is None:
            return self.advance()
        self.motor = normalized
        self.target_valence, self.target_arousal = vector
        return self.advance(urgent=urgent)

    def set_target(self, valence: float, arousal: float, *, urgent: bool = False) -> AffectSnapshot:
        """Set a non-neural target (e.g. persistent Bible-absence frustration)."""
        self.motor = None
        self.target_valence = self._clamp(valence)
        self.target_arousal = self._clamp(arousal)
        return self.advance(urgent=urgent)

    def apply_stimulus(
        self, valence_delta: float, arousal_delta: float, *, urgent: bool = False
    ) -> AffectSnapshot:
        """Accumulate a bounded stimulus without replacing the underlying mood."""
        self.motor = None
        self.target_valence = self._clamp(self.target_valence + valence_delta)
        self.target_arousal = self._clamp(self.target_arousal + arousal_delta)
        return self.advance(urgent=urgent)

    def advance(self, *, now: float | None = None, urgent: bool = False) -> AffectSnapshot:
        """Advance exponential smoothing and update the stable expression."""
        current = float(self._clock() if now is None else now)
        if not math.isfinite(current):
            raise ValueError("clock value must be finite")
        dt = max(0.0, current - self._last_advance)
        k = 1.0 - math.exp(-dt / self.tau)
        self.valence += (self.target_valence - self.valence) * k
        self.arousal += (self.target_arousal - self.arousal) * k
        self._last_advance = max(self._last_advance, current)

        candidate = self._classify(self.valence, self.arousal, self.motor)
        if candidate == self.expression:
            self._candidate = None
        elif urgent:
            self.expression = candidate
            self.changed_at = current
            self._candidate = None
        else:
            if candidate != self._candidate:
                self._candidate = candidate
                self._candidate_since = current
            elif current - self._candidate_since >= self.dwell:
                self.expression = candidate
                self.changed_at = current
                self._candidate = None

        return self.snapshot()

    def snapshot(self) -> AffectSnapshot:
        return AffectSnapshot(
            valence=self.valence,
            arousal=self.arousal,
            target_valence=self.target_valence,
            target_arousal=self.target_arousal,
            expression=self.expression,
            motor=self.motor,
            changed_at=self.changed_at,
        )
