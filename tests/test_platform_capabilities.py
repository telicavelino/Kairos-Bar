"""Capability probes distinguish absent, unknown and supported desktop APIs."""

import unittest
import os
from unittest.mock import patch

import gi

gi.require_version("Gio", "2.0")
from gi.repository import GLib

from kairos_bar.core.platform_capabilities import PlatformCapabilities


class _FakeBus:
    def __init__(self, names=(), portal_xml="<node/>"):
        self.names = tuple(names)
        self.portal_xml = portal_xml

    def call_sync(self, _name, _path, _interface, method, *_args):
        if method == "ListNames":
            return GLib.Variant("(as)", (self.names,))
        if method == "Introspect":
            return GLib.Variant("(s)", (self.portal_xml,))
        raise AssertionError(method)


class PlatformCapabilitiesTests(unittest.TestCase):
    def test_session_type_does_not_stand_in_for_unknown_gdk_backend(self):
        from kairos_bar.core.platform_capabilities import _backend_name

        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}):
            self.assertEqual(_backend_name(None), "unknown")

    def test_wayland_reports_layer_shell_library_separately_from_protocol(self):
        xml = (
            '<node><interface name="org.freedesktop.portal.Screenshot">'
            '<method name="PickColor"/></interface></node>'
        )
        bus = _FakeBus(
            names=(
                "org.freedesktop.portal.Desktop",
                "org.freedesktop.Notifications",
                "org.mpris.MediaPlayer2.TestPlayer",
            ),
            portal_xml=xml,
        )
        with (
            patch("kairos_bar.core.platform_capabilities._backend_name", return_value="wayland"),
            patch("kairos_bar.core.platform_capabilities.ctypes.util.find_library", return_value="libgtk4-layer-shell.so"),
            patch("kairos_bar.core.platform_capabilities._wayland_layer_shell_protocol_supported", return_value=True),
        ):
            capabilities = PlatformCapabilities.detect(display=object(), connection=bus)
        self.assertEqual(capabilities.gdk_backend, "wayland")
        self.assertTrue(capabilities.layer_shell_library_available)
        self.assertTrue(capabilities.layer_shell_protocol_supported)
        self.assertTrue(capabilities.notification_service_available)
        self.assertTrue(capabilities.portal_screenshot_interface_available)
        self.assertTrue(capabilities.portal_pick_color_supported)
        self.assertEqual(capabilities.mpris_services, ("org.mpris.MediaPlayer2.TestPlayer",))

    def test_portal_owner_does_not_imply_pick_color_support(self):
        bus = _FakeBus(
            names=("org.freedesktop.portal.Desktop",),
            portal_xml="<node><interface name='org.freedesktop.portal.Screenshot'/></node>",
        )
        with patch("kairos_bar.core.platform_capabilities._backend_name", return_value="x11"):
            capabilities = PlatformCapabilities.detect(display=object(), connection=bus)
        self.assertTrue(capabilities.portal_service_available)
        self.assertTrue(capabilities.portal_screenshot_interface_available)
        self.assertFalse(capabilities.portal_pick_color_supported)

    def test_unavailable_session_bus_keeps_optional_services_unknown(self):
        with (
            patch("kairos_bar.core.platform_capabilities._backend_name", return_value="unknown"),
            patch("kairos_bar.core.platform_capabilities.Gio.bus_get_sync", side_effect=OSError("no bus")),
        ):
            capabilities = PlatformCapabilities.detect(display=object())
        self.assertFalse(capabilities.session_bus_available)
        self.assertIsNone(capabilities.notification_service_available)
        self.assertIsNone(capabilities.portal_service_available)


if __name__ == "__main__":
    unittest.main()
