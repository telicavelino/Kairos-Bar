from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Gtk, Pango

from kairos_bar.interface.phase3 import _build_clipboard


class _FakeSettings:
    def get(self, key, default=None):
        return 440 if key == "clipboard_panel_width" else default


class _FakeClipboardManager:
    settings = _FakeSettings()
    capture_images = False
    capture_files = False
    paused = False

    def entries(self):
        return [
            {
                "id": str(index),
                "created": index + 1,
                "kind": "text",
                "text": "https://" + "x" * 500 if index == 0 else "normal clipboard text",
            }
            for index in range(40)
        ]

    def subscribe(self, callback):
        self.callback = callback

    def unsubscribe(self, callback):
        self.callback = None


class ClipboardWidthRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Gtk.init()

    def _make_clipboard_label(self, text: str, max_chars: int) -> Gtk.Label:
        label = Gtk.Label(label=text)
        label.set_wrap(True)
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_lines(2)
        label.set_width_chars(1)
        label.set_max_width_chars(max_chars)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        return label

    def test_long_unbroken_url_or_filename_has_bounded_natural_width(self):
        label = self._make_clipboard_label("https://" + "x" * 500, 28)
        _minimum, natural, _min_baseline, _natural_baseline = label.measure(
            Gtk.Orientation.HORIZONTAL, -1
        )
        self.assertLessEqual(natural, 28 * 9)

    def test_popover_natural_width_stays_constant_as_history_batches_load(self):
        manager = _FakeClipboardManager()
        panel, cleanup = _build_clipboard(manager)
        try:
            before = panel.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            context = GLib.MainContext.default()
            while context.pending():
                context.iteration(False)
            after = panel.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            self.assertEqual(before, 440)
            self.assertEqual(after, before)
        finally:
            cleanup()

    def test_worst_case_entry_text_budget_fits_configured_panel(self):
        # 24px is the list's horizontal inset; 156px reserves the image,
        # three actions, row spacing and padding.
        for panel_width in (300, 440, 960):
            inner_width = max(276, panel_width - 24)
            max_chars = max(12, min(36, (inner_width - 156) // 9))
            label = self._make_clipboard_label("W" * 500, max_chars)
            _minimum, natural, _min_baseline, _natural_baseline = label.measure(
                Gtk.Orientation.HORIZONTAL, -1
            )
            self.assertLessEqual(
                natural + 156,
                inner_width,
                msg=f"Clipboard row exceeds {panel_width}px panel budget",
            )


if __name__ == "__main__":
    unittest.main()
