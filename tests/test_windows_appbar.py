"""Portable tests for the Win32 AppBar geometry and lifecycle contract."""

from __future__ import annotations

import unittest

from kairos_bar.platform.windows.appbar import (
    ABM_NEW,
    ABM_QUERYPOS,
    ABM_REMOVE,
    ABM_SETPOS,
    ABM_WINDOWPOSCHANGED,
    ABE_BOTTOM,
    ABE_TOP,
    ScreenRect,
    Win32AppBar,
    calculate_appbar_rect,
)


class AppBarGeometryTests(unittest.TestCase):
    def test_top_and_bottom_placements_reserve_full_screen_width(self):
        screen = ScreenRect(-1920, 0, 0, 1080)
        top = calculate_appbar_rect(screen, edge="top", thickness=56)
        bottom = calculate_appbar_rect(screen, edge="bottom", thickness=64)
        self.assertEqual(top.edge, ABE_TOP)
        self.assertEqual(top.rect, ScreenRect(-1920, 0, 0, 56))
        self.assertEqual(bottom.edge, ABE_BOTTOM)
        self.assertEqual(bottom.rect, ScreenRect(-1920, 1016, 0, 1080))

    def test_thickness_is_clamped_to_available_screen(self):
        screen = ScreenRect(0, 0, 100, 50)
        self.assertEqual(
            calculate_appbar_rect(screen, edge="bottom", thickness=900).rect,
            screen,
        )

    def test_only_top_and_bottom_edges_are_supported(self):
        with self.assertRaises(ValueError):
            calculate_appbar_rect(ScreenRect(0, 0, 100, 100), edge="left", thickness=40)


class AppBarLifecycleTests(unittest.TestCase):
    def test_register_position_and_unregister_follow_shell_protocol(self):
        calls = []

        def shell_message(message, data):
            calls.append(message)
            if message == ABM_QUERYPOS:
                data.rc.top = 0
                data.rc.bottom = 56
            return 1

        appbar = Win32AppBar(123, shell_message=shell_message, platform_name="win32")
        self.assertTrue(appbar.register())
        rect = appbar.position(ScreenRect(0, 0, 1920, 1080), edge="top", thickness=56)
        self.assertEqual(rect, ScreenRect(0, 0, 1920, 56))
        appbar.unregister()
        self.assertEqual(calls, [ABM_NEW, ABM_QUERYPOS, ABM_SETPOS, ABM_WINDOWPOSCHANGED, ABM_REMOVE])
        self.assertFalse(appbar.registered)

    def test_refused_registration_is_reported(self):
        appbar = Win32AppBar(
            123,
            shell_message=lambda *_args: 0,
            platform_name="win32",
        )
        with self.assertRaises(RuntimeError):
            appbar.position(ScreenRect(0, 0, 800, 600), edge="bottom", thickness=56)


if __name__ == "__main__":
    unittest.main()
