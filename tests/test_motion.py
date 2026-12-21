"""Tests for the centralized macOS-inspired motion system."""

import unittest
from unittest.mock import Mock, patch

import gi

gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from kairos_bar.core import motion
from kairos_bar.core.theme import build_theme_css


class MotionSystemTests(unittest.TestCase):
    def test_theme_css_with_motion_rules_parses_cleanly(self):
        for mode in ("dark", "white"):
            css = build_theme_css(
                mode,
                panel_background="rgba(0, 0, 0, 0.72)",
                popover_background="rgba(28, 30, 28, 0.72)",
            )
            self.assertIn("popover.kairos-animated-popover", css)
            self.assertIn("kairos-popover-entering", css)
            self.assertIn("kairos-popover-closing", css)
            self.assertIn("kairos-panel-animated", css)
            provider = Gtk.CssProvider()
            errors = []
            provider.connect(
                "parsing-error",
                lambda _p, _s, err: errors.append(str(err)),
            )
            provider.load_from_string(css)
            self.assertEqual(errors, [])

    def test_effective_duration_respects_reduced_motion(self):
        with patch.object(motion, "is_reduced_motion", return_value=False):
            self.assertEqual(motion.effective_duration(220), 220)
        with patch.object(motion, "is_reduced_motion", return_value=True):
            self.assertEqual(motion.effective_duration(220), 0)

    def test_configure_revealer_and_stack_apply_durations(self):
        revealer = Gtk.Revealer()
        stack = Gtk.Stack()
        with patch.object(motion, "is_reduced_motion", return_value=False):
            motion.configure_revealer(revealer)
            motion.configure_stack(stack)
            self.assertEqual(revealer.get_transition_duration(), motion.DURATION_MEDIUM_MS)
            self.assertEqual(stack.get_transition_duration(), motion.DURATION_MEDIUM_MS)
        with patch.object(motion, "is_reduced_motion", return_value=True):
            motion.configure_revealer(revealer)
            motion.configure_stack(stack)
            self.assertEqual(revealer.get_transition_duration(), 0)
            self.assertEqual(stack.get_transition_duration(), 0)

    def test_recent_autohide_closes_keep_all_dismissed_anchors(self):
        first_anchor = object()
        second_anchor = object()
        motion._AUTOHIDE_CLOSED.clear()

        motion._record_autohide_close(first_anchor, now=10.0)
        motion._record_autohide_close(second_anchor, now=10.1)

        self.assertEqual(
            motion._consume_recent_autohide_closes(now=10.2),
            [first_anchor, second_anchor],
        )
        self.assertEqual(motion._AUTOHIDE_CLOSED, [])

    def test_recent_autohide_closes_expire(self):
        anchor = object()
        motion._AUTOHIDE_CLOSED.clear()
        motion._record_autohide_close(anchor, now=10.0)

        self.assertEqual(motion._consume_recent_autohide_closes(now=10.66), [])

    def test_switch_target_falls_back_when_activate_is_declined(self):
        class FakeButton:
            def __init__(self, activate_result):
                self.activate_result = activate_result
                self.clicked = 0

            def activate(self):
                return self.activate_result

            def emit(self, signal):
                if signal == "clicked":
                    self.clicked += 1

        declined = FakeButton(False)
        handled = FakeButton(True)

        self.assertFalse(motion._activate_switch_target(declined))
        self.assertEqual(declined.clicked, 1)
        self.assertFalse(motion._activate_switch_target(handled))
        self.assertEqual(handled.clicked, 0)

    def test_popover_rapid_open_close_cleans_up_timers(self):
        window = Gtk.Window()
        anchor = Gtk.Button(label="Anchor")
        window.set_child(anchor)
        popover = Gtk.Popover()
        popover.set_autohide(True)
        popover.set_parent(anchor)
        popover.set_child(Gtk.Label(label="Body"))
        motion._AUTOHIDE_CLOSED.clear()

        with patch.object(motion, "is_reduced_motion", return_value=False):
            motion.attach_popover_motion(popover)
            self.assertTrue(popover.has_css_class("kairos-animated-popover"))

            popover.set_position(Gtk.PositionType.TOP)
            motion.popup_popover(popover)
            self.assertTrue(popover.has_css_class("kairos-origin-bottom"))

            # Rapid close then immediate reopen cancels close timer.
            motion.popdown_popover(popover)
            if popover.get_visible():
                self.assertIn(popover, motion._CLOSE_TIMERS)
                self.assertTrue(popover.has_css_class("kairos-popover-closing"))
                # Autohide must remain enabled; changing it while mapped
                # invalidates GTK 4.14's native popup on repeated transitions.
                self.assertTrue(popover.get_autohide())
            # Reopening during the exit animation must reuse the existing
            # native popup instead of presenting it a second time.
            popup_calls = Mock(wraps=popover.popup)
            popover.popup = popup_calls
            motion.popup_popover(popover)
            self.assertNotIn(popover, motion._CLOSE_TIMERS)
            self.assertFalse(popover.has_css_class("kairos-popover-closing"))
            self.assertTrue(popover.get_autohide())
            if popover.get_visible():
                popup_calls.assert_not_called()
            else:
                # Headless/unmapped backends may not retain the visible state.
                popup_calls.assert_called_once()
            del popover.popup

            popover.popdown()
            loop = GLib.MainLoop()
            GLib.idle_add(lambda: (loop.quit(), False)[1])
            loop.run()
            self.assertNotIn(popover, motion._CLOSE_TIMERS)
            # A dismissal is remembered so the first click on another toolbar
            # button can be replayed after GTK's autohide consumes it.
            self.assertIn(anchor, motion._consume_recent_autohide_closes())

        popover.unparent()
        window.destroy()


if __name__ == "__main__":
    unittest.main()
