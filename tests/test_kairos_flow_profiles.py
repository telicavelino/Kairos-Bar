"""Regression tests for Kairos Flow profile defaults and custom modules."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from kairos_bar.core.kairos_flow import DEFAULT_PROFILES, get_profiles
from kairos_bar.core.settings import Settings


class KairosFlowProfileTests(unittest.TestCase):
    def test_builtin_profiles_include_default_core_modules(self):
        required = {"bible", "notes", "timer"}
        for profile in DEFAULT_PROFILES:
            with self.subTest(profile=profile["name"]):
                self.assertTrue(required.issubset(set(profile["modules"])))

    def test_profile_behavior_is_preserved_and_invalid_values_fall_back(self):
        profiles = [
            {"name": "Quiet", "modules": ["timer"], "kai_behavior": "discreet"},
            {"name": "Broken", "modules": [], "kai_behavior": "unknown"},
        ]
        settings = SimpleNamespace(get=lambda key, default=None: profiles if key == "flow_profiles" else default)
        normalized = get_profiles(settings)
        self.assertEqual(normalized[0]["kai_behavior"], "discreet")
        self.assertEqual(normalized[1]["kai_behavior"], "default")

    def test_custom_modules_are_persisted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = Settings(path)
            custom = [{
                "id": "custom-test",
                "name": "Test Tool",
                "command": "true",
                "description": "A test command",
                "icon": "application-x-executable-symbolic",
            }]
            settings.set("flow_custom_modules", custom)
            reloaded = Settings(path)
            self.assertEqual(reloaded.get("flow_custom_modules"), custom)


if __name__ == "__main__":
    unittest.main()
