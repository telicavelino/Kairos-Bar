"""Verification tests for Kai visual integration (Phase 4)."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from kairos_bar.core.settings import Settings
from kairos_bar.interface.bar.kai_behavior import MOTOR_EXPRESSIONS
from kairos_bar.interface.bar.kai import (
    EYE_SHAPES,
    KAI_GREEN_HEX,
    KAI_GREEN_RGB,
    KAI_RED_RGB,
    KaiAnimator,
    KaiConfig,
    KaiRenderer,
    KaiState,
    KaiWidget,
)


class KaiTests(unittest.TestCase):
    def test_official_color_is_spotify_green(self):
        self.assertEqual(KAI_GREEN_HEX, "#1DB954")
        self.assertAlmostEqual(KAI_GREEN_RGB[0], 29 / 255.0)
        self.assertAlmostEqual(KAI_GREEN_RGB[1], 185 / 255.0)
        self.assertAlmostEqual(KAI_GREEN_RGB[2], 84 / 255.0)

    def test_neutral_eyes_are_square_and_mouth_is_invisible(self):
        neutral = EYE_SHAPES["neutral"]
        self.assertEqual(neutral["w_ratio"], neutral["h_ratio"])

        state = KaiState()
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
        ctx = cairo.Context(surface)
        KaiRenderer.draw(ctx, 80, 56, state)
        surface.flush()

        data = bytes(surface.get_data())
        stride = surface.get_stride()

        # Check center-bottom area (mouth zone) has zero alpha in neutral state
        mouth_alpha_sum = 0
        for y in range(42, 54):
            for x in range(30, 50):
                mouth_alpha_sum += data[y * stride + x * 4 + 3]
        self.assertEqual(mouth_alpha_sum, 0)

        # Check borders (y=0, x=0) have zero alpha (no frame/box drawn)
        border_alpha = sum(data[x * 4 + 3] for x in range(80))
        self.assertEqual(border_alpha, 0)

        # Check green pixels exist in eye regions (BGRA premultiplied in cairo ARGB32 little-endian)
        green_pixels = 0
        for y in range(14, 42):
            for x in range(12, 68):
                offset = y * stride + x * 4
                b, g, r, a = data[offset], data[offset + 1], data[offset + 2], data[offset + 3]
                if a == 255 and abs(r - 29) <= 2 and abs(g - 185) <= 2 and abs(b - 84) <= 2:
                    green_pixels += 1
        self.assertGreater(green_pixels, 100)

    def test_angry_expression_is_available_and_renders_on_the_existing_two_square_face(self):
        self.assertIn("angry", EYE_SHAPES)
        state = KaiState()
        state.set_expression("angry")
        state.current_shape = dict(state.target_shape)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
        KaiRenderer.draw(cairo.Context(surface), 80, 56, state)
        surface.flush()
        self.assertGreater(sum(surface.get_data()), 0)

    def test_red_eyes_render_in_red_without_changing_the_eye_geometry(self):
        state = KaiState(red_eyes=True)
        state.set_expression("angry")
        state.current_shape = dict(state.target_shape)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
        KaiRenderer.draw(cairo.Context(surface), 80, 56, state)
        surface.flush()
        data = bytes(surface.get_data())
        stride = surface.get_stride()
        red_pixels = 0
        for y in range(8, 48):
            for x in range(8, 72):
                offset = y * stride + x * 4
                blue, green, red, alpha = data[offset:offset + 4]
                if alpha == 255 and abs(red - 229) <= 2 and abs(green - 57) <= 2 and abs(blue - 53) <= 2:
                    red_pixels += 1
        self.assertGreater(red_pixels, 100)

    def test_bible_absence_activates_red_eyes_on_day_ten_and_clears_on_return(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        try:
            widget.set_bible_absence_state(9)
            self.assertFalse(widget.state.red_eyes)
            widget.set_bible_absence_state(10)
            self.assertTrue(widget.state.red_eyes)
            widget.set_bible_absence_state(0)
            self.assertFalse(widget.state.red_eyes)
        finally:
            widget.shutdown()

    def test_poke_blink_can_close_only_the_struck_eye(self):
        state = KaiState(left_blink_open=0.08, right_blink_open=1.0)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
        KaiRenderer.draw(cairo.Context(surface), 80, 56, state)
        surface.flush()
        data = bytes(surface.get_data())
        stride = surface.get_stride()

        def green_pixels(x0, x1):
            count = 0
            for y in range(10, 46):
                for x in range(x0, x1):
                    offset = y * stride + x * 4
                    blue, green, red, alpha = data[offset:offset + 4]
                    if alpha == 255 and abs(red - 29) <= 2 and abs(green - 185) <= 2 and abs(blue - 84) <= 2:
                        count += 1
            return count

        self.assertLess(green_pixels(8, 32), green_pixels(48, 72) * 0.25)

    def test_every_neural_expression_renders_inside_the_existing_cairo_surface(self):
        for expression in MOTOR_EXPRESSIONS.values():
            with self.subTest(expression=expression):
                state = KaiState()
                state.set_expression(expression)
                state.current_shape = dict(state.target_shape)
                surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
                KaiRenderer.draw(cairo.Context(surface), 80, 56, state)
                surface.flush()

                data = bytes(surface.get_data())
                stride = surface.get_stride()
                green_pixels = 0
                for y in range(56):
                    for x in range(80):
                        offset = y * stride + x * 4
                        blue, green, red, alpha = data[offset:offset + 4]
                        if (
                            alpha == 255
                            and abs(red - 29) <= 2
                            and abs(green - 185) <= 2
                            and abs(blue - 84) <= 2
                        ):
                            green_pixels += 1
                self.assertGreater(green_pixels, 40)

    def test_conditional_mouth_appears_and_disappears(self):
        state = KaiState()
        state.mouth_open = 1.0
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
        ctx = cairo.Context(surface)
        KaiRenderer.draw(ctx, 80, 56, state)
        surface.flush()

        data = bytes(surface.get_data())
        stride = surface.get_stride()
        mouth_green_pixels = 0
        for y in range(34, 52):
            for x in range(25, 55):
                offset = y * stride + x * 4
                b, g, r, a = data[offset], data[offset + 1], data[offset + 2], data[offset + 3]
                if a == 255 and abs(r - 29) <= 2 and abs(g - 185) <= 2 and abs(b - 84) <= 2:
                    mouth_green_pixels += 1
        self.assertGreater(mouth_green_pixels, 30)

        # Revert to neutral mouth_open = 0.0 -> mouth disappears
        state.mouth_open = 0.0
        surface2 = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
        ctx2 = cairo.Context(surface2)
        KaiRenderer.draw(ctx2, 80, 56, state)
        surface2.flush()
        data2 = bytes(surface2.get_data())
        mouth_alpha_after = sum(
            data2[y * stride + x * 4 + 3] for y in range(42, 54) for x in range(30, 50)
        )
        self.assertEqual(mouth_alpha_after, 0)

    def test_animator_stops_frame_loop_when_idle_and_on_shutdown(self):
        state = KaiState()
        redraws = 0

        def on_redraw():
            nonlocal redraws
            redraws += 1

        animator = KaiAnimator(state, on_redraw)
        animator.start()
        self.assertIsNotNone(animator._blink_timer_id)
        self.assertIsNone(animator._frame_timer_id)

        animator.trigger_rejected(duration_ms=500)
        self.assertIsNotNone(animator._frame_timer_id)
        animator.stop()
        self.assertIsNone(animator._frame_timer_id)
        self.assertIsNone(animator._blink_timer_id)
        self.assertIsNone(animator._revert_timer_id)

    def test_settings_include_compact_kai_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            self.assertEqual(settings.get("kai_width"), 64)
            self.assertEqual(settings.get("kai_height"), 42)
            self.assertEqual(settings.get("kai_eye_size"), 16)
            self.assertEqual(settings.get("kai_eye_spacing"), 10)

    def test_responsive_scaling_preserves_eye_proportions_and_fits_bounds(self):
        cfg = KaiConfig(width=80, height=56, eye_size=24, eye_spacing=16)
        # Normal size fits without shrinking
        eye_full, gap_full = KaiRenderer.compute_scaled_metrics(80, 56, cfg)
        self.assertAlmostEqual(eye_full, 24.0)
        self.assertAlmostEqual(gap_full, 16.0)

        # Constrained bar height/width scales both eye_size and eye_spacing uniformly
        eye_small, gap_small = KaiRenderer.compute_scaled_metrics(36, 26, cfg)
        self.assertLess(eye_small, 24.0)
        self.assertAlmostEqual(eye_small / gap_small, 24.0 / 16.0)
        self.assertLessEqual(2.0 * eye_small + gap_small, 36.0 - 4.0 + 0.01)

    def test_widget_caps_height_to_bar_without_forcing_bar_growth(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        cfg = KaiConfig(width=120, height=90, eye_size=30, eye_spacing=16)
        widget = KaiWidget(config=cfg, bar_height=34)
        self.assertEqual(widget.get_content_height(), 30)  # capped to bar_height - 4
        min_w, _nat_w, _mb, _nb = widget.measure(Gtk.Orientation.HORIZONTAL, -1)
        min_h, _nat_h, _mb2, _nb2 = widget.measure(Gtk.Orientation.VERTICAL, -1)
        self.assertLessEqual(min_w, 120)
        self.assertLessEqual(min_h, 30)

    def test_kai_popover_requires_double_click_without_cancelling_petting(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        opened = []
        popover_visible = False

        def toggle_popover():
            nonlocal popover_visible
            popover_visible = not popover_visible
            opened.append(popover_visible)

        widget.popover = SimpleNamespace(open_idle=toggle_popover)
        widget._petting_tracker.enter(10, 10)
        widget._petting_tracker.confirmed = True
        try:
            widget._on_click_released(None, 1, 10, 10)
            self.assertEqual(opened, [])
            self.assertTrue(widget._petting_tracker.active)
            widget._on_click_released(None, 2, 10, 10)
            self.assertEqual(opened, [True])
            self.assertTrue(widget._petting_tracker.active)
            self.assertTrue(widget._petting_tracker.confirmed)
        finally:
            widget.shutdown()

    def test_petting_expression_does_not_block_petting_but_completion_does(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        try:
            widget.animator.set_behavior_expression("petting", "happy", priority=30)
            self.assertFalse(widget._petting_is_blocked())
            widget.animator.set_behavior_expression(
                "completion", "interacting", priority=70
            )
            self.assertTrue(widget._petting_is_blocked())
        finally:
            widget.shutdown()

    def test_manual_drag_is_independent_and_returns_without_changing_expression(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        widget.animator.start()
        widget.configure_movement(1_000, 60, [])
        events = []
        widget.set_personality_event_handler(
            lambda event, payload: events.append((event, payload))
        )
        initial_expression = widget.state.expression
        gesture = SimpleNamespace(set_state=lambda state: self.fail(
            f"unexpectedly denied drag: {state}"
        ))
        try:
            widget._on_manual_drag_begin(gesture, 20, 12)
            self.assertEqual(widget.movement.owner, "manual_drag")
            widget._on_manual_drag_update(gesture, -60, 0)
            self.assertEqual(widget.animator._drag_tilt_direction, -1.0)
            widget.animator._on_frame()
            self.assertLess(widget.state.tilt, 0.0)
            widget._on_manual_drag_update(gesture, 240, 0)
            self.assertEqual(widget.animator._drag_tilt_direction, 1.0)
            for _ in range(40):
                widget.movement.advance(0.016)
            self.assertGreater(widget.movement.x, 500)
            widget._on_manual_drag_end(gesture, 240, 0)
            self.assertEqual(widget.animator._drag_tilt_direction, 0.0)
            self.assertEqual(widget.movement.owner, "rest")
            self.assertEqual(events[0][0], "manual_drag_completed")
            for _ in range(1_000):
                if not widget.movement.moving:
                    break
                widget.movement.advance(0.016)
            self.assertAlmostEqual(widget.movement.x, widget.movement._rest_x, places=1)
            self.assertEqual(widget.state.expression, initial_expression)
        finally:
            widget.shutdown()

    def test_idle_movement_starts_only_when_due_and_user_activity_stops_it(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        try:
            widget.configure_movement(800, 30, [])
            widget.set_autonomous_movement_guard(lambda: True)
            now = time.monotonic()
            widget._last_activity_at = now - widget.idle_movement_policy.IDLE_DELAY_SECONDS
            widget._autonomous_last_move_at = now - widget.idle_movement_policy.COOLDOWN_SECONDS
            original_expression = widget.state.expression
            widget._check_autonomous_movement(now=now)
            self.assertEqual(widget.movement.owner, "wander")
            self.assertTrue(widget.movement.moving)
            self.assertEqual(widget.state.expression, original_expression)

            home = widget.movement._rest_x
            widget.movement.advance(0.1)
            interrupted_at = widget.movement.x
            self.assertNotAlmostEqual(interrupted_at, home)
            widget.note_activity()
            self.assertEqual(widget.movement.owner, "rest")
            self.assertTrue(widget.movement.moving)
            self.assertAlmostEqual(widget.movement.target_x, home)
            for _ in range(1_000):
                if not widget.movement.moving:
                    break
                widget.movement.advance(0.016)
            self.assertAlmostEqual(widget.movement.x, home, places=1)
        finally:
            widget.shutdown()

    def test_idle_movement_yields_when_popover_guard_closes(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        try:
            widget.configure_movement(800, 30, [])
            allowed = {"value": True}
            widget.set_autonomous_movement_guard(lambda: allowed["value"])
            now = time.monotonic()
            widget._last_activity_at = now - widget.idle_movement_policy.IDLE_DELAY_SECONDS
            widget._autonomous_last_move_at = now - widget.idle_movement_policy.COOLDOWN_SECONDS
            widget._check_autonomous_movement(now=now)
            self.assertEqual(widget.movement.owner, "wander")

            allowed["value"] = False
            home = widget.movement._rest_x
            widget.movement.advance(0.1)
            widget._check_autonomous_movement(now=now + 1)
            self.assertEqual(widget.movement.owner, "rest")
            self.assertTrue(widget.movement.moving)
            self.assertAlmostEqual(widget.movement.target_x, home)
            self.assertTrue(widget._autonomous_suspended)
            for _ in range(1_000):
                if not widget.movement.moving:
                    break
                widget.movement.advance(0.016)
            self.assertAlmostEqual(widget.movement.x, home, places=1)
        finally:
            widget.shutdown()

    def test_idle_movement_pauses_then_returns_to_safe_rest_position(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        loop = GLib.MainLoop()
        try:
            widget.configure_movement(800, 30, [])
            widget.set_autonomous_movement_guard(lambda: True)
            widget.idle_movement_policy.pause_seconds = lambda: 0.05
            now = time.monotonic()
            widget._last_activity_at = now - widget.idle_movement_policy.IDLE_DELAY_SECONDS
            widget._autonomous_last_move_at = now - widget.idle_movement_policy.COOLDOWN_SECONDS
            original_expression = widget.state.expression
            home = widget.movement._rest_x
            widget._check_autonomous_movement(now=now)

            def finished():
                if widget.movement.owner == "rest" and not widget.movement.moving:
                    loop.quit()
                    return GLib.SOURCE_REMOVE
                return GLib.SOURCE_CONTINUE

            GLib.timeout_add(20, finished)
            GLib.timeout_add(5_000, lambda: (loop.quit(), GLib.SOURCE_REMOVE)[1])
            loop.run()
            self.assertEqual(widget.movement.owner, "rest")
            self.assertFalse(widget.movement.moving)
            self.assertAlmostEqual(widget.movement.x, home, places=1)
            self.assertEqual(widget.state.expression, original_expression)
        finally:
            if loop.is_running():
                loop.quit()
            widget.shutdown()

    def test_cancelled_manual_drag_is_not_counted_and_yields_to_processing(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        widget.configure_movement(1_000, 60, [])
        events = []
        widget.set_personality_event_handler(
            lambda event, payload: events.append((event, payload))
        )
        gesture_states = []
        gesture = SimpleNamespace(set_state=gesture_states.append)
        try:
            self.assertTrue(widget.hold_movement("processing"))
            widget._on_manual_drag_begin(gesture, 20, 12)
            self.assertEqual(gesture_states, [Gtk.EventSequenceState.DENIED])
            self.assertEqual(widget.movement.owner, "processing")
            self.assertEqual(events, [])

            widget.release_movement("processing")
            widget._on_manual_drag_begin(gesture, 20, 12)
            self.assertEqual(widget.movement.owner, "manual_drag")
            widget._on_manual_drag_cancel(gesture, None)
            self.assertEqual(events, [])
            self.assertNotEqual(widget.movement.owner, "manual_drag")
        finally:
            widget.shutdown()
