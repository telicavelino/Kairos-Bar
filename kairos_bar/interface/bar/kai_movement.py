"""Collision-aware, horizontal motion model for Kai.

This module is deliberately independent of GTK and the neural runtime. GTK owns
the frame scheduling and applies the returned x coordinate to the overlay child.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
from typing import Iterable


@dataclass(frozen=True)
class FreeSegment:
    """Inclusive range of x coordinates where Kai's full widget fits."""

    start: float
    end: float

    def clamp(self, value: float) -> float:
        return min(self.end, max(self.start, value))

    def contains(self, value: float) -> bool:
        return self.start - 1e-6 <= value <= self.end + 1e-6


class KaiIdleMovementPolicy:
    """Deterministic policy for occasional, bounded movement while Kai is idle.

    This policy only chooses a destination inside the current collision-free
    segment. It has no GTK, neural, personality, or expression dependencies.
    """

    IDLE_DELAY_SECONDS = 90.0
    COOLDOWN_SECONDS = 180.0
    MIN_TRAVEL_DISTANCE = 40.0
    MAX_TRAVEL_DISTANCE = 112.0
    PAUSE_MIN_SECONDS = 4.0
    PAUSE_MAX_SECONDS = 8.0

    def __init__(self, *, seed: int | None = None) -> None:
        self._random = random.Random(seed)

    def is_due(
        self,
        now: float,
        last_activity_at: float,
        last_move_at: float,
    ) -> bool:
        """Require sustained local inactivity and a long interval between moves."""
        return (
            math.isfinite(now)
            and math.isfinite(last_activity_at)
            and math.isfinite(last_move_at)
            and now - last_activity_at >= self.IDLE_DELAY_SECONDS
            and now - last_move_at >= self.COOLDOWN_SECONDS
        )

    def choose_target(self, movement: "KaiMovement") -> float | None:
        """Choose a modest target without crossing an obstacle or segment edge."""
        if not movement.configured or movement.moving:
            return None
        segment = next(
            (item for item in movement.segments if item.contains(movement.x)),
            None,
        )
        if segment is None:
            return None
        directions = []
        if movement.x - segment.start >= self.MIN_TRAVEL_DISTANCE:
            directions.append(-1.0)
        if segment.end - movement.x >= self.MIN_TRAVEL_DISTANCE:
            directions.append(1.0)
        if not directions:
            return None
        direction = self._random.choice(directions)
        available = (
            movement.x - segment.start
            if direction < 0
            else segment.end - movement.x
        )
        maximum = min(self.MAX_TRAVEL_DISTANCE, available)
        distance = self._random.uniform(self.MIN_TRAVEL_DISTANCE, maximum)
        return segment.clamp(movement.x + direction * distance)

    def pause_seconds(self) -> float:
        return self._random.uniform(self.PAUSE_MIN_SECONDS, self.PAUSE_MAX_SECONDS)


def calculate_free_segments(
    bar_width: float,
    kai_width: float,
    obstacles: Iterable[tuple[float, float]],
    *,
    clearance: float = 2.0,
) -> tuple[FreeSegment, ...]:
    """Find legal left-edge positions by subtracting real GTK obstacle bounds.

    Each obstacle is ``(x, width)`` in bar coordinates. Its blocked range is
    expanded by Kai's width and a small clearance so the widgets cannot touch.
    """
    if not all(math.isfinite(v) for v in (bar_width, kai_width, clearance)):
        return ()
    maximum_x = max(0.0, bar_width - kai_width)
    if bar_width <= 0 or kai_width <= 0:
        return ()

    blocked: list[tuple[float, float]] = []
    for raw_x, raw_width in obstacles:
        if not math.isfinite(raw_x) or not math.isfinite(raw_width) or raw_width <= 0:
            continue
        left = max(0.0, raw_x - kai_width - max(0.0, clearance))
        right = min(maximum_x, raw_x + raw_width + max(0.0, clearance))
        if right >= left:
            blocked.append((left, right))
    blocked.sort()

    merged: list[list[float]] = []
    for left, right in blocked:
        if merged and left <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], right)
        else:
            merged.append([left, right])

    free: list[FreeSegment] = []
    cursor = 0.0
    for left, right in merged:
        if left > cursor + 1e-6:
            free.append(FreeSegment(cursor, left))
        cursor = max(cursor, right)
    if cursor < maximum_x - 1e-6:
        free.append(FreeSegment(cursor, maximum_x))
    # With no obstacles, the entire interval is free. With an obstacle that
    # touches an edge, a zero-length position can still be a safe resting point.
    if not merged:
        free.append(FreeSegment(0.0, maximum_x))
    elif not free and len(merged) == 1:
        left, right = merged[0]
        if left > 0:
            free.append(FreeSegment(0.0, 0.0))
        elif right < maximum_x:
            free.append(FreeSegment(maximum_x, maximum_x))
    return tuple(free)


class KaiMovement:
    """One-owner movement coordinator with acceleration and collision bounds."""

    NORMAL_SPEED = 150.0
    RUN_SPEED = 460.0
    MANUAL_DRAG_SPEED = 1_200.0
    ACCELERATION = 900.0
    MANUAL_DRAG_ACCELERATION = 5_000.0
    RETURN_SPRING_STIFFNESS = 100.0
    RETURN_SPRING_DAMPING = 14.0
    ARRIVAL_DISTANCE = 0.55
    STOP_SPEED = 4.0
    RETURN_STOP_SPEED = 1.0

    PRIORITIES = {
        "rest": 0,
        "wander": 1,
        "manual_drag": 2,
        "drag": 10,
        "petting_refusal": 5,
        "safe_browsing": 25,
        "receive": 30,
        "processing": 40,
    }

    def __init__(self) -> None:
        self.x = 0.0
        self.velocity = 0.0
        self.bar_width = 0.0
        self.kai_width = 0.0
        self.segments: tuple[FreeSegment, ...] = ()
        self._active_segment: FreeSegment | None = None
        self._rest_x = 0.0
        self._owner = "rest"
        self._priority = self.PRIORITIES["rest"]
        self._target_x = 0.0
        self._running = False
        self._configured = False
        self._spring_returning = False

    @property
    def owner(self) -> str:
        return self._owner

    @property
    def target_x(self) -> float:
        return self._target_x

    @property
    def configured(self) -> bool:
        return self._configured

    @property
    def returning(self) -> bool:
        return self._spring_returning

    @property
    def moving(self) -> bool:
        return self._configured and (
            abs(self._target_x - self.x) > self.ARRIVAL_DISTANCE
            or abs(self.velocity) > (
                self.RETURN_STOP_SPEED if self._spring_returning else self.STOP_SPEED
            )
        )

    def configure(
        self,
        bar_width: float,
        kai_width: float,
        obstacles: Iterable[tuple[float, float]],
        *,
        clearance: float = 2.0,
    ) -> tuple[FreeSegment, ...]:
        """Recalculate legal regions from current widget geometry."""
        old_x = self.x
        old_owner = self._owner
        old_target = self._target_x
        old_running = self._running
        old_spring_returning = self._spring_returning
        had_geometry = self._configured
        self.bar_width = max(0.0, float(bar_width))
        self.kai_width = max(0.0, float(kai_width))
        self.segments = calculate_free_segments(
            self.bar_width,
            self.kai_width,
            obstacles,
            clearance=clearance,
        )
        self._configured = bool(self.segments)
        if not self.segments:
            self.velocity = 0.0
            self._active_segment = None
            self._target_x = min(max(0.0, old_x), max(0.0, self.bar_width - self.kai_width))
            self._spring_returning = False
            return self.segments

        center = max(0.0, (self.bar_width - self.kai_width) / 2.0)
        home_segment = min(self.segments, key=lambda s: abs(s.clamp(center) - center))
        self._rest_x = home_segment.clamp(center)
        current_segment = (
            min(self.segments, key=lambda s: abs(s.clamp(old_x) - old_x))
            if had_geometry
            else home_segment
        )
        self._active_segment = current_segment
        self.x = current_segment.clamp(old_x if had_geometry else self._rest_x)
        # If a layout change placed Kai inside a newly introduced obstacle, move
        # to the nearest legal point immediately rather than rendering overlap.
        if had_geometry and not current_segment.contains(old_x):
            self.x = current_segment.clamp(old_x)
            self.velocity = 0.0

        self._owner = old_owner if old_owner != "rest" else "rest"
        self._priority = self.PRIORITIES.get(self._owner, 0)
        self._spring_returning = old_spring_returning and self._owner == "rest"
        if old_owner == "rest":
            self._target_x = self._segment_clamp(self._rest_x)
            self._running = False
        else:
            self._target_x = self._segment_clamp(old_target)
            self._running = old_running
        if self._spring_returning and not self.moving:
            self._spring_returning = False
        return self.segments

    def _segment_clamp(self, value: float) -> float:
        if self._active_segment is None:
            return self.x
        return self._active_segment.clamp(value)

    def nearest_safe_x(self, value: float) -> float | None:
        if not self.segments:
            return None
        return min(self.segments, key=lambda s: abs(s.clamp(value) - value)).clamp(value)

    def request(
        self,
        owner: str,
        target_x: float,
        *,
        priority: int | None = None,
        running: bool = False,
    ) -> bool:
        """Request a destination; lower-priority owners cannot take control."""
        if not math.isfinite(target_x) or not self._configured:
            return False
        requested_priority = self.PRIORITIES.get(owner, 0) if priority is None else priority
        if owner != self._owner and requested_priority < self._priority:
            return False
        safe_x = self._segment_clamp(target_x)
        self._owner = owner
        self._priority = requested_priority
        self._target_x = safe_x
        self._running = bool(running)
        self._spring_returning = False
        return True

    def hold(self, owner: str, *, priority: int | None = None) -> bool:
        """Pin Kai at its current safe location under one named owner."""
        accepted = self.request(owner, self.x, priority=priority, running=False)
        if accepted:
            self.velocity = 0.0
            self._target_x = self.x
            self._spring_returning = False
        return accepted

    def release(self, owner: str) -> bool:
        """Release a matching owner and return toward the reachable rest point."""
        if owner != self._owner:
            return False
        was_manual_drag = owner == "manual_drag"
        self._owner = "rest"
        self._priority = self.PRIORITIES["rest"]
        self._running = False
        if self._active_segment is not None:
            self._target_x = self._active_segment.clamp(self._rest_x)
        else:
            self._target_x = self.x
        self._spring_returning = was_manual_drag
        if self._spring_returning and not self.moving:
            self._spring_returning = False
        return True

    def cancel(self, owner: str) -> bool:
        """Stop a matching owner in place without starting a return movement."""
        if owner != self._owner:
            return False
        self._owner = "rest"
        self._priority = self.PRIORITIES["rest"]
        self._target_x = self.x
        self._running = False
        self.velocity = 0.0
        self._spring_returning = False
        return True

    def advance(self, elapsed_seconds: float) -> float:
        """Advance physics with bounded elapsed time; return the new x coordinate."""
        if not self._configured or not self.moving or self._active_segment is None:
            self.velocity = 0.0 if not self.moving else self.velocity
            return self.x
        if not math.isfinite(elapsed_seconds) or elapsed_seconds <= 0:
            return self.x
        dt = min(float(elapsed_seconds), 0.1)
        if self._spring_returning:
            acceleration = (
                self.RETURN_SPRING_STIFFNESS * (self._target_x - self.x)
                - self.RETURN_SPRING_DAMPING * self.velocity
            )
            self.velocity += acceleration * dt
            next_x = self.x + self.velocity * dt
            clamped_x = self._active_segment.clamp(next_x)
            if clamped_x != next_x:
                self.velocity = 0.0
            self.x = clamped_x
            if (
                abs(self._target_x - self.x) <= self.ARRIVAL_DISTANCE
                and abs(self.velocity) <= self.RETURN_STOP_SPEED
            ):
                self.x = self._target_x
                self.velocity = 0.0
                self._spring_returning = False
            return self.x

        distance = self._target_x - self.x
        if abs(distance) <= self.ARRIVAL_DISTANCE and abs(self.velocity) <= self.STOP_SPEED:
            self.x = self._target_x
            self.velocity = 0.0
            return self.x

        direction = 1.0 if distance > 0 else -1.0
        if self._owner == "manual_drag":
            speed_limit = self.MANUAL_DRAG_SPEED
            acceleration_limit = self.MANUAL_DRAG_ACCELERATION
        else:
            speed_limit = self.RUN_SPEED if self._running else self.NORMAL_SPEED
            acceleration_limit = self.ACCELERATION
        braking_speed = math.sqrt(max(0.0, 2.0 * acceleration_limit * abs(distance)))
        desired_velocity = direction * min(speed_limit, braking_speed)
        velocity_delta = desired_velocity - self.velocity
        max_delta = acceleration_limit * dt
        self.velocity += min(max_delta, max(-max_delta, velocity_delta))

        next_x = self.x + self.velocity * dt
        if (self._target_x - self.x) * (self._target_x - next_x) <= 0:
            next_x = self._target_x
            self.velocity = 0.0
        self.x = self._active_segment.clamp(next_x)
        if abs(self._target_x - self.x) <= self.ARRIVAL_DISTANCE and abs(self.velocity) <= self.STOP_SPEED:
            self.x = self._target_x
            self.velocity = 0.0
        return self.x


def vertical_drift_offset(
    elapsed: float,
    *,
    max_amplitude: float = 2.0,
    intensity: float = 1.0,
) -> float:
    """Compute a subtle, non-mechanical vertical bobbing offset within safe bounds."""
    if not math.isfinite(elapsed) or not math.isfinite(max_amplitude) or not math.isfinite(intensity):
        return 0.0
    amp = max(0.0, min(3.0, float(max_amplitude))) * max(0.0, min(1.5, float(intensity)))
    if amp <= 0.0:
        return 0.0
    # Combine two incommensurate frequencies with a smooth envelope so motion
    # feels organic rather than a rigid metronome loop.
    raw = 0.65 * math.sin(elapsed * 1.15) + 0.35 * math.sin(elapsed * 0.53 + 1.1)
    return max(-amp, min(amp, raw * amp))
