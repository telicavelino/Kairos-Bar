"""Profile definitions and optional X11 context hints for Kairos Flow."""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


DEFAULT_PROFILES = [
    {"name": "Developer Mode", "modules": ["color_picker", "clipboard", "launcher", "timer", "media", "tools", "kairos_flow"]},
    {"name": "Study Mode", "modules": ["timer", "reminders", "holy_touch", "bible", "tools", "kairos_flow"]},
    {"name": "Creative Mode", "modules": ["color_picker", "media", "clipboard", "tools", "kairos_flow"]},
    {"name": "Gaming Mode", "modules": ["media", "timer", "launcher", "kairos_flow"]},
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
        valid.append({"name": str(item["name"]).strip(), "modules": module_list})
    return valid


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
