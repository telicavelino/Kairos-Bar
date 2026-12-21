"""Profile definitions and optional X11 context hints for Kairos Flow."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


DEFAULT_PROFILES = [
    {"name": "Developer Mode", "modules": ["color_picker", "clipboard", "launcher", "timer", "media", "tools", "kairos_flow", "bible", "notes"], "kai_behavior": "default"},
    {"name": "Study Mode", "modules": ["timer", "reminders", "holy_touch", "bible", "notes", "tools", "kairos_flow"], "kai_behavior": "default"},
    {"name": "Creative Mode", "modules": ["color_picker", "media", "clipboard", "tools", "kairos_flow", "bible", "notes", "timer"], "kai_behavior": "default"},
    {"name": "Gaming Mode", "modules": ["media", "timer", "launcher", "kairos_flow", "bible", "notes"], "kai_behavior": "default"},
]

CONTEXT_MATCHES = {
    "Developer Mode": ("code", "codium", "pycharm", "idea", "terminal", "konsole", "gnome-terminal"),
    "Study Mode": ("obsidian", "zotero", "libreoffice", "writer", "evince", "okular"),
    "Creative Mode": ("gimp", "krita", "blender", "inkscape", "darktable"),
    "Gaming Mode": ("steam", "lutris", "heroic", "gamescope"),
}


def get_profiles(settings) -> list[dict]:
    stored = settings.get("flow_profiles", [])
    profiles = stored if isinstance(stored, list) and stored else DEFAULT_PROFILES
    valid = []
    for item in profiles:
        if not isinstance(item, dict) or not str(item.get("name", "")).strip():
            continue
        modules = item.get("modules", [])
        if not isinstance(modules, list):
            modules = []
        module_list = list(dict.fromkeys(modules))
        if "kairos_flow" not in module_list:
            module_list.append("kairos_flow")
        behavior = str(item.get("kai_behavior", "default"))
        if behavior not in {"default", "discreet", "interactive", "cold"}:
            behavior = "default"
        valid.append({
            "name": str(item["name"]).strip(),
            "modules": module_list,
            "kai_behavior": behavior,
        })
    return valid


def _window_covers_screen(extents, screen_size) -> bool:
    """Return whether an accessible top-level window covers the full display."""
    try:
        x, y, width, height = (int(value) for value in extents)
        screen_width, screen_height = (int(value) for value in screen_size)
    except (TypeError, ValueError):
        return False
    return (
        screen_width > 0
        and screen_height > 0
        and x <= 1
        and y <= 1
        and width >= screen_width - 2
        and height >= screen_height - 2
    )


def _any_focused_window_covers_screen(candidates, screen_size) -> bool:
    """Check every focused top-level window; focus trees can expose duplicates."""
    return any(
        focused and _window_covers_screen(extents, screen_size)
        for focused, extents in candidates
    )


def _atspi_has_state(states, state_id: int) -> bool:
    """Decode AT-SPI's two-word state bitset using the enum's numeric ID."""
    try:
        word_index, bit_index = divmod(int(state_id), 32)
        return len(states) > word_index and bool(
            int(states[word_index]) & (1 << bit_index)
        )
    except (TypeError, ValueError, IndexError):
        return False


def _any_visible_window_covers_screen(candidates, screen_size) -> bool:
    """A visible app window covering the display is fullscreen, even if
    GNOME exposes focus only on its shell panel through AT-SPI.
    Candidates contain (states, extents) from top-level app windows.
    """
    return any(
        _atspi_has_state(states, 25)  # SHOWING
        and _atspi_has_state(states, 30)  # VISIBLE
        and _window_covers_screen(extents, screen_size)
        for states, extents in candidates
    )


_AT_SPI_CONNECTION = None


def active_wayland_fullscreen() -> bool | None:
    """Detect a visible fullscreen app window through GNOME's AT-SPI tree.

    GNOME may expose FOCUSED on its shell panel instead of the foreground app.
    Therefore fullscreen detection must use visible top-level app-window bounds,
    not a focused descendant. Shell and desktop surfaces are excluded.
    The AT-SPI connection is kept alive: dbus-python's close() can block while
    joining its reader thread, which would permanently stall fullscreen polling.
    """
    global _AT_SPI_CONNECTION
    try:
        import dbus

        threads_init = getattr(dbus, "threads_init", None)
        if callable(threads_init):
            threads_init()
        session_bus = dbus.SessionBus()

        # GNOME Shell can inspect native Wayland windows even when the
        # application (notably Zen) does not expose an AT-SPI window.
        try:
            shell_bridge = session_bus.get_object(
                "org.gnome.Shell", "/org/kairos/KairosShell", introspect=False
            )
            bridge = dbus.Interface(shell_bridge, "org.kairos.KairosShell")
            return bool(bridge.IsActiveWindowFullscreen(timeout=0.8))
        except Exception:
            # The bridge is optional; keep AT-SPI as the fallback for systems
            # where the Kairos Shell extension has not been enabled.
            pass

        a11y_object = session_bus.get_object("org.a11y.Bus", "/org/a11y/bus", introspect=False)
        address = str(dbus.Interface(a11y_object, "org.a11y.Bus").GetAddress(timeout=1.5))
        if _AT_SPI_CONNECTION is None:
            _AT_SPI_CONNECTION = dbus.bus.BusConnection(address)
        accessibility_bus = _AT_SPI_CONNECTION
        try:
            registry = accessibility_bus.get_object(
                "org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root",
                introspect=False,
            )
            root = dbus.Interface(registry, "org.a11y.atspi.Accessible")
            shell = session_bus.get_object(
                "org.gnome.Shell", "/org/gnome/Shell/Introspect", introspect=False
            )
            screen_size = dbus.Interface(
                shell, "org.freedesktop.DBus.Properties"
            ).Get("org.gnome.Shell.Introspect", "ScreenSize", timeout=1.5)
            screen_size = tuple(int(value) for value in screen_size)

            # AT-SPI services can stop responding (or deny access) under Wayland.
            # Bound every remote call so one stale app cannot freeze fullscreen
            # polling forever and leave _FULLSCREEN_PENDING latched.
            visible_windows = []
            app_refs = root.GetChildren(timeout=1.5)
            for app_ref in app_refs:
                app_name, app_path = app_ref
                try:
                    app_obj = accessibility_bus.get_object(app_name, app_path, introspect=False)
                    app = dbus.Interface(app_obj, "org.a11y.atspi.Accessible")
                    app_title = str(dbus.Interface(
                        app_obj, "org.freedesktop.DBus.Properties"
                    ).Get("org.a11y.atspi.Accessible", "Name", timeout=1.0)).casefold()
                    if app_title in {"gnome-shell", "gjs"}:
                        continue
                    for window_ref in app.GetChildren(timeout=1.0):
                        try:
                            win_bus, win_path = window_ref
                            win_obj = accessibility_bus.get_object(win_bus, win_path, introspect=False)
                            accessible = dbus.Interface(
                                win_obj, "org.a11y.atspi.Accessible"
                            )
                            states = accessible.GetState(timeout=1.0)
                            extents = dbus.Interface(
                                win_obj, "org.a11y.atspi.Component"
                            ).GetExtents(dbus.UInt32(0), timeout=1.0)  # AT-SPI_COORD_TYPE_SCREEN
                            visible_windows.append((states, extents))
                        except Exception:
                            continue
                except Exception:
                    continue
            return _any_visible_window_covers_screen(
                visible_windows, screen_size
            )
        finally:
            # Keep the shared AT-SPI connection open for the next poll.
            pass
    except Exception:
        return None


def active_x11_fullscreen() -> bool | None:
    """Return whether the foreground window is fullscreen on X11 or Wayland."""
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return active_wayland_fullscreen()
    if not shutil.which("xprop"):
        return None
    try:
        active = subprocess.run(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
            check=True, capture_output=True, text=True, timeout=1,
        ).stdout
        match = re.search(r"0x[0-9a-fA-F]+", active)
        if not match or match.group(0) == "0x0":
            return False
        state = subprocess.run(
            ["xprop", "-id", match.group(0), "_NET_WM_STATE"],
            check=True, capture_output=True, text=True, timeout=1,
        ).stdout
        return "_NET_WM_STATE_FULLSCREEN" in state
    except (OSError, subprocess.SubprocessError):
        return None


_FULLSCREEN_PENDING = False


def check_fullscreen_state(kai) -> None:
    """Poll fullscreen state asynchronously and deliver it on the GTK thread."""
    global _FULLSCREEN_PENDING
    with _CONTEXT_LOCK:
        if _FULLSCREEN_PENDING:
            return
        _FULLSCREEN_PENDING = True
    future = _CONTEXT_POOL.submit(active_x11_fullscreen)

    def completed(result):
        try:
            fullscreen = result.result()
        except Exception:
            fullscreen = None

        def apply_result():
            global _FULLSCREEN_PENDING
            with _CONTEXT_LOCK:
                _FULLSCREEN_PENDING = False
            if fullscreen is not None:
                kai.set_sleep_condition("fullscreen", fullscreen, wake_delay=180)
            return GLib.SOURCE_REMOVE

        GLib.idle_add(apply_result)

    future.add_done_callback(completed)


def active_x11_profile() -> str | None:
    """Return a suggested profile from the foreground X11 window, if available."""
    if not shutil.which("xprop"):
        return None
    try:
        active = subprocess.run(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
            check=True, capture_output=True, text=True, timeout=1,
        ).stdout
        match = re.search(r"0x[0-9a-fA-F]+", active)
        if not match or match.group(0) == "0x0":
            return None
        properties = subprocess.run(
            ["xprop", "-id", match.group(0), "WM_CLASS"],
            check=True, capture_output=True, text=True, timeout=1,
        ).stdout.casefold()
    except (OSError, subprocess.SubprocessError):
        return None
    classes = re.findall(r'"([^"\n]+)"', properties.casefold())
    identifiers = {token for value in classes for token in re.split(r"[^a-z0-9]+", value) if token}
    for profile, terms in CONTEXT_MATCHES.items():
        if any(term.casefold() in identifiers for term in terms):
            return profile
    return None


_CONTEXT_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kairos-flow-context")
_CONTEXT_LOCK = threading.Lock()
_CONTEXT_PENDING = False


def _apply_context_suggestion(settings, application, suggested):
    if not settings.get("flow_context_suggestions", False):
        return
    if not suggested:
        if settings.get("flow_last_suggested", ""):
            settings.set("flow_last_suggested", "")
        return
    if suggested == settings.get("active_flow_profile", ""):
        return
    if suggested == settings.get("flow_last_suggested", ""):
        return
    if not any(profile["name"] == suggested for profile in get_profiles(settings)):
        return
    notification = Gio.Notification.new("Sugestão do Kairos Flow")
    notification.set_body(f"A aplicação ativa combina com {suggested}.")
    notification.add_button_with_target(
        f"Mudar para {suggested}",
        "app.switch-flow-profile",
        GLib.Variant("s", suggested),
    )
    application.send_notification("kairos-flow-context", notification)
    settings.set("flow_last_suggested", suggested)


def check_context_suggestion(settings, application):
    """Check foreground app context asynchronously, without blocking GTK."""
    global _CONTEXT_PENDING
    if not settings.get("flow_context_suggestions", False):
        return GLib.SOURCE_CONTINUE
    with _CONTEXT_LOCK:
        if _CONTEXT_PENDING:
            return GLib.SOURCE_CONTINUE
        _CONTEXT_PENDING = True
    future = _CONTEXT_POOL.submit(active_x11_profile)

    def completed(result):
        try:
            suggested = result.result()
        except Exception:
            suggested = None

        def apply_result():
            global _CONTEXT_PENDING
            with _CONTEXT_LOCK:
                _CONTEXT_PENDING = False
            _apply_context_suggestion(settings, application, suggested)
            return GLib.SOURCE_REMOVE

        GLib.idle_add(apply_result)

    future.add_done_callback(completed)
    return GLib.SOURCE_CONTINUE
