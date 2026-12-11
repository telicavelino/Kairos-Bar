"""Kai — native GTK4/Cairo mascot integrated into Kairos Bar.

Responsibilities are separated across:
- KaiConfig: configurable dimensions and eye proportions.
- KaiState: facial expressions, eye shapes, blink and conditional mouth state.
- KaiRenderer: pure Cairo drawing using Spotify Green (#1DB954) with no borders or background.
- KaiAnimator: GLib-driven ~60 FPS interpolation that stops drawing ticks when idle.
- KaiWidget: Gtk.DrawingArea with DnD, click gesture and popover anchor.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import random
import time
from typing import TYPE_CHECKING, Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from kairos_bar.core.kai_affect import KaiAffectEngine
from kairos_bar.core.kai_messages import KaiMessage, KaiMessageCategory
from kairos_bar.core.kai_personality import KaiPettingTracker
from kairos_bar.core.kai_stimuli import POKE_PULSE_SECONDS, KaiStimuli
from kairos_bar.interface.bar.kai_behavior import KaiBehavior
from kairos_bar.interface.bar.kai_movement import KaiIdleMovementPolicy, KaiMovement
from kairos_bar.interface.bar.kai_runtime import KaiBehaviorCoordinator, KaiRuntime

if TYPE_CHECKING:
    from kairos_bar.interface.bar.kai_popover import KaiPopover

KAI_GREEN_HEX = "#1DB954"
KAI_GREEN_RGB = (29 / 255.0, 185 / 255.0, 84 / 255.0)
KAI_RED_HEX = "#E53935"
KAI_RED_RGB = (229 / 255.0, 57 / 255.0, 53 / 255.0)

EYE_SHAPES: dict[str, dict[str, float]] = {
    # Neutral: rounded square (w_ratio == h_ratio == 1.0)
    "neutral": {"w_ratio": 1.0, "h_ratio": 1.0, "inner": 0.0, "outer": 0.0, "dy": 0.0},
    # Incompatible drop: eyes closed into a clean horizontal rounded slit
    "rejected": {"w_ratio": 1.05, "h_ratio": 0.16, "inner": 0.0, "outer": 0.0, "dy": 0.08},
    # Subtle attentive/happy reaction during interaction
    "interacting": {"w_ratio": 1.04, "h_ratio": 0.88, "inner": 0.0, "outer": 0.0, "dy": -0.06},
    # Clear attentive eyes while dragging a file over Kai
    "drag_hover": {"w_ratio": 1.16, "h_ratio": 1.16, "inner": 0.0, "outer": 0.0, "dy": -0.10},
    # Neural expressions: use the same rounded-square eyes and Cairo geometry.
    "surprised": {"w_ratio": 1.08, "h_ratio": 1.30, "inner": 0.0, "outer": 0.0, "dy": -0.04},
    "attentive": {"w_ratio": 1.04, "h_ratio": 1.04, "inner": 0.0, "outer": 0.0, "dy": -0.04},
    "happy": {"w_ratio": 1.10, "h_ratio": 0.78, "inner": 0.0, "outer": 0.0, "dy": -0.01},
    "calm": {"w_ratio": 1.00, "h_ratio": 0.88, "inner": 0.0, "outer": 0.0, "dy": 0.02},
    "sleepy": {"w_ratio": 1.00, "h_ratio": 0.48, "inner": 0.0, "outer": 0.0, "dy": 0.10},
    "frustrated": {"w_ratio": 1.05, "h_ratio": 0.72, "inner": 0.24, "outer": 0.04, "dy": 0.02},
    # Persistent anger: stronger inward brow tilt, still only the two green squares.
    "angry": {"w_ratio": 1.08, "h_ratio": 0.70, "inner": 0.34, "outer": 0.02, "dy": 0.015},
    "melancholic": {"w_ratio": 1.00, "h_ratio": 0.82, "inner": 0.04, "outer": 0.20, "dy": 0.06},
}


def _lerp(current: float, target: float, factor: float) -> float:
    return current + (target - current) * factor


def _lerp_shape(
    current: dict[str, float],
    target: dict[str, float],
    factor: float,
) -> dict[str, float]:
    """Interpolate eye shape parameters (adapted from Pestinha's lerp_shape)."""
    return {key: _lerp(current[key], target[key], factor) for key in target}


@dataclass(frozen=True)
class KaiConfig:
    """Adjustable dimensions for Kai inside the bar."""

    width: int = 64
    height: int = 42
    eye_size: int = 16
    eye_spacing: int = 10


@dataclass
class KaiState:
    """Single source of truth for Kai's facial state."""

    expression: str = "neutral"
    current_shape: dict[str, float] = field(
        default_factory=lambda: dict(EYE_SHAPES["neutral"])
    )
    target_shape: dict[str, float] = field(
        default_factory=lambda: dict(EYE_SHAPES["neutral"])
    )
    blink_open: float = 1.0
    left_blink_open: float = 1.0
    right_blink_open: float = 1.0
    mouth_open: float = 0.0
    mouth_target: float = 0.0
    tilt: float = 0.0
    vertical_offset: float = 0.0
    red_eyes: bool = False

    def set_expression(self, expression: str) -> None:
        if expression not in EYE_SHAPES:
            expression = "neutral"
        self.expression = expression
        self.target_shape = dict(EYE_SHAPES[expression])


@dataclass(frozen=True)
class _UtilityVisual:
    expression: str
    priority: int
    sequence: int
    mouth_target: float
    expires_at: float | None


class KaiRenderer:
    """Pure Cairo renderer for Kai. Draws only eyes and conditional mouth in #1DB954."""

    @staticmethod
    def _rounded_rect_path(
        ctx, x: float, y: float, width: float, height: float, radius: float
    ) -> None:
        r = max(0.0, min(radius, width / 2.0, height / 2.0))
        ctx.new_sub_path()
        ctx.arc(x + width - r, y + r, r, -math.pi / 2.0, 0.0)
        ctx.arc(x + width - r, y + height - r, r, 0.0, math.pi / 2.0)
        ctx.arc(x + r, y + height - r, r, math.pi / 2.0, math.pi)
        ctx.arc(x + r, y + r, r, math.pi, 3.0 * math.pi / 2.0)
        ctx.close_path()

    @staticmethod
    def compute_scaled_metrics(
        width: int, height: int, config: KaiConfig
    ) -> tuple[float, float]:
        """Scale eye size and spacing uniformly so Kai fits without distorting eyes."""
        avail_w = max(8.0, float(width) - 4.0)
        avail_h = max(8.0, float(height) - 4.0)

        req_eye = max(4.0, float(config.eye_size))
        req_spacing = max(2.0, float(config.eye_spacing))

        needed_w = 2.0 * req_eye + req_spacing
        # Reserve enough vertical headroom for eyes + temporary mouth when opened
        needed_h = req_eye * 1.55

        scale = min(1.0, avail_w / needed_w, avail_h / needed_h)
        return max(3.0, req_eye * scale), max(1.5, req_spacing * scale)

    @classmethod
    def draw(
        cls,
        ctx,
        width: int,
        height: int,
        state: KaiState,
        config: KaiConfig | None = None,
    ) -> None:
        """Render Kai directly onto the bar surface without borders or background."""
        if width <= 0 or height <= 0:
            return

        cfg = config or KaiConfig()
        base_size, eye_gap = cls.compute_scaled_metrics(width, height, cfg)
        eye_center_dist = base_size + eye_gap
        center_x = width / 2.0
        ctx.save()
        ctx.translate(center_x, height / 2.0 + state.vertical_offset)
        ctx.rotate(state.tilt)
        ctx.translate(-center_x, -height / 2.0)
        # Shift eyes slightly up only while the temporary mouth is visible
        mouth_shift = state.mouth_open * (base_size * 0.18)
        center_y = (height / 2.0) - mouth_shift

        shape = state.current_shape
        eye_w = base_size * shape["w_ratio"]
        eye_y_center = center_y + shape["dy"] * base_size

        red, green, blue = KAI_RED_RGB if state.red_eyes else KAI_GREEN_RGB
        ctx.set_source_rgb(red, green, blue)

        for side in (-1.0, 1.0):
            cx = center_x + side * (eye_center_dist / 2.0)
            eye_blink = state.left_blink_open if side < 0 else state.right_blink_open
            eye_h = max(2.0, base_size * shape["h_ratio"] * state.blink_open * eye_blink)
            corner_radius = min(eye_w, eye_h) * 0.26
            x = cx - eye_w / 2.0
            y = eye_y_center - eye_h / 2.0

            ctx.save()
            cls._rounded_rect_path(ctx, x, y, eye_w, eye_h, corner_radius)

            # Optional eyelid slope clipping when eyes are open
            if state.blink_open * eye_blink > 0.5 and (shape["inner"] > 0.01 or shape["outer"] > 0.01):
                ctx.clip()
                inner_x = cx - side * (eye_w / 2.0)
                outer_x = cx + side * (eye_w / 2.0)
                ctx.move_to(inner_x - side * 2.0, y + shape["inner"] * eye_h)
                ctx.line_to(outer_x + side * 2.0, y + shape["outer"] * eye_h)
                ctx.line_to(outer_x + side * 2.0, y + eye_h + 2.0)
                ctx.line_to(inner_x - side * 2.0, y + eye_h + 2.0)
                ctx.close_path()
                ctx.fill()
            else:
                ctx.fill()
            ctx.restore()

        # Conditional mouth: completely invisible when mouth_open <= 0.01
        if state.mouth_open > 0.01:
            mouth_w = base_size * (0.62 + 0.34 * state.mouth_open)
            mouth_h = max(2.0, base_size * 0.54 * state.mouth_open)
            mouth_x = center_x - mouth_w / 2.0
            mouth_y = center_y + base_size * 0.52 - mouth_h / 2.0
            mouth_r = min(mouth_w, mouth_h) * 0.35

            ctx.save()
            cls._rounded_rect_path(ctx, mouth_x, mouth_y, mouth_w, mouth_h, mouth_r)
            ctx.set_source_rgb(red, green, blue)
            ctx.fill()
            ctx.restore()
        ctx.restore()


class KaiAnimator:
    """GLib animation controller that only runs 60 FPS ticks during visual changes."""

    FRAME_INTERVAL_MS = 16
    LERP_SPEED = 0.22
    STARTLE_LERP_SPEED = 0.38
    UTILITY_PRIORITIES = {
        "rejected": 100,
        "processing": 90,
        "drag": 90,
        "completion": 70,
        "temporary": 50,
    }

    def __init__(
        self,
        state: KaiState,
        on_redraw: Callable[[], None],
        on_utility_override: Callable[[str, bool], None] | None = None,
    ) -> None:
        self.state = state
        self._on_redraw = on_redraw
        self._on_utility_override = on_utility_override
        self._utility_tokens: set[str] = set()
        self._utility_visuals: dict[str, _UtilityVisual] = {}
        self._utility_sequence = 0
        self._shape_lerp_speed = self.LERP_SPEED
        self._frame_timer_id: int | None = None
        self._blink_timer_id: int | None = None
        self._revert_timer_id: int | None = None
        self._blink_phase = 0  # 0=idle, 1=closing, 2=opening
        self._running = False
        self._petting_direction = 0.0
        self._drag_tilt_direction = 0.0
        self._petting_started_at: float | None = None
        self._celebration_until = 0.0
        self._poke_blink_until = {"left": 0.0, "right": 0.0}
        self._poke_tilt_direction = 0.0
        self._poke_tilt_until = 0.0

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._schedule_next_blink()
        if self._has_visual_transition():
            self._ensure_frame_loop()
        self._schedule_utility_expiry()

    def stop(self) -> None:
        self._running = False
        for attr in ("_frame_timer_id", "_blink_timer_id", "_revert_timer_id"):
            source_id = getattr(self, attr)
            if source_id is not None:
                GLib.source_remove(source_id)
                setattr(self, attr, None)
        self._blink_phase = 0
        self._petting_direction = 0.0
        self._drag_tilt_direction = 0.0
        self._petting_started_at = None
        self._celebration_until = 0.0
        self._poke_blink_until = {"left": 0.0, "right": 0.0}
        self._poke_tilt_direction = 0.0
        self._poke_tilt_until = 0.0
        self.state.left_blink_open = 1.0
        self.state.right_blink_open = 1.0
        self.state.tilt = 0.0
        self.state.vertical_offset = 0.0
        had_utility_visuals = bool(self._utility_visuals)
        self._utility_visuals.clear()
        if had_utility_visuals:
            self.state.mouth_target = 0.0
            self.state.set_expression("neutral")
            self._shape_lerp_speed = self.LERP_SPEED
        for token in tuple(self._utility_tokens):
            self._set_utility_override(token, False)

    def _set_utility_override(self, token: str, active: bool) -> None:
        was_active = token in self._utility_tokens
        if active:
            self._utility_tokens.add(token)
        else:
            self._utility_tokens.discard(token)
        if was_active != active and self._on_utility_override is not None:
            self._on_utility_override(token, active)

    def has_utility_priority_at_least(self, priority: int) -> bool:
        """Report active visual operations that must outrank user interaction."""
        threshold = max(0, int(priority))
        return any(
            visual.priority >= threshold
            for visual in self._utility_visuals.values()
        )

    def trigger_expression(self, expression: str, duration_ms: int | None = None) -> None:
        """Show a direct interaction above neural expressions for a short time."""
        self._set_utility_visual(
            "temporary",
            expression,
            self.UTILITY_PRIORITIES["temporary"],
            mouth_target=0.0,
            duration_ms=duration_ms,
        )

    def set_behavior_expression(
        self,
        token: str,
        expression: str,
        priority: int,
        duration_ms: int | None = None,
    ) -> None:
        """Hold an existing expression at the caller's explicit priority."""
        if expression not in EYE_SHAPES or not token:
            return
        self._set_utility_visual(
            token,
            expression,
            max(0, int(priority)),
            mouth_target=0.0,
            duration_ms=duration_ms,
        )

    def release_behavior_expression(self, token: str) -> None:
        self._remove_utility_visual(token)

    def blink_eyes(self, sides: tuple[str, ...], duration_ms: int = 115) -> None:
        """Close only the struck eye(s), then smoothly reopen them."""
        until = time.monotonic() + max(40, int(duration_ms)) / 1000.0
        for side in sides:
            if side in self._poke_blink_until:
                self._poke_blink_until[side] = until
        # Lean very slightly toward the side that was struck.
        if sides == ("left",):
            self._poke_tilt_direction = -1.0
        elif sides == ("right",):
            self._poke_tilt_direction = 1.0
        else:
            self._poke_tilt_direction = 0.0
        self._poke_tilt_until = time.monotonic() + 0.32
        self._ensure_frame_loop()

    def set_petting_motion(self, direction: float) -> None:
        self._petting_direction = max(-1.0, min(1.0, float(direction)))
        if self._petting_started_at is None:
            self._petting_started_at = time.monotonic()
        self._ensure_frame_loop()

    def clear_petting_motion(self) -> None:
        self._petting_direction = 0.0
        self._petting_started_at = None
        self._ensure_frame_loop()

    def set_drag_motion(self, direction: float) -> None:
        """Lean the whole face in the direction the user is dragging Kai."""
        self._drag_tilt_direction = max(-1.0, min(1.0, float(direction)))
        self._ensure_frame_loop()

    def clear_drag_motion(self) -> None:
        """Release drag lean; the frame loop eases the face back to neutral."""
        self._drag_tilt_direction = 0.0
        self._ensure_frame_loop()

    def celebrate(self, duration_ms: int = 1_500) -> None:
        duration_ms = max(1, int(duration_ms))
        self._celebration_until = time.monotonic() + duration_ms / 1_000.0
        self.set_behavior_expression(
            "celebration", "surprised", priority=60, duration_ms=duration_ms
        )
        self._ensure_frame_loop()

    def trigger_mouth_test(self, open_duration_ms: int = 1200) -> None:
        """Show the existing completion animation as a utility state."""
        self._set_utility_visual(
            "completion",
            "interacting",
            self.UTILITY_PRIORITIES["completion"],
            mouth_target=1.0,
            duration_ms=open_duration_ms,
        )

    def begin_file_processing(self) -> None:
        """Hold file-processing feedback until the operation queue finishes."""
        # New work supersedes a previous completion/error animation. Register
        # processing first so neural priority never opens for an intermediate
        # frame while the older utility tokens are cleared.
        self._set_utility_visual(
            "processing",
            "interacting",
            self.UTILITY_PRIORITIES["processing"],
            mouth_target=0.0,
            duration_ms=None,
        )
        self._remove_utility_visual("completion")
        self._remove_utility_visual("rejected")

    def end_file_processing(self) -> None:
        """Release the persistent file-processing utility state."""
        self._remove_utility_visual("processing")

    def start_drag_hover(self) -> None:
        """Aumenta os olhos e abre a boca enquanto um ficheiro passa sobre o Kai."""
        self._set_utility_visual(
            "drag",
            "drag_hover",
            self.UTILITY_PRIORITIES["drag"],
            mouth_target=1.0,
            duration_ms=None,
        )
        self._remove_utility_visual("temporary")

    def end_drag_hover(self) -> None:
        """Release the DnD override without interrupting another utility state."""
        self._remove_utility_visual("drag")

    def trigger_rejected(self, duration_ms: int = 1200) -> None:
        """Close eyes without showing mouth (incompatible file reaction)."""
        self._set_utility_visual(
            "rejected",
            "rejected",
            self.UTILITY_PRIORITIES["rejected"],
            mouth_target=0.0,
            duration_ms=duration_ms,
        )

    def show_neural_expression(self, expression: str) -> bool:
        """Apply a mapped neural expression unless a utility owns the display."""
        if self._utility_tokens:
            return False
        expression = expression if expression in EYE_SHAPES else "neutral"
        changed = expression != self.state.expression or self.state.mouth_target != 0.0
        if not changed:
            return False
        self.state.set_expression(expression)
        self.state.mouth_target = 0.0
        self._shape_lerp_speed = (
            self.STARTLE_LERP_SPEED if expression == "surprised" else self.LERP_SPEED
        )
        self._ensure_frame_loop()
        return True

    def _set_utility_visual(
        self,
        token: str,
        expression: str,
        priority: int,
        *,
        mouth_target: float,
        duration_ms: int | None,
    ) -> None:
        self._utility_sequence += 1
        expires_at = (
            time.monotonic() + max(1, int(duration_ms)) / 1000.0
            if duration_ms is not None and self._running
            else None
        )
        self._utility_visuals[token] = _UtilityVisual(
            expression=expression,
            priority=priority,
            sequence=self._utility_sequence,
            mouth_target=mouth_target,
            expires_at=expires_at,
        )
        self._set_utility_override(token, True)
        self._render_highest_utility()
        self._schedule_utility_expiry()

    def _remove_utility_visual(self, token: str, *, schedule: bool = True) -> None:
        if self._utility_visuals.pop(token, None) is None:
            return
        if self._utility_visuals:
            self._render_highest_utility()
        else:
            self.state.mouth_target = 0.0
            self.state.set_expression("neutral")
            self._shape_lerp_speed = self.LERP_SPEED
            self._ensure_frame_loop()
        self._set_utility_override(token, False)
        if schedule:
            self._schedule_utility_expiry()

    def _render_highest_utility(self) -> None:
        if not self._utility_visuals:
            return
        visual = max(
            self._utility_visuals.values(),
            key=lambda item: (item.priority, item.sequence),
        )
        if self.state.expression != visual.expression:
            self.state.set_expression(visual.expression)
        if self.state.mouth_target != visual.mouth_target:
            self.state.mouth_target = visual.mouth_target
        self._shape_lerp_speed = self.LERP_SPEED
        self._ensure_frame_loop()

    def _schedule_utility_expiry(self) -> None:
        self._cancel_revert()
        if not self._running:
            return
        expiries = [
            visual.expires_at
            for visual in self._utility_visuals.values()
            if visual.expires_at is not None
        ]
        if not expiries:
            return
        delay_ms = max(1, round((min(expiries) - time.monotonic()) * 1000.0))
        self._revert_timer_id = GLib.timeout_add(delay_ms, self._expire_utility_visuals)

    def _expire_utility_visuals(self) -> bool:
        self._revert_timer_id = None
        now = time.monotonic()
        expired = [
            token
            for token, visual in self._utility_visuals.items()
            if visual.expires_at is not None and visual.expires_at <= now
        ]
        for token in expired:
            self._remove_utility_visual(token, schedule=False)
        self._schedule_utility_expiry()
        return GLib.SOURCE_REMOVE

    def _has_visual_transition(self) -> bool:
        return (
            self.state.current_shape != self.state.target_shape
            or abs(self.state.left_blink_open - 1.0) > 0.015
            or abs(self.state.right_blink_open - 1.0) > 0.015
            or abs(self.state.mouth_open - self.state.mouth_target) > 0.005
        )

    def _cancel_revert(self) -> None:
        if self._revert_timer_id is not None:
            GLib.source_remove(self._revert_timer_id)
            self._revert_timer_id = None

    def _on_close_mouth(self) -> bool:
        self._revert_timer_id = None
        self._remove_utility_visual("completion")
        return GLib.SOURCE_REMOVE

    def _on_revert_to_neutral(self) -> bool:
        self._revert_timer_id = None
        now = time.monotonic()
        expiring = [
            token
            for token, visual in self._utility_visuals.items()
            if visual.expires_at is not None and visual.expires_at <= now
        ]
        # This public callback is also retained for backwards-compatible tests
        # that force the active timed utility to finish.
        if not expiring:
            expiring = [
                token
                for token, visual in self._utility_visuals.items()
                if visual.expires_at is not None
            ]
        for token in expiring:
            self._remove_utility_visual(token, schedule=False)
        self._schedule_utility_expiry()
        return GLib.SOURCE_REMOVE

    def _schedule_next_blink(self) -> None:
        if not self._running or self._blink_timer_id is not None:
            return
        delay_ms = random.randint(2400, 5200)
        self._blink_timer_id = GLib.timeout_add(delay_ms, self._start_blink)

    def _start_blink(self) -> bool:
        self._blink_timer_id = None
        if not self._running:
            return GLib.SOURCE_REMOVE
        if self.state.expression != "rejected":
            self._blink_phase = 1
            self._ensure_frame_loop()
        else:
            self._schedule_next_blink()
        return GLib.SOURCE_REMOVE

    def _ensure_frame_loop(self) -> None:
        if self._running and self._frame_timer_id is None:
            self._frame_timer_id = GLib.timeout_add(
                self.FRAME_INTERVAL_MS, self._on_frame
            )

    def _on_frame(self) -> bool:
        if not self._running:
            self._frame_timer_id = None
            return GLib.SOURCE_REMOVE

        active = False
        now = time.monotonic()

        # 1. Blink cycle (original timing).
        if self._blink_phase == 1:
            self.state.blink_open = max(0.08, self.state.blink_open - 0.24)
            active = True
            if self.state.blink_open <= 0.09:
                self._blink_phase = 2
        elif self._blink_phase == 2:
            self.state.blink_open = min(1.0, self.state.blink_open + 0.20)
            active = True
            if self.state.blink_open >= 0.99:
                self.state.blink_open = 1.0
                self._blink_phase = 0
                self._schedule_next_blink()

        # 1b. Independent blink for the eye that received the poke.
        for side, attr in (("left", "left_blink_open"), ("right", "right_blink_open")):
            target = 0.08 if now < self._poke_blink_until[side] else 1.0
            current = getattr(self.state, attr)
            updated = _lerp(current, target, 0.42)
            if abs(updated - target) > 0.015:
                active = True
            else:
                updated = target
            setattr(self.state, attr, updated)

        # 2. Eye shape interpolation (original speed).
        next_shape = _lerp_shape(
            self.state.current_shape, self.state.target_shape, self._shape_lerp_speed
        )
        for key, value in next_shape.items():
            if abs(value - self.state.target_shape[key]) > 0.005:
                active = True
            else:
                next_shape[key] = self.state.target_shape[key]
        self.state.current_shape = next_shape

        # 3. Conditional mouth interpolation (original speed).
        if abs(self.state.mouth_open - self.state.mouth_target) > 0.005:
            self.state.mouth_open = _lerp(
                self.state.mouth_open, self.state.mouth_target, self.LERP_SPEED
            )
            active = True
        else:
            self.state.mouth_open = self.state.mouth_target

        # Keep the previous tilt response for petting, with a brief gentle lean on a poke.
        poke_tilt = (self._poke_tilt_direction * 0.12) if now < self._poke_tilt_until else 0.0
        drag_tilt = self._drag_tilt_direction * 0.14
        target_tilt = (self._petting_direction * 0.075) + drag_tilt + poke_tilt
        target_tilt = max(-0.20, min(0.20, target_tilt))
        tilt_speed = 0.48 if now < self._poke_tilt_until else 0.30
        self.state.tilt = _lerp(self.state.tilt, target_tilt, tilt_speed)
        if abs(self.state.tilt - target_tilt) > 0.001:
            active = True
        elif target_tilt == 0.0:
            self.state.tilt = 0.0
        if now < self._poke_tilt_until:
            active = True

        if self._petting_started_at is not None:
            elapsed = now - self._petting_started_at
            self.state.vertical_offset = -1.4 * abs(math.sin(elapsed * 5.0))
            active = True
        elif now < self._celebration_until:
            elapsed = max(0.0, self._celebration_until - now)
            self.state.vertical_offset = -2.8 * abs(math.sin(elapsed * 10.0))
            active = True
        else:
            self.state.vertical_offset = _lerp(self.state.vertical_offset, 0.0, 0.2)
            if abs(self.state.vertical_offset) > 0.03:
                active = True
            else:
                self.state.vertical_offset = 0.0

        self._on_redraw()

        if not active:
            self._frame_timer_id = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE


class KaiWidget(Gtk.DrawingArea):
    """GTK4 DrawingArea whose horizontal position is controlled independently.

    Phase 5 additions:
    - Gtk.GestureClick to open the popover on click.
    - self.popover: KaiPopover reference set by window.py after construction.
    """

    def __init__(self, config: KaiConfig | None = None, bar_height: int = 56) -> None:
        super().__init__()
        self.config = config or KaiConfig()
        self.state = KaiState()
        self._latest_neural_motor: str | None = None
        self.affect_engine = KaiAffectEngine(clock=time.monotonic)
        self._affect_timer_id: int | None = None
        self._bible_absence_active = False
        self.behavior_coordinator = KaiBehaviorCoordinator(self._on_neural_motor)
        self.animator = KaiAnimator(
            self.state,
            self.queue_draw,
            on_utility_override=self._on_utility_override,
        )
        self.expression_behavior = KaiBehavior(self.animator.show_neural_expression)
        self.neural_stimuli = KaiStimuli()
        self.neural_runtime = KaiRuntime(self.behavior_coordinator.receive_neural_motor)
        self.movement = KaiMovement()
        self.idle_movement_policy = KaiIdleMovementPolicy()
        self._movement_tick_id: int | None = None
        self._movement_last_tick = 0.0
        self._movement_arrival_callback: Callable[[], object] | None = None
        self._autonomous_movement_source_id = 0
        self._autonomous_pause_source_id = 0
        self._autonomous_movement_guard: Callable[[], bool] | None = None
        self._autonomous_last_move_at = (
            time.monotonic() - self.idle_movement_policy.COOLDOWN_SECONDS
        )
        self._autonomous_suspended = False
        self._autonomous_pointer_present = False
        self._shutdown = False
        self._drop_pending = False
        self._bar_drag_active = False
        self._drop_targets: list[Gtk.DropTarget] = []
        self._poke_timeout_id: int | None = None
        self._petting_tracker = KaiPettingTracker()
        self._petting_idle_seconds_at_enter = 0.0
        self._petting_tick_id = 0
        self._petting_happy_id = 0
        self._refusal_release_id = 0
        self._manual_drag_active = False
        self._manual_drag_origin_x = 0.0
        self._manual_drag_event_id = ""
        self._manual_drag_idle_seconds = 0.0
        self._suppress_drag_click = False
        self._drag_click_suppression_id: int | None = None
        self._petting_refused = False
        self._personality_event_handler: Callable[[str, dict], object] | None = None
        self._last_activity_at = time.monotonic()
        self._idle_seconds_at_pointer_entry = 0.0
        self._pointer_entered_at = 0.0
        self._last_idle_expression_at = 0.0
        # Set by window.py after both KaiWidget and KaiPopover are constructed.
        self.popover: "KaiPopover | None" = None
        self._message_handler: Callable[[KaiMessage], object] | None = None

        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.CENTER)
        self.set_hexpand(False)
        self.set_vexpand(False)
        self.set_draw_func(self._on_draw)

        self.apply_config(self.config, bar_height=bar_height)
        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)
        self.connect("destroy", lambda _w: self.shutdown())

        # --- Click to open popover ------------------------------------------
        click = Gtk.GestureClick()
        click.set_button(Gdk.BUTTON_PRIMARY)
        click.connect("released", self._on_click_released)
        self.add_controller(click)

        # A separate drag gesture means popover clicks remain ordinary clicks.
        manual_drag = Gtk.GestureDrag()
        manual_drag.set_button(Gdk.BUTTON_PRIMARY)
        manual_drag.connect("drag-begin", self._on_manual_drag_begin)
        manual_drag.connect("drag-update", self._on_manual_drag_update)
        manual_drag.connect("drag-end", self._on_manual_drag_end)
        manual_drag.connect("cancel", self._on_manual_drag_cancel)
        self.add_controller(manual_drag)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._on_pointer_enter)
        motion.connect("motion", self._on_pointer_motion)
        motion.connect("leave", self._on_pointer_leave)
        self.add_controller(motion)

    # ------------------------------------------------------------------
    # DnD handlers
    # ------------------------------------------------------------------

    def attach_drop_targets(self, bar_surface: Gtk.Widget) -> None:
        """Observe file drags over the whole bar, not only over Kai's current x."""
        for value_type in (Gio.File, Gdk.FileList):
            target = Gtk.DropTarget.new(value_type, Gdk.DragAction.COPY)
            target.connect("enter", self._on_bar_drag_enter)
            target.connect("motion", self._on_bar_drag_motion)
            target.connect("leave", self._on_bar_drag_leave)
            target.connect("drop", self._on_bar_drop)
            bar_surface.add_controller(target)
            self._drop_targets.append(target)

    def set_message_handler(
        self, handler: Callable[[KaiMessage], object] | None
    ) -> None:
        """Attach the GTK-owned message adapter without coupling Kai to its UI."""
        self._message_handler = handler

    def set_autonomous_movement_guard(
        self, guard: Callable[[], bool] | None
    ) -> None:
        """Attach a GTK-owned check for open popovers or unavailable UI state."""
        self._autonomous_movement_guard = guard

    def set_personality_event_handler(
        self, handler: Callable[[str, dict], object] | None
    ) -> None:
        """Attach deterministic local rules without coupling Kai to persistence."""
        self._personality_event_handler = handler

    def _emit_personality_event(self, event: str, **payload):
        self._last_activity_at = time.monotonic()
        if self._personality_event_handler is None:
            return None
        response = self._personality_event_handler(event, payload)
        message = getattr(response, "message", None)
        if message is not None and self._message_handler is not None:
            self._message_handler(message)
        return response

    def _petting_is_blocked(self) -> bool:
        return (
            self._bar_drag_active
            or self._manual_drag_active
            or self.movement.returning
            or self.animator.has_utility_priority_at_least(
                self.animator.UTILITY_PRIORITIES["completion"]
            )
            or self.movement.owner in {
                "manual_drag", "drag", "receive", "processing", "petting_refusal"
            }
        )

    def _on_pointer_enter(self, _controller, x: float, y: float) -> None:
        if self._petting_is_blocked():
            return
        entered_at = time.monotonic()
        self._autonomous_pointer_present = True
        self._idle_seconds_at_pointer_entry = max(
            0.0, entered_at - self._last_activity_at
        )
        self._pointer_entered_at = entered_at
        self._petting_idle_seconds_at_enter = self._idle_seconds_at_pointer_entry
        self.note_activity()
        self._petting_tracker.enter(x, y)
        self._ensure_petting_tick()

    def _on_pointer_motion(self, _controller, x: float, y: float) -> None:
        self.note_activity()
        if self._petting_is_blocked():
            self._cancel_petting()
            return
        if not self._petting_tracker.active:
            self._petting_tracker.enter(x, y)
        self._petting_tracker.move(x, y, self.get_width())
        if self._petting_tracker.confirmed:
            self.animator.set_petting_motion(self._petting_tracker.direction)
        self._ensure_petting_tick()

    def _on_pointer_leave(self, _controller) -> None:
        self._autonomous_pointer_present = False
        was_petting = self._petting_tracker.leave()
        self._stop_petting_tick()
        self.animator.clear_petting_motion()
        if self._petting_happy_id:
            GLib.source_remove(self._petting_happy_id)
            self._petting_happy_id = 0
        if was_petting and not self._petting_refused:
            self.animator.set_behavior_expression(
                "petting", "calm", priority=30, duration_ms=700
            )
            self._emit_personality_event("petting_released")
        self._petting_refused = False

    def _ensure_petting_tick(self) -> None:
        if not self._petting_tick_id and self._petting_tracker.active:
            self._petting_tick_id = GLib.timeout_add(100, self._on_petting_tick)

    def _stop_petting_tick(self) -> None:
        if self._petting_tick_id:
            GLib.source_remove(self._petting_tick_id)
            self._petting_tick_id = 0

    def _cancel_petting(self) -> None:
        self._petting_tracker.cancel()
        self._stop_petting_tick()
        self.animator.clear_petting_motion()
        if self._petting_happy_id:
            GLib.source_remove(self._petting_happy_id)
            self._petting_happy_id = 0

    def _on_petting_tick(self) -> bool:
        if self._petting_is_blocked():
            self._petting_tracker.cancel()
            self._petting_tick_id = 0
            return GLib.SOURCE_REMOVE
        event = self._petting_tracker.tick()
        if event in {"confirmed", "repeated"}:
            self.apply_affect_stimulus(0.10, 0.08)
            response = self._emit_personality_event(
                "petting_confirmed",
                event_id=f"petting-{time.time_ns()}",
                repeated=event == "repeated",
                direction=self._petting_tracker.direction,
                idle_seconds=self._petting_idle_seconds_at_enter,
            )
            if bool(getattr(response, "refuse_petting", False)):
                self._refuse_petting()
            else:
                self._petting_refused = False
                self.animator.set_behavior_expression(
                    "petting", "surprised", priority=30
                )
                self.animator.set_petting_motion(self._petting_tracker.direction)
                if self._petting_happy_id:
                    GLib.source_remove(self._petting_happy_id)
                self._petting_happy_id = GLib.timeout_add(
                    420, self._finish_petting_surprise
                )
        elif event == "short":
            self.apply_affect_stimulus(0.05, 0.03)
            self.animator.set_behavior_expression("petting", "happy", priority=30)
            self._emit_personality_event("petting_short")
        elif event == "prolonged":
            self.apply_affect_stimulus(0.08, 0.02)
            self.animator.set_behavior_expression("petting", "happy", priority=30)
            self._emit_personality_event("petting_prolonged")

        if self._petting_tracker.active:
            return GLib.SOURCE_CONTINUE
        self._petting_tick_id = 0
        return GLib.SOURCE_REMOVE

    def _finish_petting_surprise(self) -> bool:
        self._petting_happy_id = 0
        if self._petting_tracker.confirmed and not self._petting_refused:
            self.animator.set_behavior_expression("petting", "happy", priority=30)
        return GLib.SOURCE_REMOVE

    def _refuse_petting(self) -> None:
        self._petting_refused = True
        self._petting_tracker.cancel()
        self.animator.clear_petting_motion()
        self.animator.set_behavior_expression(
            "holy-book-refusal", "frustrated", priority=60, duration_ms=650
        )
        segment = next(
            (item for item in self.movement.segments if item.contains(self.movement.x)),
            None,
        )
        if segment is not None:
            target = (
                segment.start
                if self._petting_tracker.direction >= 0
                else segment.end
            )
            self.move_to_x(
                "petting_refusal", target, running=True, priority=5
            )
        if self._refusal_release_id:
            GLib.source_remove(self._refusal_release_id)
        self._refusal_release_id = GLib.timeout_add(
            1_800, self._finish_petting_refusal
        )

    def _finish_petting_refusal(self) -> bool:
        self._refusal_release_id = 0
        self.animator.set_behavior_expression(
            "holy-book-refusal", "rejected", priority=60, duration_ms=800
        )
        self.release_movement("petting_refusal")
        return GLib.SOURCE_REMOVE

    def set_bible_absence_state(self, days_absent: int) -> None:
        """Keep Bible-absence frustration in affect and protect its visual state."""
        active = days_absent > 0
        self.state.red_eyes = days_absent >= 10
        self.queue_draw()
        if active and not self._bible_absence_active:
            self.affect_engine.set_target(-0.9, 0.9, urgent=True)
        elif not active and self._bible_absence_active:
            # An explicit return to Bible reading eases the accumulated affect.
            self.affect_engine.set_target(0.35, -0.15)
        self._bible_absence_active = active
        if active:
            self.animator.set_behavior_expression(
                "bible-absence", "angry", priority=80
            )
        else:
            self.animator.release_behavior_expression("bible-absence")
        self._refresh_affect_visual()

    def on_bible_opened(self, *, celebration: bool = False) -> None:
        self.note_activity()
        # One valid Bible-opening event contributes a positive affect impulse.
        self.apply_affect_stimulus(0.20, -0.05)
        if self._refusal_release_id:
            GLib.source_remove(self._refusal_release_id)
            self._refusal_release_id = 0
        self._petting_refused = False
        self.animator.release_behavior_expression("holy-book-refusal")
        self.release_movement("petting_refusal")
        if celebration:
            self.animator.celebrate()
        else:
            self.animator.set_behavior_expression(
                "bible-return", "happy", priority=60, duration_ms=1_600
            )

    def note_activity(self) -> None:
        self._last_activity_at = time.monotonic()
        self._interrupt_autonomous_movement()

    def _autonomous_movement_available(self) -> bool:
        if (
            self._shutdown
            or self._autonomous_pointer_present
            or self._bar_drag_active
            or self._manual_drag_active
            or self._drop_pending
            or self._petting_tracker.active
            or self._petting_tracker.confirmed
            or self.movement.returning
            or self.movement.owner not in {"rest", "wander"}
            or self.behavior_coordinator.utility_active
            or self.animator.has_utility_priority_at_least(
                self.animator.UTILITY_PRIORITIES["completion"]
            )
        ):
            return False
        if self._autonomous_movement_guard is not None:
            try:
                return bool(self._autonomous_movement_guard())
            except Exception:
                return False
        return True

    def _interrupt_autonomous_movement(self, *, return_to_rest: bool = True) -> None:
        if self._autonomous_pause_source_id:
            GLib.source_remove(self._autonomous_pause_source_id)
            self._autonomous_pause_source_id = 0
        if self.movement.owner == "wander":
            if return_to_rest and not self._shutdown:
                self.release_movement("wander")
            else:
                self.movement.cancel("wander")
                self._movement_arrival_callback = None
                self._apply_movement_position()

    def _check_autonomous_movement(self, now: float | None = None) -> bool:
        """Start one short idle excursion when geometry and UI state permit it."""
        if self._shutdown:
            self._autonomous_movement_source_id = 0
            return GLib.SOURCE_REMOVE
        now = time.monotonic() if now is None else float(now)
        if not self._autonomous_movement_available():
            self._autonomous_suspended = True
            self._interrupt_autonomous_movement()
            return GLib.SOURCE_CONTINUE
        if self._autonomous_suspended:
            # Restart the quiet period after a popup, utility task, or pointer visit.
            self._last_activity_at = now
            self._autonomous_suspended = False
        if self.movement.owner == "wander":
            return GLib.SOURCE_CONTINUE
        if self.movement.moving or not self.idle_movement_policy.is_due(
            now, self._last_activity_at, self._autonomous_last_move_at
        ):
            return GLib.SOURCE_CONTINUE

        target = self.idle_movement_policy.choose_target(self.movement)
        if target is None:
            # No safe span is currently wide enough; retry only after the cooldown.
            self._autonomous_last_move_at = now
            return GLib.SOURCE_CONTINUE
        if self.move_to_x(
            "wander",
            target,
            running=False,
            priority=KaiMovement.PRIORITIES["wander"],
            on_arrival=self._on_autonomous_movement_arrival,
        ):
            self._autonomous_last_move_at = now
        return GLib.SOURCE_CONTINUE

    def _on_autonomous_movement_arrival(self) -> None:
        if (
            self.movement.owner != "wander"
            or not self._autonomous_movement_available()
            or self._autonomous_pause_source_id
        ):
            return
        pause_ms = round(self.idle_movement_policy.pause_seconds() * 1000)
        self._autonomous_pause_source_id = GLib.timeout_add(
            pause_ms, self._finish_autonomous_pause
        )

    def _finish_autonomous_pause(self) -> bool:
        self._autonomous_pause_source_id = 0
        if (
            self.movement.owner != "wander"
            or not self._autonomous_movement_available()
        ):
            self._interrupt_autonomous_movement()
            return GLib.SOURCE_REMOVE
        self.release_movement("wander")
        return GLib.SOURCE_REMOVE

    def _start_autonomous_movement_monitor(self) -> None:
        if not self._autonomous_movement_source_id and not self._shutdown:
            self._last_activity_at = time.monotonic()
            self._autonomous_movement_source_id = GLib.timeout_add_seconds(
                1, self._check_autonomous_movement
            )

    def check_idle_behavior(self, *, flow_active: bool) -> None:
        now = time.monotonic()
        if (
            not flow_active
            or self.behavior_coordinator.utility_active
            or self._petting_tracker.confirmed
            or now - self._last_activity_at < 120.0
            or now - self._last_idle_expression_at < 600.0
        ):
            return
        self._last_idle_expression_at = now
        self.animator.set_behavior_expression(
            "flow-idle", "sleepy", priority=10, duration_ms=4_500
        )

    def configure_movement(
        self,
        bar_width: float,
        kai_width: float,
        obstacles: list[tuple[float, float]],
    ) -> None:
        """Apply current measured GTK geometry to the pure movement model."""
        self.movement.configure(bar_width, kai_width, obstacles)
        self._apply_movement_position()
        if self.movement.moving:
            self._ensure_movement_tick()

    def move_to_x(
        self,
        owner: str,
        x: float,
        *,
        running: bool = False,
        priority: int | None = None,
        on_arrival: Callable[[], object] | None = None,
    ) -> bool:
        accepted = self.movement.request(
            owner, x, priority=priority, running=running
        )
        if not accepted:
            return False
        self._movement_arrival_callback = on_arrival
        if self.movement.moving:
            self._ensure_movement_tick()
        else:
            self._schedule_movement_arrival()
        return True

    def hold_movement(self, owner: str, *, priority: int | None = None) -> bool:
        accepted = self.movement.hold(owner, priority=priority)
        if accepted:
            self._movement_arrival_callback = None
            self._ensure_movement_tick()
        return accepted

    def release_movement(self, owner: str) -> bool:
        released = self.movement.release(owner)
        if released:
            self._movement_arrival_callback = None
            self._ensure_movement_tick()
        return released

    def _apply_movement_position(self) -> None:
        self.set_margin_start(max(0, round(self.movement.x)))

    def _ensure_movement_tick(self) -> None:
        if self._movement_tick_id is not None or not self.movement.moving:
            if self._movement_tick_id is None and self._movement_arrival_callback is not None:
                self._schedule_movement_arrival()
            return
        self._movement_last_tick = time.monotonic()
        self._movement_tick_id = GLib.timeout_add(16, self._on_movement_frame)

    def _schedule_movement_arrival(self) -> None:
        if self._movement_arrival_callback is None:
            return
        callback = self._movement_arrival_callback
        self._movement_arrival_callback = None
        GLib.idle_add(self._dispatch_movement_arrival, callback)

    @staticmethod
    def _dispatch_movement_arrival(callback: Callable[[], object]) -> bool:
        callback()
        return GLib.SOURCE_REMOVE

    def _on_movement_frame(self) -> bool:
        if (
            self.movement.owner == "wander"
            and not self._autonomous_movement_available()
        ):
            self._autonomous_suspended = True
            # This callback is about to be removed. Clear its id before release
            # so the return-to-rest movement can schedule a fresh frame source.
            self._movement_tick_id = None
            self._interrupt_autonomous_movement()
            return GLib.SOURCE_REMOVE
        if not self.movement.moving:
            self._movement_tick_id = None
            self._apply_movement_position()
            self._schedule_movement_arrival()
            return GLib.SOURCE_REMOVE
        now = time.monotonic()
        elapsed = now - self._movement_last_tick
        self._movement_last_tick = now
        self.movement.advance(elapsed)
        self._apply_movement_position()
        if not self.movement.moving:
            self._movement_tick_id = None
            self._schedule_movement_arrival()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _set_drag_stimulus(self, active: bool) -> None:
        self.neural_stimuli.set_file_dragging(active)
        self.neural_runtime.submit_stimuli(self.neural_stimuli.snapshot())
        if active:
            self._cancel_petting()
            self.animator.start_drag_hover()
        else:
            self.animator.end_drag_hover()

    def _on_manual_drag_begin(self, gesture, _start_x: float, _start_y: float) -> None:
        """Claim only a real primary-button drag; never convert a click to motion."""
        if (
            self.animator.has_utility_priority_at_least(
                self.animator.UTILITY_PRIORITIES["completion"]
            )
            or self._bar_drag_active
            or self._drop_pending
            or not self.movement.configured
            or not self.movement.request(
                "manual_drag", self.movement.x, running=True
            )
        ):
            self._suppress_click_for_drag()
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self._manual_drag_active = True
        self._manual_drag_origin_x = self.movement.x
        self._manual_drag_event_id = f"manual-drag-{time.time_ns()}"
        self._manual_drag_idle_seconds = max(
            0.0, time.monotonic() - self._last_activity_at
        )
        if time.monotonic() - self._pointer_entered_at <= 10.0:
            self._manual_drag_idle_seconds = max(
                self._manual_drag_idle_seconds,
                self._idle_seconds_at_pointer_entry,
            )
        self._cancel_petting()
        self.animator.set_drag_motion(0.0)
        self.note_activity()
        self._apply_movement_position()
        self._ensure_movement_tick()

    def _on_manual_drag_update(
        self, _gesture, offset_x: float, _offset_y: float
    ) -> None:
        if not self._manual_drag_active:
            return
        pointer_delta = float(offset_x)
        self.animator.set_drag_motion(max(-1.0, min(1.0, pointer_delta / 60.0)))
        self.note_activity()
        self.move_to_x(
            "manual_drag",
            self._manual_drag_origin_x + pointer_delta,
            running=True,
        )

    def _on_manual_drag_end(
        self, _gesture, offset_x: float, _offset_y: float
    ) -> None:
        if not self._manual_drag_active:
            return
        self._on_manual_drag_update(_gesture, offset_x, _offset_y)
        self._manual_drag_active = False
        self.animator.clear_drag_motion()
        self._suppress_click_for_drag()
        completed_event_id = self._manual_drag_event_id
        self._manual_drag_event_id = ""
        if self.movement.owner == "manual_drag":
            self.movement.release("manual_drag")
            self._ensure_movement_tick()
            self._emit_personality_event(
                "manual_drag_completed",
                event_id=completed_event_id,
                idle_seconds=self._manual_drag_idle_seconds,
            )
            self._manual_drag_idle_seconds = 0.0

    def _on_manual_drag_cancel(self, _gesture, _sequence) -> None:
        if not self._manual_drag_active:
            return
        self._manual_drag_active = False
        self.animator.clear_drag_motion()
        self._manual_drag_event_id = ""
        self._manual_drag_idle_seconds = 0.0
        self._suppress_click_for_drag()
        if self.movement.owner == "manual_drag":
            self.movement.release("manual_drag")
            self._ensure_movement_tick()

    def _suppress_click_for_drag(self) -> None:
        self._suppress_drag_click = True
        if self._drag_click_suppression_id is not None:
            GLib.source_remove(self._drag_click_suppression_id)
        self._drag_click_suppression_id = GLib.idle_add(
            self._clear_drag_click_suppression
        )

    def _clear_drag_click_suppression(self) -> bool:
        self._drag_click_suppression_id = None
        self._suppress_drag_click = False
        return GLib.SOURCE_REMOVE

    def _on_bar_drag_enter(self, _target, x, _y) -> Gdk.DragAction:
        self._bar_drag_active = True
        self._set_drag_stimulus(True)
        self.move_to_x("drag", x - self.get_width() / 2, running=True)
        return Gdk.DragAction.COPY

    def _on_bar_drag_motion(self, _target, x, _y) -> Gdk.DragAction:
        self._bar_drag_active = True
        self.move_to_x("drag", x - self.get_width() / 2, running=True)
        return Gdk.DragAction.COPY

    def _on_bar_drag_leave(self, _target) -> None:
        self._bar_drag_active = False
        if self._drop_pending:
            return
        self._set_drag_stimulus(False)
        self.release_movement("drag")

    def _on_bar_drop(self, _target, value, x, _y) -> bool:
        if isinstance(value, Gio.File):
            files = [value]
        elif isinstance(value, Gdk.FileList):
            files = list(value.get_files())
        else:
            return False
        if not files:
            return False
        self._drop_pending = True
        self._bar_drag_active = False
        self._set_drag_stimulus(True)

        def receive_after_arrival() -> None:
            self._drop_pending = False
            self._handle_dropped_files(files, hold_at_receive=True)

        accepted = self.move_to_x(
            "receive",
            x - self.get_width() / 2,
            running=True,
            on_arrival=receive_after_arrival,
        )
        if not accepted:
            # No safe interval or a higher-priority operation owns movement.
            self._drop_pending = False
            self._handle_dropped_files(files)
        return True

    def _on_drag_leave(self, _target) -> None:
        """Diminui e fecha a boca se o ficheiro sair de perto do Kai."""
        self._set_drag_stimulus(False)

    def _on_drop_single(self, _target, value: Gio.File, _x, _y) -> bool:
        """Recebe um Gio.File e encaminha para o handler unificado."""
        return self._handle_dropped_files([value])

    def _on_drop_multi(self, _target, value: Gdk.FileList, _x, _y) -> bool:
        """Recebe um Gdk.FileList e encaminha para o handler unificado."""
        files: list[Gio.File] = list(value.get_files())
        return self._handle_dropped_files(files)

    def _handle_dropped_files(
        self, gio_files: list[Gio.File], *, hold_at_receive: bool = False
    ) -> bool:
        """Ponto central de processamento após qualquer drop sobre o Kai.

        Extrai os caminhos locais, identifica os ficheiros e reage:
        - Ficheiros compatíveis → expressão interacting + abre popover.
        - Todos incompatíveis   → expressão rejected (sem abrir popover).
        """
        from kairos_bar.interface.bar.kai_files import identify_files

        self.neural_stimuli.set_file_dragging(False)
        self.neural_runtime.submit_stimuli(self.neural_stimuli.snapshot())
        self.animator.end_drag_hover()

        paths: list[str] = []
        for gf in gio_files:
            local = gf.get_path()
            if local:
                paths.append(local)

        if not paths:
            if hold_at_receive:
                self.release_movement("receive")
            return False

        infos = identify_files(paths)
        compatible = [i for i in infos if i.is_compatible]
        incompatible = [i for i in infos if not i.is_compatible]

        if not compatible:
            # Todos incompatíveis
            self.animator.trigger_rejected(1400)
            if self.popover is not None:
                self.popover.notify_incompatible([i.filename for i in incompatible])
            if self._message_handler is not None:
                names = ", ".join(info.filename for info in incompatible[:3])
                if len(incompatible) > 3:
                    names += f" e mais {len(incompatible) - 3}"
                self._message_handler(KaiMessage(
                    id=f"file-rejection:{time.monotonic_ns()}",
                    category=KaiMessageCategory.UTILITY,
                    title="Formato não suportado",
                    body=names,
                    priority=100,
                    duration_ms=6_000,
                    source="file_drop",
                ))
            if hold_at_receive:
                self.release_movement("receive")
            return True

        # Pelo menos um compatível: o estado de DnD já foi libertado acima.
        if self.popover is not None:
            # Passar apenas ficheiros identificados (compatíveis + incompatíveis)
            if hold_at_receive:
                self.hold_movement("receive")
            self.popover.open_with_files(infos)
        elif hold_at_receive:
            self.release_movement("receive")
        self._emit_personality_event("files_received", count=len(compatible))

        return True

    # ------------------------------------------------------------------
    # Click handler
    # ------------------------------------------------------------------

    def _on_click_released(self, _gesture, _n_press, _x, _y) -> None:
        """Treat a single click as a poke; only a double-click opens the popover."""
        if self._manual_drag_active or self._suppress_drag_click:
            return
        now = time.monotonic()
        idle_seconds = max(0.0, now - self._last_activity_at)
        if now - self._pointer_entered_at <= 10.0:
            idle_seconds = max(idle_seconds, self._idle_seconds_at_pointer_entry)
        self._emit_personality_event(
            "kai_interaction", idle_seconds=idle_seconds
        )
        self.note_activity()
        self.neural_stimuli.record_click()
        center = self.get_width() / 2.0
        middle_zone = max(5.0, self.get_width() * 0.12)
        if _x < center - middle_zone:
            struck_eyes = ("left",)
        elif _x > center + middle_zone:
            struck_eyes = ("right",)
        else:
            struck_eyes = ("left", "right")
        self.animator.blink_eyes(struck_eyes)
        # Repeated pokes accumulate irritation in the continuous affect model.
        self.apply_affect_stimulus(-0.18, 0.18)
        self.neural_runtime.submit_stimuli(self.neural_stimuli.snapshot())
        if self._poke_timeout_id is not None:
            GLib.source_remove(self._poke_timeout_id)
        self._poke_timeout_id = GLib.timeout_add(
            max(1, round(POKE_PULSE_SECONDS * 1000)), self._clear_expired_poke
        )
        # O clique simples continua a ser uma interacção com o Kai,
        # mas o conversor só abre quando o GTK confirma duplo clique.
        if self.popover is not None and _n_press >= 2:
            self.popover.open_idle()

    def _clear_expired_poke(self) -> bool:
        self._poke_timeout_id = None
        self.neural_runtime.submit_stimuli(self.neural_stimuli.snapshot())
        return GLib.SOURCE_REMOVE

    def _on_unmap(self, _widget) -> None:
        self.animator.stop()
        self._cancel_petting()
        if self._autonomous_movement_source_id:
            GLib.source_remove(self._autonomous_movement_source_id)
            self._autonomous_movement_source_id = 0
        self._interrupt_autonomous_movement(return_to_rest=False)
        self._manual_drag_active = False
        self._manual_drag_event_id = ""
        if self._drag_click_suppression_id is not None:
            GLib.source_remove(self._drag_click_suppression_id)
            self._drag_click_suppression_id = None
        self._suppress_drag_click = False
        if self._refusal_release_id:
            GLib.source_remove(self._refusal_release_id)
            self._refusal_release_id = 0
        self.neural_runtime.pause()
        if self._affect_timer_id is not None:
            GLib.source_remove(self._affect_timer_id)
            self._affect_timer_id = None
        self._clear_neural_stimuli()
        if self.movement.owner in {"drag", "manual_drag"}:
            self.movement.release(self.movement.owner)
        if self._movement_tick_id is not None:
            GLib.source_remove(self._movement_tick_id)
            self._movement_tick_id = None

    def _on_map(self, _widget) -> None:
        self.animator.start()
        if self._affect_timer_id is None:
            self._affect_timer_id = GLib.timeout_add(100, self._on_affect_tick)
        self.neural_runtime.start()
        self._start_autonomous_movement_monitor()
        self._ensure_movement_tick()

    def _clear_neural_stimuli(self) -> None:
        if self._poke_timeout_id is not None:
            GLib.source_remove(self._poke_timeout_id)
            self._poke_timeout_id = None
        self.neural_stimuli.reset()
        self.neural_runtime.submit_stimuli({})

    def _on_neural_motor(self, motor: str | None) -> None:
        """Feed decoded neural motors into the continuous affect model."""
        self._latest_neural_motor = motor
        normalized = motor.strip().upper() if isinstance(motor, str) else None
        if normalized == "STARTLE":
            self.animator.set_behavior_expression(
                "neural-startle", "surprised", priority=55, duration_ms=1_200
            )
            return
        if normalized in {"CHEER", "ANGRY", "SAD", "SETTLE", "DROWSE", "WATCH", "WANDER"}:
            self.affect_engine.receive_motor(normalized)
            self._refresh_affect_visual()

    def apply_affect_stimulus(
        self, valence_delta: float, arousal_delta: float, *, urgent: bool = False
    ) -> None:
        """Apply a bounded non-neural stimulus without erasing the current mood."""
        self.affect_engine.apply_stimulus(
            valence_delta, arousal_delta, urgent=urgent
        )
        self._refresh_affect_visual()

    def _refresh_affect_visual(self) -> None:
        """Translate affect classification into Kai's existing two-square face."""
        visual = {
            "happy": "happy",
            "content": "calm",
            "curious": "attentive",
            "calm": "calm",
            "angry": "angry",
            "melancholic": "melancholic",
            "sleepy": "sleepy",
        }.get(self.affect_engine.expression, "calm")
        self.animator.show_neural_expression(visual)

    def _on_affect_tick(self) -> bool:
        if self._shutdown:
            self._affect_timer_id = None
            return GLib.SOURCE_REMOVE
        self.affect_engine.advance()
        self._refresh_affect_visual()
        return GLib.SOURCE_CONTINUE

    def _on_utility_override(self, name: str, active: bool) -> None:
        """Invalidate visual deduplication before utility priority changes."""
        self.expression_behavior.invalidate_visual_state()
        self.behavior_coordinator.set_utility_override(name, active)

    def apply_config(
        self, config: KaiConfig, *, bar_height: int | None = None
    ) -> None:
        """Update Kai dimensions without imposing minimum size pressure on the bar."""
        self.config = config
        eff_w = max(24, int(config.width))
        eff_h = max(18, int(config.height))
        if bar_height is not None:
            eff_h = min(eff_h, max(18, int(bar_height) - 4))
        self.set_content_width(eff_w)
        self.set_content_height(eff_h)
        self.queue_draw()

    def update_bar_height(self, bar_height: int) -> None:
        """Re-fit Kai inside the updated bar height without growing the bar."""
        self.apply_config(self.config, bar_height=bar_height)

    def _on_draw(self, _area, ctx, width: int, height: int) -> None:
        KaiRenderer.draw(ctx, width, height, self.state, self.config)

    def shutdown(self) -> None:
        """Stop GTK timers and request clean termination of the neural worker."""
        self._shutdown = True
        if self._affect_timer_id is not None:
            GLib.source_remove(self._affect_timer_id)
            self._affect_timer_id = None
        self.animator.stop()
        self._cancel_petting()
        for name in ("_autonomous_movement_source_id", "_autonomous_pause_source_id"):
            source_id = getattr(self, name, 0)
            if source_id:
                GLib.source_remove(source_id)
                setattr(self, name, 0)
        self._interrupt_autonomous_movement(return_to_rest=False)
        self._manual_drag_active = False
        self._manual_drag_event_id = ""
        if self._drag_click_suppression_id is not None:
            GLib.source_remove(self._drag_click_suppression_id)
            self._drag_click_suppression_id = None
        self._suppress_drag_click = False
        if self._refusal_release_id:
            GLib.source_remove(self._refusal_release_id)
            self._refusal_release_id = 0
        if self._movement_tick_id is not None:
            GLib.source_remove(self._movement_tick_id)
            self._movement_tick_id = None
        self._movement_arrival_callback = None
        self._clear_neural_stimuli()
        self.neural_runtime.shutdown()
