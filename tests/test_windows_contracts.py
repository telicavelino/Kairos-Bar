"""Pure tests for the Windows backdrop and privacy-safe diagnostics contracts."""

from __future__ import annotations

import json
import unittest

from kairos_bar.core.backdrop import (
    BackdropMode,
    BackdropPreferences,
    resolve_backdrop,
)
from kairos_bar.core.diagnostics import DiagnosticIssue, DiagnosticReport
from kairos_bar.platform.windows.backdrop import (
    DWMSBT_NONE,
    DWMSBT_TRANSIENTWINDOW,
    DWMWA_SYSTEMBACKDROP_TYPE,
    apply_system_backdrop,
)


class BackdropContractTests(unittest.TestCase):
    def test_preference_is_not_silently_replaced_when_acrylic_unavailable(self):
        preference = BackdropPreferences(BackdropMode.ACRYLIC, "#111111", 42)
        resolution = resolve_backdrop(preference, acrylic_supported=False)
        self.assertEqual(resolution.requested, BackdropMode.ACRYLIC)
        self.assertEqual(resolution.effective, BackdropMode.OPAQUE)
        self.assertEqual(resolution.reason, "system-backdrop-unavailable")
        self.assertEqual(preference.requested_mode, BackdropMode.ACRYLIC)
        self.assertEqual(preference.tint_opacity_percent, 42)

    def test_windows_11_applies_documented_transient_acrylic_backdrop(self):
        calls = []
        preference = BackdropPreferences(BackdropMode.ACRYLIC)
        result = apply_system_backdrop(
            77,
            preference,
            platform_name="win32",
            build_number=22621,
            setter=lambda hwnd, attr, value: calls.append((hwnd, attr, value)) or True,
        )
        self.assertEqual(calls, [(77, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_TRANSIENTWINDOW)])
        self.assertEqual((result.requested, result.effective), (BackdropMode.ACRYLIC, BackdropMode.ACRYLIC))

    def test_unsupported_build_and_native_failure_use_opaque_fallback(self):
        preference = BackdropPreferences(BackdropMode.ACRYLIC)
        unsupported = apply_system_backdrop(
            77, preference, platform_name="win32", build_number=22000,
            setter=lambda *_args: self.fail("must not call unsupported API"),
        )
        failed = apply_system_backdrop(
            77, preference, platform_name="win32", build_number=22621,
            setter=lambda *_args: False,
        )
        self.assertEqual(unsupported.effective, BackdropMode.OPAQUE)
        self.assertEqual(failed.effective, BackdropMode.OPAQUE)
        self.assertEqual(failed.reason, "system-backdrop-rejected")

    def test_opaque_preference_requests_native_none_without_changing_mode(self):
        calls = []
        preference = BackdropPreferences(BackdropMode.OPAQUE)
        result = apply_system_backdrop(
            77,
            preference,
            platform_name="win32",
            build_number=22621,
            setter=lambda hwnd, attr, value: calls.append((hwnd, attr, value)) or True,
        )
        self.assertEqual(calls, [(77, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_NONE)])
        self.assertEqual((result.requested, result.effective), (BackdropMode.OPAQUE, BackdropMode.OPAQUE))

    def test_backdrop_preference_validates_tint_and_opacity(self):
        with self.assertRaises(ValueError):
            BackdropPreferences(tint_color="#111")
        with self.assertRaises(ValueError):
            BackdropPreferences(tint_opacity_percent=101)


class DiagnosticContractTests(unittest.TestCase):
    def test_manual_export_contains_only_allowlisted_normalized_fields(self):
        report = DiagnosticReport(
            app_version="0.2.0",
            os_family="windows-11",
            os_version="10.0.22621",
            architecture="AMD64",
            python_version="3.12.3",
            capabilities=("dwm-acrylic", "qt-widgets"),
            issues=(DiagnosticIssue("DWM_BACKDROP_FAILED", "0x80070005"),),
        )
        payload = json.loads(report.to_json())
        self.assertEqual(
            set(payload),
            {
                "schema_version", "app_version", "os_family", "os_version",
                "architecture", "python_version", "capabilities", "issues",
            },
        )
        self.assertEqual(payload["capabilities"], ["dwm-acrylic", "qt-widgets"])
        self.assertEqual(payload["issues"], [{"code": "DWM_BACKDROP_FAILED", "hresult": "0x80070005"}])
        serialized = report.to_json().lower()
        for forbidden in ("username", "hostname", "home/", "clipboard", "music_history", "personality"):
            self.assertNotIn(forbidden, serialized)

    def test_free_form_paths_and_error_messages_are_rejected(self):
        with self.assertRaises(ValueError):
            DiagnosticIssue("DWM failed at C:/Users/Avelino")
        with self.assertRaises(ValueError):
            DiagnosticReport(
                app_version="0.2.0", os_family="Windows 11", os_version="10.0",
                architecture="AMD64", python_version="3.12",
            )


if __name__ == "__main__":
    unittest.main()
