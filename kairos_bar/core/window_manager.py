"""X11 dock hints and reserved-edge placement for the Kairos Bar panel."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
from typing import TYPE_CHECKING

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib

if TYPE_CHECKING:
    from gi.repository import Gtk

LOGGER = logging.getLogger(__name__)
BAR_HEIGHT = 56
MIN_BAR_HEIGHT = 30
MAX_BAR_HEIGHT = 96
MIN_BAR_WIDTH_PERCENT = 60
MAX_BAR_WIDTH_PERCENT = 100


class WindowManager:
    """Configure the GTK window as a non-decorated EWMH dock on X11."""

    def __init__(self, window: Gtk.Window) -> None:
        self.window = window
        self._base_edges: tuple[int, int] | None = None
        self._configured = False
        self._layer_shell = None
        self._last_configured_position: str | None = None
        self._last_configured_height = 0

    @staticmethod
    def supports_x11() -> bool:
        try:
            gi.require_version("GdkX11", "4.0")
            from gi.repository import GdkX11
        except (ImportError, ValueError):
            return False
        display = Gdk.Display.get_default()
        return display is not None and isinstance(display, GdkX11.X11Display)

    @staticmethod
    def supports_x11_ewmh() -> bool | None:
        """Return whether the current X server's WM advertises dock EWMH atoms.

        ``None`` means the active GTK backend is not X11 or the root window
        could not be queried. Merely having libX11 installed does not count as
        compositor/window-manager protocol support.
        """
        if not WindowManager.supports_x11():
            return None
        library_name = ctypes.util.find_library("X11")
        if not library_name:
            return False
        xlib = ctypes.CDLL(library_name)
        WindowManager._declare_xlib(xlib)
        xdisplay = xlib.XOpenDisplay(None)
        if not xdisplay:
            return False
        try:
            root = xlib.XDefaultRootWindow(xdisplay)
            actual_type = ctypes.c_ulong()
            actual_format = ctypes.c_int()
            item_count = ctypes.c_ulong()
            bytes_after = ctypes.c_ulong()
            data = ctypes.POINTER(ctypes.c_ulong)()
            atom_type = xlib.XInternAtom(xdisplay, b"ATOM", 0)
            property_atom = xlib.XInternAtom(xdisplay, b"_NET_SUPPORTED", 0)
            status = xlib.XGetWindowProperty(
                xdisplay,
                root,
                property_atom,
                0,
                4096,
                0,
                atom_type,
                ctypes.byref(actual_type),
                ctypes.byref(actual_format),
                ctypes.byref(item_count),
                ctypes.byref(bytes_after),
                ctypes.byref(data),
            )
            if status != 0 or actual_format.value != 32 or not data:
                if data:
                    xlib.XFree(data)
                return False
            try:
                supported = {int(data[i]) for i in range(item_count.value)}
            finally:
                xlib.XFree(data)
            required = {
                xlib.XInternAtom(xdisplay, name.encode(), 0)
                for name in (
                    "_NET_WM_WINDOW_TYPE",
                    "_NET_WM_WINDOW_TYPE_DOCK",
                    "_NET_WM_STRUT_PARTIAL",
                )
            }
            return required.issubset(supported)
        finally:
            xlib.XCloseDisplay(xdisplay)

    @staticmethod
    def backend_name() -> str:
        display = Gdk.Display.get_default()
        if display is not None:
            try:
                gi.require_version("GdkX11", "4.0")
                from gi.repository import GdkX11

                if isinstance(display, GdkX11.X11Display):
                    return "x11"
            except (ImportError, ValueError):
                pass
            try:
                gi.require_version("GdkWayland", "4.0")
                from gi.repository import GdkWayland

                if isinstance(display, GdkWayland.WaylandDisplay):
                    return "wayland"
            except (ImportError, ValueError):
                pass
        return os.environ.get("XDG_SESSION_TYPE", "unknown").lower()

    @staticmethod
    def _layer_shell_module():
        try:
            gi.require_version("Gtk4LayerShell", "1.0")
            from gi.repository import Gtk4LayerShell
        except (ImportError, ValueError):
            return None
        try:
            if not Gtk4LayerShell.is_supported():
                return None
        except (AttributeError, RuntimeError, GLib.Error):
            return None
        return Gtk4LayerShell

    @classmethod
    def supports_wayland_layer_shell(cls) -> bool:
        return cls.backend_name() == "wayland" and cls._layer_shell_module() is not None

    @property
    def layer_shell_configured(self) -> bool:
        return self._layer_shell is not None

    def configure_layer_shell(
        self,
        position: str,
        *,
        width_percent: int = MAX_BAR_WIDTH_PERCENT,
        height: int = BAR_HEIGHT,
    ) -> bool:
        """Configure a true Wayland layer surface when the compositor supports it."""
        if self.backend_name() != "wayland":
            return False
        layer_shell = self._layer_shell or self._layer_shell_module()
        if layer_shell is None:
            LOGGER.warning(
                "The active Wayland compositor does not support the layer-shell protocol"
            )
            return False
        if position not in ("top", "bottom"):
            position = "bottom"
        display = Gdk.Display.get_default()
        if display is None:
            LOGGER.warning("Could not determine the output size for the Wayland dock")
            return False
        monitors = display.get_monitors()
        if not monitors.get_n_items():
            LOGGER.warning("Could not determine the output size for the Wayland dock")
            return False
        monitor = monitors.get_item(0)
        geometry = monitor.get_geometry()
        screen = (geometry.width, geometry.height)

        width_percent = max(
            MIN_BAR_WIDTH_PERCENT,
            min(int(width_percent), MAX_BAR_WIDTH_PERCENT),
        )
        height = max(MIN_BAR_HEIGHT, min(int(height), MAX_BAR_HEIGHT))
        requested_width = round(screen[0] * width_percent / 100)
        side_margin = max((screen[0] - requested_width) // 2, 0)

        initializing = self._layer_shell is None
        try:
            if initializing:
                layer_shell.init_for_window(self.window)
                self._layer_shell = layer_shell
            layer_shell.set_layer(self.window, layer_shell.Layer.TOP)
            layer_shell.set_anchor(self.window, layer_shell.Edge.LEFT, True)
            layer_shell.set_anchor(self.window, layer_shell.Edge.RIGHT, True)
            layer_shell.set_margin(
                self.window, layer_shell.Edge.LEFT, side_margin
            )
            layer_shell.set_margin(
                self.window, layer_shell.Edge.RIGHT, side_margin
            )
            edge = (
                layer_shell.Edge.TOP
                if position == "top"
                else layer_shell.Edge.BOTTOM
            )
            opposite = (
                layer_shell.Edge.BOTTOM
                if position == "top"
                else layer_shell.Edge.TOP
            )
            layer_shell.set_anchor(self.window, edge, True)
            layer_shell.set_anchor(self.window, opposite, False)
            layer_shell.set_exclusive_zone(self.window, height)
            if initializing:
                layer_shell.set_monitor(self.window, monitor)
        except (AttributeError, RuntimeError, TypeError, ValueError) as error:
            LOGGER.warning("Could not configure the Wayland layer dock: %s", error)
            return False
        return True

    @staticmethod
    def screen_size() -> tuple[int, int] | None:
        display = Gdk.Display.get_default()
        if display is None:
            return None
        monitors = display.get_monitors()
        if monitors.get_n_items() == 0:
            return None
        geometries = [
            monitors.get_item(index).get_geometry()
            for index in range(monitors.get_n_items())
        ]
        left = min(geometry.x for geometry in geometries)
        top = min(geometry.y for geometry in geometries)
        right = max(geometry.x + geometry.width for geometry in geometries)
        bottom = max(geometry.y + geometry.height for geometry in geometries)
        return right - left, bottom - top

    def configure_dock(
        self,
        position: str,
        *,
        width_percent: int = MAX_BAR_WIDTH_PERCENT,
        height: int = BAR_HEIGHT,
        minimum_width: int = 1,
    ) -> bool:
        """Center a dock at the selected edge and reserve only its occupied span."""
        try:
            gi.require_version("GdkX11", "4.0")
            from gi.repository import GdkX11
        except (ImportError, ValueError):
            LOGGER.warning("A reserved dock panel requires the X11 GTK backend")
            return False

        surface = self.window.get_surface()
        if not isinstance(surface, GdkX11.X11Surface):
            LOGGER.warning(
                "The Wayland compositor does not allow this app to reserve screen space"
            )
            return False
        if position not in ("top", "bottom"):
            position = "bottom"

        library_name = ctypes.util.find_library("X11")
        if not library_name:
            LOGGER.warning("libX11 was not found; cannot create a reserved dock")
            return False

        xlib = ctypes.CDLL(library_name)
        self._declare_xlib(xlib)
        xdisplay = xlib.XOpenDisplay(None)
        if not xdisplay:
            LOGGER.warning("Could not connect to the X server")
            return False

        try:
            screen = xlib.XDefaultScreen(xdisplay)
            root = xlib.XDefaultRootWindow(xdisplay)
            screen_width = xlib.XDisplayWidth(xdisplay, screen)
            screen_height = xlib.XDisplayHeight(xdisplay, screen)
            width_percent = max(
                MIN_BAR_WIDTH_PERCENT,
                min(int(width_percent), MAX_BAR_WIDTH_PERCENT),
            )
            height = max(MIN_BAR_HEIGHT, min(int(height), MAX_BAR_HEIGHT))
            height = min(height, max(screen_height, 1))
            width = max(1, round(screen_width * width_percent / 100))
            width = min(screen_width, max(width, min(int(minimum_width), screen_width)))
            x = max((screen_width - width) // 2, 0)
            # Refresh EWMH work-area reservations on every placement. GNOME's
            # panel may appear or move after this dock has already started.
            # Exclude our own previous strut so it is not counted twice.
            work_area = self._work_area(xlib, xdisplay, root)
            if work_area:
                _work_x, work_y, _work_width, work_height = work_area
                top_reserved = max(work_y, 0)
                bottom_reserved = max(
                    screen_height - (work_y + work_height), 0
                )
                if self._last_configured_position == "top":
                    top_reserved = max(0, top_reserved - self._last_configured_height)
                elif self._last_configured_position == "bottom":
                    bottom_reserved = max(0, bottom_reserved - self._last_configured_height)
                self._base_edges = (top_reserved, bottom_reserved)
            elif self._base_edges is None:
                self._base_edges = (0, 0)
            top_reserved, bottom_reserved = self._base_edges

            if position == "top":
                y = top_reserved
                top_strut = top_reserved + height
                bottom_strut = 0
            else:
                y = max(screen_height - bottom_reserved - height, 0)
                top_strut = 0
                bottom_strut = bottom_reserved + height

            xid = surface.get_xid()
            self._set_wm_class(xlib, xdisplay, xid)
            if not self._configured:
                self._set_atom_property(
                    xlib,
                    xdisplay,
                    xid,
                    "_NET_WM_WINDOW_TYPE",
                    "_NET_WM_WINDOW_TYPE_DOCK",
                )
                self._set_atom_list_property(
                    xlib,
                    xdisplay,
                    xid,
                    "_NET_WM_STATE",
                    ("_NET_WM_STATE_ABOVE", "_NET_WM_STATE_STICKY"),
                )
            partial_strut = (
                0,
                0,
                top_strut,
                bottom_strut,
                0,
                0,
                0,
                0,
                x,
                min(x + width - 1, screen_width - 1),
                x,
                min(x + width - 1, screen_width - 1),
            )
            # A legacy strut reserves the entire edge. Keep it only when the bar
            # spans the full screen; partial-width docks use the partial property.
            self._set_cardinal_property(
                xlib,
                xdisplay,
                xid,
                "_NET_WM_STRUT_PARTIAL",
                partial_strut,
            )
            legacy_strut = (
                (0, 0, top_strut, bottom_strut)
                if x == 0 and width == screen_width
                else (0, 0, 0, 0)
            )
            self._set_cardinal_property(
                xlib, xdisplay, xid, "_NET_WM_STRUT", legacy_strut
            )
            xlib.XMoveResizeWindow(xdisplay, xid, x, y, width, height)
            xlib.XFlush(xdisplay)
            self._last_configured_position = position
            self._last_configured_height = height
            self._configured = True
        finally:
            xlib.XCloseDisplay(xdisplay)
        return True

    def center_window_on_parent_monitor(self, window: Gtk.Window) -> bool:
        """Center a GTK4 top-level on the monitor containing the main bar (X11)."""
        try:
            gi.require_version("GdkX11", "4.0")
            from gi.repository import GdkX11
        except (ImportError, ValueError):
            return False

        parent_surface = self.window.get_surface()
        surface = window.get_surface()
        if not isinstance(parent_surface, GdkX11.X11Surface) or not isinstance(
            surface, GdkX11.X11Surface
        ):
            return False

        display = Gdk.Display.get_default()
        if display is None:
            return False
        monitor = display.get_monitor_at_surface(parent_surface)
        if monitor is None:
            monitors = display.get_monitors()
            if monitors.get_n_items() > 0:
                monitor = monitors.get_item(0)
        if monitor is None:
            return False

        geometry = monitor.get_geometry()
        scale = monitor.get_scale_factor()
        width, height = window.get_width(), window.get_height()
        if width <= 0 or height <= 0:
            return False
        x, y = self.centered_position(
            geometry.x,
            geometry.y,
            geometry.width,
            geometry.height,
            width,
            height,
            scale,
        )

        library_name = ctypes.util.find_library("X11")
        if not library_name:
            return False
        xlib = ctypes.CDLL(library_name)
        self._declare_xlib(xlib)
        xdisplay = xlib.XOpenDisplay(None)
        if not xdisplay:
            return False
        try:
            xlib.XMoveWindow(xdisplay, surface.get_xid(), x, y)
            xlib.XFlush(xdisplay)
        finally:
            xlib.XCloseDisplay(xdisplay)
        return True

    def remove_minimize_maximize_controls(self, window: Gtk.Window) -> bool:
        """Ask X11 window managers to keep resize, move and close only."""
        try:
            gi.require_version("GdkX11", "4.0")
            from gi.repository import GdkX11
        except (ImportError, ValueError):
            return False

        surface = window.get_surface()
        if not isinstance(surface, GdkX11.X11Surface):
            return False
        library_name = ctypes.util.find_library("X11")
        if not library_name:
            return False

        xlib = ctypes.CDLL(library_name)
        self._declare_xlib(xlib)
        xdisplay = xlib.XOpenDisplay(None)
        if not xdisplay:
            return False
        try:
            hints_atom = xlib.XInternAtom(xdisplay, b"_MOTIF_WM_HINTS", 0)
            # MWM_HINTS_FUNCTIONS; MWM_FUNC_RESIZE | MWM_FUNC_MOVE |
            # MWM_FUNC_CLOSE. MINIMIZE and MAXIMIZE are intentionally absent.
            hints = (ctypes.c_ulong * 5)(1, (1 << 1) | (1 << 2) | (1 << 5), 0, 0, 0)
            xlib.XChangeProperty(
                xdisplay,
                surface.get_xid(),
                hints_atom,
                hints_atom,
                32,
                0,
                ctypes.cast(hints, ctypes.c_void_p),
                len(hints),
            )
            xlib.XFlush(xdisplay)
        finally:
            xlib.XCloseDisplay(xdisplay)
        return True

    @staticmethod
    def centered_position(
        monitor_x: int,
        monitor_y: int,
        monitor_width: int,
        monitor_height: int,
        window_width: int,
        window_height: int,
        scale: int = 1,
    ) -> tuple[int, int]:
        """Return a centered top-left position in X11 device pixels."""
        x = round((monitor_x + (monitor_width - window_width) / 2) * scale)
        y = round((monitor_y + (monitor_height - window_height) / 2) * scale)
        return x, y

    @staticmethod
    def _declare_xlib(xlib: ctypes.CDLL) -> None:
        xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        xlib.XOpenDisplay.restype = ctypes.c_void_p
        xlib.XDefaultScreen.argtypes = [ctypes.c_void_p]
        xlib.XDefaultScreen.restype = ctypes.c_int
        xlib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        xlib.XDefaultRootWindow.restype = ctypes.c_ulong
        xlib.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        xlib.XDisplayWidth.restype = ctypes.c_int
        xlib.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        xlib.XDisplayHeight.restype = ctypes.c_int
        xlib.XMoveResizeWindow.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
        ]
        xlib.XMoveResizeWindow.restype = ctypes.c_int
        xlib.XMoveWindow.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
        ]
        xlib.XMoveWindow.restype = ctypes.c_int
        xlib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        xlib.XInternAtom.restype = ctypes.c_ulong
        xlib.XChangeProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_int,
        ]
        xlib.XChangeProperty.restype = ctypes.c_int
        xlib.XGetWindowProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_long,
            ctypes.c_long,
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
        ]
        xlib.XGetWindowProperty.restype = ctypes.c_int
        xlib.XFree.argtypes = [ctypes.c_void_p]
        xlib.XSetClassHint.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_void_p,
        ]
        xlib.XSetClassHint.restype = ctypes.c_int
        xlib.XFlush.argtypes = [ctypes.c_void_p]
        xlib.XCloseDisplay.argtypes = [ctypes.c_void_p]

    @classmethod
    def _set_wm_class(
        cls, xlib: ctypes.CDLL, xdisplay: ctypes.c_void_p, xid: int
    ) -> None:
        class XClassHint(ctypes.Structure):
            _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]

        class_hint = XClassHint(b"kairos-bar-synapse", b"KairosBarSynapse")
        xlib.XSetClassHint(xdisplay, xid, ctypes.byref(class_hint))

    @classmethod
    def _set_atom_property(
        cls,
        xlib: ctypes.CDLL,
        xdisplay: ctypes.c_void_p,
        xid: int,
        property_name: str,
        atom_name: str,
    ) -> None:
        property_atom = xlib.XInternAtom(xdisplay, property_name.encode(), 0)
        atom_type = xlib.XInternAtom(xdisplay, b"ATOM", 0)
        value = ctypes.c_ulong(xlib.XInternAtom(xdisplay, atom_name.encode(), 0))
        xlib.XChangeProperty(
            xdisplay,
            xid,
            property_atom,
            atom_type,
            32,
            0,
            ctypes.byref(value),
            1,
        )

    @classmethod
    def _set_atom_list_property(
        cls,
        xlib: ctypes.CDLL,
        xdisplay: ctypes.c_void_p,
        xid: int,
        property_name: str,
        atom_names: tuple[str, ...],
    ) -> None:
        property_atom = xlib.XInternAtom(xdisplay, property_name.encode(), 0)
        atom_type = xlib.XInternAtom(xdisplay, b"ATOM", 0)
        values = (ctypes.c_ulong * len(atom_names))(
            *(xlib.XInternAtom(xdisplay, name.encode(), 0) for name in atom_names)
        )
        xlib.XChangeProperty(
            xdisplay,
            xid,
            property_atom,
            atom_type,
            32,
            0,
            ctypes.cast(values, ctypes.c_void_p),
            len(atom_names),
        )

    @classmethod
    def _set_cardinal_property(
        cls,
        xlib: ctypes.CDLL,
        xdisplay: ctypes.c_void_p,
        xid: int,
        property_name: str,
        values: tuple[int, ...],
    ) -> None:
        property_atom = xlib.XInternAtom(xdisplay, property_name.encode(), 0)
        cardinal_type = xlib.XInternAtom(xdisplay, b"CARDINAL", 0)
        data = (ctypes.c_ulong * len(values))(*values)
        xlib.XChangeProperty(
            xdisplay,
            xid,
            property_atom,
            cardinal_type,
            32,
            0,
            ctypes.cast(data, ctypes.c_void_p),
            len(values),
        )

    @classmethod
    def _work_area(
        cls,
        xlib: ctypes.CDLL,
        xdisplay: ctypes.c_void_p,
        root: int,
    ) -> tuple[int, int, int, int] | None:
        cardinal = xlib.XInternAtom(xdisplay, b"CARDINAL", 0)
        current_desktop = cls._get_cardinals(
            xlib, xdisplay, root, "_NET_CURRENT_DESKTOP", cardinal, 1
        )
        desktop = current_desktop[0] if current_desktop else 0
        values = cls._get_cardinals(
            xlib,
            xdisplay,
            root,
            "_NET_WORKAREA",
            cardinal,
            (desktop + 1) * 4,
        )
        offset = desktop * 4
        if len(values) < offset + 4:
            return None
        return tuple(values[offset : offset + 4])

    @classmethod
    def _get_cardinals(
        cls,
        xlib: ctypes.CDLL,
        xdisplay: ctypes.c_void_p,
        root: int,
        property_name: str,
        cardinal_type: int,
        length: int,
    ) -> list[int]:
        property_atom = xlib.XInternAtom(xdisplay, property_name.encode(), 0)
        actual_type = ctypes.c_ulong()
        actual_format = ctypes.c_int()
        item_count = ctypes.c_ulong()
        bytes_after = ctypes.c_ulong()
        data = ctypes.POINTER(ctypes.c_ulong)()
        status = xlib.XGetWindowProperty(
            xdisplay,
            root,
            property_atom,
            0,
            length,
            0,
            cardinal_type,
            ctypes.byref(actual_type),
            ctypes.byref(actual_format),
            ctypes.byref(item_count),
            ctypes.byref(bytes_after),
            ctypes.byref(data),
        )
        if status != 0 or actual_format.value != 32 or not data:
            if data:
                xlib.XFree(data)
            return []
        try:
            return [int(data[index]) & 0xFFFFFFFF for index in range(item_count.value)]
        finally:
            xlib.XFree(data)
