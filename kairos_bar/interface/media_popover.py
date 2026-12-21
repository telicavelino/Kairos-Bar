"""Music player popover, built independently from the legacy module menu."""

from __future__ import annotations

import time

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from kairos_bar.core.mpris import MprisPlayer
from kairos_bar.core.motion import popdown_popover, popup_popover
from kairos_bar.core.timer import format_duration
from kairos_bar.interface.phase3 import (
    _icon_button,
    create_square_artwork,
    load_artwork,
)
from kairos_bar.interface.popover_state import track_popover_anchor_state

POPOVER_BAR_GAP = 8
POPOVER_COVER_ALIGN_OFFSET = 8


def create_media_popover(
    anchor: Gtk.Button,
    player: MprisPlayer | None,
    *,
    bar_position: str = "bottom",
) -> Gtk.Popover:
    """Build and show the music popover anchored to the media button."""
    popover = Gtk.Popover()
    popover.add_css_class("module-popover")
    popover.add_css_class("music-player-popover")
    popover.set_autohide(True)
    popover.set_position(
        Gtk.PositionType.BOTTOM if bar_position == "top" else Gtk.PositionType.TOP
    )
    popover.set_halign(Gtk.Align.START)
    popover.set_has_arrow(False)
    popover.set_margin_top(0)
    popover.set_margin_bottom(0)
    popover.set_margin_start(0)
    popover.set_margin_end(0)
    shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    shell.add_css_class("music-player-shell")
    shell.set_halign(Gtk.Align.CENTER)
    shell.set_size_request(240, -1)
    shell.set_hexpand(False)
    shell.set_vexpand(False)

    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    card.add_css_class("music-player-card")
    card.set_size_request(240, -1)
    card.set_hexpand(False)
    shell.append(card)

    heading = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    heading.add_css_class("music-player-heading")
    heading.set_hexpand(False)
    cover_box, _cover_sizer, cover = create_square_artwork(
        38, "music-symbolic", "music-player-cover"
    )
    heading.append(cover_box)

    metadata = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    metadata.set_valign(Gtk.Align.CENTER)
    metadata.set_hexpand(True)
    title = Gtk.Label(label="Nenhum leitor MPRIS encontrado")
    title.set_xalign(0)
    title.set_justify(Gtk.Justification.LEFT)
    title.set_wrap(False)
    title.set_single_line_mode(True)
    title.set_ellipsize(Pango.EllipsizeMode.NONE)
    title.set_hexpand(False)
    title.add_css_class("music-player-title")
    title_scroll = Gtk.ScrolledWindow()
    title_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.NEVER)
    title_scroll.set_min_content_width(0)
    title_scroll.set_max_content_width(130)
    title_scroll.set_propagate_natural_width(False)
    title_scroll.set_hexpand(True)
    title_scroll.set_child(title)
    metadata.append(title_scroll)
    artists = Gtk.Label(label="")
    artists.set_xalign(0)
    artists.set_justify(Gtk.Justification.LEFT)
    artists.set_wrap(False)
    artists.set_single_line_mode(True)
    artists.set_ellipsize(Pango.EllipsizeMode.NONE)
    artists.set_hexpand(False)
    artists.add_css_class("music-player-artists")
    artists_scroll = Gtk.ScrolledWindow()
    artists_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.NEVER)
    artists_scroll.set_min_content_width(0)
    artists_scroll.set_max_content_width(130)
    artists_scroll.set_propagate_natural_width(False)
    artists_scroll.set_hexpand(True)
    artists_scroll.set_child(artists)
    metadata.append(artists_scroll)
    metadata.set_size_request(0, -1)
    metadata.set_hexpand(True)
    heading.append(metadata)

    progress = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    progress.add_css_class("music-player-progress")
    progress.set_hexpand(False)
    progress.set_margin_top(6)
    progress.set_margin_bottom(4)
    position = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 1)
    position.set_draw_value(False)
    position.set_digits(0)
    position.set_hexpand(True)
    position.set_sensitive(False)
    progress.append(position)
    times = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    elapsed = Gtk.Label(label="00:00")
    elapsed.add_css_class("media-time-label")
    duration = Gtk.Label(label="00:00")
    duration.set_hexpand(True)
    duration.set_xalign(1)
    duration.add_css_class("media-time-label")
    times.append(elapsed)
    times.append(duration)
    progress.append(times)
    card.append(heading)
    card.append(progress)

    controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
    controls.set_halign(Gtk.Align.CENTER)
    controls.add_css_class("music-player-controls")
    shuffle_button, shuffle_icon = _icon_button("shuffle-symbolic", "Aleatório", 12)
    previous_button, _ = _icon_button("skip-back-symbolic", "Anterior", 12)
    play_button, play_icon = _icon_button("play-symbolic", "Reproduzir", 14)
    next_button, _ = _icon_button("skip-forward-symbolic", "Seguinte", 12)
    repeat_button, repeat_icon = _icon_button("repeat-symbolic", "Repetir", 12)
    for control in (shuffle_button, previous_button, play_button, next_button, repeat_button):
        control.set_sensitive(False)
        control.set_focus_on_click(False)
        control.add_css_class("music-player-small-control")
        diameter = 32 if control is play_button else 24
        control.set_size_request(diameter, diameter)
        control.set_hexpand(False)
        control.set_vexpand(False)
        control.set_halign(Gtk.Align.CENTER)
        control.set_valign(Gtk.Align.CENTER)
        round_frame = Gtk.AspectFrame.new(0.5, 0.5, 1.0, False)
        round_frame.set_size_request(diameter, diameter)
        round_frame.set_child(control)
        controls.append(round_frame)
    play_button.add_css_class("music-player-play-button")
    card.append(controls)

    if player is not None:
        next_button.connect("clicked", lambda *_: player.control("Next"))
        previous_button.connect("clicked", lambda *_: player.control("Previous"))
        play_button.connect("clicked", lambda *_: player.control("PlayPause"))
        shuffle_button.connect("clicked", lambda *_: player.toggle_shuffle())
        repeat_button.connect("clicked", lambda *_: player.toggle_repeat())

    state = {
        "setting": False,
        "user_seeking_until": 0.0,
        "pending": 0,
        "seekable": False,
        "poll_id": 0,
        "marquee_id": 0,
        "marquee_offsets": {"title": 0.0, "artists": 0.0},
        "marquee_directions": {"title": 1.0, "artists": 1.0},
    }

    def _animate_metadata() -> bool:
        for key, scroller in (("title", title_scroll), ("artists", artists_scroll)):
            adjustment = scroller.get_hadjustment()
            maximum = max(0.0, adjustment.get_upper() - adjustment.get_page_size())
            if maximum <= 1.0:
                state["marquee_offsets"][key] = 0.0
                adjustment.set_value(0.0)
                continue
            offset = state["marquee_offsets"][key] + state["marquee_directions"][key] * 0.65
            if offset >= maximum:
                offset = maximum
                state["marquee_directions"][key] = -1.0
            elif offset <= 0.0:
                offset = 0.0
                state["marquee_directions"][key] = 1.0
            state["marquee_offsets"][key] = offset
            adjustment.set_value(offset)
        return GLib.SOURCE_CONTINUE

    def send_seek() -> bool:
        state["pending"] = 0
        state["user_seeking_until"] = time.monotonic() + 0.25
        if player is not None and state["seekable"]:
            player.seek_to(round(position.get_value() * 1_000_000))
        return GLib.SOURCE_REMOVE

    def on_position_changed(scale: Gtk.Scale) -> None:
        if state["setting"]:
            return
        state["user_seeking_until"] = time.monotonic() + 0.6
        elapsed.set_text(format_duration(int(scale.get_value())))
        if player is None or not state["seekable"]:
            return
        if state["pending"]:
            GLib.source_remove(state["pending"])
        state["pending"] = GLib.timeout_add(200, send_seek)

    position.connect("value-changed", on_position_changed)

    def update(snapshot: dict) -> None:
        available = bool(snapshot.get("available") and player and player.proxy)
        for control in (shuffle_button, previous_button, play_button, next_button, repeat_button):
            control.set_sensitive(available)
        if not snapshot.get("available"):
            title.set_text("Nenhum leitor MPRIS encontrado")
            artists.set_text("")
            load_artwork(cover, "", "music-symbolic")
            position.set_sensitive(False)
            state["seekable"] = False
            # Clear active states
            shuffle_button.remove_css_class("active-player-state")
            repeat_button.remove_css_class("active-player-state")
            repeat_icon.set_from_icon_name("repeat-symbolic")
            play_icon.set_from_icon_name("play-symbolic")
            play_button.set_tooltip_text("Reproduzir")
            return

        title.set_text(snapshot.get("title") or "Sem título")
        artist_names = snapshot.get("artists") or ([snapshot["artist"]] if snapshot.get("artist") else [])
        artists.set_text(" · ".join(artist_names))
        load_artwork(cover, snapshot.get("art_url", ""), "music-symbolic")

        # ── Play/Pause ───────────────────────────────────────────────────────
        playing = snapshot.get("status") == "Playing"
        play_icon.set_from_icon_name("pause-symbolic" if playing else "play-symbolic")
        play_button.set_tooltip_text("Pausar" if playing else "Reproduzir")

        # ── Shuffle ──────────────────────────────────────────────────────────
        shuffle_on = bool(snapshot.get("shuffle"))
        if shuffle_on:
            shuffle_button.add_css_class("active-player-state")
            shuffle_button.set_tooltip_text("Aleatório: ligado")
        else:
            shuffle_button.remove_css_class("active-player-state")
            shuffle_button.set_tooltip_text("Aleatório: desligado")

        # ── Repeat / Loop ────────────────────────────────────────────────────
        loop = snapshot.get("loop_status", "None")
        if loop == "Track":
            repeat_button.add_css_class("active-player-state")
            repeat_button.set_tooltip_text("Repetir: faixa")
            repeat_icon.set_from_icon_name("repeat-1-symbolic")
        elif loop == "Playlist":
            repeat_button.add_css_class("active-player-state")
            repeat_button.set_tooltip_text("Repetir: lista")
            repeat_icon.set_from_icon_name("repeat-symbolic")
        else:
            repeat_button.remove_css_class("active-player-state")
            repeat_button.set_tooltip_text("Repetir: desligado")
            repeat_icon.set_from_icon_name("repeat-symbolic")

        # ── Can-go controls ──────────────────────────────────────────────────
        can_prev = snapshot.get("can_go_previous", True)
        can_next = snapshot.get("can_go_next", True)
        previous_button.set_sensitive(available and can_prev)
        next_button.set_sensitive(available and can_next)

        # ── Seek / Progress ──────────────────────────────────────────────────
        length = max(0, int(snapshot.get("length", 0)) // 1_000_000)
        state["seekable"] = bool(snapshot.get("can_seek") and length > 0)
        position.set_sensitive(available and state["seekable"])
        if position.get_adjustment().get_upper() != max(length, 1):
            state["setting"] = True
            position.set_range(0, max(length, 1))
            state["setting"] = False
        duration.set_text(format_duration(length))
        if time.monotonic() >= state["user_seeking_until"] and not state["pending"]:
            state["setting"] = True
            seconds = max(0, int(snapshot.get("position", 0)) // 1_000_000)
            position.set_value(min(seconds, max(length, 1)))
            elapsed.set_text(format_duration(seconds))
            state["setting"] = False

    listener = player.add_listener(update) if player is not None else None
    # Fire immediately so controls reflect current state when popover opens
    if player is not None:
        GLib.idle_add(lambda: update(player.snapshot()) or False)
    if player is not None:
        def _poll_open_popover() -> bool:
            player.refresh_position()
            return GLib.SOURCE_CONTINUE

        state["poll_id"] = GLib.timeout_add(500, _poll_open_popover)
    state["marquee_id"] = GLib.timeout_add(35, _animate_metadata)
    popover.set_child(shell)
    popover.set_parent(anchor)
    anchor._kairos_media_popover = popover
    track_popover_anchor_state(anchor, popover)

    key_ctrl = Gtk.EventControllerKey()
    key_ctrl.connect(
        "key-pressed",
        lambda _c, keyval, _kc, _st: (
            (popdown_popover(popover), True)[1] if keyval == Gdk.KEY_Escape else False
        ),
    )
    popover.add_controller(key_ctrl)

    root_window = anchor.get_root()
    bar_widget = (
        root_window.get_child() if isinstance(root_window, Gtk.Window) else None
    )
    # Compute anchor position relative to bar to point the popover above the whole
    # bar, aligned so the popover cover art sits roughly above the bar's cover art.
    x_offset = -POPOVER_COVER_ALIGN_OFFSET
    if bar_widget is not None:
        computed, bounds = anchor.compute_bounds(bar_widget)
        if computed and bounds.size.width > 0:
            rect = Gdk.Rectangle()
            rect.x = 0
            rect.y = round(-bounds.origin.y)
            rect.width = max(1, round(bounds.size.width))
            rect.height = max(1, bar_widget.get_height())
            popover.set_pointing_to(rect)
            # Shift popover leftward so its cover aligns with bar cover art.
            x_offset = -min(POPOVER_COVER_ALIGN_OFFSET, max(0, round(bounds.origin.x)))
        else:
            # Fallback: no bounds yet — use anchor width heuristic
            bar_h = bar_widget.get_height() if bar_widget else 36
            rect = Gdk.Rectangle()
            rect.x = 0
            rect.y = 0
            rect.width = anchor.get_width() or 60
            rect.height = max(1, bar_h)
            popover.set_pointing_to(rect)
            x_offset = 0
    y_offset = POPOVER_BAR_GAP if bar_position == "top" else -POPOVER_BAR_GAP
    popover.set_offset(x_offset, y_offset)

    def on_closed(popup: Gtk.Popover) -> None:
        if state["pending"]:
            GLib.source_remove(state["pending"])
            state["pending"] = 0
        if state["poll_id"]:
            GLib.source_remove(state["poll_id"])
            state["poll_id"] = 0
        if state["marquee_id"]:
            GLib.source_remove(state["marquee_id"])
            state["marquee_id"] = 0
        if player is not None and listener is not None:
            player.remove_listener(listener)
        if getattr(anchor, "_kairos_media_popover", None) is popup:
            anchor._kairos_media_popover = None
        GLib.idle_add(lambda p=popup: (p.unparent() if p.get_parent() is not None else None, False)[1])

    popover.connect("closed", on_closed)
    anchor.add_css_class("popover-open")
    popup_popover(popover)
    return popover
