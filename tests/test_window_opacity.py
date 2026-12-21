"""Regression tests: window background opacity and deferred settings persistence."""

import json
import re
import tempfile
import unittest
from pathlib import Path

from kairos_bar.core.settings import DEFAULTS, Settings
from kairos_bar.core.theme import build_theme_css
from kairos_bar.interface.bar.window_opacity import (
    Surface,
    build_window_opacity_css,
    clamp_percent,
    mixed_alpha,
    selectors_painted_with,
)

POPOVER_COLOR = "rgba(28, 30, 28, 0.18)"
PANEL_COLOR = "rgba(0, 0, 0, 0)"


def _theme_css(mode: str = "dark") -> str:
    return build_theme_css(
        mode,
        panel_background=PANEL_COLOR,
        panel_text="#FFFFFF",
        panel_muted="#AAAAAA",
        popover_background=POPOVER_COLOR,
    )


class MixedAlphaTests(unittest.TestCase):
    def test_zero_keeps_the_theme_alpha_exactly(self):
        for base in (0.0, 0.18, 0.26, 0.85, 1.0):
            self.assertEqual(mixed_alpha(base, 0), base)

    def test_hundred_is_fully_opaque(self):
        for base in (0.0, 0.18, 0.26, 1.0):
            self.assertEqual(mixed_alpha(base, 100), 1.0)

    def test_is_monotonic_and_never_below_the_base(self):
        previous = -1.0
        for percent in range(0, 101):
            value = mixed_alpha(0.18, percent)
            self.assertGreaterEqual(value, previous)
            self.assertGreaterEqual(value, 0.18)
            previous = value

    def test_clamps_out_of_range_and_invalid_values(self):
        self.assertEqual(clamp_percent(-20), 0)
        self.assertEqual(clamp_percent(250), 100)
        self.assertEqual(clamp_percent("abc"), 0)
        self.assertEqual(clamp_percent(None), 0)
        self.assertEqual(clamp_percent(41.6), 42)


class BuildCssTests(unittest.TestCase):
    SURFACE = Surface((".kairos-panel",), 0.2, 0.4, 0.6, 0.18)  # 51, 102, 153: no .5 rounding ties

    def test_zero_percent_adds_no_css_so_the_default_look_is_untouched(self):
        self.assertEqual(build_window_opacity_css(0, [self.SURFACE]), "")

    def test_hundred_percent_makes_each_background_solid(self):
        css = build_window_opacity_css(100, [self.SURFACE])
        self.assertIn("rgba(51, 102, 153, 1.000)", css)

    def test_only_the_background_color_is_overridden(self):
        # Text, icons and controls must never become transparent.
        css = build_window_opacity_css(60, [self.SURFACE, Surface(("popover > contents",), 0, 0, 0, 0.18)])
        properties = re.findall(r"([a-z-]+)\s*:", re.sub(r"\{|\}", ";", css).replace("rgba(", "("))
        self.assertTrue(properties)
        self.assertEqual(set(properties), {"background-color"})

    def test_ignores_missing_or_empty_surfaces(self):
        self.assertEqual(build_window_opacity_css(50, [None, Surface((), 0, 0, 0, 0.5)]), "")


class DiscoveredSurfacesTests(unittest.TestCase):
    def test_every_popover_background_is_found_in_the_generated_theme(self):
        for mode in ("dark", "white"):
            selectors = selectors_painted_with(_theme_css(mode), POPOVER_COLOR)
            for expected in (
                "popover.kairos-preferences-popover > contents",
                "popover.module-popover > contents",
                "popover.kai-popover > contents",
            ):
                self.assertIn(expected, selectors, mode)
            self.assertIn(".kai-dialog-card", selectors, mode)

    def test_the_panel_background_is_found(self):
        self.assertIn(".kairos-panel", selectors_painted_with(_theme_css(), PANEL_COLOR))

    def test_no_control_is_ever_treated_as_a_window_background(self):
        selectors = selectors_painted_with(_theme_css(), POPOVER_COLOR)
        for selector in selectors:
            for control in ("button", "entry", "label", "scale", "switch", "scrollbar", "image"):
                self.assertNotRegex(selector, rf"\b{control}\b", selector)


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "settings.json"

    def _stored(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_default_keeps_the_current_look(self):
        self.assertEqual(DEFAULTS["window_background_opacity"], 0)

    def test_rejects_invalid_values(self):
        settings = Settings(self.path)
        for bad in (-1, 101, True, "40", 40.5, None):
            settings.set("window_background_opacity", bad)
            self.assertEqual(settings.get("window_background_opacity"), 0, bad)

    def test_value_is_preserved_across_runs(self):
        Settings(self.path).set("window_background_opacity", 63)
        reopened = Settings(self.path)
        self.assertEqual(reopened.get("window_background_opacity"), 63)

    def test_deferred_set_does_not_touch_the_disk_until_flush(self):
        settings = Settings(self.path)
        settings.set("bar_height", 60)  # creates the file
        before = self.path.read_text(encoding="utf-8")
        for value in range(1, 31):  # a dragged slider
            settings.set("window_background_opacity", value, persist=False)
        self.assertEqual(settings.get("window_background_opacity"), 30)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        settings.flush()
        self.assertEqual(self._stored()["window_background_opacity"], 30)

    def test_flush_without_pending_changes_writes_nothing(self):
        settings = Settings(self.path)
        settings.set("bar_height", 60)
        calls = []
        original = settings.save
        settings.save = lambda: (calls.append(1), original())
        settings.flush()
        self.assertEqual(calls, [])

    def test_a_normal_set_still_persists_immediately(self):
        settings = Settings(self.path)
        settings.set("window_background_opacity", 20)
        self.assertEqual(self._stored()["window_background_opacity"], 20)


if __name__ == "__main__":
    unittest.main()
