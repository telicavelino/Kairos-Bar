"""Verification tests for Kai visual integration (Phase 4)."""

from __future__ import annotations

import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from kairos_bar.core.settings import Settings
from kairos_bar.core import kairos_flow
from kairos_bar.core.kairos_flow import (
    _any_focused_window_covers_screen,
    _any_visible_window_covers_screen,
    _atspi_has_state,
    _window_covers_screen,
)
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
    def test_fullscreen_detection_uses_wayland_backend_in_wayland_session(self):
        with patch.dict("os.environ", {"XDG_SESSION_TYPE": "wayland"}):
            with patch.object(kairos_flow, "active_wayland_fullscreen", return_value=True) as detector:
                self.assertTrue(kairos_flow.active_x11_fullscreen())
                detector.assert_called_once_with()

    def test_wayland_fullscreen_prefers_gnome_shell_bridge(self):
        for fullscreen in (True, False):
            with self.subTest(fullscreen=fullscreen):
                bridge = SimpleNamespace(
                    IsActiveWindowFullscreen=lambda timeout: fullscreen
                )
                session = SimpleNamespace(
                    get_object=lambda *args, **kwargs: bridge
                )
                fake_dbus = SimpleNamespace(
                    SessionBus=lambda: session,
                    Interface=lambda obj, _interface: obj,
                )
                with patch.dict("sys.modules", {"dbus": fake_dbus}):
                    self.assertIs(
                        kairos_flow.active_wayland_fullscreen(), fullscreen
                    )

    def test_atspi_states_are_decoded_from_the_two_word_bitset(self):
        self.assertTrue(_atspi_has_state([1 << 12, 0], 12))
        self.assertTrue(_atspi_has_state([1 << 25, 0], 25))
        self.assertTrue(_atspi_has_state([0, 1 << 1], 33))
        self.assertFalse(_atspi_has_state([12, 0], 12))
        self.assertFalse(_atspi_has_state([], 12))

    def test_fullscreen_detection_uses_visible_window_not_focus_tree(self):
        visible = (1 << 25) | (1 << 30)
        candidates = [
            ([visible, 0], (0, 0, 1920, 1080)),
            ([visible, 0], (0, 0, 1920, 30)),
            ([1 << 25, 0], (0, 0, 1920, 1080)),
            ([1 << 30, 0], (0, 0, 1920, 1080)),
        ]
        self.assertTrue(_any_visible_window_covers_screen(candidates, (1920, 1080)))
        self.assertFalse(_any_visible_window_covers_screen(candidates[1:], (1920, 1080)))

    def test_fullscreen_detection_requires_window_to_cover_display(self):
        self.assertTrue(_window_covers_screen((0, 0, 1920, 1080), (1920, 1080)))
        self.assertTrue(_window_covers_screen((1, 1, 1918, 1078), (1920, 1080)))
        self.assertFalse(_window_covers_screen((0, 0, 1920, 1040), (1920, 1080)))
        self.assertFalse(_window_covers_screen((100, 0, 1920, 1080), (1920, 1080)))
        self.assertFalse(_window_covers_screen((0, 0, 0, 0), (1920, 1080)))

    def test_fullscreen_detection_checks_all_focused_windows(self):
        candidates = [
            (True, (0, 55, 99, 56)),
            (True, (0, 0, 750, 572)),
            (True, (0, 0, 1920, 1080)),
        ]
        self.assertTrue(
            _any_focused_window_covers_screen(candidates, (1920, 1080))
        )
        self.assertFalse(
            _any_focused_window_covers_screen(candidates[:2], (1920, 1080))
        )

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

    def test_cold_kai_renders_fixed_white_neutral_eyes_without_mouth(self):
        state = KaiState(cold_mode=True, mouth_open=1.0, tilt=0.4, vertical_offset=8.0)
        state.set_expression("angry")
        state.current_shape = dict(state.target_shape)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
        KaiRenderer.draw(cairo.Context(surface), 80, 56, state)
        surface.flush()
        data = bytes(surface.get_data())
        stride = surface.get_stride()
        white_pixels = 0
        green_pixels = 0
        for y in range(8, 48):
            for x in range(8, 72):
                offset = y * stride + x * 4
                blue, green, red, alpha = data[offset:offset + 4]
                if alpha == 255 and red == 255 and green == 255 and blue == 255:
                    white_pixels += 1
                if alpha == 255 and abs(red - 29) <= 2 and abs(green - 185) <= 2 and abs(blue - 84) <= 2:
                    green_pixels += 1
        self.assertGreater(white_pixels, 100)
        self.assertEqual(green_pixels, 0)
        mouth_alpha = sum(
            data[y * stride + x * 4 + 3]
            for y in range(40, 55)
            for x in range(28, 52)
        )
        self.assertEqual(mouth_alpha, 0)

    def test_angry_expression_is_available_and_renders_on_the_existing_two_square_face(self):
        self.assertIn("angry", EYE_SHAPES)
        state = KaiState()
        state.set_expression("angry")
        state.current_shape = dict(state.target_shape)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
        KaiRenderer.draw(cairo.Context(surface), 80, 56, state)
        surface.flush()
        self.assertGreater(sum(surface.get_data()), 0)

    def test_confused_expression_renders_asymmetric_questioning_eyes(self):
        state = KaiState()
        state.set_expression("confused")
        state.current_shape = dict(state.target_shape)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 56)
        KaiRenderer.draw(cairo.Context(surface), 80, 56, state)
        surface.flush()
        data = bytes(surface.get_data())
        stride = surface.get_stride()

        def green_pixels(x0, x1):
            total = 0
            for y in range(8, 48):
                for x in range(x0, x1):
                    offset = y * stride + x * 4
                    blue, green, red, alpha = data[offset:offset + 4]
                    if alpha == 255 and abs(red - 29) <= 2 and abs(green - 185) <= 2 and abs(blue - 84) <= 2:
                        total += 1
            return total

        self.assertLess(green_pixels(8, 32), green_pixels(48, 72))
        self.assertIn("confused", EYE_SHAPES)

    def test_releasing_last_temporary_reaction_restores_current_mood(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        try:
            widget.animator.start()
            with patch.object(widget, "_refresh_affect_visual") as refresh:
                widget.animator.set_behavior_expression(
                    "reaction-startle", "surprised", priority=1100, duration_ms=3000
                )
                widget.animator.set_behavior_expression(
                    "reaction-watch", "attentive", priority=35, duration_ms=3000
                )

                # Releasing STARTLE must not restore mood while WATCH is active.
                widget.animator.release_behavior_expression("reaction-startle")
                refresh.assert_not_called()

                # Once WATCH is also gone, the current affect expression is
                # explicitly restored, rather than leaving a neutral face stuck.
                widget.animator.release_behavior_expression("reaction-watch")
                refresh.assert_called_once_with()
        finally:
            widget.shutdown()

    def test_conversion_temporarily_wakes_natural_night_sleep_and_restores_it(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        try:
            widget.set_sleep_condition("schedule", True)
            self.assertTrue(widget.is_sleeping)
            self.assertEqual(widget._sleep_conditions, {"schedule"})

            self.assertTrue(widget.begin_conversion_wake())
            self.assertFalse(widget.is_sleeping)
            self.assertEqual(widget._sleep_conditions, {"schedule"})

            widget.end_conversion_wake()
            self.assertTrue(widget.is_sleeping)
            self.assertEqual(widget._sleep_conditions, {"schedule"})
        finally:
            widget.shutdown()

    def test_new_sleep_cause_takes_priority_during_conversion_wake(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        try:
            widget.set_sleep_condition("schedule", True)
            self.assertTrue(widget.begin_conversion_wake())
            self.assertFalse(widget.is_sleeping)

            widget.set_sleep_condition("fullscreen", True)
            self.assertTrue(widget.is_sleeping)
            widget.end_conversion_wake()
            self.assertTrue(widget.is_sleeping)

            widget.set_sleep_condition("fullscreen", False)
            self.assertTrue(widget.is_sleeping)
            self.assertEqual(widget._sleep_conditions, {"schedule"})
        finally:
            widget.shutdown()

    def test_conversion_does_not_override_fullscreen_or_study_mode_sleep(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        try:
            widget.set_sleep_condition("schedule", True)
            widget.set_sleep_condition("fullscreen", True)
            self.assertTrue(widget.is_sleeping)
            self.assertFalse(widget.begin_conversion_wake())
            self.assertTrue(widget.is_sleeping)
            self.assertEqual(widget._sleep_conditions, {"schedule", "fullscreen"})
        finally:
            widget.shutdown()

    def test_inappropriate_content_exposure_drives_a_staged_neural_response(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        messages = []
        widget.set_message_handler(messages.append)
        widget._inappropriate_content_started_at = 100.0
        widget._inappropriate_content_session_id = "test-session"
        try:
            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=280.0):
                self.assertTrue(widget._tick_inappropriate_content())
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0].body, "Tem certeza do que está fazendo?")
            self.assertEqual(widget.neural_runtime._latest_stimuli, {"LONELY": 0.005})

            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=599.0):
                widget._tick_inappropriate_content()
            self.assertLess(widget.neural_runtime._latest_stimuli["LONELY"], 0.04)

            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=700.0):
                widget._tick_inappropriate_content()
            self.assertEqual(widget.neural_runtime._latest_stimuli, {"LONELY": 1.0})
            self.assertTrue(widget._inappropriate_content_prompted)
        finally:
            widget._inappropriate_content_started_at = None
            widget._inappropriate_content_timer_id = 0
            widget.shutdown()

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

    def test_hit_blink_is_visible_for_every_facial_expression(self):
        surface_size = (80, 56)

        def green_pixels(data, stride, x0, x1):
            count = 0
            for y in range(8, 48):
                for x in range(x0, x1):
                    offset = y * stride + x * 4
                    blue, green, red, alpha = data[offset:offset + 4]
                    if (
                        alpha > 0
                        and abs(red - 29) <= 3
                        and abs(green - 185) <= 3
                        and abs(blue - 84) <= 3
                    ):
                        count += 1
            return count

        for expression in EYE_SHAPES:
            with self.subTest(expression=expression):
                opened = KaiState()
                opened.set_expression(expression)
                opened.current_shape = dict(opened.target_shape)
                closed = KaiState()
                closed.set_expression(expression)
                closed.current_shape = dict(closed.target_shape)
                closed.left_blink_open = 0.08

                open_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, *surface_size)
                closed_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, *surface_size)
                KaiRenderer.draw(cairo.Context(open_surface), *surface_size, opened)
                KaiRenderer.draw(cairo.Context(closed_surface), *surface_size, closed)
                open_surface.flush()
                closed_surface.flush()

                open_data = bytes(open_surface.get_data())
                closed_data = bytes(closed_surface.get_data())
                stride = open_surface.get_stride()
                left_open = green_pixels(open_data, stride, 8, 32)
                left_closed = green_pixels(closed_data, stride, 8, 32)
                right_open = green_pixels(open_data, stride, 48, 72)
                right_closed = green_pixels(closed_data, stride, 48, 72)

                self.assertGreater(right_open, 0, 'right eye must remain visible')
                self.assertEqual(right_closed, right_open, 'unstruck eye must not change')
                self.assertLess(left_closed, left_open, 'struck eye must visibly close')

    def test_click_press_starts_hit_blink_for_left_right_and_center(self):
        from kairos_bar.interface.bar.kai import KaiWidget

        for x, expected in ((8.0, ("left",)), (56.0, ("right",)), (32.0, ("left", "right"))):
            calls = []
            fake = SimpleNamespace(
                get_width=lambda: 64,
                animator=SimpleNamespace(
                    blink_eyes=lambda sides, duration_ms: calls.append((sides, duration_ms))
                ),
                queue_draw=lambda: None,
            )
            KaiWidget._on_click_pressed(fake, None, 1, x, 20.0)
            self.assertEqual(calls, [(expected, 420)])

    def test_cold_mode_shuts_down_neural_runtime_and_recreates_it_lazily(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        first_runtime = widget.neural_runtime
        try:
            widget.set_cold_mode(True)
            self.assertTrue(widget.cold_mode)
            self.assertTrue(widget.state.cold_mode)
            self.assertTrue(widget.animator._disabled)
            self.assertTrue(first_runtime._shutdown)
            self.assertFalse(first_runtime.worker_alive)

            widget.set_cold_mode(False)
            self.assertFalse(widget.cold_mode)
            self.assertFalse(widget.state.cold_mode)
            self.assertFalse(widget.animator._disabled)
            self.assertIsNot(widget.neural_runtime, first_runtime)
            self.assertFalse(widget.neural_runtime._shutdown)
            self.assertFalse(widget.neural_runtime.worker_alive)
        finally:
            widget.shutdown()

    def test_cold_mode_still_applies_collision_safe_layout_position(self):
        from kairos_bar.interface.bar.kai import KaiWidget

        applied = []
        fake = SimpleNamespace(
            _cold_mode=True,
            movement=SimpleNamespace(x=347.6),
            set_margin_start=lambda value: applied.append(value),
        )
        KaiWidget._apply_movement_position(fake)
        self.assertEqual(applied, [348])

    def test_cold_kai_single_click_opens_converter_without_personality(self):
        opened = []
        fake = SimpleNamespace(
            _cold_mode=True,
            popover=SimpleNamespace(
                get_visible=lambda: False,
                open_idle=lambda: opened.append(True),
            ),
        )
        KaiWidget._on_click_released(fake, None, 1, 10.0, 10.0)
        self.assertEqual(opened, [True])

    def test_cold_mode_disables_animator_timers(self):
        animator = KaiAnimator(KaiState(), lambda: None)
        animator.set_enabled(False)
        animator.blink_eyes(("left",), duration_ms=260)
        animator.trigger_vertical_breath()
        animator.set_behavior_expression("cold-test", "happy", priority=50)
        self.assertFalse(animator._running)
        self.assertIsNone(animator._frame_timer_id)
        self.assertIsNone(animator._blink_timer_id)
        self.assertIsNone(animator._revert_timer_id)
        animator.set_enabled(True)
        animator.start()
        self.assertTrue(animator._running)
        animator.stop()

    def test_hit_blink_starts_independently_of_expression_state(self):
        for expression in EYE_SHAPES:
            with self.subTest(expression=expression):
                state = KaiState()
                state.set_expression(expression)
                animator = KaiAnimator(state, lambda: None)
                try:
                    self.assertFalse(animator._running)
                    animator.blink_eyes(("left",), duration_ms=260)
                    self.assertTrue(animator._running)
                    self.assertIsNotNone(animator._frame_timer_id)
                    self.assertGreater(animator._poke_blink_until["left"], time.monotonic())
                    animator._on_frame()
                    self.assertLess(state.left_blink_open, 1.0)
                    self.assertEqual(state.right_blink_open, 1.0)
                finally:
                    animator.stop()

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
            self.assertTrue(settings.get("kai_speech_enabled"))
            self.assertFalse(settings.get("kai_cold_mode"))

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

    def test_sleep_visual_mode_has_soft_preparation_then_no_blinks(self):
        state = KaiState()
        animator = KaiAnimator(state, lambda: None)
        animator.start()
        try:
            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=10.0):
                animator.set_sleep_visual_mode(True)
            self.assertIsNone(animator._blink_timer_id)
            self.assertIsNotNone(animator._sleep_preparation_started_at)
            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=10.6):
                animator._on_frame()
            self.assertLess(state.blink_open, 0.8)
            animator.blink_eyes(("left",), duration_ms=420)
            self.assertEqual(animator._poke_blink_until["left"], 0.0)
            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=13.0):
                animator._on_frame()
            self.assertIsNone(animator._sleep_preparation_started_at)
            self.assertEqual(state.blink_open, 1.0)
            self.assertGreater(state.vertical_offset, 0.0)
            self.assertIsNone(animator._blink_timer_id)
        finally:
            animator.stop()

    def test_wake_transition_opens_softly_blinks_and_settles(self):
        state = KaiState()
        animator = KaiAnimator(state, lambda: None)
        animator.start()
        try:
            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=10.0):
                animator.set_sleep_visual_mode(True)
            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=13.0):
                animator._on_frame()
            self.assertGreater(state.vertical_offset, 0.0)

            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=20.0):
                animator.set_sleep_visual_mode(False)
            self.assertIsNotNone(animator._wake_transition_started_at)
            self.assertLess(state.blink_open, 0.6)

            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=20.50):
                animator._on_frame()
            # Post-wake blink dips eyelids cleanly around t=0.50s
            self.assertLess(state.blink_open, 0.5)

            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=21.0):
                animator._on_frame()
            self.assertIsNone(animator._wake_transition_started_at)
            self.assertEqual(state.blink_open, 1.0)
            self.assertIsNotNone(animator._blink_timer_id)
        finally:
            animator.stop()

    def test_sleep_state_runs_sleepy_transition_then_lowers_head(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        widget.animator.start()
        try:
            widget.set_sleep_condition("schedule", True)
            self.assertTrue(widget.is_sleeping)
            self.assertTrue(widget.animator._sleep_visual_mode)
            self.assertEqual(widget.animator._utility_visuals["sleep-state"].expression, "sleepy")
            widget._finish_sleep_transition()
            self.assertEqual(widget.animator._utility_visuals["sleep-state"].expression, "sleeping")
            widget.set_sleep_condition("schedule", False)
            self.assertFalse(widget.animator._sleep_visual_mode)
        finally:
            widget.shutdown()

    def test_click_does_not_wake_kai_during_natural_sleep_schedule(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        widget.animator.start()
        try:
            widget.set_sleep_condition("schedule", True)
            self.assertTrue(widget.is_sleeping)
            widget._on_click_released(None, 1, 10, 10)
            self.assertTrue(widget.is_sleeping)
            self.assertIn("schedule", widget._sleep_conditions)
            self.assertEqual(widget.state.expression, "attentive")
            self.assertIn("sleep-state", widget.animator._utility_visuals)
            self.assertIn("sleep-hit-watch", widget.animator._utility_visuals)
        finally:
            widget.shutdown()

    def test_click_wakes_kai_outside_natural_sleep_schedule(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        widget.animator.start()
        try:
            widget.set_sleep_condition("fullscreen", True)
            widget.set_sleep_condition("study_mode", True)
            self.assertTrue(widget.is_sleeping)
            widget._on_click_released(None, 1, 10, 10)
            self.assertFalse(widget.is_sleeping)
            self.assertEqual(widget._sleep_conditions, set())
            self.assertNotIn("sleep-state", widget.animator._utility_visuals)
            self.assertNotIn("sleep-hit-watch", widget.animator._utility_visuals)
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


class ColdModeSwitchHandlerTests(unittest.TestCase):
    def test_switch_persists_only_after_runtime_transition_succeeds(self):
        from kairos_bar.interface.bar.window import KairosBarWindow

        events = []
        fake = SimpleNamespace(
            _updating_cold_mode_switch=False,
            kai=SimpleNamespace(
                cold_mode=False,
                set_cold_mode=lambda value: events.append(("runtime", value)),
            ),
            settings=SimpleNamespace(
                get=lambda key, default=False: default,
                set=lambda key, value: events.append(("setting", value)),
            ),
        )
        switch = SimpleNamespace(get_active=lambda: True, set_active=lambda value: None)
        KairosBarWindow._on_kai_cold_mode_toggled(fake, switch, None)
        self.assertEqual(events, [("runtime", True), ("setting", True)])
        self.assertFalse(fake._updating_cold_mode_switch)

    def test_switch_rolls_back_when_runtime_transition_fails(self):
        from kairos_bar.interface.bar.window import KairosBarWindow

        events = []
        fake = SimpleNamespace(
            _updating_cold_mode_switch=False,
            kai=SimpleNamespace(
                cold_mode=False,
                set_cold_mode=lambda value: (_ for _ in ()).throw(RuntimeError("boom")),
            ),
            settings=SimpleNamespace(
                get=lambda key, default=False: default,
                set=lambda key, value: events.append(("setting", value)),
            ),
        )
        switch = SimpleNamespace(get_active=lambda: True, set_active=lambda value: events.append(("switch", value)))
        # The exception is deliberately injected to exercise rollback; capture
        # the expected error log so a passing suite does not look like a crash.
        with self.assertLogs("kairos_bar.interface.bar.window", level="ERROR"):
            KairosBarWindow._on_kai_cold_mode_toggled(fake, switch, None)
        self.assertEqual(events, [("switch", False), ("setting", False)])
        self.assertFalse(fake._updating_cold_mode_switch)

    def test_reentrant_switch_notification_is_ignored(self):
        from kairos_bar.interface.bar.window import KairosBarWindow

        fake = SimpleNamespace(_updating_cold_mode_switch=True)
        switch = SimpleNamespace(get_active=lambda: True)
        KairosBarWindow._on_kai_cold_mode_toggled(fake, switch, None)
        self.assertTrue(fake._updating_cold_mode_switch)
