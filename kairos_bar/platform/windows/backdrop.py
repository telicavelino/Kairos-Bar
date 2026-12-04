"""Documented DWM system-backdrop adapter for Windows 11 Acrylic.

``DWMSBT_TRANSIENTWINDOW`` maps to Desktop Acrylic on Windows 11 build 22621+
and ``DWMSBT_NONE`` requests the native opaque backdrop. DWM does not expose a
blur-radius control through this API; tint opacity belongs to the window's
renderer and remains a separate preference.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Callable

from kairos_bar.core.backdrop import (
    BackdropMode,
    BackdropPreferences,
    BackdropResolution,
    resolve_backdrop,
)


DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMSBT_NONE = 1
DWMSBT_TRANSIENTWINDOW = 3
MINIMUM_ACRYLIC_BUILD = 22621


def _windows_build() -> int | None:
    if sys.platform != "win32":
        return None
    try:
        return int(sys.getwindowsversion().build)
    except (AttributeError, OSError):
        return None


def _dwm_set_window_attribute(hwnd: int, attribute: int, value: int) -> bool:
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        function = dwmapi.DwmSetWindowAttribute
        function.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint)
        function.restype = ctypes.c_long
        native_value = ctypes.c_int(value)
        result = function(
            ctypes.c_void_p(hwnd),
            attribute,
            ctypes.byref(native_value),
            ctypes.sizeof(native_value),
        )
        return result == 0
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def apply_system_backdrop(
    hwnd: int,
    preferences: BackdropPreferences,
    *,
    build_number: int | None = None,
    platform_name: str | None = None,
    setter: Callable[[int, int, int], bool] | None = None,
) -> BackdropResolution:
    """Apply DWM Acrylic when supported; otherwise report an opaque fallback.

    ``setter`` and platform/build overrides exist for deterministic contract
    tests. The application must paint an opaque surface when ``effective`` is
    ``OPAQUE``; this adapter never fakes blur with transparency.
    """
    platform_name = sys.platform if platform_name is None else platform_name
    if build_number is None and platform_name == "win32":
        build_number = _windows_build()
    supported = (
        platform_name == "win32"
        and build_number is not None
        and build_number >= MINIMUM_ACRYLIC_BUILD
    )

    if preferences.requested_mode is BackdropMode.OPAQUE:
        if supported:
            native_setter = setter or _dwm_set_window_attribute
            if not native_setter(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_NONE):
                return BackdropResolution(
                    BackdropMode.OPAQUE,
                    BackdropMode.OPAQUE,
                    "native-opaque-request-failed; paint-opaque-client-surface",
                )
        return resolve_backdrop(preferences, acrylic_supported=supported)

    if not supported:
        return resolve_backdrop(preferences, acrylic_supported=False)
    native_setter = setter or _dwm_set_window_attribute
    succeeded = native_setter(
        hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_TRANSIENTWINDOW
    )
    return resolve_backdrop(
        preferences,
        acrylic_supported=True,
        native_call_succeeded=succeeded,
    )
