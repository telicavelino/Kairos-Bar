"""GTK popovers for the first tools phase."""

from __future__ import annotations

import colorsys
import hashlib
import math
import os
import time
import urllib.request
import urllib.parse
import socket
import ipaddress
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

from kairos_bar.core.mpris import MprisPlayer
from kairos_bar.core.timer import format_duration
from kairos_bar.core.xdg_paths import app_cache_path
from kairos_bar.interface.popover_state import track_popover_anchor_state


def _icon_button(icon_name: str, label: str, size: int = 18) -> tuple[Gtk.Button, Gtk.Image]:
    button = Gtk.Button()
    image = Gtk.Image.new_from_icon_name(icon_name)
    image.set_pixel_size(size)
    image.add_css_class("module-icon")
    button.set_child(image)
    button.set_tooltip_text(label)
    button.update_property([Gtk.AccessibleProperty.LABEL], [label])
    button.add_css_class("icon-control-button")
    return button, image


def make_module_popover(
    button: Gtk.Button,
    module: str,
    title: str,
    settings,
    timer_service,
    clipboard_history,
    media_player,
    *,
    bar_height: int = 56,
    bar_position: str = "bottom",
    on_color_selected=None,
    on_profile_selected=None,
    on_bible_read=None,
    notes_store=None,
    theme_mode: str = "dark",
    on_notes_controller=None,
) -> Gtk.Popover:
    current = getattr(button, "_kairos_module_popover", None)
    if current is not None:
        if current.get_visible():
            current.popdown()
            return current
        if module == "clipboard":
            current.popup()
            return current
    popover = Gtk.Popover()
    popover.set_autohide(True)
    popover.set_position(
        Gtk.PositionType.BOTTOM
        if bar_position == "top"
        else Gtk.PositionType.TOP
    )
    popover.add_css_class("module-popover")
    if module == "clipboard":
        popover.add_css_class("clipboard-popover")
    elif module == "bible":
        popover.add_css_class("bible-popover")
    elif module == "notes":
        popover.add_css_class("notes-popover")
    cleanup = None
    if module == "color_picker":
        content = _build_color_picker(settings, on_color_selected)
    elif module == "timer":
        content, cleanup = _build_timer(timer_service, bar_height)
    elif module == "clipboard":
        content, cleanup = _build_clipboard(clipboard_history)
    elif module == "kairos_flow":
        from kairos_bar.interface.phase5 import build_kairos_flow

        content = build_kairos_flow(settings, on_profile_selected)
    elif module == "holy_touch":
        from kairos_bar.interface.holy_touch import build_holy_touch

        content = build_holy_touch(settings, on_bible_read)
    elif module == "bible":
        from kairos_bar.interface.bible_popover import build_bible_popover

        content = build_bible_popover(settings, on_bible_read)
    elif module == "notes":
        from kairos_bar.core.notes import NotesStore
        from kairos_bar.interface.notes_popover import build_notes_popover

        store = notes_store if notes_store is not None else NotesStore()
        content, notes_cleanup = build_notes_popover(
            store, theme_mode, on_controller_created=on_notes_controller
        )

        def cleanup() -> None:
            notes_cleanup()
            if on_notes_controller is not None:
                on_notes_controller(None)
    elif module in {"reminders", "launcher", "tools"}:
        from kairos_bar.interface.phase4 import build_productivity_module

        content, cleanup = build_productivity_module(module, settings)
    else:
        content = _placeholder(title)
    popover_child = content
    if module == "notes":
        display = button.get_display()
        native = button.get_native()
        surface = native.get_surface() if native is not None else None
        monitor = (
            display.get_monitor_at_surface(surface)
            if surface is not None and hasattr(display, "get_monitor_at_surface")
            else None
        )
        if monitor is None:
            monitors = display.get_monitors()
            if monitors.get_n_items():
                monitor = monitors.get_item(0)
        screen_height = monitor.get_geometry().height if monitor is not None else 768
        max_height = max(300, min(560, screen_height - int(bar_height) - 72))
        notes_scroll = Gtk.ScrolledWindow()
        notes_scroll.add_css_class("notes-popover-scroll")
        notes_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        notes_scroll.set_propagate_natural_height(True)
        notes_scroll.set_max_content_height(max_height)
        notes_scroll.set_child(content)
        popover_child = notes_scroll
    popover.set_child(popover_child)
    popover.set_parent(button)
    button._kairos_module_popover = popover
    if module == "clipboard":
        popover._kairos_persistent_cleanup = cleanup
    track_popover_anchor_state(button, popover)

    key_ctrl = Gtk.EventControllerKey()
    key_ctrl.connect(
        "key-pressed",
        lambda _c, keyval, _kc, _st: (
            popover.popdown() or True if keyval == Gdk.KEY_Escape else False
        ),
    )
    key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    popover.add_controller(key_ctrl)

    bible_reading_timer = {"id": 0}

    def _complete_bible_reading() -> bool:
        # Award one reading interval every three uninterrupted minutes.
        if callable(on_bible_read):
            on_bible_read()
        return GLib.SOURCE_CONTINUE

    def on_closed(popup) -> None:
        if module == "clipboard":
            return
        if bible_reading_timer["id"]:
            GLib.source_remove(bible_reading_timer["id"])
            bible_reading_timer["id"] = 0
        if cleanup:
            cleanup()
        if getattr(button, "_kairos_module_popover", None) is popup:
            button._kairos_module_popover = None
        GLib.idle_add(lambda p=popup: (p.unparent() if p.get_parent() is not None else None, False)[1])

    popover.connect("closed", on_closed)
    button.add_css_class("popover-open")
    popover.popup()
    if module == "bible":
        # A Bible session only counts as reading after three uninterrupted
        # minutes with the Bible popover open.
        bible_reading_timer["id"] = GLib.timeout_add_seconds(
            180, _complete_bible_reading
        )
    return popover


def _section(title: str) -> tuple[Gtk.Box, Gtk.Box]:
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    outer.add_css_class("popover-content")
    heading = Gtk.Label(label=title)
    heading.set_xalign(0)
    heading.add_css_class("popover-heading")
    outer.append(heading)
    return outer, outer


def _placeholder(title: str) -> Gtk.Widget:
    outer, content = _section(title)
    note = Gtk.Label(label="Este módulo será ligado numa fase seguinte.")
    note.set_xalign(0)
    note.set_wrap(True)
    note.add_css_class("popover-note")
    content.append(note)
    return outer


_ARTWORK_TEXTURES: OrderedDict[str, Gdk.Texture] = OrderedDict()
_ARTWORK_WAITERS: dict[str, list[tuple[Gtk.Image | Gtk.Picture, str]]] = {}
_ARTWORK_CACHE_LIMIT = 48
class _ArtworkRedirectGuard(urllib.request.HTTPRedirectHandler):
    """Refuse redirects to loopback, private, or link-local destinations."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        host = (parsed.hostname or "").casefold()
        if parsed.scheme not in ("http", "https") or host in {"localhost", "localhost.localdomain"}:
            return None
        try:
            addresses = {ipaddress.ip_address(host)} if host else set()
            if not addresses:
                addresses = {
                    ipaddress.ip_address(item[4][0])
                    for item in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
                }
            if not addresses or any(not address.is_global for address in addresses):
                return None
        except (OSError, ValueError):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_ARTWORK_MAX_PIXELS = 128
_ARTWORK_DISK_CACHE_LIMIT = 120
_FALLBACK_PAINTABLES: dict[str, object] = {}

_CLIPBOARD_THUMB_CACHE: OrderedDict[str, Gdk.Texture | None] = OrderedDict()
_CLIPBOARD_THUMB_LIMIT = 64

_IO_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kairos-io")


def _artwork_cache_dir() -> Path:
    return app_cache_path("artwork", preserve_legacy=True)


def _disk_cache_path(art_url: str) -> Path:
    digest = hashlib.sha256(art_url.encode("utf-8", "replace")).hexdigest()
    return _artwork_cache_dir() / digest


def _prune_disk_cache(cache_dir: Path) -> None:
    try:
        files = sorted(
            (p for p in cache_dir.iterdir() if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in files[_ARTWORK_DISK_CACHE_LIMIT:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def _decode_scaled_pixbuf(data: bytes, max_size: int) -> GdkPixbuf.Pixbuf | None:
    """Decode and downscale image bytes off the GTK main thread."""
    if not data:
        return None
    try:
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
        return GdkPixbuf.Pixbuf.new_from_stream_at_scale(
            stream, max_size, max_size, True, None
        )
    except GLib.Error:
        return None


def _fetch_artwork_worker(art_url: str) -> GdkPixbuf.Pixbuf | None:
    """Read (from disk cache, file://, or HTTP) and decode+scale off main thread."""
    data: bytes | None = None
    parsed = urllib.parse.urlparse(art_url)
    if parsed.scheme not in ("https", "http", "file", ""):
        return None
    is_remote = parsed.scheme in ("http", "https")
    if is_remote:
        host = (parsed.hostname or "").casefold()
        if not host or host in {"localhost", "localhost.localdomain"}:
            return None
        try:
            addresses = {ipaddress.ip_address(host)} if host else set()
            if not addresses:
                addresses = {
                    ipaddress.ip_address(item[4][0])
                    for item in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
                }
            if not addresses or any(not address.is_global for address in addresses):
                return None
        except (OSError, ValueError):
            return None
    cache_file = _disk_cache_path(art_url) if is_remote else None

    if cache_file is not None and cache_file.is_file():
        try:
            if cache_file.stat().st_size > 16 * 1024 * 1024:
                return None
            data = cache_file.read_bytes()
        except OSError:
            data = None

    if data is None:
        if art_url.startswith("file://"):
            try:
                local_path = Gio.File.new_for_uri(art_url).get_path()
                if local_path:
                    local_file = Path(local_path)
                    if local_file.stat().st_size > 16 * 1024 * 1024:
                        return None
                    data = local_file.read_bytes()
            except OSError:
                data = None
        elif os.path.isfile(art_url):
            try:
                if Path(art_url).stat().st_size > 16 * 1024 * 1024:
                    return None
                data = Path(art_url).read_bytes()
            except OSError:
                data = None
        elif is_remote:
            try:
                req = urllib.request.Request(
                    art_url, headers={"User-Agent": "KairosBar/1.0"}
                )
                opener = urllib.request.build_opener(_ArtworkRedirectGuard())
                with opener.open(req, timeout=6) as resp:
                    data = resp.read(16 * 1024 * 1024 + 1)
                if len(data) > 16 * 1024 * 1024:
                    return None
                if data and cache_file is not None:
                    try:
                        cache_file.parent.mkdir(parents=True, exist_ok=True)
                        cache_file.write_bytes(data)
                        _prune_disk_cache(cache_file.parent)
                    except OSError:
                        pass
            except Exception:
                data = None
        else:
            try:
                gfile = Gio.File.new_for_uri(art_url)
                ok, contents, _etag = gfile.load_contents(None)
                if ok and len(contents) <= 16 * 1024 * 1024:
                    data = contents
            except GLib.Error:
                data = None

    if not data:
        return None
    return _decode_scaled_pixbuf(data, _ARTWORK_MAX_PIXELS)


def create_square_artwork(
    size: int, fallback_icon: str, *css_classes: str
) -> tuple[Gtk.Overlay, Gtk.Box, Gtk.Picture]:
    """Build a square Gtk.Picture wrapped so large textures never inflate box layout."""
    sizer = Gtk.Box()
    sizer.set_size_request(size, size)

    overlay = Gtk.Overlay()
    overlay.set_valign(Gtk.Align.CENTER)
    overlay.set_halign(Gtk.Align.CENTER)
    overlay.set_overflow(Gtk.Overflow.HIDDEN)
    overlay.set_child(sizer)

    picture = Gtk.Picture()
    picture.set_can_shrink(True)
    picture.set_content_fit(Gtk.ContentFit.COVER)
    picture.set_halign(Gtk.Align.FILL)
    picture.set_valign(Gtk.Align.FILL)
    picture.set_overflow(Gtk.Overflow.HIDDEN)
    for css_class in css_classes:
        overlay.add_css_class(css_class)
        picture.add_css_class(css_class)

    overlay.add_overlay(picture)
    overlay.set_measure_overlay(picture, False)
    load_artwork(picture, "", fallback_icon)
    return overlay, sizer, picture


def _apply_artwork(image: Gtk.Image | Gtk.Picture, texture: Gdk.Texture) -> None:
    if isinstance(image, Gtk.Picture):
        image.set_paintable(texture)
    else:
        image.set_from_paintable(texture)


def load_artwork(
    image: Gtk.Image | Gtk.Picture, art_url: str, fallback_icon: str
) -> None:
    if getattr(image, "_kairos_art_url", None) == art_url:
        return
    image._kairos_art_url = art_url
    if not art_url:
        _set_artwork_fallback(image, fallback_icon)
        return
    cached = _ARTWORK_TEXTURES.get(art_url)
    if cached is not None:
        _ARTWORK_TEXTURES.move_to_end(art_url)
        _apply_artwork(image, cached)
        return
    waiters = _ARTWORK_WAITERS.get(art_url)
    if waiters is not None:
        waiters.append((image, fallback_icon))
        return
    _ARTWORK_WAITERS[art_url] = [(image, fallback_icon)]
    future = _IO_POOL.submit(_fetch_artwork_worker, art_url)
    future.add_done_callback(
        lambda fut, url=art_url: GLib.idle_add(_finish_artwork_load, url, fut)
    )


def _set_artwork_fallback(
    image: Gtk.Image | Gtk.Picture, fallback_icon: str
) -> None:
    if isinstance(image, Gtk.Picture):
        paintable = _FALLBACK_PAINTABLES.get(fallback_icon)
        if paintable is None:
            fallback = Gtk.Image.new_from_icon_name(fallback_icon)
            paintable = fallback.get_paintable()
            _FALLBACK_PAINTABLES[fallback_icon] = paintable
        image.set_paintable(paintable)
    else:
        image.set_from_icon_name(fallback_icon)


def _finish_artwork_load(art_url: str, future) -> bool:
    waiters = _ARTWORK_WAITERS.pop(art_url, [])
    pixbuf = None
    try:
        pixbuf = future.result()
    except Exception:
        pixbuf = None

    if pixbuf is not None:
        texture = Gdk.Texture.new_for_pixbuf(pixbuf)
        _ARTWORK_TEXTURES[art_url] = texture
        _ARTWORK_TEXTURES.move_to_end(art_url)
        while len(_ARTWORK_TEXTURES) > _ARTWORK_CACHE_LIMIT:
            _ARTWORK_TEXTURES.popitem(last=False)
        for image, _fallback_icon in waiters:
            if getattr(image, "_kairos_art_url", None) == art_url:
                _apply_artwork(image, texture)
    else:
        for image, fallback_icon in waiters:
            if getattr(image, "_kairos_art_url", None) == art_url:
                _set_artwork_fallback(image, fallback_icon)
    return False


def _color_formats(rgba: Gdk.RGBA) -> dict[str, str]:
    red, green, blue = rgba.red, rgba.green, rgba.blue
    hue, lightness, saturation_hsl = colorsys.rgb_to_hls(red, green, blue)
    hue_hsv, saturation_hsv, value = colorsys.rgb_to_hsv(red, green, blue)
    return {
        "HEX": f"#{round(red * 255):02X}{round(green * 255):02X}{round(blue * 255):02X}",
        "RGB": f"rgb({round(red * 255)}, {round(green * 255)}, {round(blue * 255)})",
        "HSL": f"hsl({round(hue * 360)}, {round(saturation_hsl * 100)}%, {round(lightness * 100)}%)",
        "HSV": f"hsv({round(hue_hsv * 360)}, {round(saturation_hsv * 100)}%, {round(value * 100)}%)",
    }


def _color_css(rgba: Gdk.RGBA) -> str:
    red, green, blue = (
        round(rgba.red * 255),
        round(rgba.green * 255),
        round(rgba.blue * 255),
    )
    alpha = round(rgba.alpha, 3)
    if alpha >= 1:
        return f"#{red:02X}{green:02X}{blue:02X}"
    return f"rgba({red}, {green}, {blue}, {alpha:.3f})"


def _build_color_picker(settings, on_color_selected=None) -> Gtk.Widget:
    outer, content = _section("Color Picker")
    chooser = Gtk.ColorChooserWidget()
    chooser.set_use_alpha(True)
    initial_color = Gdk.RGBA()
    initial_color.parse(str(settings.get("selected_color", "#FFFFFF")))
    chooser.set_rgba(initial_color)
    chooser.set_size_request(300, 260)
    content.append(chooser)

    formats_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    format_labels: dict[str, Gtk.Label] = {}
    copy_buttons: list[Gtk.Button] = []
    _current_formats: dict[str, str] = {}
    clipboard = Gdk.Display.get_default().get_clipboard()
    for name in ("HEX", "RGB", "HSL", "HSV"):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        label = Gtk.Label(label=f"{name}: —")
        label.set_xalign(0)
        label.set_hexpand(True)
        label.add_css_class("setting-label")
        copy_button = Gtk.Button(label="Copiar")
        copy_button.set_sensitive(False)
        copy_button.connect(
            "clicked",
            lambda _button, key=name: clipboard.set_text(_current_formats.get(key, "")),
        )
        copy_buttons.append(copy_button)
        format_labels[name] = label
        row.append(label)
        row.append(copy_button)
        formats_box.append(row)
    content.append(formats_box)
    color_history = list(settings.get("color_history", []) or [])
    history_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    history_heading = Gtk.Label(label="Cores recentes e favoritas")
    history_heading.set_xalign(0)
    history_heading.add_css_class("setting-label")
    content.append(history_heading)
    content.append(history_box)

    def refresh_history() -> None:
        child = history_box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            history_box.remove(child)
            child = next_child
        favorites = list(settings.get("favorite_colors", []) or [])
        shown = list(dict.fromkeys(favorites + color_history))[:10]
        for value in shown:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            use_button = Gtk.Button(label=value)
            use_button.set_hexpand(True)
            use_button.connect("clicked", lambda _button, hex_color=value: _set_color(hex_color))
            favorite_button = Gtk.Button(label="★" if value in favorites else "☆")
            favorite_button.set_tooltip_text("Remover dos favoritos" if value in favorites else "Guardar como favorito")
            favorite_button.connect("clicked", lambda _button, hex_color=value: _toggle_favorite(hex_color))
            row.append(use_button)
            row.append(favorite_button)
            history_box.append(row)

    def _set_color(value: str) -> None:
        rgba = Gdk.RGBA()
        if rgba.parse(value):
            chooser.set_rgba(rgba)

    def _toggle_favorite(value: str) -> None:
        favorites = list(settings.get("favorite_colors", []) or [])
        favorites = [item for item in favorites if item != value] if value in favorites else [value, *favorites]
        settings.set("favorite_colors", favorites[:50])
        refresh_history()

    def update_color(_chooser, _property=None) -> None:
        _current_formats.clear()
        _current_formats.update(_color_formats(chooser.get_rgba()))
        alpha = round(chooser.get_rgba().alpha * 255)
        if alpha < 255:
            _current_formats["HEX"] += f"{alpha:02X}"
        for name, value in _current_formats.items():
            format_labels[name].set_text(f"{name}: {value}")
        for copy_button in copy_buttons:
            copy_button.set_sensitive(True)
        hex_color = _current_formats["HEX"]
        if on_color_selected is not None:
            on_color_selected(_color_css(chooser.get_rgba()))
        if not color_history or color_history[0] != hex_color:
            color_history.insert(0, hex_color)
            del color_history[30:]
            settings.set("color_history", color_history)
            refresh_history()

    chooser.connect("notify::rgba", update_color)
    refresh_history()
    update_color(chooser)
    return outer


def _build_timer(timer, bar_height: int = 56) -> tuple[Gtk.Widget, object]:
    outer, content = _section("Timer")
    RING_SIZE = 120
    ring = Gtk.DrawingArea()
    ring.add_css_class("timer-progress-ring")
    ring.set_content_width(RING_SIZE)
    ring.set_content_height(RING_SIZE)
    ring.set_size_request(RING_SIZE, RING_SIZE)
    ring.set_halign(Gtk.Align.CENTER)
    ring.set_valign(Gtk.Align.CENTER)
    ring_state = {"progress": 0.0}
    time_label = Gtk.Label(label="00:00")
    time_label.add_css_class("timer-ring-label")
    timer_display = Gtk.Overlay()
    timer_display.set_halign(Gtk.Align.CENTER)
    timer_display.set_child(ring)
    timer_display.add_overlay(time_label)
    content.append(timer_display)

    def draw_timer_ring(_area, context, width: int, height: int) -> None:
        center_x, center_y = width / 2, height / 2
        radius = max(min(width, height) / 2 - 8, 1)
        stroke_w = 7
        context.set_line_width(stroke_w)
        context.set_line_cap(1)
        # Track (background ring)
        context.set_source_rgba(0.62, 0.66, 0.63, 0.20)
        context.arc(center_x, center_y, radius, 0, math.tau)
        context.stroke()
        progress = min(max(ring_state["progress"], 0.0), 1.0)
        if progress:
            # Read the active CSS accent so an open timer follows live theme changes.
            accent = ring.get_style_context().get_color()
            context.set_source_rgb(accent.red, accent.green, accent.blue)
            context.arc(
                center_x,
                center_y,
                radius,
                -math.pi / 2,
                -math.pi / 2 + math.tau * progress,
            )
            context.stroke()

    ring.set_draw_func(draw_timer_ring)
    status_label = Gtk.Label(label="Pronto")
    status_label.add_css_class("popover-note")
    content.append(status_label)

    duration = Gtk.SpinButton.new_with_range(1, 180, 1)
    from kairos_bar.interface.phase4 import _enable_entry_focus
    _enable_entry_focus(duration)
    duration.set_value(25)
    duration.set_tooltip_text("Duração personalizada em minutos")
    content.append(duration)
    presets = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
    presets.set_halign(Gtk.Align.CENTER)
    for minutes in (5, 15, 25, 50):
        button = Gtk.Button(label=f"{minutes} min")
        button.connect("clicked", lambda _button, mins=minutes: duration.set_value(mins))
        presets.append(button)
    content.append(presets)

    controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
    controls.add_css_class("timer-action-controls")
    controls.set_halign(Gtk.Align.CENTER)
    run_button, run_image = _icon_button("play-symbolic", "Iniciar")

    def toggle_timer(_button: Gtk.Button) -> None:
        if timer.state.get("status") == "running":
            timer.pause()
        elif timer.state.get("status") == "paused":
            timer.resume()
        else:
            timer.start(duration.get_value_as_int() * 60)

    run_button.connect("clicked", toggle_timer)
    controls.append(run_button)
    reset_button, _reset_image = _icon_button(
        "rotate-ccw-symbolic", "Reiniciar"
    )
    reset_button.connect("clicked", lambda _button: timer.reset())
    controls.append(reset_button)
    stop_button, _stop_image = _icon_button(
        "circle-stop-symbolic", "Parar"
    )
    stop_button.connect("clicked", lambda _button: timer.stop())
    controls.append(stop_button)
    content.append(controls)

    def update(state: dict) -> None:
        remaining = int(state.get("remaining", 0))
        if state.get("status") == "running":
            remaining = max(0, int(state.get("deadline", 0) - time.time()))
        time_label.set_text(format_duration(remaining))
        initial_seconds = max(1, int(state.get("initial_seconds", 0)))
        if status_is_idle := state.get("status", "idle") == "idle":
            if not int(state.get("initial_seconds", 0)):
                remaining = duration.get_value_as_int() * 60
                initial_seconds = max(1, remaining)
                time_label.set_text(format_duration(remaining))
        ring_state["progress"] = timer_remaining_fraction(
            remaining, initial_seconds
        )
        ring.queue_draw()
        status = state.get("status", "idle")
        segment = state.get("segment", "")
        if status == "running":
            status_label.set_text("Foco" if segment == "focus" else "Pausa" if segment == "break" else "A decorrer")
            run_image.set_from_icon_name("pause-symbolic")
            run_button.set_tooltip_text("Pausar")
            run_button.update_property(
                [Gtk.AccessibleProperty.LABEL], ["Pausar"]
            )
        elif status == "paused":
            status_label.set_text("Em pausa")
            run_image.set_from_icon_name("play-symbolic")
            run_button.set_tooltip_text("Continuar")
            run_button.update_property(
                [Gtk.AccessibleProperty.LABEL], ["Continuar"]
            )
        elif status == "finished":
            status_label.set_text("Concluído")
            run_image.set_from_icon_name("play-symbolic")
            run_button.set_tooltip_text("Iniciar")
            run_button.update_property(
                [Gtk.AccessibleProperty.LABEL], ["Iniciar"]
            )
        else:
            status_label.set_text("Pronto" if status_is_idle else "Concluído")
            run_image.set_from_icon_name("play-symbolic")
            run_button.set_tooltip_text(
                "Iniciar" if status_is_idle else "Reiniciar para continuar"
            )
            run_button.update_property(
                [Gtk.AccessibleProperty.LABEL],
                ["Iniciar" if status_is_idle else "Reiniciar para continuar"],
            )

    duration.connect(
        "value-changed",
        lambda _spin: update(dict(timer.state))
        if timer.state.get("status", "idle") == "idle"
        else None,
    )
    listener_id = timer.add_listener(update)
    return outer, lambda: timer.remove_listener(listener_id)


def timer_remaining_fraction(remaining: int, initial_seconds: int) -> float:
    """Fraction of the original timer still left, clamped to the ring bounds."""
    if initial_seconds <= 0:
        return 0.0
    return min(max(remaining / initial_seconds, 0.0), 1.0)


def _clipboard_icon_btn(icon: str, tooltip: str) -> Gtk.Button:
    """Small icon-only button for clipboard row actions."""
    btn = Gtk.Button()
    btn.set_focus_on_click(False)
    img = Gtk.Image.new_from_icon_name(icon)
    img.set_pixel_size(14)
    img.add_css_class("module-icon")
    btn.set_child(img)
    btn.set_tooltip_text(tooltip)
    btn.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    btn.add_css_class("clipboard-icon-btn")
    return btn


def _build_clipboard(manager) -> tuple[Gtk.Widget, Callable[[], None]]:
    outer, content = _section("Clipboard Manager")
    outer.add_css_class("clipboard-panel")
    panel_width = min(
        960, max(300, int(manager.settings.get("clipboard_panel_width", 440)))
    )
    panel_width = 300 + round((panel_width - 300) / 20) * 20
    outer.set_size_request(panel_width, -1)
    outer.set_hexpand(False)

    # ── Top bar: search + pause toggle ──────────────────────────────────────
    topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    topbar.add_css_class("clipboard-panel-topbar")
    search = Gtk.SearchEntry()
    from kairos_bar.interface.phase4 import _enable_entry_focus
    _enable_entry_focus(search)
    search.set_editable(True)
    search.set_focusable(True)
    search.set_focus_on_click(True)
    search.set_placeholder_text("Pesquisar no histórico")
    search.set_hexpand(True)
    topbar.append(search)

    pause_img = Gtk.Image.new_from_icon_name("pause-symbolic")
    pause_img.set_pixel_size(14)
    pause_btn = Gtk.Button()
    pause_btn.set_child(pause_img)
    pause_btn.set_tooltip_text("Pausar monitorização")
    pause_btn.add_css_class("clipboard-pause-button")
    pause_btn.add_css_class("clipboard-icon-btn")
    topbar.append(pause_btn)
    content.append(topbar)

    # ── Settings bar: capture toggles + clear actions ────────────────────────
    settings_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    settings_bar.add_css_class("clipboard-panel-settings")

    img_check = Gtk.CheckButton(label="Imagens")
    img_check.set_active(manager.capture_images)
    settings_bar.append(img_check)

    file_check = Gtk.CheckButton(label="Ficheiros")
    file_check.set_active(manager.capture_files)
    settings_bar.append(file_check)

    spacer = Gtk.Box()
    spacer.set_hexpand(True)
    settings_bar.append(spacer)

    clear_unpinned_btn = _clipboard_icon_btn("filter-x-symbolic", "Limpar não-fixados")
    clear_unpinned_btn.add_css_class("clipboard-action-button")
    settings_bar.append(clear_unpinned_btn)

    clear_all_btn = _clipboard_icon_btn("list-x-symbolic", "Limpar tudo")
    clear_all_btn.add_css_class("clipboard-action-button")
    settings_bar.append(clear_all_btn)

    content.append(settings_bar)

    # ── Scrolled history list ────────────────────────────────────────────────
    scrolled = Gtk.ScrolledWindow()
    scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scrolled.set_propagate_natural_width(False)
    scrolled.set_propagate_natural_height(False)
    scrolled.set_min_content_width(panel_width - 24)
    scrolled.set_max_content_width(panel_width - 24)
    scrolled.set_min_content_height(180)
    scrolled.set_max_content_height(320)
    list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    scrolled.set_child(list_box)
    content.append(scrolled)

    empty_label = Gtk.Label(
        label="Copie texto, URLs, cores ou imagens para criar histórico."
    )
    empty_label.set_wrap(True)
    empty_label.set_xalign(0)
    empty_label.add_css_class("popover-note")

    # ── Bind topbar & settings_bar buttons once (avoid re-traversing rows) ──

    def _decode_thumb_worker(path: str) -> GdkPixbuf.Pixbuf | None:
        if not path or not os.path.isfile(path):
            return None
        try:
            return GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 96, 96, True)
        except GLib.Error:
            return None

    def _load_thumb_async(path: str, preview: Gtk.Picture) -> None:
        if path in _CLIPBOARD_THUMB_CACHE:
            _CLIPBOARD_THUMB_CACHE.move_to_end(path)
            tex = _CLIPBOARD_THUMB_CACHE[path]
            if tex is not None:
                preview.set_paintable(tex)
            else:
                _set_artwork_fallback(preview, "image-x-generic-symbolic")
            return

        _set_artwork_fallback(preview, "image-x-generic-symbolic")
        preview._kairos_thumb_path = path

        def _on_done(fut) -> bool:
            pixbuf = None
            try:
                pixbuf = fut.result()
            except Exception:
                pixbuf = None
            tex = Gdk.Texture.new_for_pixbuf(pixbuf) if pixbuf is not None else None
            _CLIPBOARD_THUMB_CACHE[path] = tex
            _CLIPBOARD_THUMB_CACHE.move_to_end(path)
            while len(_CLIPBOARD_THUMB_CACHE) > _CLIPBOARD_THUMB_LIMIT:
                _CLIPBOARD_THUMB_CACHE.popitem(last=False)
            if (
                tex is not None
                and preview.get_parent() is not None
                and getattr(preview, "_kairos_thumb_path", None) == path
            ):
                preview.set_paintable(tex)
            return False

        fut = _IO_POOL.submit(_decode_thumb_worker, path)
        fut.add_done_callback(lambda f: GLib.idle_add(_on_done, f))

    def _relative_time(ts: int) -> str:
        if not ts:
            return ""
        diff = int(time.time()) - ts
        if diff < 60:
            return "agora mesmo"
        if diff < 3600:
            return f"há {diff // 60}m"
        if diff < 86400:
            return f"há {diff // 3600}h"
        import datetime
        return datetime.datetime.fromtimestamp(ts).strftime("%d/%m %H:%M")

    def _build_entry_row(item: dict) -> Gtk.Box:
        pinned = bool(item.get("pinned"))
        kind = item.get("kind", "text")

        item_row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        item_row.add_css_class("clipboard-entry-row")
        item_row.set_hexpand(True)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_valign(Gtk.Align.CENTER)
        row.set_hexpand(True)
        row.add_css_class("clipboard-entry-hover-target")
        hover = Gtk.EventControllerMotion()
        hover.connect("enter", lambda *_args: (
            item_row.add_css_class("clipboard-entry-hover"),
            row.add_css_class("clipboard-entry-hover"),
        ))
        hover.connect("leave", lambda *_args: (
            item_row.remove_css_class("clipboard-entry-hover"),
            row.remove_css_class("clipboard-entry-hover"),
        ))
        row.add_controller(hover)

        if kind == "image":
            item_text = (
                f"Imagem · {item.get('width', '?')}×{item.get('height', '?')} px"
            )
            preview = Gtk.Picture()
            preview.set_can_shrink(True)
            preview.set_content_fit(Gtk.ContentFit.COVER)
            preview.set_size_request(48, 48)
            preview.add_css_class("clipboard-image-thumb")
            _load_thumb_async(item.get("path", ""), preview)
            row.append(preview)
        elif kind in ("video", "audio"):
            cat = "Vídeo" if kind == "video" else "Áudio"
            item_text = f"{cat} copiado · {item.get('mime_type', 'media')}"
            iname = "video-x-generic-symbolic" if kind == "video" else "audio-x-generic-symbolic"
            ico = Gtk.Image.new_from_icon_name(iname)
            ico.set_pixel_size(28)
            row.append(ico)
        elif kind == "files":
            names = [
                Gio.File.new_for_uri(uri).get_basename() or uri
                for uri in item.get("uris", [])
            ]
            item_text = ", ".join(names) if names else " ".join(item.get("uris", []))
            ico = Gtk.Image.new_from_icon_name("folder-symbolic")
            ico.set_pixel_size(28)
            row.append(ico)
        else:
            item_text = item.get("text", "")

        item_text = str(item_text).replace("\n", " ").replace("\r", " ").strip()

        text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text_col.set_valign(Gtk.Align.CENTER)
        text_col.set_hexpand(True)

        if pinned:
            pin_badge = Gtk.Label(label="📌")
            pin_badge.set_xalign(0)
            pin_badge.add_css_class("clipboard-pinned-badge")
            text_col.append(pin_badge)

        text_label = Gtk.Label(label=item_text)
        text_label.set_xalign(0)
        text_label.set_wrap(True)
        # Pango's default WORD mode refuses to split a long unbroken token
        # (URLs and file names), allowing its natural width to reach thousands
        # of pixels. WORD_CHAR also breaks inside such tokens, bounding the
        # row's natural width before GTK measures the popover.
        text_label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        text_label.set_lines(2)
        # Reserve room for the widest row: 48px thumbnail, three 26px action
        # buttons, gaps and horizontal row padding. Pango's average character
        # width is ~9px at the Clipboard's 12px text size.
        inner_width = max(276, panel_width - 24)
        available_text_chars = max(12, min(36, (inner_width - 156) // 9))
        text_label.set_width_chars(1)
        text_label.set_max_width_chars(available_text_chars)
        text_label.set_ellipsize(Pango.EllipsizeMode.END)
        text_label.add_css_class("clipboard-entry-text")
        text_col.append(text_label)

        ts = _relative_time(int(item.get("created", 0)))
        if ts:
            ts_label = Gtk.Label(label=ts)
            ts_label.set_xalign(0)
            ts_label.add_css_class("clipboard-entry-time")
            text_col.append(ts_label)

        row.append(text_col)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=1)
        btn_box.set_valign(Gtk.Align.CENTER)

        copy_btn = _clipboard_icon_btn("copy-symbolic", "Copiar para a área de transferência")

        def _on_copy_clicked(_b, e=item, btn=copy_btn) -> None:
            manager.copy(e)
            _scroll_to_top_smooth()
            btn.add_css_class("clipboard-pinned")
            GLib.timeout_add(
                450,
                lambda: (btn.remove_css_class("clipboard-pinned"), False)[1],
            )

        copy_btn.connect("clicked", _on_copy_clicked)
        btn_box.append(copy_btn)

        pin_icon = "pin-off-symbolic" if pinned else "pin-symbolic"
        pin_tip = "Desafixar" if pinned else "Fixar"
        pin_btn = _clipboard_icon_btn(pin_icon, pin_tip)
        if pinned:
            pin_btn.add_css_class("clipboard-pinned")
        pin_btn.connect(
            "clicked",
            lambda _b, e=item: (
                manager.set_pinned(e["id"], not e.get("pinned", False)),
                refresh(),
            ),
        )
        btn_box.append(pin_btn)

        del_btn = _clipboard_icon_btn("trash-2-symbolic", "Remover do histórico")
        del_btn.connect(
            "clicked",
            lambda _b, e=item: (manager.remove(e["id"]), refresh()),
        )
        del_btn.add_css_class("clipboard-delete-btn")
        btn_box.append(del_btn)

        row.append(btn_box)
        item_row.append(row)
        return item_row

    # Track last rendered entry ids + pin state to skip full rebuild when unchanged.
    _last_state: list[tuple[str, bool]] = []
    _batch_state = {"token": 0, "idle_id": 0, "scroll_id": 0}

    def _scroll_to_top_smooth() -> None:
        if _batch_state["scroll_id"]:
            GLib.source_remove(_batch_state["scroll_id"])
            _batch_state["scroll_id"] = 0
        vadj = scrolled.get_vadjustment()
        if vadj is None:
            return
        lower = vadj.get_lower()
        start_val = vadj.get_value()
        if start_val <= lower + 0.5:
            vadj.set_value(lower)
            return

        duration = 0.28
        start_time = time.monotonic()

        def _step() -> bool:
            target_lower = vadj.get_lower()
            elapsed = time.monotonic() - start_time
            progress = min(1.0, elapsed / duration)
            # Cubic ease-out for fluid deceleration all the way to the top.
            eased = 1.0 - (1.0 - progress) ** 3
            vadj.set_value(start_val + (target_lower - start_val) * eased)
            if progress >= 1.0:
                vadj.set_value(target_lower)
                _batch_state["scroll_id"] = 0
                return False
            return True

        _batch_state["scroll_id"] = GLib.timeout_add(12, _step)

    def _cancel_pending_batches() -> None:
        _batch_state["token"] += 1
        if _batch_state["idle_id"]:
            GLib.source_remove(_batch_state["idle_id"])
            _batch_state["idle_id"] = 0
        if _batch_state["scroll_id"]:
            GLib.source_remove(_batch_state["scroll_id"])
            _batch_state["scroll_id"] = 0

    def refresh(*_args) -> None:
        query = search.get_text().casefold().strip()
        raw_entries = manager.entries()
        all_entries = sorted(
            raw_entries,
            key=lambda item: (not bool(item.get("pinned")), -int(item.get("created", 0))),
        )
        visible = [
            item for item in all_entries
            if not query or query in str(item.get("text", "")).casefold()
        ][:60]

        has_entries = bool(raw_entries)
        has_unpinned = any(not e.get("pinned") for e in raw_entries)
        clear_all_btn.set_sensitive(has_entries)
        clear_unpinned_btn.set_sensitive(has_unpinned)

        is_paused = manager.paused
        pause_img.set_from_icon_name("play-symbolic" if is_paused else "pause-symbolic")
        pause_btn.set_tooltip_text("Retomar monitorização" if is_paused else "Pausar monitorização")
        if is_paused:
            pause_btn.add_css_class("paused")
        else:
            pause_btn.remove_css_class("paused")

        new_state = [(item["id"], bool(item.get("pinned"))) for item in visible]
        if new_state == _last_state:
            return
        _last_state[:] = new_state

        _cancel_pending_batches()

        child = list_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            list_box.remove(child)
            child = nxt

        if not visible:
            list_box.append(empty_label)
            return

        total = len(visible)
        initial_limit = min(12, total)

        def _append_slice(start: int, end: int) -> None:
            for index in range(start, end):
                list_box.append(_build_entry_row(visible[index]))
                if index < total - 1:
                    sep = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
                    sep.add_css_class("clipboard-item-divider")
                    sep.set_hexpand(True)
                    sep.set_size_request(-1, 1)
                    list_box.append(sep)

        _append_slice(0, initial_limit)

        if initial_limit < total:
            token = _batch_state["token"]
            cursor = [initial_limit]

            def _append_next_batch() -> bool:
                if token != _batch_state["token"]:
                    _batch_state["idle_id"] = 0
                    return False
                start = cursor[0]
                end = min(start + 16, total)
                _append_slice(start, end)
                cursor[0] = end
                if end >= total:
                    _batch_state["idle_id"] = 0
                    return False
                return True

            _batch_state["idle_id"] = GLib.idle_add(_append_next_batch)

    # ── Wire up controls ─────────────────────────────────────────────────────
    def _toggle_pause(_btn) -> None:
        manager.set_paused(not manager.paused)
        refresh()

    def _toggle_images(check) -> None:
        manager.set_capture_images(check.get_active())

    def _toggle_files(check) -> None:
        manager.set_capture_files(check.get_active())

    def _clear_unpinned(_btn) -> None:
        manager.clear_unpinned()
        _last_state.clear()
        refresh()

    def _clear_all(_btn) -> None:
        manager.clear()
        _last_state.clear()
        refresh()

    pause_btn.connect("clicked", _toggle_pause)
    img_check.connect("toggled", _toggle_images)
    file_check.connect("toggled", _toggle_files)
    clear_unpinned_btn.connect("clicked", _clear_unpinned)
    clear_all_btn.connect("clicked", _clear_all)
    search.connect("search-changed", lambda _: (_last_state.clear(), refresh()))

    list_box.append(empty_label)
    GLib.idle_add(refresh)
    manager.subscribe(refresh)

    def _cleanup() -> None:
        _cancel_pending_batches()
        manager.unsubscribe(refresh)

    return outer, _cleanup
