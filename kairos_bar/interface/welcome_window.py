"""Native GTK4 window hosting the approved Kairos Welcome onboarding experience."""

from __future__ import annotations

import logging
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, Gtk

LOGGER = logging.getLogger(__name__)

_ACTIVE_WELCOME_WINDOW: Gtk.Window | None = None


def welcome_asset_path() -> Path:
    return Path(__file__).resolve().parent.parent / "assets" / "welcome" / "index.html"


def show_welcome_window(application, settings, *, force: bool = False) -> Gtk.Window | None:
    """Open the Kairos Welcome window on first run or when explicitly requested."""
    global _ACTIVE_WELCOME_WINDOW
    if not force and bool(settings.get("welcome_completed", False)):
        return None
    if _ACTIVE_WELCOME_WINDOW is not None:
        _ACTIVE_WELCOME_WINDOW.present()
        return _ACTIVE_WELCOME_WINDOW

    html_path = welcome_asset_path()
    if not html_path.is_file():
        LOGGER.warning("Kairos Welcome asset not found at %s", html_path)
        return None

    win = Gtk.Window(title="Kairos Bar — Bem-vindo")
    if application is not None:
        win.set_application(application)
    win.set_default_size(820, 560)
    win.set_resizable(False)
    win.set_decorated(False)
    win.add_css_class("kairos-welcome-gtk-window")

    css = Gtk.CssProvider()
    css.load_from_string(
        "window.kairos-welcome-gtk-window, window.kairos-welcome-gtk-window.background {"
        "  background-color: transparent; background-image: none; border: none; box-shadow: none;"
        "}"
    )
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(
            display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 3
        )

    def _mark_complete_and_close(*_args) -> None:
        settings.set("welcome_completed", True)
        if win.get_visible():
            win.close()

    def _on_destroy(_w) -> None:
        global _ACTIVE_WELCOME_WINDOW
        settings.set("welcome_completed", True)
        if _ACTIVE_WELCOME_WINDOW is win:
            _ACTIVE_WELCOME_WINDOW = None

    win.connect("destroy", _on_destroy)

    try:
        gi.require_version("WebKit", "6.0")
        from gi.repository import WebKit

        ucm = WebKit.UserContentManager()
        ucm.register_script_message_handler("kairosWelcome")

        def _on_js_msg(_ucm, js_result) -> None:
            try:
                msg = js_result.to_string()
            except Exception:
                msg = ""
            if msg == "complete":
                settings.set("welcome_completed", True)
            elif msg.startswith("download:"):
                uri = msg.partition(":")[2]
                allowed_downloads = {
                    "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/gnome-shell-extension/releases/kairos-blur@kairos-bar.shell-extension.zip",
                    "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/gnome-shell-extension/releases/kairos-blur-synapse@kairos-bar.shell-extension.zip",
                    "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/gnome-shell-extension/releases/kairos-fullscreen@kairos-bar.shell-extension.zip",
                    "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/browser-extension/releases/0.2.0/kairos-bar-browser-context-chromium-v0.2.0.zip",
                    "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/browser-extension/releases/0.2.0/kairos-bar-browser-context-firefox-v0.2.0.zip",
                }
                if uri in allowed_downloads:
                    try:
                        Gio.AppInfo.launch_default_for_uri(uri, None)
                    except Exception:
                        LOGGER.exception("Could not open Kairos extension download: %s", uri)
            elif msg.startswith("mode:"):
                mode = msg.partition(":")[2]
                mode_settings = {
                    "performance": {"blur_my_shell_enabled": False, "kai_cold_mode": False},
                    "practical": {"blur_my_shell_enabled": True, "kai_cold_mode": False},
                    "potato": {"blur_my_shell_enabled": False, "kai_cold_mode": True},
                }
                if mode not in mode_settings:
                    return
                window = getattr(application, "_window", None)
                previous = {
                    "kairos_mode": settings.get("kairos_mode", "practical"),
                    "blur_my_shell_enabled": settings.get("blur_my_shell_enabled", True),
                    "kai_cold_mode": settings.get("kai_cold_mode", False),
                }
                target = mode_settings[mode]
                try:
                    settings.set("kairos_mode", mode)
                    settings.set("blur_my_shell_enabled", target["blur_my_shell_enabled"])
                    if window is not None and hasattr(window, "kai"):
                        window.kai.set_cold_mode(target["kai_cold_mode"])
                    settings.set("kai_cold_mode", target["kai_cold_mode"])
                    if window is not None:
                        window._sync_blur_my_shell_controls()
                        window._apply_theme(window.theme_manager.theme, persist=False)
                except Exception:
                    LOGGER.exception("Could not apply Kairos Welcome mode %s", mode)
                    if window is not None and hasattr(window, "kai"):
                        try:
                            window.kai.set_cold_mode(bool(previous["kai_cold_mode"]))
                        except Exception:
                            LOGGER.exception("Could not restore Kai state after mode failure")
                    for key, value in previous.items():
                        settings.set(key, value)
            elif msg == "close":
                _mark_complete_and_close()

        ucm.connect("script-message-received::kairosWelcome", _on_js_msg)
        webview = WebKit.WebView(user_content_manager=ucm)
        rgba = Gdk.RGBA()
        rgba.parse("rgba(0,0,0,0)")
        webview.set_background_color(rgba)
        cold_enabled = bool(settings.get("kai_cold_mode", False))
        blur_enabled = bool(settings.get("blur_my_shell_enabled", True))
        if cold_enabled and not blur_enabled:
            current_mode = "potato"
        elif not blur_enabled:
            current_mode = "performance"
        else:
            current_mode = "practical"
        webview.load_uri(f"{html_path.as_uri()}?embedded=1&mode={current_mode}")
        win.set_child(webview)
    except Exception as error:
        LOGGER.debug("WebKit 6.0 unavailable for Kairos Welcome, using native fallback: %s", error)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(28)
        box.set_margin_bottom(28)
        box.set_margin_start(28)
        box.set_margin_end(28)
        title = Gtk.Label(label="Bem-vindo à Kairos Bar")
        title.add_css_class("popover-heading")
        desc = Gtk.Label(label="A tua barra está pronta. Podes explorar o Kai e todos os módulos diretamente na barra.")
        desc.set_wrap(True)
        close_btn = Gtk.Button(label="Concluir")
        close_btn.connect("clicked", _mark_complete_and_close)
        box.append(title)
        box.append(desc)
        downloads_title = Gtk.Label(label="Extensões disponíveis")
        downloads_title.add_css_class("popover-heading")
        box.append(downloads_title)
        downloads = (
            ("Kairos Blur", "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/gnome-shell-extension/releases/kairos-blur@kairos-bar.shell-extension.zip"),
            ("Kairos Blur — Synapse", "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/gnome-shell-extension/releases/kairos-blur-synapse@kairos-bar.shell-extension.zip"),
            ("Kairos Fullscreen Bridge", "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/gnome-shell-extension/releases/kairos-fullscreen@kairos-bar.shell-extension.zip"),
            ("Browser Context — Chromium", "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/browser-extension/releases/0.2.0/kairos-bar-browser-context-chromium-v0.2.0.zip"),
            ("Browser Context — Firefox / Zen", "https://raw.githubusercontent.com/telicavelino/Kairos-Bar/main/browser-extension/releases/0.2.0/kairos-bar-browser-context-firefox-v0.2.0.zip"),
        )
        for label, uri in downloads:
            box.append(Gtk.LinkButton.new_with_label(uri, f"Descarregar {label}"))
        box.append(close_btn)
        win.set_child(box)

    _ACTIVE_WELCOME_WINDOW = win
    win.present()
    return win
