"""GTK 4 interface for the optional Holy Touch module."""

from __future__ import annotations

from datetime import date, timedelta
import time

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from kairos_bar.core.holy_touch import (
    LocalBibleProvider,
    TRANSLATION_NAME,
    normalized_slots,
    set_daily_activity,
    toggle_favorite,
    valid_time,
)
from kairos_bar.core.motion import configure_stack, popdown_popover, popup_popover


def _label(text: str, css: str | None = None) -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.set_xalign(0)
    label.set_wrap(True)
    if css:
        label.add_css_class(css)
    return label


def _schedule_row(
    settings, setting_key: str, slot: dict, index: int, label: str
) -> Gtk.Box:
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    row.add_css_class("holy-touch-schedule-row")

    lbl = _label(label, "holy-touch-slot-label")
    lbl.set_hexpand(True)
    row.append(lbl)

    entry = Gtk.Entry()
    from kairos_bar.interface.phase4 import _enable_entry_focus
    _enable_entry_focus(entry)
    entry.set_text(slot["time"])
    entry.set_width_chars(5)
    entry.set_max_length(5)
    entry.set_alignment(0.5)
    entry.set_tooltip_text("Hora local no formato HH:MM")
    entry.update_property([Gtk.AccessibleProperty.LABEL], [f"Horário {label}"])
    row.append(entry)

    switch = Gtk.Switch()
    switch.set_active(bool(slot.get("enabled", True)))
    switch.set_valign(Gtk.Align.CENTER)
    switch.set_focus_on_click(False)
    switch.set_focusable(False)
    switch.set_tooltip_text(f"Ativar/desativar {label}")
    row.append(switch)

    max_slots = 8 if setting_key.endswith("verse_slots") else 3

    def save_time(*_args) -> None:
        value = entry.get_text().strip()
        current = settings.get(setting_key, [])
        slots = normalized_slots(current, [], max_slots)
        if not valid_time(value):
            entry.add_css_class("invalid-color")
            return
        entry.remove_css_class("invalid-color")
        if index >= len(slots):
            return
        if any(i != index and item["time"] == value for i, item in enumerate(slots)):
            entry.add_css_class("invalid-color")
            return
        slots[index]["time"] = value
        slots[index]["enabled"] = switch.get_active()
        settings.set(setting_key, slots)

    def save_enabled(_switch, _spec) -> None:
        current = settings.get(setting_key, [])
        slots = normalized_slots(current, [], max_slots)
        if index < len(slots):
            slots[index]["time"] = (
                entry.get_text().strip()
                if valid_time(entry.get_text())
                else slots[index]["time"]
            )
            slots[index]["enabled"] = switch.get_active()
            settings.set(setting_key, slots)

    entry.connect("activate", save_time)
    focus = Gtk.EventControllerFocus()
    focus.connect("leave", save_time)
    entry.add_controller(focus)
    switch.connect("notify::active", save_enabled)
    return row


def _open_local_chapter(
    anchor: Gtk.Widget, book: str, chapter: int, on_read=None
) -> None:
    """Show chapter context from the bundled database in an anchored popover."""
    popover = Gtk.Popover()
    popover.add_css_class("module-popover")
    popover.add_css_class("holy-touch-context-popover")
    popover.set_autohide(True)
    popover.set_parent(anchor)

    key_ctrl = Gtk.EventControllerKey()
    key_ctrl.connect(
        "key-pressed",
        lambda _c, keyval, _kc, _st: (
            (popdown_popover(popover), True)[1] if keyval == Gdk.KEY_Escape else False
        ),
    )
    popover.add_controller(key_ctrl)
    popover.connect(
        "closed",
        lambda current: GLib.idle_add(
            lambda p=current: (
                p.unparent() if p.get_parent() is not None else None,
                False,
            )[1]
        ),
    )

    try:
        data = LocalBibleProvider().fetch_chapter(book, chapter)
    except Exception as error:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.add_css_class("popover-content")
        box.append(_label(f"Não foi possível abrir o capítulo: {error}"))
        popover.set_child(box)
        popup_popover(popover)
        return

    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    content.add_css_class("popover-content")
    content.append(
        _label(
            f"{data['book_name']} {data['chapter']} · {TRANSLATION_NAME}",
            "popover-heading",
        )
    )
    for number, text in data["verses"]:
        content.append(_label(f"{number} {text}"))
    reading_timer = {"id": 0}

    def _complete_chapter_reading() -> bool:
        # Keep counting completed three-minute intervals while this chapter
        # remains open; the closed signal cancels the repeating source.
        if callable(on_read):
            on_read()
        return GLib.SOURCE_CONTINUE

    def _cancel_chapter_reading(_popup) -> None:
        if reading_timer["id"]:
            GLib.source_remove(reading_timer["id"])
            reading_timer["id"] = 0

    popover.connect("closed", _cancel_chapter_reading)
    reading_timer["id"] = GLib.timeout_add_seconds(
        180, _complete_chapter_reading
    )

    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.set_min_content_width(320)
    scroll.set_max_content_height(320)
    scroll.set_child(content)
    popover.set_child(scroll)
    popup_popover(popover)


def build_holy_touch(settings, on_bible_read=None) -> Gtk.Widget:
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    root.add_css_class("popover-content")
    root.add_css_class("holy-touch-panel")
    root.set_size_request(330, -1)

    # ── Header ───────────────────────────────────────────────────────────────
    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    title = _label("Holy Touch", "popover-heading")
    title.set_hexpand(True)
    header.append(title)

    global_switch = Gtk.Switch()
    global_switch.set_active(bool(settings.get("holy_touch_enabled", False)))
    global_switch.set_valign(Gtk.Align.CENTER)
    global_switch.set_focus_on_click(False)
    global_switch.set_focusable(False)
    global_switch.set_tooltip_text("Ativar ou desativar notificações Holy Touch")
    global_switch.update_property(
        [Gtk.AccessibleProperty.LABEL], ["Ativar Holy Touch"]
    )
    global_switch.connect(
        "notify::active",
        lambda control, _pspec: settings.set("holy_touch_enabled", control.get_active()),
    )
    header.append(global_switch)
    root.append(header)

    # ── Animated sliding tab bar (#1ED760) ───────────────────────────────────
    tab_overlay = Gtk.Overlay()
    tab_overlay.add_css_class("tools-tab-bar")

    tab_fixed = Gtk.Fixed()
    tab_fixed.set_can_target(False)
    tab_indicator = Gtk.Box()
    tab_indicator.add_css_class("tools-tab-indicator")
    tab_indicator.set_can_target(False)
    tab_fixed.put(tab_indicator, 0, 0)
    tab_overlay.set_child(tab_fixed)

    tab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
    tab_box.set_homogeneous(True)
    tab_overlay.add_overlay(tab_box)
    tab_overlay.set_measure_overlay(tab_box, True)

    anim_state = {"id": 0, "x": 0.0, "w": 0.0}

    def _animate_indicator_to(target_tab: Gtk.Widget, immediate: bool = False) -> None:
        ok, bounds = target_tab.compute_bounds(tab_box)
        if not ok or bounds.size.width <= 0:
            return
        tx = float(bounds.origin.x)
        ty = round(bounds.origin.y)
        tw = float(bounds.size.width)
        th = max(1, round(bounds.size.height))

        if anim_state["id"]:
            GLib.source_remove(anim_state["id"])
            anim_state["id"] = 0

        if immediate or anim_state["w"] <= 0:
            anim_state["x"] = tx
            anim_state["w"] = tw
            tab_indicator.set_size_request(max(1, round(tw)), th)
            tab_fixed.move(tab_indicator, round(tx), ty)
            return

        sx, sw = anim_state["x"], anim_state["w"]
        t0 = time.monotonic()
        duration = 0.22

        def _step() -> bool:
            p = min(1.0, (time.monotonic() - t0) / duration)
            e = 1.0 - (1.0 - p) ** 3
            cx = sx + (tx - sx) * e
            cw = sw + (tw - sw) * e
            anim_state["x"] = cx
            anim_state["w"] = cw
            tab_indicator.set_size_request(max(1, round(cw)), th)
            tab_fixed.move(tab_indicator, round(cx), ty)
            if p >= 1.0:
                anim_state["id"] = 0
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE

        anim_state["id"] = GLib.timeout_add(12, _step)

    stack = Gtk.Stack()
    stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
    configure_stack(stack)
    stack.set_hhomogeneous(True)
    stack.set_vhomogeneous(False)

    # ── Tab 1: Hoje ──────────────────────────────────────────────────────────
    today_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    today = date.today().isoformat()
    activity = settings.get("holy_touch_activity", {})
    today_activity = activity.get(today, {}) if isinstance(activity, dict) else {}
    if not isinstance(today_activity, dict):
        today_activity = {}

    checkin_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    checkin_card.add_css_class("holy-touch-card")
    checkin_card.append(_label("Prática de hoje", "holy-touch-card-title"))
    for key, text in (("reading", "Leitura bíblica"), ("meditation", "Meditação na Palavra")):
        check = Gtk.CheckButton(label=text)
        check.set_focus_on_click(False)
        check.set_active(bool(today_activity.get(key, False)))
        check.connect(
            "toggled",
            lambda control, name=key: set_daily_activity(settings, name, control.get_active()),
        )
        checkin_card.append(check)
    today_page.append(checkin_card)

    weekly_reading = 0
    weekly_meditation = 0
    weekly_reminders = 0
    weekly_records = []
    for offset in range(7):
        day_value = date.today() - timedelta(days=offset)
        day_key = day_value.isoformat()
        record = activity.get(day_key, {}) if isinstance(activity, dict) else {}
        if not isinstance(record, dict):
            record = {}
        weekly_reading += bool(record.get("reading", False))
        weekly_meditation += bool(record.get("meditation", False))
        responses = record.get("reminders", {})
        completed_reminders = (
            sum(value == "complete" for value in responses.values())
            if isinstance(responses, dict)
            else 0
        )
        weekly_reminders += completed_reminders
        weekly_records.append((day_value, record, completed_reminders))

    today_responses = today_activity.get("reminders", {})
    completed_today = (
        sum(value == "complete" for value in today_responses.values())
        if isinstance(today_responses, dict)
        else 0
    )

    stats_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    stats_card.add_css_class("holy-touch-card")
    stats_card.append(_label("Resumo · últimos 7 dias", "holy-touch-card-title"))
    stats_card.append(
        _label(
            f"Hoje: {completed_today} lembretes · Semana: Leitura {weekly_reading}/7 · Meditação {weekly_meditation}/7",
            "popover-note",
        )
    )
    any_week_record = False
    for day_value, record, completed_reminders in weekly_records[:4]:
        responses = record.get("reminders", {})
        if not (record.get("reading") or record.get("meditation") or responses):
            continue
        any_week_record = True
        reading_mark = "✓" if record.get("reading") else "—"
        meditation_mark = "✓" if record.get("meditation") else "—"
        stats_card.append(
            _label(
                f"{day_value.strftime('%a %d/%m')} · Leitura {reading_mark} · Meditação {meditation_mark} · {completed_reminders}",
                "holy-touch-history-line",
            )
        )
    if not any_week_record:
        stats_card.append(_label("Ainda não há registos nesta semana.", "popover-note"))
    today_page.append(stats_card)

    # ── Tab 2: Horários ──────────────────────────────────────────────────────
    schedule_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

    verse_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    verse_card.add_css_class("holy-touch-card")
    verse_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    verse_hdr_lbl = _label("Versículos diários", "holy-touch-card-title")
    verse_hdr_lbl.set_hexpand(True)
    verse_hdr.append(verse_hdr_lbl)
    verse_enabled = Gtk.Switch()
    verse_enabled.set_active(bool(settings.get("holy_touch_verses_enabled", True)))
    verse_enabled.set_valign(Gtk.Align.CENTER)
    verse_enabled.set_focus_on_click(False)
    verse_enabled.set_focusable(False)
    verse_enabled.set_tooltip_text("Ativar/desativar Daily Verses")
    verse_enabled.connect(
        "notify::active",
        lambda control, _pspec: settings.set("holy_touch_verses_enabled", control.get_active()),
    )
    verse_hdr.append(verse_enabled)
    verse_card.append(verse_hdr)
    verse_card.append(_label(f"Edição local: {TRANSLATION_NAME}", "popover-note"))

    verse_slots = normalized_slots(
        settings.get("holy_touch_verse_slots", []),
        [{"time": v, "enabled": True} for v in ("06:00", "12:00", "18:00", "00:00")],
        8,
    )
    for index, slot in enumerate(verse_slots):
        verse_card.append(
            _schedule_row(settings, "holy_touch_verse_slots", slot, index, f"Aviso {index + 1}")
        )
    schedule_page.append(verse_card)

    walk_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    walk_card.add_css_class("holy-touch-card")
    walk_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    walk_hdr_lbl = _label("Daily Walk", "holy-touch-card-title")
    walk_hdr_lbl.set_hexpand(True)
    walk_hdr.append(walk_hdr_lbl)
    walk_enabled = Gtk.Switch()
    walk_enabled.set_active(bool(settings.get("holy_touch_daily_walk_enabled", True)))
    walk_enabled.set_valign(Gtk.Align.CENTER)
    walk_enabled.set_focus_on_click(False)
    walk_enabled.set_focusable(False)
    walk_enabled.set_tooltip_text("Ativar/desativar Daily Walk")
    walk_enabled.connect(
        "notify::active",
        lambda control, _pspec: settings.set("holy_touch_daily_walk_enabled", control.get_active()),
    )
    walk_hdr.append(walk_enabled)
    walk_card.append(walk_hdr)

    walk_slots = normalized_slots(
        settings.get("holy_touch_walk_slots", []),
        [{"time": v, "enabled": True} for v in ("09:00", "15:00", "21:00")],
        3,
    )
    for index, slot in enumerate(walk_slots):
        walk_card.append(
            _schedule_row(settings, "holy_touch_walk_slots", slot, index, f"Lembrete {index + 1}")
        )
    schedule_page.append(walk_card)

    schedule_scroll = Gtk.ScrolledWindow()
    schedule_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    schedule_scroll.set_max_content_height(260)
    schedule_scroll.set_propagate_natural_height(True)
    schedule_scroll.set_child(schedule_page)

    # ── Tab 3: Versículos ────────────────────────────────────────────────────
    verses_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    history = settings.get("holy_touch_verse_history", [])
    favorites = settings.get("holy_touch_verse_favorites", [])
    history = (
        [
            v
            for v in history
            if isinstance(v, dict) and v.get("translation") == TRANSLATION_NAME
        ]
        if isinstance(history, list)
        else []
    )
    favorites = (
        [
            v
            for v in favorites
            if isinstance(v, dict) and v.get("translation") == TRANSLATION_NAME
        ]
        if isinstance(favorites, list)
        else []
    )

    if not history:
        empty_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        empty_card.add_css_class("holy-touch-card")
        empty_card.append(
            _label("Os versículos apresentados aparecerão aqui.", "popover-note")
        )
        verses_page.append(empty_card)

    for verse in reversed(history[-5:]):
        item = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        item.add_css_class("holy-touch-card")
        item.append(
            _label(
                f"{verse.get('reference', '')} · {verse.get('translation', '')}",
                "holy-touch-reference",
            )
        )
        item.append(_label(str(verse.get("text", ""))))

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        is_fav = any(
            isinstance(saved, dict) and saved.get("id") == verse.get("id")
            for saved in favorites
        )
        favorite_button = Gtk.Button(
            label="Remover favorito" if is_fav else "Guardar favorito"
        )
        favorite_button.set_focus_on_click(False)
        favorite_button.add_css_class("popover-action-button")

        def _on_toggle_fav(btn, selected=dict(verse)):
            saved = toggle_favorite(settings, selected)
            btn.set_label("Remover favorito" if saved else "Guardar favorito")

        favorite_button.connect("clicked", _on_toggle_fav)
        controls.append(favorite_button)

        book_id = str(verse.get("book_id", ""))
        chapter = int(verse.get("chapter", 0) or 0)
        if book_id and chapter > 0:
            context = Gtk.Button(label="Ler capítulo")
            context.set_focus_on_click(False)
            context.add_css_class("popover-action-button")
            context.set_tooltip_text("Abrir o capítulo completo guardado localmente")
            context.connect(
                "clicked",
                lambda button, b=book_id, c=chapter: _open_local_chapter(
                    button, b, c, on_bible_read
                ),
            )
            controls.append(context)

        source = Gtk.LinkButton.new_with_label(
            "https://www.gutenberg.org/ebooks/62383", "Fonte"
        )
        source.set_focus_on_click(False)
        source.set_tooltip_text("Edição de Lisboa de 1911 · Project Gutenberg #62383")
        controls.append(source)
        item.append(controls)
        verses_page.append(item)

    if favorites:
        fav_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        fav_card.add_css_class("holy-touch-card")
        fav_card.append(_label("Favoritos", "holy-touch-card-title"))
        for verse in reversed(favorites[-5:]):
            if isinstance(verse, dict):
                fav_card.append(
                    _label(
                        f"{verse.get('reference', '')} · {verse.get('translation', '')}",
                        "popover-note",
                    )
                )
        verses_page.append(fav_card)

    verses_scroll = Gtk.ScrolledWindow()
    verses_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    verses_scroll.set_max_content_height(260)
    verses_scroll.set_propagate_natural_height(True)
    verses_scroll.set_child(verses_page)

    # ── Bind tabs & stack ────────────────────────────────────────────────────
    pages = [
        ("today", "Hoje", today_page),
        ("schedule", "Horários", schedule_scroll),
        ("verses", "Versículos", verses_scroll),
    ]
    tab_buttons: list[Gtk.ToggleButton] = []
    first_tab = None

    for idx, (page_id, label, widget) in enumerate(pages):
        stack.add_named(widget, page_id)
        tab = Gtk.ToggleButton(label=label)
        tab.set_focus_on_click(False)
        tab.add_css_class("tools-tab-btn")
        if first_tab is None:
            first_tab = tab
            tab.set_active(True)
        else:
            tab.set_group(first_tab)

        def _on_tab_toggled(btn, pid=page_id):
            if btn.get_active():
                stack.set_visible_child_name(pid)
                _animate_indicator_to(btn)

        tab.connect("toggled", _on_tab_toggled)
        tab_buttons.append(tab)
        tab_box.append(tab)

    tab_overlay.connect(
        "realize",
        lambda *_: GLib.idle_add(lambda: (_animate_indicator_to(tab_buttons[0], True), False)[1]),
    )
    root.connect(
        "destroy",
        lambda *_: GLib.source_remove(anim_state["id"]) if anim_state["id"] else None,
    )

    root.append(tab_overlay)
    root.append(stack)
    return root
