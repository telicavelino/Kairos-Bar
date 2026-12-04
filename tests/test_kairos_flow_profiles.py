"""Tests for toolkit-neutral Kairos Flow profile storage."""
import unittest
from kairos_bar.core.kairos_flow_profiles import DEFAULT_PROFILES, get_profiles, normalize_profiles
class FakeSettings:
    def __init__(self, values=None): self.values = values or {}
    def get(self, key, default=None): return self.values.get(key, default)
class KairosFlowProfilesTests(unittest.TestCase):
    def test_empty_storage_returns_detached_defaults(self):
        profiles = get_profiles(FakeSettings())
        self.assertEqual(profiles, DEFAULT_PROFILES)
        profiles[0]["modules"].append("temporary")
        self.assertNotIn("temporary", DEFAULT_PROFILES[0]["modules"])
    def test_custom_profiles_are_normalized_and_flow_is_always_present(self):
        profiles = normalize_profiles([{"name": "  My Profile  ", "modules": ["timer", "timer", "clipboard"]}, {"name": "No modules", "modules": "invalid"}])
        self.assertEqual(profiles[0], {"name": "My Profile", "modules": ["timer", "clipboard", "kairos_flow"]})
        self.assertEqual(profiles[1], {"name": "No modules", "modules": ["kairos_flow"]})
    def test_invalid_records_are_ignored(self):
        self.assertEqual(normalize_profiles([None, {}, {"name": "  "}, "bad"]), [])
    def test_non_string_module_entries_are_ignored(self):
        self.assertEqual(normalize_profiles([{"name": "Safe", "modules": ["timer", 3, None]}]), [{"name": "Safe", "modules": ["timer", "kairos_flow"]}])
if __name__ == "__main__": unittest.main()
