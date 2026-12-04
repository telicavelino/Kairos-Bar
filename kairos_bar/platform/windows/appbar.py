"""Win32 AppBar registration and edge reservation for the Windows dock.

The module keeps Win32 calls behind an injectable API boundary so geometry and
lifecycle can be tested on non-Windows development hosts.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
from dataclasses import dataclass
from typing import Callable


ABM_NEW = 0x00000000
ABM_REMOVE = 0x00000001
ABM_QUERYPOS = 0x00000002
ABM_SETPOS = 0x00000003
ABM_WINDOWPOSCHANGED = 0x00000009
ABE_LEFT = 0
ABE_TOP = 1
ABE_RIGHT = 2
ABE_BOTTOM = 3


@dataclass(frozen=True, slots=True)
class ScreenRect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)


@dataclass(frozen=True, slots=True)
class AppBarPlacement:
    edge: int
    rect: ScreenRect


def calculate_appbar_rect(
    screen: ScreenRect, *, edge: str, thickness: int
) -> AppBarPlacement:
    """Return a clamped full-width/full-height rectangle at the requested edge."""
    thickness = max(1, int(thickness))
    if edge == "top":
        return AppBarPlacement(ABE_TOP, ScreenRect(
            screen.left, screen.top, screen.right,
            min(screen.bottom, screen.top + thickness),
        ))
    if edge == "bottom":
        return AppBarPlacement(ABE_BOTTOM, ScreenRect(
            screen.left, max(screen.top, screen.bottom - thickness),
            screen.right, screen.bottom,
        ))
    raise ValueError("Windows Kairos Bar supports the top or bottom screen edge")


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class _APPBARDATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uCallbackMessage", wintypes.UINT),
        ("uEdge", wintypes.UINT),
        ("rc", _RECT),
        ("lParam", wintypes.LPARAM),
    ]


class Win32AppBar:
    """Own the shell reservation for one top/bottom dock window."""

    CALLBACK_MESSAGE = 0x8000 + 73

    def __init__(
        self,
        hwnd: int,
        *,
        shell_message: Callable[[int, _APPBARDATA], int] | None = None,
        platform_name: str | None = None,
    ) -> None:
        self.hwnd = int(hwnd)
        self._platform_name = sys.platform if platform_name is None else platform_name
        self._shell_message = shell_message
        self._registered = False

    @property
    def registered(self) -> bool:
        return self._registered

    def _message(self, message: int, data: _APPBARDATA) -> int:
        if self._shell_message is not None:
            return int(self._shell_message(message, data))
        if self._platform_name != "win32":
            raise OSError("Win32 AppBar is available only on Windows")
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        function = shell.SHAppBarMessage
        function.argtypes = (wintypes.DWORD, ctypes.POINTER(_APPBARDATA))
        function.restype = ctypes.c_size_t
        return int(function(message, ctypes.byref(data)))

    def _data(self, placement: AppBarPlacement | None = None) -> _APPBARDATA:
        data = _APPBARDATA()
        data.cbSize = ctypes.sizeof(_APPBARDATA)
        data.hWnd = wintypes.HWND(self.hwnd)
        data.uCallbackMessage = self.CALLBACK_MESSAGE
        if placement is not None:
            data.uEdge = placement.edge
            rect = placement.rect
            data.rc = _RECT(rect.left, rect.top, rect.right, rect.bottom)
        return data

    def register(self) -> bool:
        if self._registered:
            return True
        if self._platform_name != "win32" and self._shell_message is None:
            return False
        self._registered = bool(self._message(ABM_NEW, self._data()))
        return self._registered

    def position(self, screen: ScreenRect, *, edge: str, thickness: int) -> ScreenRect:
        if not self._registered and not self.register():
            raise RuntimeError("The Windows shell refused to register the Kairos AppBar")
        placement = calculate_appbar_rect(screen, edge=edge, thickness=thickness)
        data = self._data(placement)
        self._message(ABM_QUERYPOS, data)

        # Windows may adjust the requested rectangle to avoid existing AppBars.
        rect = data.rc
        if placement.edge in (ABE_TOP, ABE_BOTTOM):
            rect.left = screen.left
            rect.right = screen.right
            if placement.edge == ABE_TOP:
                rect.bottom = min(screen.bottom, rect.top + max(1, thickness))
            else:
                rect.top = max(screen.top, rect.bottom - max(1, thickness))
        self._message(ABM_SETPOS, data)
        self._message(ABM_WINDOWPOSCHANGED, data)
        return ScreenRect(rect.left, rect.top, rect.right, rect.bottom)

    def unregister(self) -> None:
        if not self._registered:
            return
        try:
            self._message(ABM_REMOVE, self._data())
        finally:
            self._registered = False
