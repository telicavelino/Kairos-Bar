import unittest

from kairos_bar.interface.qt.theme import DARK, WHITE, build_stylesheet, palette_for, resolve_theme_mode


class WindowsThemeTests(unittest.TestCase):
    def test_dark_palette_matches_linux_identity(self):
        palette = palette_for("dark")
        self.assertEqual(palette.panel, "#000000")
        self.assertEqual(palette.popover, "#1C1E1C")
        self.assertEqual(palette.surface, "#252825")
        self.assertEqual(palette.surface_alt, "#2E322E")
        self.assertEqual(palette.accent, "#1ED760")
        self.assertEqual(palette.accent_text, "#000000")
        self.assertEqual(palette.paper, "#181A18")

    def test_white_palette_matches_linux_identity(self):
        palette = palette_for("white")
        self.assertEqual(palette.panel, "#F5F6F4")
        self.assertEqual(palette.popover, "#F5F6F4")
        self.assertEqual(palette.surface, "#FFFFFF")
        self.assertEqual(palette.accent, "#169C46")
        self.assertEqual(palette.accent_text, "#FFFFFF")
        self.assertEqual(palette.paper, "#FFFFFF")

    def test_stylesheet_uses_palette_without_system_theme_borders(self):
        dark = build_stylesheet("dark")
        white = build_stylesheet("white")
        self.assertIn("background: #1C1E1C", dark)
        self.assertIn("background: #1ED760", dark)
        self.assertIn("background: #F5F6F4", white)
        self.assertIn("border: 0", dark)
        self.assertIn("QCheckBox::indicator:checked:disabled", dark)
        self.assertIn("QSpinBox::up-arrow", white)

    def test_unknown_theme_falls_back_to_dark(self):
        self.assertEqual(palette_for("unexpected"), DARK)
        self.assertNotEqual(WHITE, DARK)

    def test_resolve_theme_mode_reads_parent_settings_or_defaults_to_dark(self):
        class FakeSettings:
            def value(self, _key, default=None):
                return "white"

        class FakeParent:
            settings = FakeSettings()

        self.assertEqual(resolve_theme_mode(FakeParent()), "white")
        self.assertEqual(resolve_theme_mode(None), "dark")


if __name__ == "__main__":
    unittest.main()
