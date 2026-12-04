"""Kairos-Bar desktop productivity application."""

import ctypes
import ctypes.util
import logging
import os
import sys

LOGGER = logging.getLogger(__name__)


def _select_gnome_xwayland_for_dock() -> None:
    """Use Mutter's XWayland/EWMH path where native GNOME Wayland has no dock API.

    This runs from the package initializer, before importing GTK/GDK. Mutter
    remains the compositor; the app only selects its existing XWayland server
    so the X11 dock hints in WindowManager can be used.
    """
    if os.environ.get("GDK_BACKEND"):
        return

    session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
    desktops = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    has_wayland = bool(os.environ.get("WAYLAND_DISPLAY"))
    has_xwayland = bool(os.environ.get("DISPLAY"))
    is_gnome = "gnome" in desktops

    if session_type == "wayland" and has_wayland and has_xwayland and is_gnome:
        os.environ["GDK_BACKEND"] = "x11"
        LOGGER.info(
            "GNOME Wayland detected; using the existing XWayland display "
            "for the EWMH dock backend"
        )


if sys.platform == "linux":
    _select_gnome_xwayland_for_dock()

    # GTK4 Layer Shell must be loaded before GTK/GDK on Wayland when present.
    # Keep this Linux-only so importing interface-independent core modules from
    # the Windows Qt proof cannot trigger native Linux display integration.
    _layer_shell_library = ctypes.util.find_library("gtk4-layer-shell")
    if _layer_shell_library:
        try:
            ctypes.CDLL(_layer_shell_library)
        except OSError:
            pass

__version__ = "0.1.7a1"
