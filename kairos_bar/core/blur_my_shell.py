"""Optional integration with the standalone Kairos Blur GNOME Shell extension.

Kairos Bar remains fully functional without Kairos Blur. When the GNOME Shell
extension ``kairos-blur-synapse@kairos-bar`` is active, the main dock surface becomes
transparent (alpha 0) when bar blur is enabled so the compositor-provided Blur
or Liquid Glass effect can show through while keeping inner text, icons, and
controls crisp.
"""

from __future__ import annotations

import fnmatch
import json
import logging
from typing import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

LOGGER = logging.getLogger(__name__)

EXTENSION_UUID = "kairos-blur-synapse@kairos-bar"
BLUR_DBUS_NAME = "org.gnome.Shell"
BLUR_DBUS_PATH = "/org/kairos/KairosBlurSynapse"
BLUR_DBUS_INTERFACE = "org.kairos.KairosBlurSynapse"
# GTK's app_id is used on Wayland; StartupWMClass is used by X11/XWayland sessions.
KAIROS_WINDOW_CLASSES = ("app.kairos.bar.synapse", "KairosBarSynapse", "kairos-bar-synapse")


class BlurMyShellIntegration:
    """Detect and communicate with the standalone Kairos Blur GNOME Shell extension."""

    def is_active(self) -> bool:
        """Return True when kairos-blur-synapse@kairos-bar is enabled and responding."""
        try:
            info = self._extension_info()
            if info and info.get("enabled") and int(info.get("state", 0)) == 1:
                return True
            return self._ping_bridge()
        except (GLib.Error, OSError, TypeError, ValueError) as error:
            LOGGER.debug("Kairos Blur integration unavailable: %s", error)
            return False

    @staticmethod
    def window_is_included(
        enable_all: bool,
        whitelist: list[str] | tuple[str, ...],
        blacklist: list[str] | tuple[str, ...],
        window_classes: tuple[str, ...] = KAIROS_WINDOW_CLASSES,
    ) -> bool:
        """Mirror wildcard app rules for compatibility."""
        rules = blacklist if enable_all else whitelist
        matches = any(
            fnmatch.fnmatchcase(window_class.casefold(), rule.casefold())
            for window_class in window_classes
            for rule in rules
        )
        return not matches if enable_all else matches

    @staticmethod
    def _extension_info() -> dict | None:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = bus.call_sync(
            "org.gnome.Shell.Extensions",
            "/org/gnome/Shell/Extensions",
            "org.gnome.Shell.Extensions",
            "GetExtensionInfo",
            GLib.Variant("(s)", (EXTENSION_UUID,)),
            GLib.VariantType.new("(a{sv})"),
            Gio.DBusCallFlags.NONE,
            400,
            None,
        )
        if reply is None:
            return None
        return reply.unpack()[0]

    @staticmethod
    def _ping_bridge() -> bool:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = bus.call_sync(
            BLUR_DBUS_NAME,
            BLUR_DBUS_PATH,
            BLUR_DBUS_INTERFACE,
            "GetStatus",
            None,
            GLib.VariantType.new("(s)"),
            Gio.DBusCallFlags.NONE,
            300,
            None,
        )
        return reply is not None

    @staticmethod
    def get_status() -> dict | None:
        """Query the extension's current status and per-target configuration."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            reply = bus.call_sync(
                BLUR_DBUS_NAME,
                BLUR_DBUS_PATH,
                BLUR_DBUS_INTERFACE,
                "GetStatus",
                None,
                GLib.VariantType.new("(s)"),
                Gio.DBusCallFlags.NONE,
                300,
                None,
            )
            if reply is None:
                return None
            payload = reply.unpack()[0]
            parsed = json.loads(payload)
            return parsed if isinstance(parsed, dict) else None
        except (GLib.Error, OSError, TypeError, ValueError, json.JSONDecodeError):
            return None

    @staticmethod
    def set_bridge_enabled(enabled: bool) -> bool:
        """Toggle the extension's global master switch without altering per-target settings."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call(
                BLUR_DBUS_NAME,
                BLUR_DBUS_PATH,
                BLUR_DBUS_INTERFACE,
                "SetEnabled",
                GLib.Variant("(b)", (bool(enabled),)),
                None,
                Gio.DBusCallFlags.NONE,
                300,
                None,
                None,
            )
            return True
        except (GLib.Error, TypeError, ValueError):
            return False

    @staticmethod
    def set_target_config(target: str, config: dict) -> bool:
        # Send target preferences asynchronously so GTK remains responsive.
        if target not in {"bar", "popovers"} or not isinstance(config, dict):
            return False
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call(
                BLUR_DBUS_NAME,
                BLUR_DBUS_PATH,
                BLUR_DBUS_INTERFACE,
                "SetTargetConfig",
                GLib.Variant("(ss)", (target, json.dumps(config))),
                None,
                Gio.DBusCallFlags.NONE,
                300,
                None,
                None,
            )
            return True
        except (GLib.Error, TypeError, ValueError):
            return False

    @staticmethod
    def subscribe_config_changed(callback: Callable[[dict], None]) -> int:
        """Subscribe to ConfigChanged signals from kairos-blur-synapse@kairos-bar."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

            def _on_signal(_conn, _sender, _path, _iface, _signal, params):
                try:
                    raw = params.unpack()[0]
                    data = json.loads(raw)
                    if isinstance(data, dict):
                        callback(data)
                except (TypeError, ValueError, json.JSONDecodeError):
                    pass

            return bus.signal_subscribe(
                None,
                BLUR_DBUS_INTERFACE,
                "ConfigChanged",
                BLUR_DBUS_PATH,
                None,
                Gio.DBusSignalFlags.NONE,
                _on_signal,
            )
        except (GLib.Error, OSError, TypeError):
            return 0

    @staticmethod
    def unsubscribe_config_changed(subscription_id: int) -> None:
        """Unsubscribe from ConfigChanged signals."""
        if not subscription_id:
            return
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.signal_unsubscribe(subscription_id)
        except (GLib.Error, OSError, TypeError):
            pass
