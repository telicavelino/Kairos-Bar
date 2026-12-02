"""Translate observed Kai-specific UI events into original network inputs.

This module has no GTK, NumPy, desktop-monitoring, or text-input dependency.
Only the click and drag events already handled by ``KaiWidget`` are mapped.
"""

from __future__ import annotations

import math
import time


POKE_PULSE_SECONDS = 0.20


class KaiStimuli:
    """Small, GTK-independent adapter for direct interactions with Kai."""

    def __init__(self) -> None:
        self._poke_until = 0.0
        self._poke_intensity = 0.0
        self._dragging_file = False

    def record_click(self, *, now: float | None = None, intensity: float = 1.0) -> None:
        """Record one real click on Kai as a short ``POKE`` pulse."""
        value = float(intensity)
        if not math.isfinite(value):
            raise ValueError("stimulus intensity must be finite")
        value = min(1.0, max(0.0, value))
        timestamp = time.monotonic() if now is None else float(now)
        if not math.isfinite(timestamp):
            raise ValueError("stimulus timestamp must be finite")
        if value == 0.0:
            return
        self._poke_until = max(self._poke_until, timestamp + POKE_PULSE_SECONDS)
        self._poke_intensity = max(self._poke_intensity, value)

    def set_file_dragging(self, active: bool) -> None:
        """Reflect whether GTK currently reports a file dragged over Kai."""
        self._dragging_file = bool(active)

    def snapshot(self, *, now: float | None = None) -> dict[str, float]:
        """Return only active, observed channels; absent events remain absent."""
        timestamp = time.monotonic() if now is None else float(now)
        if not math.isfinite(timestamp):
            raise ValueError("stimulus timestamp must be finite")

        result: dict[str, float] = {}
        if timestamp < self._poke_until:
            result["POKE"] = self._poke_intensity
        else:
            self._poke_intensity = 0.0
        if self._dragging_file:
            result["DRAG"] = 1.0
        return result

    def reset(self) -> None:
        """Clear transient input state when Kai leaves the mapped interface."""
        self._poke_until = 0.0
        self._poke_intensity = 0.0
        self._dragging_file = False
