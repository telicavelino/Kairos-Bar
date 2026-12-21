"""Tests for Kai vertical motion, LOW BATTERY, system context, weather, personality settings, and Welcome."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cairo
import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk

from kairos_bar.core.browser_content import BrowserContentMonitor
from kairos_bar.core.settings import DEFAULTS, Settings
from kairos_bar.core.system_context import KaiSystemContextMonitor
from kairos_bar.interface.bar.kai import KaiAnimator, KaiRenderer, KaiState, KaiWidget
from kairos_bar.interface.bar.kai_movement import vertical_drift_offset
from kairos_bar.interface.welcome_window import show_welcome_window, welcome_asset_path


class KaiEvolutionsTests(unittest.TestCase):
    def test_vertical_drift_offset_is_bounded_and_scaled(self):
        for t in (0.0, 0.5, 1.3, 2.7, 5.1, 11.9):
            val = vertical_drift_offset(t, max_amplitude=2.0, intensity=1.0)
            self.assertGreaterEqual(val, -2.0)
            self.assertLessEqual(val, 2.0)
        self.assertEqual(vertical_drift_offset(1.5, max_amplitude=2.0, intensity=0.0), 0.0)

    def test_low_battery_animation_runs_for_1_5s_renders_red_and_restores(self):
        state = KaiState()
        animator = KaiAnimator(state, lambda: None)
        animator.start()
        try:
            animator.show_neural_expression("calm")
            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=100.0):
                animator.trigger_low_battery_animation()
            self.assertTrue(state.low_battery_active)
            self.assertIn("low-battery", animator._utility_visuals)
            self.assertEqual(state.expression, "sleeping")

            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=100.75):
                animator._on_frame()
            self.assertTrue(state.low_battery_active)
            self.assertAlmostEqual(state.low_battery_progress, 0.5, places=2)

            # Render onto a Cairo ARGB32 surface and verify red pixels are drawn below Kai
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 64, 42)
            ctx = cairo.Context(surface)
            KaiRenderer.draw(ctx, 64, 42, state)
            surface.flush()
            data = surface.get_data()
            red_pixels = 0
            for idx in range(0, len(data), 4):
                b, g, r, a = data[idx], data[idx + 1], data[idx + 2], data[idx + 3]
                if a > 80 and r > 140 and g < 90 and b < 90:
                    red_pixels += 1
            self.assertGreater(red_pixels, 0)

            with patch("kairos_bar.interface.bar.kai.time.monotonic", return_value=101.6):
                animator._on_frame()
            self.assertFalse(state.low_battery_active)
            self.assertEqual(state.low_battery_progress, 0.0)
            self.assertNotIn("low-battery", animator._utility_visuals)
        finally:
            animator.stop()

    def test_conversion_does_not_override_schedule_plus_inactivity_sleep(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        widget = KaiWidget()
        try:
            widget.set_sleep_condition("schedule", True)
            widget.set_sleep_condition("inactivity", True)
            self.assertTrue(widget.is_sleeping)
            self.assertFalse(widget.begin_conversion_wake())
            self.assertTrue(widget.is_sleeping)
            self.assertEqual(widget._sleep_conditions, {"schedule", "inactivity"})
        finally:
            widget.shutdown()

    def test_file_processing_can_hold_mouth_open_until_result_arrives(self):
        state = KaiState()
        animator = KaiAnimator(state, lambda: None)
        animator.start()
        try:
            animator.begin_file_processing(mouth_open=True)
            self.assertEqual(state.mouth_target, 1.0)
            animator.end_file_processing()
            self.assertEqual(state.mouth_target, 0.0)
        finally:
            animator.stop()

    def test_system_context_monitor_reactions_and_debounce(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(Path(tmpdir) / "settings.json")
            settings.set("kai_last_boot_id", "boot-old")
            events: list[tuple[str, str]] = []
            now_box = [1000.0]

            mon = KaiSystemContextMonitor(
                settings,
                on_boot_welcome=lambda: events.append(("boot", "")),
                on_low_battery=lambda: events.append(("low_battery", "")),
                on_power_restored=lambda: events.append(("power_restored", "")),
                on_network_lost=lambda: events.append(("net_lost", "")),
                on_network_restored=lambda: events.append(("net_restored", "")),
                on_new_app=lambda app: events.append(("new_app", app)),
                clock=lambda: now_box[0],
            )

            # Boot welcome only when boot_id changed and uptime is low
            self.assertTrue(mon._check_boot_welcome(uptime_s=45.0, boot_id="boot-new"))
            self.assertEqual(events, [("boot", "")])
            events.clear()

            # Battery low triggers once until charge rises above reset threshold
            mon.evaluate_battery((12, "Discharging"))
            mon.evaluate_battery((10, "Discharging"))
            self.assertEqual(events, [("low_battery", "")])
            events.clear()

            # Plugging AC triggers relief
            now_box[0] += 40.0
            mon.evaluate_battery((15, "Charging"))
            self.assertEqual(events, [("power_restored", "")])
            events.clear()

            # Short network flicker (<12s) is ignored; >=12s triggers lost + restored
            mon.evaluate_network(False)
            now_box[0] += 5.0
            mon.evaluate_network(True)
            self.assertEqual(events, [])

            mon.evaluate_network(False)
            now_box[0] += 13.0
            mon.evaluate_network(False)
            self.assertEqual(events, [("net_lost", "")])
            events.clear()

            now_box[0] += 25.0
            mon.evaluate_network(True)
            self.assertEqual(events, [("net_restored", "")])
            events.clear()

            # New app triggers once per unseen app
            mon._seen_apps = {"firefox"}
            mon.evaluate_new_apps({"firefox", "gimp"})
            mon.evaluate_new_apps({"firefox", "gimp"})
            self.assertEqual(events, [("new_app", "gimp")])

    def test_two_second_power_poll_detects_low_battery_threshold(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(Path(tmpdir) / "settings.json")
            events = []
            mon = KaiSystemContextMonitor(
                settings,
                on_low_battery=lambda: events.append("low_battery"),
            )
            with patch("kairos_bar.core.system_context.read_ac_online", return_value=False), \
                 patch("kairos_bar.core.system_context.read_battery_snapshot", return_value=(20, "Discharging")):
                mon._on_power_poll()
            self.assertEqual(events, ["low_battery"])

    def test_ac_connection_transitions_are_detected_independent_of_battery_level(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(Path(tmpdir) / "settings.json")
            events = []
            mon = KaiSystemContextMonitor(
                settings,
                on_power_connected=lambda: events.append("connected"),
                on_power_disconnected=lambda: events.append("disconnected"),
            )
            # Seed an unplugged state, then observe both transitions at 94%.
            mon.evaluate_power_connection(False)
            mon.evaluate_power_connection(True)
            mon.evaluate_power_connection(True)
            mon.evaluate_power_connection(False)
            self.assertEqual(events, ["connected", "disconnected"])

    def test_browser_weather_snapshot_and_kai_personality_settings(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = Path(tmpdir) / "browser-content.json"
            now = time.time()
            state_file.write_text(
                json.dumps({
                    "active": False,
                    "category": "none",
                    "host": "",
                    "timestamp": now,
                    "weather_condition": "rain",
                    "weather_timestamp": now,
                }),
                encoding="utf-8",
            )
            monitor = BrowserContentMonitor(state_path=state_file)
            snap = monitor.snapshot()
            self.assertEqual(snap["weather_condition"], "rain")

            # Stale weather (>3600s) is rejected
            state_file.write_text(
                json.dumps({
                    "active": False,
                    "category": "none",
                    "host": "",
                    "timestamp": now,
                    "weather_condition": "rain",
                    "weather_timestamp": now - 4000,
                }),
                encoding="utf-8",
            )
            self.assertEqual(monitor.snapshot()["weather_condition"], "none")

            # Personality settings persistence & validation
            settings = Settings(Path(tmpdir) / "settings.json")
            self.assertEqual(DEFAULTS["kai_reaction_frequency"], "balanced")
            self.assertEqual(DEFAULTS["kai_work_mode"], "balanced")
            settings.set("kai_reaction_frequency", "low")
            settings.set("kai_message_frequency", "off")
            settings.set("kai_work_mode", "discreet")
            settings.set("kai_animation_intensity", 75)
            settings.set("kai_weather_reactions_enabled", False)
            reloaded = Settings(Path(tmpdir) / "settings.json")
            self.assertEqual(reloaded.get("kai_reaction_frequency"), "low")
            self.assertEqual(reloaded.get("kai_message_frequency"), "off")
            self.assertEqual(reloaded.get("kai_work_mode"), "discreet")
            self.assertEqual(reloaded.get("kai_animation_intensity"), 75)
            self.assertFalse(reloaded.get("kai_weather_reactions_enabled"))

    def test_welcome_asset_and_first_run_gate(self):
        self.assertTrue(welcome_asset_path().is_file())
        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(Path(tmpdir) / "settings.json")
            settings.set("welcome_completed", True)
            self.assertIsNone(show_welcome_window(None, settings, force=False))

    def test_eye_asymmetry_elasticity_gaze_and_state_rhythms(self):
        state = KaiState()
        animator = KaiAnimator(state, lambda: None)
        animator.start()
        try:
            # Elasticity deforms and springs back to 1.0
            animator.set_animation_intensity(1.0)
            animator.trigger_elastic_impulse(1.12, 1.15)
            self.assertGreater(state.left_scale_x, 1.05)
            self.assertGreater(state.right_scale_y, 1.05)
            for _ in range(45):
                animator._on_frame()
            self.assertAlmostEqual(state.left_scale_x, 1.0, places=2)
            self.assertAlmostEqual(state.right_scale_y, 1.0, places=2)

            # Curious asymmetry & melancholic downward gaze
            animator.show_neural_expression("attentive")
            for _ in range(25):
                animator._on_frame()
            self.assertNotEqual(round(state.left_offset_y, 2), round(state.right_offset_y, 2))

            animator.show_neural_expression("melancholic")
            for _ in range(25):
                animator._on_frame()
            self.assertGreater(state.eye_gaze_y, 0.5)

            # Angry holds steady gaze at 0.0
            animator.set_cursor_gaze(2.0, 1.5)
            animator.show_neural_expression("angry")
            for _ in range(25):
                animator._on_frame()
            self.assertAlmostEqual(state.eye_gaze_x, 0.0, places=1)
        finally:
            animator.stop()

    def test_safe_browsing_confidence_filtering_close_command_and_priority(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = Path(tmpdir) / "browser-content.json"
            now = time.time()

            # Search terms alone must never trigger high-confidence Safe Browsing
            state_file.write_text(
                json.dumps({
                    "active": True,
                    "category": "adult_search",
                    "host": "google.com",
                    "confidence": "high",
                    "event_id": "1:1:google.com",
                    "timestamp": now,
                }),
                encoding="utf-8",
            )
            monitor = BrowserContentMonitor(state_path=state_file)
            self.assertEqual(monitor.snapshot()["confidence"], "none")

            # Explicit adult domain with high confidence is accepted and can queue close
            state_file.write_text(
                json.dumps({
                    "active": True,
                    "category": "adult",
                    "host": "example-adult.test",
                    "confidence": "high",
                    "event_id": "9:2:example-adult.test",
                    "tab_id": 9,
                    "window_id": 2,
                    "window_bounds": {"left": 100, "width": 800},
                    "timestamp": now,
                }),
                encoding="utf-8",
            )
            snap = monitor.snapshot()
            self.assertEqual(snap["confidence"], "high")
            self.assertTrue(
                monitor.send_safe_browsing_close(
                    action="window",
                    tab_id=snap["tab_id"],
                    window_id=snap["window_id"],
                    event_id=snap["event_id"],
                )
            )
            cmd = json.loads(state_file.with_name("safe-browsing-command.json").read_text(encoding="utf-8"))
            self.assertEqual(cmd["action"], "window")
            self.assertEqual(cmd["window_id"], 2)

        if Gdk.Display.get_default() is not None:
            widget = KaiWidget()
            try:
                widget.animator.start()
                # Busy in higher-priority file processing must not be interrupted
                widget.animator.begin_file_processing()
                self.assertFalse(
                    widget.run_safe_browsing_intervention(
                        window_bounds=None,
                        on_close_target=lambda: None,
                        on_speak=lambda: None,
                    )
                )
                widget.animator.end_file_processing()

                closed = []
                spoken = []
                self.assertTrue(
                    widget.run_safe_browsing_intervention(
                        window_bounds=None,
                        on_close_target=lambda: closed.append(True),
                        on_speak=lambda: spoken.append("Sinceramente..."),
                    )
                )
                self.assertEqual(closed, [True])
                self.assertEqual(spoken, ["Sinceramente..."])
            finally:
                widget.shutdown()


if __name__ == "__main__":
    unittest.main()
