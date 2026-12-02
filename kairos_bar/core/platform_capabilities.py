"""Capability-based inspection of the active Linux desktop session.

Distribution names are deliberately not used to infer backend, compositor, or
service support. Library presence and compositor protocol support are separate
fields so an installed Layer Shell library is never treated as proof that a
Wayland compositor implements that protocol.
"""

from __future__ import annotations

import ctypes.util
from dataclasses import asdict, dataclass, replace
import importlib
import logging
import os
import xml.etree.ElementTree as ET

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gdk, Gio, GLib


LOGGER = logging.getLogger(__name__)
PORTAL_NAME = "org.freedesktop.portal.Desktop"
NOTIFICATIONS_NAME = "org.freedesktop.Notifications"
MPRIS_PREFIX = "org.mpris.MediaPlayer2."


@dataclass(frozen=True, slots=True)
class PlatformCapabilities:
    gdk_backend: str
    session_type: str
    x11_available: bool
    x11_ewmh_available: bool | None
    layer_shell_library_available: bool
    layer_shell_protocol_supported: bool | None
    session_bus_available: bool
    notification_service_available: bool | None
    portal_service_available: bool | None
    portal_screenshot_interface_available: bool | None
    portal_pick_color_supported: bool | None
    mpris_services: tuple[str, ...]

    @classmethod
    def detect(cls, *, display=None, connection=None) -> "PlatformCapabilities":
        """Inspect the initialized GTK backend, available protocols and bus owners."""
        from kairos_bar.core.window_manager import WindowManager

        display = display if display is not None else Gdk.Display.get_default()
        backend = _backend_name(display)
        x11 = backend == "x11"
        ewmh = _x11_ewmh_available(WindowManager, x11)

        layer_shell_path = ctypes.util.find_library("gtk4-layer-shell")
        layer_supported: bool | None = None
        if backend == "wayland":
            layer_supported = _wayland_layer_shell_protocol_supported()

        owns_bus = connection is not None
        names: set[str] | None = None
        if connection is None:
            try:
                connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                owns_bus = True
            except (GLib.Error, RuntimeError, OSError) as error:
                LOGGER.debug("Session bus is unavailable: %s", error)

        if connection is not None:
            try:
                response = connection.call_sync(
                    "org.freedesktop.DBus",
                    "/org/freedesktop/DBus",
                    "org.freedesktop.DBus",
                    "ListNames",
                    GLib.Variant("()", ()),
                    GLib.VariantType.new("(as)"),
                    Gio.DBusCallFlags.NONE,
                    700,
                    None,
                )
                names = set(response.unpack()[0])
            except (GLib.Error, RuntimeError, OSError) as error:
                LOGGER.debug("Could not enumerate session-bus services: %s", error)

        portal_owner = names is not None and PORTAL_NAME in names if names is not None else None
        portal_screenshot: bool | None = False if names is not None else None
        pick_color: bool | None = False if names is not None else None
        if portal_owner and connection is not None:
            portal_screenshot, pick_color = _portal_methods_available(connection)

        return cls(
            gdk_backend=backend,
            session_type=os.environ.get("XDG_SESSION_TYPE", "unknown").lower(),
            x11_available=x11,
            x11_ewmh_available=ewmh,
            layer_shell_library_available=bool(layer_shell_path),
            layer_shell_protocol_supported=layer_supported,
            session_bus_available=owns_bus,
            notification_service_available=(
                names is not None and NOTIFICATIONS_NAME in names
                if names is not None
                else None
            ),
            portal_service_available=portal_owner,
            portal_screenshot_interface_available=portal_screenshot,
            portal_pick_color_supported=pick_color,
            mpris_services=tuple(sorted(
                name for name in (names or ()) if name.startswith(MPRIS_PREFIX)
            )),
        )

    @classmethod
    def detect_async(cls, callback, *, display=None) -> None:
        """Probe D-Bus owners asynchronously so desktop startup stays responsive."""
        base = cls._detect_graphics(display)
        try:
            Gio.bus_get(Gio.BusType.SESSION, None, cls._on_bus_ready, (base, callback))
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("Could not start session-bus capability probe: %s", error)
            callback(base)

    @classmethod
    def _detect_graphics(cls, display=None) -> "PlatformCapabilities":
        from kairos_bar.core.window_manager import WindowManager

        display = display if display is not None else Gdk.Display.get_default()
        backend = _backend_name(display)
        x11 = backend == "x11"
        layer_shell_path = ctypes.util.find_library("gtk4-layer-shell")
        layer_supported: bool | None = None
        if backend == "wayland":
            layer_supported = _wayland_layer_shell_protocol_supported()
        return cls(
            gdk_backend=backend,
            session_type=os.environ.get("XDG_SESSION_TYPE", "unknown").lower(),
            x11_available=x11,
            x11_ewmh_available=_x11_ewmh_available(WindowManager, x11),
            layer_shell_library_available=bool(layer_shell_path),
            layer_shell_protocol_supported=layer_supported,
            session_bus_available=False,
            notification_service_available=None,
            portal_service_available=None,
            portal_screenshot_interface_available=None,
            portal_pick_color_supported=None,
            mpris_services=(),
        )

    @staticmethod
    def _on_bus_ready(_source, result, user_data) -> None:
        base, callback = user_data
        try:
            connection = Gio.bus_get_finish(result)
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("Session bus is unavailable: %s", error)
            callback(base)
            return
        try:
            connection.call(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "ListNames",
                GLib.Variant("()", ()),
                GLib.VariantType.new("(as)"),
                Gio.DBusCallFlags.NONE,
                700,
                None,
                PlatformCapabilities._on_names_ready,
                (base, callback, connection),
            )
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("Could not query session-bus service owners: %s", error)
            callback(replace(base, session_bus_available=True))

    @staticmethod
    def _on_names_ready(connection, result, user_data) -> None:
        base, callback, bus = user_data
        try:
            names = set(connection.call_finish(result).unpack()[0])
        except (GLib.Error, RuntimeError, OSError, AttributeError, TypeError) as error:
            LOGGER.debug("Could not list session-bus service owners: %s", error)
            callback(replace(base, session_bus_available=True))
            return
        portal_owner = PORTAL_NAME in names
        portal_screenshot = False if not portal_owner else None
        portal_pick_color = False if not portal_owner else None
        caps = replace(
            base,
            session_bus_available=True,
            notification_service_available=NOTIFICATIONS_NAME in names,
            portal_service_available=portal_owner,
            portal_screenshot_interface_available=portal_screenshot,
            portal_pick_color_supported=portal_pick_color,
            mpris_services=tuple(sorted(
                name for name in names if name.startswith(MPRIS_PREFIX)
            )),
        )
        if not portal_owner:
            callback(caps)
            return
        try:
            bus.call(
                PORTAL_NAME,
                "/org/freedesktop/portal/desktop",
                "org.freedesktop.DBus.Introspectable",
                "Introspect",
                GLib.Variant("()", ()),
                GLib.VariantType.new("(s)"),
                Gio.DBusCallFlags.NONE,
                500,
                None,
                PlatformCapabilities._on_portal_introspection_ready,
                (caps, callback),
            )
        except (GLib.Error, RuntimeError, OSError) as error:
            LOGGER.debug("Could not inspect the XDG portal methods: %s", error)
            callback(caps)

    @staticmethod
    def _on_portal_introspection_ready(connection, result, user_data) -> None:
        caps, callback = user_data
        try:
            response = connection.call_finish(result)
            xml = response.unpack()[0]
            root = ET.fromstring(xml)
            screenshot = next(
                (
                    interface
                    for interface in root.findall("interface")
                    if interface.attrib.get("name") == "org.freedesktop.portal.Screenshot"
                ),
                None,
            )
            interface_available = screenshot is not None
            pick_color = bool(
                screenshot is not None
                and any(
                    method.attrib.get("name") == "PickColor"
                    for method in screenshot.findall("method")
                )
            )
            caps = replace(
                caps,
                portal_screenshot_interface_available=interface_available,
                portal_pick_color_supported=pick_color,
            )
        except (GLib.Error, RuntimeError, OSError, ET.ParseError, AttributeError, TypeError) as error:
            LOGGER.debug("Could not inspect Screenshot.PickColor: %s", error)
        callback(caps)

    def as_dict(self) -> dict:
        return asdict(self)


def _backend_name(display) -> str:
    if display is None:
        return "unknown"
    for version, namespace, type_name, name in (
        ("GdkX11", "GdkX11", "X11Display", "x11"),
        ("GdkWayland", "GdkWayland", "WaylandDisplay", "wayland"),
    ):
        try:
            gi.require_version(namespace, "4.0")
            module = importlib.import_module(f"gi.repository.{namespace}")
            display_type = getattr(module, type_name)
            if isinstance(display, display_type):
                return name
        except (ImportError, ValueError, AttributeError):
            continue
    # Session type is recorded separately; it is not proof of the GDK backend.
    return "unknown"


def _x11_ewmh_available(window_manager, x11_backend: bool) -> bool | None:
    if not x11_backend:
        return None
    try:
        return window_manager.supports_x11_ewmh()
    except (OSError, RuntimeError, AttributeError, TypeError) as error:
        LOGGER.debug("Could not query X11 EWMH support: %s", error)
        return None


def _wayland_layer_shell_protocol_supported() -> bool | None:
    """Query compositor protocol support; an absent binding means unknown."""
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        module = importlib.import_module("gi.repository.Gtk4LayerShell")
        supported = module.is_supported()
        return bool(supported)
    except (ImportError, ValueError, AttributeError, RuntimeError, GLib.Error) as error:
        LOGGER.debug("Could not query Layer Shell protocol support: %s", error)
        return None


def _portal_methods_available(connection) -> tuple[bool | None, bool | None]:
    """Check the portal interface method without treating owner presence as support."""
    try:
        response = connection.call_sync(
            PORTAL_NAME,
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.DBus.Introspectable",
            "Introspect",
            GLib.Variant("()", ()),
            GLib.VariantType.new("(s)"),
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        root = ET.fromstring(response.unpack()[0])
        screenshot = next(
            (
                interface
                for interface in root.findall("interface")
                if interface.attrib.get("name") == "org.freedesktop.portal.Screenshot"
            ),
            None,
        )
        if screenshot is None:
            return False, False
        return True, any(
            method.attrib.get("name") == "PickColor"
            for method in screenshot.findall("method")
        )
    except (GLib.Error, RuntimeError, OSError, ET.ParseError, AttributeError, TypeError) as error:
        LOGGER.debug("Could not inspect portal Screenshot.PickColor: %s", error)
        return None, None
