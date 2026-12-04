"""XDG path migration and resource lookup stay safe and relocatable."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kairos_bar.core import resources, xdg_paths


class XdgPathsTests(unittest.TestCase):
    def test_relative_xdg_values_fall_back_to_standard_home_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            with (
                patch("kairos_bar.core.xdg_paths.Path.home", return_value=home),
                patch.dict(os.environ, {
                    "XDG_CONFIG_HOME": "relative/config",
                    "XDG_DATA_HOME": "relative/data",
                    "XDG_CACHE_HOME": "relative/cache",
                }, clear=False),
            ):
                self.assertEqual(xdg_paths.config_home(), home / ".config")
                self.assertEqual(xdg_paths.data_home(), home / ".local/share")
                self.assertEqual(xdg_paths.cache_home(), home / ".cache")

    def test_windows_paths_use_roaming_and_local_appdata(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            roaming = home / "Roaming"
            local = home / "Local"
            with (
                patch("kairos_bar.core.xdg_paths.Path.home", return_value=home),
                patch("kairos_bar.core.xdg_paths.sys.platform", "win32"),
                patch.dict(os.environ, {"APPDATA": str(roaming), "LOCALAPPDATA": str(local)}, clear=False),
            ):
                self.assertEqual(xdg_paths.config_home(), roaming)
                self.assertEqual(xdg_paths.data_home(), local)
                self.assertEqual(xdg_paths.cache_home(), local / "Cache")
                self.assertEqual(xdg_paths.settings_file(), roaming / "kairos-bar/settings.json")
                self.assertEqual(
                    xdg_paths.app_data_path("kai", "personality.json"),
                    local / "kairos-bar/kai/personality.json",
                )
                self.assertEqual(
                    xdg_paths.default_conversion_directory(),
                    home / "Documents/Kairos Bar/Conversions",
                )

    def test_settings_migrate_without_deleting_legacy_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / "home"
            legacy = home / ".config/kairos-bar/settings.json"
            legacy.parent.mkdir(parents=True)
            legacy.write_text('{"position":"top"}\n', encoding="utf-8")
            configured = root / "custom-config"
            with (
                patch("kairos_bar.core.xdg_paths.Path.home", return_value=home),
                patch.dict(os.environ, {"XDG_CONFIG_HOME": str(configured)}),
            ):
                target = xdg_paths.settings_file()
            self.assertEqual(target, configured / "kairos-bar/settings.json")
            self.assertEqual(target.read_text(encoding="utf-8"), legacy.read_text(encoding="utf-8"))
            self.assertTrue(legacy.is_file())

    def test_data_file_and_cache_directory_migrate_non_destructively(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            home = root / "home"
            old_file = home / ".local/share/kairos-bar/kai/personality.json"
            old_file.parent.mkdir(parents=True)
            old_file.write_text('{"drag_count":7}\n', encoding="utf-8")
            old_cache = home / ".cache/kairos-bar/artwork"
            old_cache.mkdir(parents=True)
            (old_cache / "cover.png").write_bytes(b"artwork")
            data_home = root / "data"
            cache_home = root / "cache"
            with (
                patch("kairos_bar.core.xdg_paths.Path.home", return_value=home),
                patch.dict(os.environ, {
                    "XDG_DATA_HOME": str(data_home),
                    "XDG_CACHE_HOME": str(cache_home),
                }),
            ):
                new_file = xdg_paths.app_data_path("kai", "personality.json", preserve_legacy=True)
                new_cache = xdg_paths.app_cache_path("artwork", preserve_legacy=True)
            self.assertEqual(new_file.read_text(encoding="utf-8"), old_file.read_text(encoding="utf-8"))
            self.assertTrue(old_file.is_file())
            self.assertEqual((new_cache / "cover.png").read_bytes(), b"artwork")
            self.assertTrue((old_cache / "cover.png").is_file())

    def test_application_resources_are_present_in_source_layout(self):
        self.assertTrue(resources.find_resource("interface", "styles", "bar.css").is_file())
        self.assertTrue(resources.find_resource("data", "holy_touch", "almeida_1911.sqlite").is_file())
        self.assertIsNotNone(resources.icon_theme_path())


if __name__ == "__main__":
    unittest.main()
