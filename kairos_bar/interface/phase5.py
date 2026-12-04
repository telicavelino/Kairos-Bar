"""Kairos Flow profile manager UI — focus-safe, no DropDown."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from kairos_bar.core.kairos_flow import DEFAULT_PROFILES, get_profiles
from kairos_bar.core.settings import DEFAULTS

FLOW_MODULES = {
    "launcher": "Pesquisa rápida",
    "clipboard": "Clipboard",
    "media": "Música",
    "color_picker": "Seletor de cor",
    "timer": "Timer",
    "reminders": "Lembretes",
    "tools": "Ferramentas",
    "kairos_flow": "Kairos Flow",
    "holy_touch": "Holy Touch",
    "bible": "Bíblia",
    "notes": "Notas",
}

# Icons per module (Lucide names already in assets)
MODULE_ICONS = {
    "launcher": "search-symbolic",
    "clipboard": "clipboard-symbolic",
    "media": "eighth-note-symbolic",
    "color_picker": "kairos-pipette-symbolic",
    "timer": "kairos-timer-symbolic",
    "reminders": "bell-symbolic",
    "tools": "wrench-symbolic",
    "kairos_flow": "flower-symbolic",
    "holy_touch": "holy-touch-symbolic",
    "bible": "bible-symbolic",
    "notes": "notebook-pen-symbolic",
}


def _make_icon_btn(icon: str, tooltip: str, size: int = 14) -> Gtk.Button:
    btn = Gtk.Button()
    btn.set_focus_on_click(False)
    btn.set_tooltip_text(tooltip)
    img = Gtk.Image.new_from_icon_name(icon)
    img.set_pixel_size(size)
    img.add_css_class("module-icon")
    btn.set_child(img)
    btn.add_css_class("flow-icon-btn")
    return btn


def build_kairos_flow(settings, on_profile_selected):
    # ── State ────────────────────────────────────────────────────────────────
    profiles = get_profiles(settings)
    state = {
        "selected_index": 0,
        "editing": False,   # True when the edit form is visible
        "status_timer": 0,
    }

    # ── Root ─────────────────────────────────────────────────────────────────
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    root.add_css_class("popover-content")
    root.add_css_class("flow-panel")
    root.set_size_request(300, -1)

    # ── Heading ──────────────────────────────────────────────────────────────
    heading_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    heading_row.add_css_class("flow-heading-row")
    title = Gtk.Label(label="Kairos Flow")
    title.set_xalign(0)
    title.set_hexpand(True)
    title.add_css_class("popover-heading")
    heading_row.append(title)
    new_btn = _make_icon_btn("plus-symbolic", "Novo perfil")
    new_btn.add_css_class("flow-action-btn")
    heading_row.append(new_btn)
    root.append(heading_row)

    note = Gtk.Label(label="Seleciona um perfil para ativá-lo ou edita os módulos visíveis.")
    note.set_xalign(0)
    note.set_wrap(True)
    note.add_css_class("popover-note")
    note.add_css_class("flow-intro-note")
    root.append(note)

    # ── Profile list ─────────────────────────────────────────────────────────
    profile_list_box = Gtk.ListBox()
    profile_list_box.set_selection_mode(Gtk.SelectionMode.NONE)
    profile_list_box.add_css_class("flow-profile-list")
    profile_list_box.set_focusable(False)

    profiles_scroll = Gtk.ScrolledWindow()
    profiles_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    profiles_scroll.set_min_content_height(80)
    profiles_scroll.set_max_content_height(160)
    profiles_scroll.set_propagate_natural_height(True)
    profiles_scroll.set_child(profile_list_box)
    root.append(profiles_scroll)

    # ── Separator ────────────────────────────────────────────────────────────
    sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
    sep.add_css_class("flow-sep")
    root.append(sep)

    # ── Edit form (hidden by default) ────────────────────────────────────────
    edit_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    edit_box.add_css_class("flow-edit-box")
    edit_box.set_visible(False)

    edit_heading = Gtk.Label(label="Editar perfil")
    edit_heading.set_xalign(0)
    edit_heading.add_css_class("flow-edit-heading")
    edit_box.append(edit_heading)

    name_entry = Gtk.Entry()
    from kairos_bar.interface.phase4 import _enable_entry_focus
    _enable_entry_focus(name_entry)
    name_entry.set_editable(True)
    name_entry.set_focusable(True)
    name_entry.set_focus_on_click(True)
    name_entry.set_placeholder_text("Nome do perfil")
    name_entry.add_css_class("flow-name-entry")
    edit_box.append(name_entry)

    # Module checkboxes in a 2-column grid
    modules_grid = Gtk.Grid()
    modules_grid.set_row_spacing(2)
    modules_grid.set_column_spacing(8)
    modules_grid.add_css_class("flow-modules-grid")
    checks: dict[str, Gtk.CheckButton] = {}
    module_items = list(FLOW_MODULES.items())
    for idx, (module, label) in enumerate(module_items):
        row_w = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        row_w.add_css_class("flow-module-check-row")
        icon_name = MODULE_ICONS.get(module, "circle-symbolic")
        icon_img = Gtk.Image.new_from_icon_name(icon_name)
        icon_img.set_pixel_size(12)
        icon_img.add_css_class("flow-module-icon")
        check = Gtk.CheckButton()
        check.set_focus_on_click(False)
        if module == "kairos_flow":
            check.set_active(True)
            check.set_sensitive(False)
            row_w.set_tooltip_text("Sempre visível para gerir perfis")
        check_lbl = Gtk.Label(label=label)
        check_lbl.set_xalign(0)
        check_lbl.add_css_class("flow-module-label")
        row_w.append(icon_img)
        row_w.append(check)
        row_w.append(check_lbl)
        col = idx % 2
        grid_row = idx // 2
        modules_grid.attach(row_w, col, grid_row, 1, 1)
        checks[module] = check
    edit_box.append(modules_grid)

    # Edit actions
    edit_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    edit_actions.add_css_class("flow-edit-actions")
    save_btn = Gtk.Button(label="Guardar")
    save_btn.add_css_class("flow-save-btn")
    cancel_btn = Gtk.Button(label="Cancelar")
    cancel_btn.add_css_class("flow-cancel-btn")
    edit_actions.append(save_btn)
    edit_actions.append(cancel_btn)
    edit_box.append(edit_actions)

    root.append(edit_box)

    # ── Status label ─────────────────────────────────────────────────────────
    status = Gtk.Label(label="")
    status.set_xalign(0)
    status.set_wrap(True)
    status.add_css_class("popover-note")
    status.add_css_class("flow-status")
    root.append(status)

    # ── Context suggestions row ───────────────────────────────────────────────
    suggestion_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    suggestion_row.add_css_class("flow-suggestion-row")
    suggestion_label = Gtk.Label(label="Sugestões contextuais (X11)")
    suggestion_label.set_xalign(0)
    suggestion_label.set_hexpand(True)
    suggestion_label.add_css_class("setting-label")
    suggestion_row.append(suggestion_label)
    suggestions = Gtk.Switch()
    suggestions.set_active(bool(settings.get("flow_context_suggestions", False)))
    suggestions.set_halign(Gtk.Align.END)
    suggestions.set_valign(Gtk.Align.CENTER)
    suggestions.set_focus_on_click(False)
    suggestions.set_focusable(False)
    suggestion_row.append(suggestions)
    root.append(suggestion_row)

    # ── Helpers ──────────────────────────────────────────────────────────────
    active_name = settings.get("active_flow_profile", "")

    def _cancel_status_timer() -> None:
        if state["status_timer"]:
            GLib.source_remove(state["status_timer"])
            state["status_timer"] = 0

    def _clear_status_later() -> None:
        _cancel_status_timer()

        def _clear() -> bool:
            state["status_timer"] = 0
            status.set_text("")
            return GLib.SOURCE_REMOVE

        state["status_timer"] = GLib.timeout_add(3000, _clear)

    root.connect("destroy", lambda *_: _cancel_status_timer())

    def _selected_modules() -> list[str]:
        return [m for m, ch in checks.items() if ch.get_active()]

    def _load_profile_into_form(index: int):
        if index < 0 or index >= len(profiles):
            return
        p = profiles[index]
        name_entry.set_text(p["name"])
        active_set = set(p.get("modules", []))
        for m, ch in checks.items():
            ch.set_active(m in active_set)

    row_widgets: list[dict] = []

    def _sync_active_states() -> None:
        current_active = settings.get("active_flow_profile", "")
        for item in row_widgets:
            is_active = item["name"] == current_active
            if is_active:
                item["name_lbl"].add_css_class("flow-profile-name-active")
                item["apply_btn"].add_css_class("flow-apply-active")
                item["apply_btn"].set_tooltip_text("Desativar perfil")
            else:
                item["name_lbl"].remove_css_class("flow-profile-name-active")
                item["apply_btn"].remove_css_class("flow-apply-active")
                item["apply_btn"].set_tooltip_text("Ativar perfil")

    def _rebuild_profile_list():
        row_widgets.clear()
        child = profile_list_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            profile_list_box.remove(child)
            child = nxt

        for i, prof in enumerate(profiles):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            row.add_css_class("flow-profile-row")

            name_lbl = Gtk.Label(label=prof["name"])
            name_lbl.set_xalign(0)
            name_lbl.set_hexpand(True)
            name_lbl.add_css_class("flow-profile-name")
            row.append(name_lbl)

            # Rounded-square module count badge
            mod_count = len(prof.get("modules", []))
            badge = Gtk.Label(label=f"{mod_count}")
            badge.set_valign(Gtk.Align.CENTER)
            badge.set_halign(Gtk.Align.CENTER)
            badge.set_size_request(22, 22)
            badge.add_css_class("flow-module-badge")
            row.append(badge)

            # Circle activation toggle button (empty -> green when active)
            apply_btn = Gtk.Button()
            apply_btn.set_focus_on_click(False)
            apply_btn.set_valign(Gtk.Align.CENTER)
            apply_btn.add_css_class("flow-icon-btn")
            apply_btn.add_css_class("flow-apply-btn")
            circle = Gtk.Box()
            circle.set_size_request(10, 10)
            circle.set_halign(Gtk.Align.CENTER)
            circle.set_valign(Gtk.Align.CENTER)
            circle.add_css_class("flow-circle-indicator")
            apply_btn.set_child(circle)
            row.append(apply_btn)

            # Edit button
            edit_btn = _make_icon_btn("pencil-symbolic", "Editar perfil", 12)
            edit_btn.set_valign(Gtk.Align.CENTER)
            edit_btn.add_css_class("flow-edit-btn")
            row.append(edit_btn)

            # Delete button
            del_btn = _make_icon_btn("trash-2-symbolic", "Eliminar perfil", 12)
            del_btn.set_valign(Gtk.Align.CENTER)
            del_btn.add_css_class("flow-del-btn")
            row.append(del_btn)

            list_row = Gtk.ListBoxRow()
            list_row.set_activatable(False)
            list_row.set_selectable(False)
            list_row.set_child(row)
            profile_list_box.append(list_row)

            row_widgets.append(
                {
                    "name": prof["name"],
                    "name_lbl": name_lbl,
                    "apply_btn": apply_btn,
                }
            )

            # Closures capture i
            def _on_apply(_btn, idx=i):
                if idx >= len(profiles):
                    return
                p = profiles[idx]
                active_now = settings.get("active_flow_profile", "")
                if p["name"] == active_now:
                    restore_modules = settings.get("pre_flow_visible_modules")
                    if not isinstance(restore_modules, list) or not restore_modules:
                        restore_modules = list(DEFAULTS["visible_modules"])
                    settings.set("active_flow_profile", "")
                    on_profile_selected("", restore_modules)
                    status.set_text(f"Perfil \"{p['name']}\" desativado.")
                else:
                    if not active_now:
                        settings.set(
                            "pre_flow_visible_modules",
                            list(settings.get("visible_modules", DEFAULTS["visible_modules"])),
                        )
                    settings.set("active_flow_profile", p["name"])
                    on_profile_selected(p["name"], p["modules"])
                    status.set_text(f"✓ Perfil \"{p['name']}\" ativado.")
                _clear_status_later()
                _sync_active_states()

            def _on_edit(_btn, idx=i):
                state["selected_index"] = idx
                state["editing"] = True
                _load_profile_into_form(idx)
                edit_heading.set_text(f"Editar · {profiles[idx]['name']}")
                edit_box.set_visible(True)
                note.set_visible(False)
                GLib.idle_add(name_entry.grab_focus)

            def _on_delete(_btn, idx=i):
                if idx >= len(profiles):
                    return
                removed = profiles.pop(idx)
                settings.set("flow_profiles", profiles)
                if settings.get("active_flow_profile") == removed["name"]:
                    settings.set("active_flow_profile", "")
                if not profiles:
                    profiles.extend(DEFAULT_PROFILES)
                state["selected_index"] = max(0, idx - 1)
                status.set_text(f"Perfil \"{removed['name']}\" eliminado.")
                _clear_status_later()
                _rebuild_profile_list()

            apply_btn.connect("clicked", _on_apply)
            edit_btn.connect("clicked", _on_edit)
            del_btn.connect("clicked", _on_delete)

        _sync_active_states()

    # ── New profile button ────────────────────────────────────────────────────
    def _on_new(_btn):
        state["selected_index"] = -1
        state["editing"] = True
        name_entry.set_text("")
        for ch in checks.values():
            ch.set_active(False)
        # Always keep kairos_flow checked
        checks["kairos_flow"].set_active(True)
        edit_heading.set_text("Novo perfil")
        edit_box.set_visible(True)
        note.set_visible(False)
        GLib.idle_add(name_entry.grab_focus)

    new_btn.connect("clicked", _on_new)

    # ── Save / Cancel ─────────────────────────────────────────────────────────
    def _on_save(_btn):
        name = name_entry.get_text().strip()
        if not name:
            status.set_text("⚠ Indica um nome para o perfil.")
            GLib.idle_add(name_entry.grab_focus)
            return
        module_list = _selected_modules()
        if "kairos_flow" not in module_list:
            module_list.append("kairos_flow")
            checks["kairos_flow"].set_active(True)
        updated = {"name": name, "modules": module_list}
        idx = state["selected_index"]
        existing = next((i for i, p in enumerate(profiles) if p["name"] == name), None)
        if idx == -1:
            # New profile
            if existing is not None:
                profiles[existing] = updated
            else:
                profiles.append(updated)
        else:
            # Editing existing — name may have changed
            old_name = profiles[idx]["name"] if idx < len(profiles) else ""
            if existing is not None and existing != idx:
                # Name collision with another profile
                status.set_text(f"⚠ Já existe um perfil com o nome \"{name}\".")
                return
            if idx < len(profiles):
                profiles[idx] = updated
            else:
                profiles.append(updated)
            # Update active profile name if it was the one being edited
            if settings.get("active_flow_profile") == old_name:
                settings.set("active_flow_profile", name)
        settings.set("flow_profiles", profiles)
        edit_box.set_visible(False)
        note.set_visible(True)
        state["editing"] = False
        status.set_text(f"✓ Perfil \"{name}\" guardado.")
        _clear_status_later()
        _rebuild_profile_list()

    def _on_cancel(_btn):
        edit_box.set_visible(False)
        note.set_visible(True)
        state["editing"] = False
        status.set_text("")

    save_btn.connect("clicked", _on_save)
    cancel_btn.connect("clicked", _on_cancel)
    name_entry.connect("activate", _on_save)

    # ── Suggestions switch ────────────────────────────────────────────────────
    def _on_suggestions_changed(switch, _prop):
        settings.set("flow_context_suggestions", switch.get_active())
        settings.set("flow_last_suggested", "")

    suggestions.connect("notify::active", _on_suggestions_changed)

    # ── Initial render ────────────────────────────────────────────────────────
    _rebuild_profile_list()

    return root
