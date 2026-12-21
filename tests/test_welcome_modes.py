import unittest

from kairos_bar.core.settings import DEFAULTS, Settings


class WelcomeModeSettingsTests(unittest.TestCase):
    def test_default_mode_is_practical(self):
        self.assertEqual(DEFAULTS["kairos_mode"], "practical")

    def test_supported_welcome_modes_are_valid(self):
        for mode in ("performance", "practical"):
            with self.subTest(mode=mode):
                self.assertTrue(Settings._valid_value("kairos_mode", mode))

    def test_unknown_welcome_mode_is_rejected(self):
        for mode in ("turbo", "", None, True, "potato"):
            with self.subTest(mode=mode):
                self.assertFalse(Settings._valid_value("kairos_mode", mode))


if __name__ == "__main__":
    unittest.main()
