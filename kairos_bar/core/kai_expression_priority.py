"""Deterministic utility-expression arbitration shared by UI adapters."""

from __future__ import annotations

from dataclasses import dataclass


KAI_UTILITY_PRIORITIES = {
    "rejected": 100,
    "processing": 90,
    "drag": 90,
    "completion": 70,
    "temporary": 50,
}


@dataclass(frozen=True, slots=True)
class KaiUtilityVisual:
    expression: str
    priority: int
    sequence: int
    mouth_target: float
    expires_at: float | None


class KaiExpressionPriority:
    """Select the highest-priority active visual, breaking ties by recency."""

    def __init__(self) -> None:
        self._visuals: dict[str, KaiUtilityVisual] = {}
        self._sequence = 0

    @property
    def current(self) -> KaiUtilityVisual | None:
        if not self._visuals:
            return None
        return max(
            self._visuals.values(),
            key=lambda visual: (visual.priority, visual.sequence),
        )

    @property
    def active(self) -> bool:
        return bool(self._visuals)

    @property
    def next_expiry(self) -> float | None:
        expiries = [
            visual.expires_at
            for visual in self._visuals.values()
            if visual.expires_at is not None
        ]
        return min(expiries) if expiries else None

    def has_priority_at_least(self, priority: int) -> bool:
        threshold = max(0, int(priority))
        return any(visual.priority >= threshold for visual in self._visuals.values())

    def set(
        self,
        token: str,
        expression: str,
        priority: int,
        *,
        mouth_target: float = 0.0,
        expires_at: float | None = None,
    ) -> KaiUtilityVisual:
        if not token:
            raise ValueError("utility visual token cannot be empty")
        self._sequence += 1
        visual = KaiUtilityVisual(
            expression=expression,
            priority=max(0, int(priority)),
            sequence=self._sequence,
            mouth_target=float(mouth_target),
            expires_at=expires_at,
        )
        self._visuals[token] = visual
        return visual

    def remove(self, token: str) -> bool:
        return self._visuals.pop(token, None) is not None

    def clear(self) -> None:
        self._visuals.clear()

    def expired_tokens(self, now: float) -> tuple[str, ...]:
        return tuple(
            token
            for token, visual in self._visuals.items()
            if visual.expires_at is not None and visual.expires_at <= now
        )

    def timed_tokens(self) -> tuple[str, ...]:
        """Return timed tokens for the animator's explicit force-expire hook."""
        return tuple(
            token
            for token, visual in self._visuals.items()
            if visual.expires_at is not None
        )
