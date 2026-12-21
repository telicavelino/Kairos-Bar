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
from kairos_bar.interface.bar.kai_movement import (
    KaiIdleMovementPolicy,
    KaiMovement,
    vertical_drift_offset,
)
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
    "sleeping": {"w_ratio": 1.08, "h_ratio": 0.12, "inner": 0.0, "outer": 0.0, "dy": 0.10},
    "frustrated": {"w_ratio": 1.05, "h_ratio": 0.72, "inner": 0.24, "outer": 0.04, "dy": 0.02},
    # Persistent anger: stronger inward brow tilt, still only the two green squares.
    "angry": {"w_ratio": 1.08, "h_ratio": 0.70, "inner": 0.34, "outer": 0.02, "dy": 0.015},
    "melancholic": {"w_ratio": 1.00, "h_ratio": 0.82, "inner": 0.04, "outer": 0.20, "dy": 0.06},
    # Questioning look: intentionally staggered eyes, not vertically centered.
    # The left eye is shorter and sits lower; the right eye is taller and sits higher.
    "confused": {"w_ratio": 1.04, "h_ratio": 1.00, "inner": 0.0, "outer": 0.0, "dy": 0.0},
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
    cold_mode: bool = False
    low_battery_active: bool = False
    low_battery_progress: float = 0.0
    left_scale_x: float = 1.0
    left_scale_y: float = 1.0
    right_scale_x: float = 1.0
    right_scale_y: float = 1.0
    left_offset_y: float = 0.0
    right_offset_y: float = 0.0
    left_tilt_offset: float = 0.0
    right_tilt_offset: float = 0.0
    eye_gaze_x: float = 0.0
    eye_gaze_y: float = 0.0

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
        cold_mode = bool(state.cold_mode)
        ctx.translate(center_x, height / 2.0 + (0.0 if cold_mode else state.vertical_offset))
        ctx.rotate(0.0 if cold_mode else state.tilt)
        ctx.translate(-center_x, -height / 2.0)
        # Shift eyes slightly up only while the temporary mouth is visible
        mouth_shift = 0.0 if cold_mode else state.mouth_open * (base_size * 0.18)
        center_y = (height / 2.0) - mouth_shift

        shape = EYE_SHAPES["neutral"] if cold_mode else state.current_shape
        eye_w = base_size if cold_mode else base_size * shape["w_ratio"]
        eye_y_center = center_y if cold_mode else center_y + shape["dy"] * base_size

        if cold_mode:
            red, green, blue = 1.0, 1.0, 1.0
        else:
            red, green, blue = KAI_RED_RGB if state.red_eyes else KAI_GREEN_RGB
        ctx.set_source_rgb(red, green, blue)

        for side in (-1.0, 1.0):
            cx = center_x + side * (eye_center_dist / 2.0) + (0.0 if cold_mode else state.eye_gaze_x)
            eye_blink = 1.0 if cold_mode else (state.left_blink_open if side < 0 else state.right_blink_open)
            scale_x = 1.0 if cold_mode else (state.left_scale_x if side < 0 else state.right_scale_x)
            scale_y = 1.0 if cold_mode else (state.left_scale_y if side < 0 else state.right_scale_y)
            offset_y = 0.0 if cold_mode else (state.left_offset_y if side < 0 else state.right_offset_y)
            eye_tilt = 0.0 if cold_mode else state.left_tilt_offset if side < 0 else state.right_tilt_offset
            # A sub-pixel floor lets the independent hit blink visibly close
            # even narrow angry/sad/sleepy eyes; 2px masked the animation.
            if not cold_mode and state.expression == "confused":
                # Mirror-aware asymmetric pose from the reference: Kai's left
                # eye is the short/lower one; the right eye is tall/higher.
                asymmetry = 0.60 if side < 0 else 1.00
                # Match the reference's shared lower edge: the shorter left
                # eye sits lower, while the taller right eye starts higher.
                eye_center_y = eye_y_center + (0.20 if side < 0 else 0.0) * base_size
            else:
                asymmetry = 1.0
                eye_center_y = eye_y_center
            eye_center_y += (0.0 if cold_mode else state.eye_gaze_y) + offset_y
            draw_w = max(1.0, eye_w * scale_x)
            eye_h = max(
                0.12,
                base_size * shape["h_ratio"] * asymmetry * (1.0 if cold_mode else state.blink_open) * eye_blink * scale_y,
            )
            corner_radius = min(draw_w, eye_h) * 0.26
            x = cx - draw_w / 2.0
            y = eye_center_y - eye_h / 2.0

            ctx.save()
            if abs(eye_tilt) > 0.001:
                ctx.translate(cx, eye_center_y)
                ctx.rotate(eye_tilt)
                ctx.translate(-cx, -eye_center_y)
            cls._rounded_rect_path(ctx, x, y, draw_w, eye_h, corner_radius)

            # Optional eyelid slope clipping when eyes are open
            if state.blink_open * eye_blink > 0.5 and (shape["inner"] > 0.01 or shape["outer"] > 0.01):
                ctx.clip()
                inner_x = cx - side * (draw_w / 2.0)
                outer_x = cx + side * (draw_w / 2.0)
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
        if not cold_mode and state.mouth_open > 0.01:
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

        if not cold_mode and state.low_battery_active:
            cls._draw_low_battery_badge(ctx, width, height, state.low_battery_progress)

    @classmethod
    def _draw_low_battery_badge(
        cls,
        ctx,
        width: int,
        height: int,
        progress: float,
    ) -> None:
        """Render a crisp red-filled low-battery icon emerging below Kai."""
        p = max(0.0, min(1.0, float(progress)))
        if p <= 0.0 or p >= 1.0:
            return
        if p < 0.28:
            t = p / 0.28
            alpha = 1.0 - (1.0 - t) ** 3
            rise = 1.0 - alpha
        elif p < 0.76:
            alpha = 1.0
            rise = 0.0
        else:
            t = (p - 0.76) / 0.24
            alpha = max(0.0, 1.0 - t * t)
            rise = t * 0.4

        bat_w = max(14.0, min(20.0, width * 0.28))
        bat_h = max(7.5, bat_w * 0.48)
        cap_w = max(1.8, bat_w * 0.11)
        cap_h = bat_h * 0.48
        cx = width / 2.0
        base_y = height - bat_h - 1.5
        y = base_y + rise * 7.0
        x = cx - (bat_w + cap_w) / 2.0

        ctx.save()
        # Battery body outline
        cls._rounded_rect_path(ctx, x, y, bat_w, bat_h, 2.0)
        ctx.set_source_rgba(0.11, 0.72, 0.33, 0.96 * alpha)
        ctx.set_line_width(1.2)
        ctx.stroke()

        # Positive terminal cap
        cls._rounded_rect_path(
            ctx, x + bat_w + 0.6, y + (bat_h - cap_h) / 2.0, cap_w, cap_h, 0.9
        )
        ctx.set_source_rgba(0.11, 0.72, 0.33, 0.96 * alpha)
        ctx.fill()

        # Red low-charge fill inside the battery body
        pad = 1.8
        inner_w = max(2.2, (bat_w - pad * 2.0) * 0.28)
        inner_h = max(2.0, bat_h - pad * 2.0)
        cls._rounded_rect_path(ctx, x + pad, y + pad, inner_w, inner_h, 1.0)
        ctx.set_source_rgba(0.92, 0.20, 0.20, 0.96 * alpha)
        ctx.fill()
        ctx.restore()


class KaiAnimator:
    """GLib animation controller that only runs 60 FPS ticks during visual changes."""

    FRAME_INTERVAL_MS = 16
    # Soft ease-out timing: expression changes settle over ~220–280 ms,
    # while STARTLE remains a little more responsive without snapping.
    LERP_SPEED = 0.14
    STARTLE_LERP_SPEED = 0.22
    SLEEP_LERP_SPEED = 0.055
    WAKE_LERP_SPEED = 0.075
    SLEEP_PREP_DURATION_S = 2.4
    WAKE_TRANSITION_DURATION_S = 0.90
    LOW_BATTERY_DURATION_S = 1.50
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
        self._disabled = False
        self._petting_direction = 0.0
        self._drag_tilt_direction = 0.0
        self._petting_started_at: float | None = None
        self._celebration_until = 0.0
        self._poke_blink_until = {"left": 0.0, "right": 0.0}
        self._poke_tilt_direction = 0.0
        self._poke_tilt_until = 0.0
        self._sleep_visual_mode = False
        self._sleep_preparation_started_at: float | None = None
        self._wake_transition_started_at: float | None = None
        self._animation_intensity = 1.0
        self._vertical_drift_started_at = 0.0
        self._vertical_drift_until = 0.0
        self._low_battery_started_at: float | None = None
        self._cursor_peek_until = 0.0
        self._cursor_peek_dir = 0.0
        self._cursor_peek_kind = ""
        self._target_gaze_x = 0.0
        self._target_gaze_y = 0.0
        self._elastic_vel_lx = 0.0
        self._elastic_vel_ly = 0.0
        self._elastic_vel_rx = 0.0
        self._elastic_vel_ry = 0.0
        self._blink_stagger_side = -1  # -1 = left leads, 1 = right leads

    def set_enabled(self, enabled: bool) -> None:
        """Hard-disable all Kai animation timers in Cold Kai mode."""
        self._disabled = not bool(enabled)
        if self._disabled:
            self.stop()

    def set_animation_intensity(self, intensity: float) -> None:
        """Scale subtle motion amplitude without altering emotional state logic."""
        try:
            value = float(intensity)
        except (TypeError, ValueError):
            value = 1.0
        if not math.isfinite(value):
            value = 1.0
        self._animation_intensity = max(0.0, min(1.5, value))

    def trigger_vertical_breath(self, duration_s: float = 3.2) -> None:
        """Start a brief, organic vertical bobbing cycle when awake and idle."""
        if self._sleep_visual_mode or self._animation_intensity <= 0.0:
            return
        now = time.monotonic()
        self._vertical_drift_started_at = now
        self._vertical_drift_until = now + max(0.8, min(6.0, float(duration_s)))
        self._ensure_frame_loop()

    def trigger_low_battery_animation(self) -> None:
        """Play a ~1.5s tired reaction with a red-filled battery icon rising below Kai."""
        if self._sleep_visual_mode:
            return
        now = time.monotonic()
        self._low_battery_started_at = now
        self.state.low_battery_active = True
        self.state.low_battery_progress = 0.001
        self.set_behavior_expression(
            "low-battery",
            "sleeping",
            priority=65,
            duration_ms=int(self.LOW_BATTERY_DURATION_S * 1000),
        )
        self._ensure_frame_loop()

    def cancel_low_battery_animation(self) -> None:
        """Cleanly cancel the low-battery badge and restore the prior expression."""
        self._low_battery_started_at = None
        self.state.low_battery_active = False
        self.state.low_battery_progress = 0.0
        self.release_behavior_expression("low-battery")

    def trigger_cursor_peek(self, kind: str, direction: float = 0.0) -> None:
        """Trigger a subtle, temporary cursor curiosity or shy-hide reaction."""
        if self._sleep_visual_mode or self._animation_intensity <= 0.0:
            return
        now = time.monotonic()
        self._cursor_peek_kind = kind
        self._cursor_peek_dir = max(-1.0, min(1.0, float(direction)))
        self._cursor_peek_until = now + (1.1 if kind == "shy" else 0.9)
        if kind == "curious":
            self.set_behavior_expression(
                "cursor-curious", "attentive", priority=25, duration_ms=900
            )
            self.trigger_elastic_impulse(1.04, 1.06)
        elif kind == "shy":
            self.set_behavior_expression(
                "cursor-shy", "sleepy", priority=25, duration_ms=900
            )
            self.trigger_elastic_impulse(0.91, 0.86)
        self._ensure_frame_loop()

    def set_cursor_gaze(self, gx: float, gy: float) -> None:
        """Update target eye gaze offset smoothly within safe bounds."""
        if self._sleep_visual_mode or self._animation_intensity <= 0.0:
            self._target_gaze_x = 0.0
            self._target_gaze_y = 0.0
            return
        amp = self._animation_intensity
        self._target_gaze_x = max(-2.2, min(2.2, float(gx) * amp))
        self._target_gaze_y = max(-1.6, min(1.6, float(gy) * amp))
        self._ensure_frame_loop()

    def trigger_elastic_impulse(
        self,
        scale_x: float,
        scale_y: float,
        *,
        left_scale_x: float | None = None,
        left_scale_y: float | None = None,
        right_scale_x: float | None = None,
        right_scale_y: float | None = None,
    ) -> None:
        """Apply a temporary elastic deformation that springs back to (1.0, 1.0)."""
        amp = self._animation_intensity
        if amp <= 0.0:
            return
        def _scaled(target: float) -> float:
            return max(0.75, min(1.25, 1.0 + (target - 1.0) * amp))

        self.state.left_scale_x = _scaled(scale_x if left_scale_x is None else left_scale_x)
        self.state.left_scale_y = _scaled(scale_y if left_scale_y is None else left_scale_y)
        self.state.right_scale_x = _scaled(scale_x if right_scale_x is None else right_scale_x)
        self.state.right_scale_y = _scaled(scale_y if right_scale_y is None else right_scale_y)
        self._ensure_frame_loop()

    def set_sleep_visual_mode(self, sleeping: bool) -> None:
        """Use a calm pre-sleep eyelid motion, then keep eyes still while asleep."""
        sleeping = bool(sleeping)
        if sleeping == self._sleep_visual_mode:
            return
        self._sleep_visual_mode = sleeping
        if sleeping:
            self._wake_transition_started_at = None
            if self._blink_timer_id is not None:
                GLib.source_remove(self._blink_timer_id)
                self._blink_timer_id = None
            self._blink_phase = 0
            self.state.blink_open = 1.0
            self.state.left_blink_open = 1.0
            self.state.right_blink_open = 1.0
            self._poke_blink_until = {"left": 0.0, "right": 0.0}
            self._sleep_preparation_started_at = time.monotonic()
            self._shape_lerp_speed = self.SLEEP_LERP_SPEED
            self._ensure_frame_loop()
        else:
            self._sleep_preparation_started_at = None
            self._blink_phase = 0
            self.state.left_blink_open = 1.0
            self.state.right_blink_open = 1.0
            if self._running:
                self._wake_transition_started_at = time.monotonic()
                self.state.blink_open = 0.40
                self._shape_lerp_speed = self.WAKE_LERP_SPEED
                self._ensure_frame_loop()
            else:
                self._wake_transition_started_at = None
                self.state.blink_open = 1.0

    def start(self) -> None:
        if self._disabled or self._running:
            return
        self._running = True
        if not self._sleep_visual_mode:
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
        self._sleep_visual_mode = False
        self._sleep_preparation_started_at = None
        self._wake_transition_started_at = None
        self._vertical_drift_started_at = 0.0
        self._vertical_drift_until = 0.0
        self._low_battery_started_at = None
        self._cursor_peek_until = 0.0
        self._cursor_peek_dir = 0.0
        self._cursor_peek_kind = ""
        self._target_gaze_x = 0.0
        self._target_gaze_y = 0.0
        self._elastic_vel_lx = 0.0
        self._elastic_vel_ly = 0.0
        self._elastic_vel_rx = 0.0
        self._elastic_vel_ry = 0.0
        self._blink_stagger_side = -1  # -1 = left leads, 1 = right leads
        self.state.low_battery_active = False
        self.state.low_battery_progress = 0.0
        self.state.blink_open = 1.0
        self.state.left_blink_open = 1.0
        self.state.right_blink_open = 1.0
        self.state.tilt = 0.0
        self.state.vertical_offset = 0.0
        self.state.left_scale_x = 1.0
        self.state.left_scale_y = 1.0
        self.state.right_scale_x = 1.0
        self.state.right_scale_y = 1.0
        self.state.left_offset_y = 0.0
        self.state.right_offset_y = 0.0
        self.state.left_tilt_offset = 0.0
        self.state.right_tilt_offset = 0.0
        self.state.eye_gaze_x = 0.0
        self.state.eye_gaze_y = 0.0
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

    def blink_eyes(self, sides: tuple[str, ...], duration_ms: int = 155) -> None:
        """Close only the struck eye(s), then smoothly reopen them."""
        if self._sleep_visual_mode:
            return
        # A hit reaction must be self-sufficient: do not rely on an unrelated
        # expression transition (for example, anger) to have started the
        # animator's lifecycle or frame loop.
        if not self._running:
            self.start()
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

    def begin_file_processing(self, *, mouth_open: bool = False) -> None:
        """Hold file-processing feedback until the operation queue finishes.

        The optional mouth_open flag is reserved for explicit visual feedback.
        Natural-sleep conversions pass False so Kai stays closed-mouth while
        the user chooses a format and throughout file processing.
        """
        # New work supersedes a previous completion/error animation. Register
        # processing first so neural priority never opens for an intermediate
        # frame while the older utility tokens are cleared.
        self._set_utility_visual(
            "processing",
            "interacting",
            self.UTILITY_PRIORITIES["processing"],
            mouth_target=1.0 if mouth_open else 0.0,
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
        if expression == "surprised":
            self.trigger_elastic_impulse(1.10, 1.14)
        self._shape_lerp_speed = (
            self.STARTLE_LERP_SPEED
            if expression == "surprised"
            else (
                self.WAKE_LERP_SPEED
                if self._wake_transition_started_at is not None
                else self.LERP_SPEED
            )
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
            self._shape_lerp_speed = (
                self.WAKE_LERP_SPEED
                if self._wake_transition_started_at is not None
                else self.LERP_SPEED
            )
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
        if self._sleep_visual_mode and visual.expression in {"sleepy", "sleeping"}:
            self._shape_lerp_speed = self.SLEEP_LERP_SPEED
        elif self._wake_transition_started_at is not None:
            self._shape_lerp_speed = self.WAKE_LERP_SPEED
        else:
            self._shape_lerp_speed = self.LERP_SPEED
        self._ensure_frame_loop()

    def _schedule_utility_expiry(self) -> None:
        self._cancel_revert()
        if not self._running or self._disabled:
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
            or self._sleep_preparation_started_at is not None
            or self._wake_transition_started_at is not None
            or self._low_battery_started_at is not None
            or time.monotonic() < self._vertical_drift_until
            or time.monotonic() < self._cursor_peek_until
            or abs(self.state.left_scale_x - 1.0) > 0.005
            or abs(self.state.left_scale_y - 1.0) > 0.005
            or abs(self.state.right_scale_x - 1.0) > 0.005
            or abs(self.state.right_scale_y - 1.0) > 0.005
            or abs(self.state.eye_gaze_x - self._target_gaze_x) > 0.02
            or abs(self.state.eye_gaze_y - self._target_gaze_y) > 0.02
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
        if self._disabled or not self._running or self._blink_timer_id is not None:
            return
        expr = self.state.expression
        if expr in {"melancholic", "sleepy"}:
            delay_ms = random.randint(3400, 6200)
        elif expr in {"angry", "frustrated"}:
            delay_ms = random.randint(4000, 6800)
        elif expr in {"attentive", "curious"}:
            delay_ms = random.randint(1900, 3800)
        else:
            delay_ms = random.randint(2400, 5200)
        self._blink_timer_id = GLib.timeout_add(delay_ms, self._start_blink)

    def _start_blink(self) -> bool:
        self._blink_timer_id = None
        if not self._running:
            return GLib.SOURCE_REMOVE
        if self._sleep_visual_mode:
            return GLib.SOURCE_REMOVE
        if self.state.expression != "rejected":
            self._blink_phase = 1
            self._ensure_frame_loop()
        else:
            self._schedule_next_blink()
        return GLib.SOURCE_REMOVE

    def _ensure_frame_loop(self) -> None:
        if not self._disabled and self._running and self._frame_timer_id is None:
            self._frame_timer_id = GLib.timeout_add(
                self.FRAME_INTERVAL_MS, self._on_frame
            )

    def _on_frame(self) -> bool:
        if not self._running:
            self._frame_timer_id = None
            return GLib.SOURCE_REMOVE

        active = False
        now = time.monotonic()

        # 1. Ordinary blinking is disabled throughout sleep. During the
        # preparation phase, eyelids droop in two progressively heavier nods
        # before resting shut; on wake, they open softly and do a quick wake blink.
        if self._sleep_visual_mode:
            if self._sleep_preparation_started_at is not None:
                elapsed = max(0.0, now - self._sleep_preparation_started_at)
                if elapsed < self.SLEEP_PREP_DURATION_S:
                    if elapsed < 1.05:
                        u = elapsed / 1.05
                        droop = 0.5 - 0.5 * math.cos(u * math.tau)
                        self.state.blink_open = 1.0 - 0.34 * droop
                    else:
                        u = (elapsed - 1.05) / (self.SLEEP_PREP_DURATION_S - 1.05)
                        droop = 0.5 - 0.5 * math.cos(u * math.tau)
                        self.state.blink_open = 1.0 - 0.50 * droop
                    active = True
                else:
                    self.state.blink_open = 1.0
                    self._sleep_preparation_started_at = None
        elif self._wake_transition_started_at is not None:
            elapsed = max(0.0, now - self._wake_transition_started_at)
            if elapsed < self.WAKE_TRANSITION_DURATION_S:
                if elapsed < 0.38:
                    u = elapsed / 0.38
                    ease = 1.0 - (1.0 - u) ** 3
                    self.state.blink_open = 0.40 + 0.60 * ease
                elif elapsed < 0.62:
                    u = (elapsed - 0.38) / 0.24
                    self.state.blink_open = 1.0 - 0.82 * math.sin(u * math.pi)
                else:
                    self.state.blink_open = 1.0
                active = True
            else:
                self._wake_transition_started_at = None
                self.state.blink_open = 1.0
                self._shape_lerp_speed = self.LERP_SPEED
                self._schedule_next_blink()
        elif self._blink_phase == 1:
            # Ease into closure; sleepy/melancholic expressions blink slightly slower.
            close_speed = 0.20 if self.state.expression in {"sleepy", "melancholic"} else 0.34
            self.state.blink_open = _lerp(self.state.blink_open, 0.08, close_speed)
            active = True
            if self.state.blink_open <= 0.095:
                self.state.blink_open = 0.08
                self._blink_phase = 2
        elif self._blink_phase == 2:
            # A slightly slower ease-out makes reopening feel soft and organic.
            open_speed = 0.14 if self.state.expression in {"sleepy", "melancholic"} else 0.22
            self.state.blink_open = _lerp(self.state.blink_open, 1.0, open_speed)
            active = True
            if self.state.blink_open >= 0.99:
                self.state.blink_open = 1.0
                self._blink_phase = 0
                self._blink_stagger_side *= -1
                self._schedule_next_blink()

        # 1b. Independent blink for poke + subtle staggered blink asymmetry during normal blinks.
        stagger_active = self._blink_phase in {1, 2} and not self._sleep_visual_mode
        for side, attr in (("left", "left_blink_open"), ("right", "right_blink_open")):
            if self._sleep_visual_mode:
                target = 1.0
            elif now < self._poke_blink_until[side]:
                target = 0.08
            elif stagger_active:
                is_lead = (side == "left" and self._blink_stagger_side < 0) or (
                    side == "right" and self._blink_stagger_side > 0
                )
                target = 0.94 if is_lead else 1.0
            else:
                target = 1.0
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

        # 2b. Elastic scale spring recovery & state-specific eye asymmetry/gaze.
        intensity = self._animation_intensity
        for scale_attr, vel_attr in (
            ("left_scale_x", "_elastic_vel_lx"),
            ("left_scale_y", "_elastic_vel_ly"),
            ("right_scale_x", "_elastic_vel_rx"),
            ("right_scale_y", "_elastic_vel_ry"),
        ):
            cur = getattr(self.state, scale_attr)
            vel = getattr(self, vel_attr)
            force = (1.0 - cur) * 0.24
            vel = (vel + force) * 0.66
            nxt = cur + vel
            if abs(1.0 - nxt) > 0.003 or abs(vel) > 0.003:
                setattr(self.state, scale_attr, nxt)
                setattr(self, vel_attr, vel)
                active = True
            else:
                setattr(self.state, scale_attr, 1.0)
                setattr(self, vel_attr, 0.0)

        expr = self.state.expression
        if self._sleep_visual_mode or expr in {"angry", "frustrated"}:
            t_l_off, t_r_off = 0.0, 0.0
            t_l_tilt = (0.035 * intensity) if expr in {"frustrated", "rejected"} else 0.0
            t_r_tilt = (-0.025 * intensity) if expr in {"frustrated", "rejected"} else 0.0
        elif expr in {"attentive", "curious"}:
            t_l_off = 0.35 * intensity
            t_r_off = -0.65 * intensity
            t_l_tilt = -0.025 * intensity
            t_r_tilt = 0.0
        else:
            t_l_off, t_r_off = 0.0, 0.0
            t_l_tilt, t_r_tilt = 0.0, 0.0

        for attr, target in (
            ("left_offset_y", t_l_off),
            ("right_offset_y", t_r_off),
            ("left_tilt_offset", t_l_tilt),
            ("right_tilt_offset", t_r_tilt),
        ):
            cur = getattr(self.state, attr)
            nxt = _lerp(cur, target, 0.16)
            if abs(nxt - target) > 0.005:
                setattr(self.state, attr, nxt)
                active = True
            else:
                setattr(self.state, attr, target)

        gaze_x_target = 0.0 if (self._sleep_visual_mode or expr in {"angry", "frustrated"}) else self._target_gaze_x
        if self._sleep_visual_mode:
            gaze_y_target = 0.0
        elif expr == "melancholic":
            gaze_y_target = max(self._target_gaze_y, 1.3 * intensity)
        elif expr in {"angry", "frustrated"}:
            gaze_y_target = 0.0
        else:
            gaze_y_target = self._target_gaze_y
        gaze_speed = 0.24 if expr in {"attentive", "curious"} else 0.16
        self.state.eye_gaze_x = _lerp(self.state.eye_gaze_x, gaze_x_target, gaze_speed)
        self.state.eye_gaze_y = _lerp(self.state.eye_gaze_y, gaze_y_target, gaze_speed)
        if abs(self.state.eye_gaze_x - gaze_x_target) > 0.02 or abs(self.state.eye_gaze_y - gaze_y_target) > 0.02:
            active = True
        else:
            self.state.eye_gaze_x = gaze_x_target
            self.state.eye_gaze_y = gaze_y_target

        # 3. Conditional mouth interpolation (original speed).
        if abs(self.state.mouth_open - self.state.mouth_target) > 0.005:
            self.state.mouth_open = _lerp(
                self.state.mouth_open, self.state.mouth_target, self.LERP_SPEED
            )
            active = True
        else:
            self.state.mouth_open = self.state.mouth_target

        # Keep the previous tilt response for petting, with a brief gentle lean on a poke
        # and subtle drowsy/wake head sway during sleep/wake transitions.
        poke_tilt = (self._poke_tilt_direction * 0.12) if now < self._poke_tilt_until else 0.0
        drag_tilt = self._drag_tilt_direction * 0.14
        cursor_tilt = (
            (self._cursor_peek_dir * (0.08 if self._cursor_peek_kind == "curious" else -0.06))
            if now < self._cursor_peek_until
            else 0.0
        )
        if self._sleep_visual_mode:
            if self._sleep_preparation_started_at is not None:
                u = min(1.0, max(0.0, now - self._sleep_preparation_started_at) / self.SLEEP_PREP_DURATION_S)
                target_tilt = 0.04 * math.sin(u * math.tau)
            else:
                target_tilt = 0.0
        else:
            wake_tilt = (
                0.045
                * math.sin(
                    min(1.0, max(0.0, now - self._wake_transition_started_at) / self.WAKE_TRANSITION_DURATION_S)
                    * math.pi
                )
                if self._wake_transition_started_at is not None
                else 0.0
            )
            target_tilt = (
                (self._petting_direction * 0.075)
                + drag_tilt
                + poke_tilt
                + wake_tilt
                + cursor_tilt
            )
        target_tilt = max(-0.20, min(0.20, target_tilt))
        tilt_speed = 0.48 if now < self._poke_tilt_until else (0.14 if self._sleep_visual_mode else 0.30)
        self.state.tilt = _lerp(self.state.tilt, target_tilt, tilt_speed)
        if abs(self.state.tilt - target_tilt) > 0.001:
            active = True
        elif target_tilt == 0.0:
            self.state.tilt = 0.0
        if now < self._poke_tilt_until or now < self._cursor_peek_until:
            active = True

        # Low-battery badge progress (~1.5s)
        if self._low_battery_started_at is not None:
            if self._sleep_visual_mode:
                self.cancel_low_battery_animation()
            else:
                lb_elapsed = max(0.0, now - self._low_battery_started_at)
                lb_progress = lb_elapsed / self.LOW_BATTERY_DURATION_S
                if lb_progress >= 1.0:
                    self.cancel_low_battery_animation()
                else:
                    self.state.low_battery_active = True
                    self.state.low_battery_progress = lb_progress
                    active = True

        intensity = self._animation_intensity
        if self._sleep_visual_mode:
            if self._sleep_preparation_started_at is not None:
                u = min(1.0, max(0.0, now - self._sleep_preparation_started_at) / self.SLEEP_PREP_DURATION_S)
                eased = u * u * (3.0 - 2.0 * u)
                target_offset = 1.5 + 4.5 * eased
                self.state.vertical_offset = _lerp(self.state.vertical_offset, target_offset, 0.10)
                active = True
            else:
                self.state.vertical_offset = _lerp(self.state.vertical_offset, 6.0, 0.12)
                if abs(self.state.vertical_offset - 6.0) > 0.04:
                    active = True
        elif self._wake_transition_started_at is not None:
            u = min(1.0, max(0.0, now - self._wake_transition_started_at) / self.WAKE_TRANSITION_DURATION_S)
            if u < 0.52:
                phase = u / 0.52
                target_offset = -1.4 * math.sin(phase * (math.pi * 0.5))
            else:
                phase = (u - 0.52) / 0.48
                ease = 1.0 - (1.0 - phase) ** 2
                target_offset = -1.4 * (1.0 - ease)
            self.state.vertical_offset = _lerp(self.state.vertical_offset, target_offset, 0.18)
            active = True
        elif self._low_battery_started_at is not None:
            self.state.vertical_offset = _lerp(self.state.vertical_offset, -4.0, 0.14)
            active = True
        elif now < self._cursor_peek_until and self._cursor_peek_kind == "shy":
            self.state.vertical_offset = _lerp(self.state.vertical_offset, 3.8 * intensity, 0.16)
            active = True
        elif self._petting_started_at is not None:
            elapsed = now - self._petting_started_at
            self.state.vertical_offset = -1.4 * intensity * abs(math.sin(elapsed * 5.0))
            active = True
        elif now < self._celebration_until:
            elapsed = max(0.0, self._celebration_until - now)
            self.state.vertical_offset = -2.8 * intensity * abs(math.sin(elapsed * 10.0))
            active = True
        elif now < self._vertical_drift_until and intensity > 0.0:
            elapsed = max(0.0, now - self._vertical_drift_started_at)
            # Smooth fade in/out envelope so vertical drift returns cleanly to 0.0
            remaining = self._vertical_drift_until - now
            env = min(1.0, elapsed / 0.6, remaining / 0.6)
            target_y = vertical_drift_offset(elapsed, max_amplitude=1.8, intensity=intensity) * env
            self.state.vertical_offset = _lerp(self.state.vertical_offset, target_y, 0.12)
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
        self.behavior_coordinator = KaiBehaviorCoordinator(self._on_neural_motor)
        self.animator = KaiAnimator(
            self.state,
            self.queue_draw,
            on_utility_override=self._on_utility_override,
        )
        self.expression_behavior = KaiBehavior(self.animator.show_neural_expression)
        self.neural_stimuli = KaiStimuli()
        self._cold_mode = False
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
        self._inappropriate_content_started_at: float | None = None
        self._inappropriate_content_timer_id = 0
        self._inappropriate_content_release_id = 0
        self._inappropriate_content_prompted = False
        self._inappropriate_content_session_id = ""
        self._petting_tracker = KaiPettingTracker()
        self._petting_idle_seconds_at_enter = 0.0
        self._petting_tick_id = 0
        self._petting_previous_mood: str | None = None
        self._petting_watch_active = False
        self._bible_read_seconds = 0.0
        self._happy_timeout_id = 0
        self._startle_timeout_id = 0
        self._sleep_conditions: set[str] = set()
        self._sleep_wake_sources: dict[str, int] = {}
        self._sleeping = False
        self._sleep_transition_source_id = 0
        self._notification_wake_source_id = 0
        self._notification_wake = False
        self._conversion_wake = False
        self._refusal_release_id = 0
        self._manual_drag_active = False
        self._manual_drag_moved = False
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
        self._cursor_play_enabled = True
        self._work_mode = "balanced"
        self._weather_reactions_enabled = True
        self._system_reactions_enabled = True
        self._reaction_frequency = "balanced"
        self._last_cursor_play_at = 0.0
        self._last_vertical_breath_at = time.monotonic()
        self._safe_browsing_active = False
        self._safe_browsing_release_id = 0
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

        # Clicks are captured by the parent Gtk.Overlay. This keeps hit
        # reactions and popover activation reliable when the bar wins hit-testing.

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
        if self._cold_mode:
            return None
        self._last_activity_at = time.monotonic()
        if self._personality_event_handler is None:
            return None
        response = self._personality_event_handler(event, payload)
        message = getattr(response, "message", None)
        if message is not None and self._message_handler is not None:
            self._message_handler(message)
        return response

    def set_inappropriate_content_active(self, active: bool) -> None:
        """Feed confirmed inappropriate-content exposure into Kai’s neural network."""
        active = bool(active)
        if active:
            if self._inappropriate_content_started_at is not None:
                return
            if self._inappropriate_content_release_id:
                GLib.source_remove(self._inappropriate_content_release_id)
                self._inappropriate_content_release_id = 0
            self._inappropriate_content_started_at = time.monotonic()
            self.neural_stimuli.set_inappropriate_content(0.0)
            self.neural_stimuli.set_inappropriate_content_final(False)
            self.neural_runtime.submit_stimuli(self.neural_stimuli.snapshot())
            self._inappropriate_content_session_id = str(time.time_ns())
            self._inappropriate_content_prompted = False
            self.animator.set_behavior_expression(
                "inappropriate-content", "confused", priority=55
            )
            self._tick_inappropriate_content()
            self._inappropriate_content_timer_id = GLib.timeout_add_seconds(
                1, self._tick_inappropriate_content
            )
            return

        started_at = self._inappropriate_content_started_at
        if started_at is None:
            return
        elapsed = max(0.0, time.monotonic() - started_at)
        self._inappropriate_content_started_at = None
        if self._inappropriate_content_timer_id:
            GLib.source_remove(self._inappropriate_content_timer_id)
            self._inappropriate_content_timer_id = 0
        self.animator.release_behavior_expression("inappropriate-content")
        self._inappropriate_content_prompted = False
        if elapsed >= 600.0:
            # Keep the final neural cue briefly so the decoder can emit SAD;
            # the affect engine then retains the resulting emotional state.
            self.neural_stimuli.set_inappropriate_content_final(True)
            self.neural_runtime.submit_stimuli(self.neural_stimuli.snapshot())
            self._inappropriate_content_release_id = GLib.timeout_add_seconds(
                15, self._release_inappropriate_neural_stimulus
            )
        else:
            self.neural_stimuli.set_inappropriate_content(0.0)
            self.neural_runtime.submit_stimuli(self.neural_stimuli.snapshot())

    def _release_inappropriate_neural_stimulus(self) -> bool:
        self._inappropriate_content_release_id = 0
        self.neural_stimuli.set_inappropriate_content(0.0)
        self.neural_stimuli.set_inappropriate_content_final(False)
        self.neural_runtime.submit_stimuli(self.neural_stimuli.snapshot())
        return GLib.SOURCE_REMOVE

    def _tick_inappropriate_content(self) -> bool:
        started_at = self._inappropriate_content_started_at
        if started_at is None or self._shutdown:
            self._inappropriate_content_timer_id = 0
            return GLib.SOURCE_REMOVE
        elapsed = max(0.0, time.monotonic() - started_at)
        if elapsed >= 180.0 and not self._inappropriate_content_prompted:
            self._inappropriate_content_prompted = True
            if self._message_handler is not None:
                self._message_handler(KaiMessage(
                    id=f"inappropriate-content:{self._inappropriate_content_session_id}:3m",
                    category=KaiMessageCategory.QUESTION,
                    title="Kai",
                    body="Tem certeza do que está fazendo?",
                    priority=70,
                    duration_ms=8_000,
                    source="inappropriate_content",
                ))
        if elapsed < 180.0:
            intensity = 0.0
        elif elapsed < 600.0:
            progress = (elapsed - 180.0) / 420.0
            intensity = 0.005 + 0.025 * progress
        else:
            intensity = 0.05
            self.neural_stimuli.set_inappropriate_content_final(True)
        self.neural_stimuli.set_inappropriate_content(intensity)
        self.neural_runtime.submit_stimuli(self.neural_stimuli.snapshot())
        return GLib.SOURCE_CONTINUE

    def _petting_is_blocked(self) -> bool:
        return (
            self._cold_mode
            or self._sleeping
            or self._bar_drag_active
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
        if self._sleeping:
            # Direct attention can wake an inactivity nap, but never overrides
            # the schedule, Study Mode, or fullscreen sleep conditions.
            if self._sleep_conditions == {"inactivity"}:
                self.note_activity()
            if self._sleeping:
                return
        if self._petting_is_blocked():
            return
        entered_at = time.monotonic()
        self._autonomous_pointer_present = True
        self._idle_seconds_at_pointer_entry = max(
            0.0, entered_at - self._last_activity_at
        )
        self._pointer_entered_at = entered_at
        if (
            self._cursor_play_enabled
            and self._work_mode != "discreet"
            and not self._manual_drag_active
            and not self._petting_tracker.active
        ):
            freq_mult = {"low": 1.8, "balanced": 1.0, "high": 0.6}.get(
                self._reaction_frequency, 1.0
            )
            if (entered_at - self._last_cursor_play_at) >= (18.0 * freq_mult):
                self._last_cursor_play_at = entered_at
                width = max(1.0, float(self.get_width()))
                direction = -1.0 if x < width / 2.0 else 1.0
                kind = "shy" if random.random() < 0.30 else "curious"
                self.animator.trigger_cursor_peek(kind, direction)
        self._petting_idle_seconds_at_enter = self._idle_seconds_at_pointer_entry
        self._petting_previous_mood = self.affect_engine.expression
        self.note_activity()
        # Pointer entry only starts a candidate session. Affection is not
        # accepted (and no petting animation starts) until one second of
        # deliberate movement has been observed by the tracker.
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
        if self._cursor_play_enabled and self._work_mode != "discreet":
            w = max(1.0, float(self.get_width()))
            h = max(1.0, float(self.get_height()))
            gx = ((x / w) - 0.5) * 4.0
            gy = ((y / h) - 0.5) * 2.6
            self.animator.set_cursor_gaze(gx, gy)
        self._ensure_petting_tick()

    def _on_pointer_leave(self, _controller) -> None:
        self._autonomous_pointer_present = False
        self.animator.set_cursor_gaze(0.0, 0.0)
        was_petting = self._petting_tracker.leave()
        self._stop_petting_tick()
        self.animator.clear_petting_motion()
        if self._petting_watch_active:
            self.animator.release_behavior_expression("petting-watch")
            self._petting_watch_active = False
        if was_petting and not self._petting_refused:
            duration = max(0.0, time.monotonic() - self._petting_tracker.started_at)
            previous_mood = self._petting_previous_mood
            # Dialogue is intentionally emitted only after the pointer leaves.
            response = self._emit_personality_event(
                "petting_confirmed",
                event_id=f"petting-{time.time_ns()}",
                repeated=False,
                direction=self._petting_tracker.direction,
                idle_seconds=self._petting_idle_seconds_at_enter,
                duration_seconds=duration,
            )
            if bool(getattr(response, "refuse_petting", False)):
                self._refuse_petting()
            reading_minutes = self._bible_read_seconds / 60.0
            petting_minutes = duration / 60.0
            if previous_mood == "melancholic":
                self._trigger_startle()
                happy_minutes = min(30.0, max(5.0, 0.10 * petting_minutes * reading_minutes))
                self._schedule_happiness(happy_minutes * 60.0, after_startle=True)
            elif reading_minutes > 0.0:
                # Reading followed by affection combines both stimuli.
                happy_minutes = min(30.0, max(5.0, 0.10 * petting_minutes * reading_minutes))
                self._schedule_happiness(happy_minutes * 60.0)
            if reading_minutes > 0.0:
                self._bible_read_seconds = 0.0
            self._petting_previous_mood = None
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
        if self._petting_watch_active:
            self.animator.release_behavior_expression("petting-watch")
            self._petting_watch_active = False
        self._petting_previous_mood = None

    def _on_petting_tick(self) -> bool:
        if self._petting_is_blocked():
            self._petting_tracker.cancel()
            self._petting_tick_id = 0
            return GLib.SOURCE_REMOVE
        # Keep the hover session alive until Gtk.EventControllerMotion emits
        # leave. Thresholds may classify a stroke, but never end petting or
        # trigger speech while the pointer is still over Kai.
        event = self._petting_tracker.tick()
        if event in {"confirmed", "repeated"} and not self._petting_watch_active:
            self.animator.set_behavior_expression(
                "petting-watch", "attentive", priority=30
            )
            self._petting_watch_active = True
            self.animator.set_petting_motion(self._petting_tracker.direction)

        if self._petting_tracker.active:
            return GLib.SOURCE_CONTINUE
        self._petting_tick_id = 0
        return GLib.SOURCE_REMOVE

    def trigger_watch(self) -> None:
        """Show a 3-second contextual observation animation, never a mood."""
        self.animator.set_behavior_expression(
            "reaction-watch", "attentive", priority=35, duration_ms=3_000
        )

    def _trigger_startle(self) -> None:
        """Show a 3-second surprise animation without changing Kai's mood."""
        if self._startle_timeout_id:
            GLib.source_remove(self._startle_timeout_id)
            self._startle_timeout_id = 0
        self.animator.set_behavior_expression(
            "reaction-startle", "surprised", priority=1_100, duration_ms=3_000
        )

    def _schedule_happiness(self, duration_seconds: float, *, after_startle: bool = False) -> None:
        """Apply a bounded happy mood, optionally after the STARTLE reaction."""
        if self._happy_timeout_id:
            GLib.source_remove(self._happy_timeout_id)
            self._happy_timeout_id = 0
        if self._startle_timeout_id:
            GLib.source_remove(self._startle_timeout_id)
            self._startle_timeout_id = 0
        if after_startle:
            self._startle_timeout_id = GLib.timeout_add(3_000, self._begin_happiness, duration_seconds)
        else:
            self._begin_happiness(duration_seconds)

    def _begin_happiness(self, duration_seconds: float) -> bool:
        self._startle_timeout_id = 0
        if self._happy_timeout_id:
            GLib.source_remove(self._happy_timeout_id)
        self._happy_timeout_id = GLib.timeout_add_seconds(
            max(1, round(duration_seconds)), self._finish_happiness
        )
        self.affect_engine.set_target(0.9, 0.8, urgent=True)
        self._refresh_affect_visual()
        return GLib.SOURCE_REMOVE

    def _finish_happiness(self) -> bool:
        self._happy_timeout_id = 0
        if (
            self.affect_engine.target_valence >= 0.8
            and self.affect_engine.target_arousal >= 0.7
        ):
            self.affect_engine.set_target(0.0, 0.0)
            self._refresh_affect_visual()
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
        """Keep the day-10 red-eye marker without forcing a mood change."""
        self.state.red_eyes = days_absent >= 10
        self.queue_draw()

    def on_bible_opened(self, *, startle: bool = False, celebration: bool = False) -> None:
        """Opening the Bible is not reading; after a day away it only triggers STARTLE."""
        sleep_was_active = set(self._sleep_conditions) if self._sleeping else set()
        self.note_activity()
        for cause in sleep_was_active:
            self.set_sleep_condition(cause, True)
        if self._refusal_release_id:
            GLib.source_remove(self._refusal_release_id)
            self._refusal_release_id = 0
        self._petting_refused = False
        self.animator.release_behavior_expression("holy-book-refusal")
        self.release_movement("petting_refusal")
        if startle:
            self._trigger_startle()

    def on_bible_read_interval(self, seconds: float = 180.0) -> None:
        """Use the Bible reader's repeating 3-minute stopwatch as positive input."""
        interval = max(0.0, min(600.0, float(seconds)))
        if interval <= 0:
            return
        self._bible_read_seconds = min(3_600.0, self._bible_read_seconds + interval)
        self.apply_affect_stimulus(0.18, -0.02, urgent=True)
        self._schedule_happiness(300.0)

    @property
    def is_sleeping(self) -> bool:
        return self._sleeping

    def set_sleep_condition(
        self, name: str, active: bool, *, wake_delay: int = 0
    ) -> None:
        """Track independent sleep causes; schedule sleep always wins over wake delays."""
        if active:
            pending = self._sleep_wake_sources.pop(name, 0)
            if pending:
                GLib.source_remove(pending)
            self._sleep_conditions.add(name)
        elif name in self._sleep_conditions:
            if name in self._sleep_wake_sources and wake_delay > 0:
                return
            pending = self._sleep_wake_sources.pop(name, 0)
            if pending:
                GLib.source_remove(pending)
            if wake_delay > 0 and name in {"fullscreen", "study_mode"}:
                self._sleep_wake_sources[name] = GLib.timeout_add_seconds(
                    int(wake_delay), self._release_sleep_condition, name
                )
            else:
                self._sleep_conditions.discard(name)
        self._sync_sleep_state()

    def _release_sleep_condition(self, name: str) -> bool:
        self._sleep_wake_sources.pop(name, None)
        self._sleep_conditions.discard(name)
        self._sync_sleep_state()
        return GLib.SOURCE_REMOVE

    def _sync_sleep_state(self) -> None:
        conversion_is_only_override = (
            self._conversion_wake and self._sleep_conditions == {"schedule"}
        )
        should_sleep = bool(self._sleep_conditions) and not (
            self._notification_wake or conversion_is_only_override
        )
        if should_sleep == self._sleeping:
            return
        self._sleeping = should_sleep
        if should_sleep:
            self._cancel_petting()
            self.animator.start()
            self.animator.set_sleep_visual_mode(True)
            # A short, gentle sleepy-eye sequence precedes the fully closed
            # sleeping expression. It is cancelled cleanly if Kai wakes early.
            self.animator.set_behavior_expression(
                "sleep-state", "sleepy", priority=1_000
            )
            if self._sleep_transition_source_id:
                GLib.source_remove(self._sleep_transition_source_id)
            self._sleep_transition_source_id = GLib.timeout_add(
                2_400, self._finish_sleep_transition
            )
            self._interrupt_autonomous_movement()
        else:
            if self._sleep_transition_source_id:
                GLib.source_remove(self._sleep_transition_source_id)
                self._sleep_transition_source_id = 0
            self.animator.set_sleep_visual_mode(False)
            self.animator.release_behavior_expression("sleep-state")
            self._refresh_affect_visual()

    def _finish_sleep_transition(self) -> bool:
        self._sleep_transition_source_id = 0
        if self._sleeping:
            self.animator.set_behavior_expression(
                "sleep-state", "sleeping", priority=1_000
            )
        return GLib.SOURCE_REMOVE

    def begin_conversion_wake(self) -> bool:
        """Temporarily wake Kai for file conversion without cancelling scheduled sleep.

        Conversion only overrides the natural night schedule. Other sleep causes
        (fullscreen, Study Mode) remain authoritative.
        """
        if self._cold_mode or not self._sleeping or self._sleep_conditions != {"schedule"}:
            return False
        self._conversion_wake = True
        self._sync_sleep_state()
        return not self._sleeping

    def end_conversion_wake(self) -> None:
        """Restore the natural sleep state after the conversion interaction ends."""
        if not self._conversion_wake:
            return
        self._conversion_wake = False
        self._sync_sleep_state()

    def wake_for_message(self, duration_ms: int | None = None) -> None:
        """Temporarily wake Kai for a timer or a deferred message."""
        self._notification_wake = True
        self._sync_sleep_state()
        if self._notification_wake_source_id:
            GLib.source_remove(self._notification_wake_source_id)
        seconds = 60 if duration_ms is None else max(3, round(duration_ms / 1000) + 1)
        self._notification_wake_source_id = GLib.timeout_add_seconds(
            seconds, self._finish_notification_wake
        )

    def _finish_notification_wake(self) -> bool:
        self._notification_wake_source_id = 0
        self._notification_wake = False
        self._sync_sleep_state()
        return GLib.SOURCE_REMOVE

    def note_activity(self) -> None:
        self._last_activity_at = time.monotonic()
        self.set_sleep_condition("inactivity", False)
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
        if not self._cold_mode and not self._autonomous_movement_source_id and not self._shutdown:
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
        if self._cold_mode:
            return False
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
        if self._cold_mode:
            return False
        accepted = self.movement.hold(owner, priority=priority)
        if accepted:
            self._movement_arrival_callback = None
            self._ensure_movement_tick()
        return accepted

    def release_movement(self, owner: str) -> bool:
        if self._cold_mode:
            return False
        released = self.movement.release(owner)
        if released:
            self._movement_arrival_callback = None
            self._ensure_movement_tick()
        return released

    def _apply_movement_position(self) -> None:
        # Cold mode disables autonomous movement, not layout positioning. GTK
        # still needs the collision-safe x coordinate calculated from the bar
        # geometry; skipping this margin leaves Kai at Align.START over buttons.
        self.set_margin_start(max(0, round(self.movement.x)))

    def _ensure_movement_tick(self) -> None:
        if self._cold_mode:
            return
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
        if self._cold_mode:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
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
        self._manual_drag_moved = False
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
        if abs(pointer_delta) >= 6.0:
            self._manual_drag_moved = True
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
        self._manual_drag_moved = False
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
        self._manual_drag_moved = False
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

    def _on_click_pressed(self, _gesture, _n_press, x, _y) -> None:
        """Animate the hit immediately, independent of mood and release handling."""
        if getattr(self, "_cold_mode", False):
            return
        center = self.get_width() / 2.0
        middle_zone = max(5.0, self.get_width() * 0.12)
        if x < center - middle_zone:
            struck_eyes = ("left",)
        elif x > center + middle_zone:
            struck_eyes = ("right",)
        else:
            struck_eyes = ("left", "right")
        if not getattr(self, "_sleeping", False):
            self.animator.blink_eyes(struck_eyes, duration_ms=420)
        self.queue_draw()

    def _wake_for_direct_click(self) -> bool:
        """Wake for a direct click unless the configured natural sleep schedule is active."""
        if not self._sleeping or "schedule" in self._sleep_conditions:
            return False
        # A click is an explicit request for attention: release every temporary
        # sleep cause immediately, including a pending fullscreen wake delay.
        for cause in tuple(self._sleep_conditions):
            self.set_sleep_condition(cause, False)
        return not self._sleeping

    def _on_click_released(self, _gesture, _n_press, _x, _y) -> None:
        """Process click effects; the hit blink already began on press."""
        if getattr(self, "_cold_mode", False):
            if self.popover is not None and not self.popover.get_visible():
                self.popover.open_idle()
            return
        if self._manual_drag_active and not self._manual_drag_moved:
            # Gtk.GestureDrag starts on button press; a stationary release is a click.
            self._manual_drag_active = False
            self.animator.clear_drag_motion()
            if self.movement.owner == "manual_drag":
                self.movement.release("manual_drag")
                self._ensure_movement_tick()
        elif self._manual_drag_active or self._suppress_drag_click:
            return
        if self._sleeping and not self._wake_for_direct_click():
            self.animator.set_behavior_expression(
                "sleep-hit-watch", "attentive", priority=1_100, duration_ms=3_000
            )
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
        if self._cold_mode:
            self.animator.stop()
            return
        self.animator.start()
        if self._sleeping:
            self.animator.set_behavior_expression(
                "sleep-state", "sleeping", priority=1_000
            )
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
        if self._cold_mode:
            return
        self._latest_neural_motor = motor
        normalized = motor.strip().upper() if isinstance(motor, str) else None
        if normalized == "STARTLE":
            self.animator.set_behavior_expression(
                "neural-startle", "surprised", priority=1_100, duration_ms=3_000
            )
            return
        if normalized in {"CHEER", "ANGRY", "SAD", "SETTLE", "DROWSE", "WANDER"}:
            self.affect_engine.receive_motor(normalized)
            self._refresh_affect_visual()

    def apply_affect_stimulus(
        self, valence_delta: float, arousal_delta: float, *, urgent: bool = False
    ) -> None:
        """Apply a bounded non-neural stimulus without erasing the current mood."""
        if self._cold_mode:
            return
        self.affect_engine.apply_stimulus(
            valence_delta, arousal_delta, urgent=urgent
        )
        self._refresh_affect_visual()

    def _refresh_affect_visual(self) -> None:
        """Translate affect classification into Kai's existing two-square face."""
        if self._cold_mode:
            return
        visual = {
            "happy": "happy",
            "content": "calm",
            "curious": "calm",
            "calm": "calm",
            "angry": "angry",
            "melancholic": "melancholic",
            "sleepy": "sleepy",
        }.get(self.affect_engine.expression, "calm")
        self.animator.show_neural_expression(visual)

    def _on_affect_tick(self) -> bool:
        if self._shutdown or self._cold_mode:
            self._affect_timer_id = None
            return GLib.SOURCE_REMOVE
        now = time.monotonic()
        if now - self._last_activity_at >= 7_200:
            self.set_sleep_condition("inactivity", True)
        if (
            not self._sleeping
            and self._work_mode != "discreet"
            and not self.animator._utility_tokens
            and (now - self._last_vertical_breath_at) >= 16.0
        ):
            self._last_vertical_breath_at = now
            self.animator.trigger_vertical_breath(3.0)
        self.affect_engine.advance()
        self._refresh_affect_visual()
        return GLib.SOURCE_CONTINUE

    @property
    def cold_mode(self) -> bool:
        return self._cold_mode

    def set_cold_mode(self, enabled: bool) -> None:
        """Disable Kai's neural/emotional runtime while preserving file conversion."""
        enabled = bool(enabled)
        if enabled == self._cold_mode:
            return
        self._cold_mode = enabled
        self.state.cold_mode = enabled

        if enabled:
            # Stop the network completely; keep the original matrix/state files intact.
            self.neural_runtime.shutdown()
            for timer_name in (
                "_inappropriate_content_timer_id",
                "_inappropriate_content_release_id",
                "_happy_timeout_id",
                "_startle_timeout_id",
                "_sleep_transition_source_id",
                "_notification_wake_source_id",
                "_poke_timeout_id",
                "_refusal_release_id",
            ):
                timer_id = getattr(self, timer_name, 0)
                if timer_id:
                    GLib.source_remove(timer_id)
                    setattr(self, timer_name, 0)
            for timer_id in tuple(self._sleep_wake_sources.values()):
                GLib.source_remove(timer_id)
            self._sleep_wake_sources.clear()
            self._inappropriate_content_started_at = None
            self._inappropriate_content_prompted = False
            self._notification_wake = False
            self._conversion_wake = False
            if self._affect_timer_id is not None:
                GLib.source_remove(self._affect_timer_id)
                self._affect_timer_id = None
            for name in ("_autonomous_movement_source_id", "_autonomous_pause_source_id"):
                source_id = getattr(self, name, 0)
                if source_id:
                    GLib.source_remove(source_id)
                    setattr(self, name, 0)
            if self._movement_tick_id is not None:
                GLib.source_remove(self._movement_tick_id)
                self._movement_tick_id = None
            self._cancel_petting()
            self._interrupt_autonomous_movement(return_to_rest=False)
            self._movement_arrival_callback = None
            self.animator.set_enabled(False)
            self.state.set_expression("neutral")
            self.state.current_shape = dict(EYE_SHAPES["neutral"])
            self.state.target_shape = dict(EYE_SHAPES["neutral"])
            self.state.mouth_open = 0.0
            self.state.mouth_target = 0.0
            self.state.low_battery_active = False
            self.state.low_battery_progress = 0.0
            self.state.red_eyes = False
            self.state.tilt = 0.0
            self.state.vertical_offset = 0.0
        else:
            # shutdown() is terminal for a KaiRuntime instance; create a fresh,
            # lazy runtime so the matrix is loaded only if normal mode resumes.
            self.neural_runtime = KaiRuntime(self.behavior_coordinator.receive_neural_motor)
            self.animator.set_enabled(True)
            if self.get_mapped():
                self.animator.start()
                if self._affect_timer_id is None:
                    self._affect_timer_id = GLib.timeout_add(100, self._on_affect_tick)
                self.neural_runtime.start()
                self._start_autonomous_movement_monitor()
                self._ensure_movement_tick()

        self.queue_draw()

    def apply_personality_settings(self, settings) -> None:
        """Apply persisted Kai Personality Settings without altering affect rules."""
        self._reaction_frequency = str(settings.get("kai_reaction_frequency", "balanced"))
        self._work_mode = str(settings.get("kai_work_mode", "balanced"))
        self._system_reactions_enabled = bool(
            settings.get("kai_system_reactions_enabled", True)
        )
        self._weather_reactions_enabled = bool(
            settings.get("kai_weather_reactions_enabled", True)
        )
        self._cursor_play_enabled = bool(
            settings.get("kai_cursor_play_enabled", True)
        )
        raw_intensity = settings.get("kai_animation_intensity", 100)
        try:
            intensity = max(25, min(150, int(raw_intensity))) / 100.0
        except (TypeError, ValueError):
            intensity = 1.0
        if self._work_mode == "discreet":
            intensity = min(intensity, 0.5)
        self.animator.set_animation_intensity(intensity)

    def react_system_event(self, event: str, detail: str = "") -> None:
        """Play a bounded, priority-safe reaction to a system event."""
        if self._shutdown or self._sleeping or not self._system_reactions_enabled:
            return
        if event == "low_battery":
            self.animator.trigger_low_battery_animation()
            return
        if event in {"boot_welcome", "power_restored", "power_connected", "network_restored", "rare"}:
            self.animator.set_behavior_expression(
                f"sys-{event}", "happy", priority=32, duration_ms=2_000
            )
            self.animator.trigger_vertical_breath(2.4)
            return
        if event == "power_disconnected":
            # Unplugging is a low-energy event; use the same short battery
            # reaction as an actual threshold crossing, without a second state.
            self.animator.trigger_low_battery_animation()
            return
        if event == "network_lost":
            self.animator.set_behavior_expression(
                "sys-network-lost", "melancholic", priority=32, duration_ms=2_200
            )
            return
        if event == "new_app":
            self.animator.set_behavior_expression(
                "sys-new-app", "attentive", priority=28, duration_ms=1_600
            )

    def react_weather(self, condition: str) -> None:
        """Play a brief contextual reaction to local weather from the browser extension."""
        if self._shutdown or self._sleeping or not self._weather_reactions_enabled:
            return
        normalized = (condition or "").strip().lower()
        mapping = {
            "rain": ("melancholic", 2_400),
            "storm": ("melancholic", 2_400),
            "snow": ("surprised", 2_200),
            "cold": ("sleepy", 2_200),
            "hot": ("sleepy", 2_400),
            "clear": ("happy", 2_200),
            "pleasant": ("happy", 2_200),
        }
        entry = mapping.get(normalized)
        if entry is None:
            return
        expr, dur = entry
        self.animator.set_behavior_expression(
            "weather-reaction", expr, priority=26, duration_ms=dur
        )
        if expr == "happy":
            self.animator.trigger_vertical_breath(2.2)

    def run_safe_browsing_intervention(
        self,
        *,
        window_bounds: dict | None,
        on_close_target: Callable[[], object],
        on_speak: Callable[[], object],
    ) -> bool:
        """Execute Kai Safe Browsing intervention: confused -> move -> close -> return -> speak."""
        if (
            self._shutdown
            or self._sleeping
            or self._safe_browsing_active
            or self.animator.has_utility_priority_at_least(70)
            or self.movement.owner in {"processing", "receive", "drag", "manual_drag"}
        ):
            return False

        self._safe_browsing_active = True
        self.animator.set_behavior_expression(
            "safe-browsing", "confused", priority=55
        )

        def _finish_cleanup() -> bool:
            self._safe_browsing_release_id = 0
            self._safe_browsing_active = False
            self.animator.release_behavior_expression("safe-browsing")
            self._refresh_affect_visual()
            return GLib.SOURCE_REMOVE

        def _on_arrived() -> None:
            try:
                on_close_target()
            except Exception:
                pass
            self.release_movement("safe_browsing")
            try:
                on_speak()
            except Exception:
                pass
            if self._safe_browsing_release_id:
                GLib.source_remove(self._safe_browsing_release_id)
            self._safe_browsing_release_id = GLib.timeout_add(2_200, _finish_cleanup)

        target_x = None
        if (
            isinstance(window_bounds, dict)
            and self.movement.configured
            and self.movement.segments
            and int(window_bounds.get("width", 0)) > 0
        ):
            center_x = float(window_bounds.get("left", 0)) + float(window_bounds["width"]) / 2.0
            desired = center_x - max(24.0, float(self.config.width)) / 2.0
            # Pick the nearest legal position within Kai's collision-free segments
            best_seg = min(
                self.movement.segments,
                key=lambda seg: abs(seg.clamp(desired) - desired),
            )
            target_x = best_seg.clamp(desired)

        if target_x is not None and self.move_to_x(
            "safe_browsing",
            target_x,
            running=True,
            on_arrival=_on_arrived,
        ):
            return True

        # Safe fallback when valid window coordinates or movement space are unavailable
        _on_arrived()
        return True

    def _on_utility_override(self, name: str, active: bool) -> None:
        """Invalidate visual deduplication before utility priority changes."""
        self.expression_behavior.invalidate_visual_state()
        self.behavior_coordinator.set_utility_override(name, active)
        # A temporary reaction can outlive the neural update that preceded it.
        # When the final utility override is released, explicitly restore the
        # current affect expression instead of leaving the face at neutral or
        # waiting for a future neural motor to happen to refresh it.
        if not active and not self.animator._utility_tokens:
            self._refresh_affect_visual()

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
        if self._inappropriate_content_timer_id:
            GLib.source_remove(self._inappropriate_content_timer_id)
            self._inappropriate_content_timer_id = 0
        if self._inappropriate_content_release_id:
            GLib.source_remove(self._inappropriate_content_release_id)
            self._inappropriate_content_release_id = 0
        for source_id in tuple(self._sleep_wake_sources.values()):
            GLib.source_remove(source_id)
        self._sleep_wake_sources.clear()
        if self._notification_wake_source_id:
            GLib.source_remove(self._notification_wake_source_id)
            self._notification_wake_source_id = 0
        if self._sleep_transition_source_id:
            GLib.source_remove(self._sleep_transition_source_id)
            self._sleep_transition_source_id = 0
        for timer_name in ("_happy_timeout_id", "_startle_timeout_id", "_safe_browsing_release_id"):
            timer_id = getattr(self, timer_name, 0)
            if timer_id:
                GLib.source_remove(timer_id)
                setattr(self, timer_name, 0)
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
