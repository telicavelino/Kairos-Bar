"""Regression tests for the preferences popover layout and the live opacity control."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from kairos_bar.core.settings import Settings

XDG = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME")
# The right gutter (content padding) that keeps room to move the pointer to the
# scrollbar without touching a control. The theme gives the content 20px.
MIN_RIGHT_GUTTER = 15
_app_counter = 0  # one D-Bus application id per test: GTK refuses to export the same one twice


def _pump(milliseconds: int, until=None) -> bool:
    end = time.monotonic() + milliseconds / 1000.0
    context = GLib.MainContext.default()
    while time.monotonic() < end:
        while context.pending():
            context.iteration(False)
        if until is not None and until():
            return True
        time.sleep(0.005)
    return bool(until()) if until is not None else True


def _walk(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from _walk(child)
        child = child.get_next_sibling()


class PreferencesLayoutTests(unittest.TestCase):
    def setUp(self):
        if Gdk.Display.get_default() is None:
            self.skipTest("No active GDK display")
        from kairos_bar.interface.bar.window import KairosBarWindow

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(
            os.environ, {name: str(Path(self._tmp.name) / name.lower()) for name in XDG}
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.settings_path = Path(self._tmp.name) / "settings.json"
        self.settings = Settings(self.settings_path)
        self.saves = 0
        original_save = self.settings.save

        def counting_save():
            self.saves += 1
            original_save()

        self.settings.save = counting_save
        global _app_counter
        _app_counter += 1
        self.app = Gtk.Application(
            application_id=f"test.kairos.prefs.layout.t{_app_counter}",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self.app.register(None)
        self.win = KairosBarWindow(self.app, self.settings)
        self.addCleanup(self._close_window)
        self.win.present()
        _pump(1500)
        self.win._toggle_preferences_window(self.win._settings_button)
        self.assertTrue(
            _pump(8000, lambda: self.win._preferences_window.get_mapped()
                  and self.win._preferences_window.get_child().get_child().get_width() > 0),
            "the preferences popover did not open",
        )
        _pump(500)

    def _close_window(self):
        try:
            self.win.shutdown()
            self.win.destroy()
        except Exception:  # pragma: no cover - teardown must never mask a failure
            pass

    def _viewport(self):
        scrolled = self.win._preferences_window.get_child()
        return scrolled, scrolled.get_child()

    # --- layout -----------------------------------------------------------------

    def test_vertical_scrollbar_width_is_reserved_not_stolen_from_the_content(self):
        scrolled, _ = self._viewport()
        horizontal, vertical = scrolled.get_policy()
        self.assertEqual(horizontal, Gtk.PolicyType.NEVER)
        # AUTOMATIC measures the minimum width without the (non-overlay) bar and
        # adds it afterwards, leaving the viewport narrower than the content.
        self.assertEqual(vertical, Gtk.PolicyType.ALWAYS)

    def _assert_nothing_is_cut(self):
        _, viewport = self._viewport()
        content = self.win._preferences_content
        viewport_width = viewport.get_width()
        minimum = content.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        self.assertLessEqual(minimum, viewport_width,
                             f"content needs {minimum}px but the viewport has {viewport_width}px")
        rightmost = 0.0
        for widget in _walk(content):
            if not widget.get_mapped():
                continue
            found, rect = widget.compute_bounds(viewport)
            if not found:
                continue
            rightmost = max(rightmost, rect.get_x() + rect.get_width())
            self.assertGreaterEqual(rect.get_x(), -0.5, type(widget).__name__)
            if isinstance(widget, Gtk.Label):
                self.assertFalse(widget.get_layout().is_ellipsized(),
                                 f"truncated label: {widget.get_label()!r}")
        self.assertLessEqual(rightmost, viewport_width - MIN_RIGHT_GUTTER,
                             "controls touch the scrollbar: the right gutter was lost")

    def test_no_control_is_cut_and_the_right_gutter_is_kept(self):
        self._assert_nothing_is_cut()

    def test_still_fits_with_larger_text(self):
        gtk_settings = Gtk.Settings.get_default()
        original = gtk_settings.get_property("gtk-xft-dpi")
        self.addCleanup(gtk_settings.set_property, "gtk-xft-dpi", original)
        gtk_settings.set_property("gtk-xft-dpi", int(96 * 1024 * 1.5))
        _pump(1200)
        self._assert_nothing_is_cut()

    def test_scrolling_reaches_the_last_control_fully(self):
        scrolled, viewport = self._viewport()
        adjustment = scrolled.get_vadjustment()
        self.assertGreater(adjustment.get_upper(), adjustment.get_page_size())
        adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
        _pump(500)
        last = self.win._preferences_content.get_last_child()
        found, rect = last.compute_bounds(viewport)
        self.assertTrue(found)
        self.assertGreaterEqual(rect.get_y(), -0.5)
        self.assertLessEqual(rect.get_y() + rect.get_height(), viewport.get_height() + 0.5)

    # --- window background opacity ---------------------------------------------

    def test_opacity_slider_exists_and_starts_at_the_current_look(self):
        scale = self.win._window_opacity_scale
        self.assertEqual(scale.get_adjustment().get_lower(), 0)
        self.assertEqual(scale.get_adjustment().get_upper(), 100)
        self.assertEqual(scale.get_value(), 0)
        self.assertEqual(self.win._dimension_value_labels["window_background_opacity"].get_text(), "Padrão")
        self.assertEqual(self.win._opacity_css.to_string().strip(), "")

    def test_opacity_applies_instantly_and_only_to_window_backgrounds(self):
        self.win._window_opacity_scale.set_value(60)
        css = self.win._opacity_css.to_string()
        self.assertIn("popover.kairos-preferences-popover > contents", css)
        bar_blur_active = (
            self.win._blur_my_shell_active
            and bool(self.settings.get("blur_my_shell_enabled", True))
            and self.win._blur_bar_enabled_in_ext
        )
        if bar_blur_active:
            # The main panel must remain alpha 0 for compositor blur.
            self.assertNotIn(".kairos-panel", css)
        else:
            self.assertIn(".kairos-panel", css)
        declared = {line.split(":")[0].strip() for line in css.replace("{", "\n").replace("}", "\n").split(";")
                    if ":" in line and not line.strip().startswith((".", "popover"))}
        declared |= {"background-color"} if "background-color" in css else set()
        self.assertEqual({p for p in declared if p}, {"background-color"})
        self.assertEqual(self.win._dimension_value_labels["window_background_opacity"].get_text(), "60%")
        self.win._window_opacity_scale.set_value(0)
        self.assertEqual(self.win._opacity_css.to_string().strip(), "")

    def test_dragging_the_slider_does_not_write_to_disk_on_every_tick(self):
        _pump(400)
        self.saves = 0
        for value in range(1, 31):
            self.win._window_opacity_scale.set_value(value)
        self.assertEqual(self.saves, 0, "a dragged slider must not hit the disk per tick")
        _pump(700)
        self.assertEqual(self.saves, 1, "the settled value must be written exactly once")
        self.assertEqual(Settings(self.settings_path).get("window_background_opacity"), 30)

    def test_existing_sliders_also_defer_the_disk_write(self):
        _pump(400)
        self.saves = 0
        for value in range(10, 40):
            self.win._set_setting_live("icon_size", value)
        self.assertEqual(self.saves, 0)
        _pump(700)
        self.assertEqual(self.saves, 1)

    def test_a_pending_value_is_flushed_on_shutdown(self):
        self.win._window_opacity_scale.set_value(55)
        self.win.shutdown()  # before the debounce timer fires
        self.assertEqual(Settings(self.settings_path).get("window_background_opacity"), 55)

    def test_the_chosen_value_is_restored_on_the_next_run(self):
        self.win._window_opacity_scale.set_value(45)
        _pump(700)
        self.assertEqual(Settings(self.settings_path).get("window_background_opacity"), 45)


if __name__ == "__main__":
    unittest.main()
