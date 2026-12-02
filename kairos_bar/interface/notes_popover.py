"""Ruled-notebook Notes popover for Kairos Bar."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Gtk, Pango

from kairos_bar.core.notes import Note, NotesStore
from kairos_bar.core.theme import THEME_WHITE

# Solid opaque colors for the ruled notebook paper (no RGBA transparency)
_DARK_PAPER_RGB = (24 / 255.0, 26 / 255.0, 24 / 255.0)       # #181A18
_DARK_RULE_RGB = (56 / 255.0, 61 / 255.0, 56 / 255.0)        # #383D38 (clear grey lines)
_WHITE_PAPER_RGB = (1.0, 1.0, 1.0)                           # #FFFFFF
_WHITE_RULE_RGB = (214 / 255.0, 219 / 255.0, 214 / 255.0)    # #D6DBD6 (subtle grey lines)


def _enable_widget_focus(widget: Gtk.Widget) -> None:
    """Ensure clicks inside an X11 dock popover focus the input widget."""
    def focus_now() -> None:
        root = widget.get_root()
        if isinstance(root, Gtk.Window):
            root.present()
            root.set_focus(widget)
        widget.grab_focus()

    focus = Gtk.EventControllerFocus()
    focus.connect("enter", lambda *_args: focus_now())
    widget.add_controller(focus)

    click = Gtk.GestureClick()
    click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    click.connect("pressed", lambda *_args: focus_now())
    widget.add_controller(click)


class RuledPaperArea(Gtk.DrawingArea):
    """Draws solid paper and horizontal ruled lines aligned with a Gtk.TextView."""

    def __init__(self, text_view: Gtk.TextView, scroller: Gtk.ScrolledWindow, mode: str) -> None:
        super().__init__()
        self._text_view = text_view
        self._scroller = scroller
        self._mode = mode
        self.set_can_target(False)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self._on_draw)

        vadj = scroller.get_vadjustment()
        if vadj is not None:
            vadj.connect("value-changed", lambda _a: self.queue_draw())

    @property
    def mode(self) -> str:
        return self._mode

    def set_theme(self, mode: str) -> None:
        self._mode = mode
        self.queue_draw()

    def _line_height(self) -> float:
        try:
            ctx = self._text_view.get_pango_context()
            metrics = ctx.get_metrics(ctx.get_font_description(), None)
            height = (metrics.get_ascent() + metrics.get_descent()) / Pango.SCALE
            if height > 6:
                return float(height)
        except Exception:
            pass
        return 20.0

    def _on_draw(self, _area, ctx, width: int, height: int) -> None:
        is_white = self._mode == THEME_WHITE
        paper_rgb = _WHITE_PAPER_RGB if is_white else _DARK_PAPER_RGB
        rule_rgb = _WHITE_RULE_RGB if is_white else _DARK_RULE_RGB

        ctx.set_source_rgb(*paper_rgb)
        ctx.rectangle(0, 0, width, height)
        ctx.fill()

        line_h = self._line_height()
        vadj = self._scroller.get_vadjustment()
        scroll_y = vadj.get_value() if vadj is not None else 0.0
        top_margin = float(self._text_view.get_top_margin())

        # Start first rule at the baseline/bottom of the first text line
        offset = (top_margin - scroll_y) % line_h
        if offset <= 2.0:
            offset += line_h

        ctx.set_source_rgb(*rule_rgb)
        ctx.set_line_width(1.0)
        y = offset
        while y < height:
            y_snap = int(round(y)) + 0.5
            ctx.move_to(10.0, y_snap)
            ctx.line_to(max(10.0, float(width) - 10.0), y_snap)
            y += line_h
        ctx.stroke()


class NotesPopoverController:
    """Controller bound to an open Notes popover instance."""

    DEBOUNCE_MS = 450

    def __init__(self, store: NotesStore, initial_theme: str) -> None:
        self.store = store
        self._theme = initial_theme
        self._save_timer_id = 0
        self._dirty = False
        self._loading = False
        self._current_note_id: str | None = None

        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.root.add_css_class("popover-content")
        self.root.add_css_class("notes-panel")

        # ── Header ───────────────────────────────────────────────────────────
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self._list_toggle_btn = Gtk.Button()
        self._list_toggle_btn.set_focus_on_click(False)
        self._list_toggle_btn.set_tooltip_text("Ver lista de notas")
        list_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        list_icon = Gtk.Image.new_from_icon_name("book-symbolic")
        list_icon.set_pixel_size(14)
        self._list_btn_label = Gtk.Label(label="Notas")
        list_box.append(list_icon)
        list_box.append(self._list_btn_label)
        self._list_toggle_btn.set_child(list_box)
        self._list_toggle_btn.connect("clicked", self._on_toggle_view)
        header.append(self._list_toggle_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        header.append(spacer)

        new_btn = Gtk.Button()
        new_btn.set_focus_on_click(False)
        new_btn.set_tooltip_text("Nova nota")
        new_icon = Gtk.Image.new_from_icon_name("plus-symbolic")
        new_icon.set_pixel_size(14)
        new_btn.set_child(new_icon)
        new_btn.connect("clicked", self._on_new_note)
        header.append(new_btn)

        self._delete_btn = Gtk.Button()
        self._delete_btn.set_focus_on_click(False)
        self._delete_btn.set_tooltip_text("Apagar nota")
        del_icon = Gtk.Image.new_from_icon_name("trash-2-symbolic")
        del_icon.set_pixel_size(14)
        self._delete_btn.set_child(del_icon)
        self._delete_btn.connect("clicked", self._on_request_delete)
        header.append(self._delete_btn)

        self.root.append(header)

        # ── Inline delete confirmation bar ───────────────────────────────────
        self._confirm_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._confirm_bar.add_css_class("notes-confirm-bar")
        self._confirm_bar.set_visible(False)

        confirm_lbl = Gtk.Label(label="Apagar esta nota?")
        confirm_lbl.set_xalign(0)
        confirm_lbl.set_hexpand(True)
        self._confirm_bar.append(confirm_lbl)

        cancel_del_btn = Gtk.Button(label="Cancelar")
        cancel_del_btn.set_focus_on_click(False)
        cancel_del_btn.connect("clicked", lambda _b: self._confirm_bar.set_visible(False))
        self._confirm_bar.append(cancel_del_btn)

        confirm_del_btn = Gtk.Button(label="Apagar")
        confirm_del_btn.set_focus_on_click(False)
        confirm_del_btn.add_css_class("suggested-action")
        confirm_del_btn.connect("clicked", self._on_confirm_delete)
        self._confirm_bar.append(confirm_del_btn)

        self.root.append(self._confirm_bar)

        # ── Stack: editor | list ─────────────────────────────────────────────
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_transition_duration(140)
        self._stack.set_hhomogeneous(True)
        self._stack.set_vhomogeneous(False)

        # Editor view
        editor_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        self._title_entry = Gtk.Entry()
        self._title_entry.add_css_class("notes-title-entry")
        self._title_entry.set_placeholder_text("Título da nota")
        self._title_entry.set_editable(True)
        self._title_entry.set_focusable(True)
        self._title_entry.set_focus_on_click(True)
        _enable_widget_focus(self._title_entry)
        self._title_entry.connect("changed", self._on_content_changed)
        editor_box.append(self._title_entry)

        notebook_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        notebook_frame.add_css_class("notes-notebook-frame")
        notebook_frame.set_overflow(Gtk.Overflow.HIDDEN)

        self._text_view = Gtk.TextView()
        self._text_view.add_css_class("notes-textview")
        self._text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._text_view.set_editable(True)
        self._text_view.set_cursor_visible(True)
        self._text_view.set_focusable(True)
        self._text_view.set_left_margin(14)
        self._text_view.set_right_margin(14)
        self._text_view.set_top_margin(8)
        self._text_view.set_bottom_margin(10)
        _enable_widget_focus(self._text_view)

        self._buffer = self._text_view.get_buffer()
        self._buffer.connect("changed", self._on_content_changed)

        editor_scroll = Gtk.ScrolledWindow()
        editor_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        editor_scroll.set_min_content_width(340)
        editor_scroll.set_min_content_height(320)
        editor_scroll.set_max_content_height(440)
        editor_scroll.set_propagate_natural_width(True)
        editor_scroll.set_propagate_natural_height(True)
        editor_scroll.set_child(self._text_view)

        self.paper = RuledPaperArea(self._text_view, editor_scroll, self._theme)

        overlay = Gtk.Overlay()
        overlay.set_child(self.paper)
        overlay.add_overlay(editor_scroll)
        overlay.set_measure_overlay(editor_scroll, True)
        notebook_frame.append(overlay)
        editor_box.append(notebook_frame)

        self._stack.add_named(editor_box, "editor")

        # List view
        list_scroll = Gtk.ScrolledWindow()
        list_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scroll.set_min_content_width(340)
        list_scroll.set_min_content_height(300)
        list_scroll.set_max_content_height(420)
        list_scroll.set_propagate_natural_width(True)
        list_scroll.set_propagate_natural_height(True)

        self._notes_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        list_scroll.set_child(self._notes_list_box)
        self._stack.add_named(list_scroll, "list")

        self.root.append(self._stack)

        # ── Footer status ────────────────────────────────────────────────────
        self._status_label = Gtk.Label(label="Guardado localmente")
        self._status_label.set_xalign(0)
        self._status_label.add_css_class("dim-label")
        self.root.append(self._status_label)

        # Load active note
        active = self.store.ensure_active_note()
        self._load_note(active)
        self._dirty = not self.store.last_save_succeeded
        if self.store.last_load_warning:
            self._status_label.set_text(self.store.last_load_warning)
        elif not self.store.last_save_succeeded:
            self._show_save_error()

    # ── Theme updates ────────────────────────────────────────────────────────

    def apply_theme(self, mode: str) -> None:
        """Update notebook appearance immediately without losing any content."""
        self._theme = mode
        self.paper.set_theme(mode)

    # ── Note loading & saving ────────────────────────────────────────────────

    def _load_note(self, note: Note) -> None:
        self._loading = True
        try:
            self._current_note_id = note.id
            self._title_entry.set_text(note.title)
            self._buffer.set_text(note.content)
            self._dirty = False
            self._confirm_bar.set_visible(False)
            self._status_label.set_text("Guardado localmente")
            self._status_label.set_tooltip_text(None)
        finally:
            self._loading = False

    def _on_content_changed(self, *_args) -> None:
        if self._loading or self._current_note_id is None:
            return
        self._dirty = True
        self._status_label.set_text("A guardar…")
        self._schedule_autosave()

    def _schedule_autosave(self) -> None:
        if self._save_timer_id:
            GLib.source_remove(self._save_timer_id)
        self._save_timer_id = GLib.timeout_add(self.DEBOUNCE_MS, self._on_autosave_timer)

    def _on_autosave_timer(self) -> bool:
        self._save_timer_id = 0
        self.flush_save()
        return GLib.SOURCE_REMOVE

    def _show_save_error(self) -> None:
        detail = self.store.last_save_error
        self._status_label.set_text("Não foi possível guardar; alterações pendentes.")
        self._status_label.set_tooltip_text(detail)

    def flush_save(self) -> bool:
        """Persist any pending edits immediately."""
        if self._save_timer_id:
            GLib.source_remove(self._save_timer_id)
            self._save_timer_id = 0
        if not self._dirty or self._current_note_id is None:
            return True
        start, end = self._buffer.get_bounds()
        content = self._buffer.get_text(start, end, False)
        title = self._title_entry.get_text().strip() or "Sem título"
        self.store.update_note(self._current_note_id, title=title, content=content)
        if not self.store.last_save_succeeded:
            self._show_save_error()
            return False
        self._dirty = False
        self._status_label.set_text("Guardado localmente")
        self._status_label.set_tooltip_text(None)
        return True

    # ── Actions ──────────────────────────────────────────────────────────────

    def _on_toggle_view(self, _btn: Gtk.Button) -> None:
        if self._stack.get_visible_child_name() == "list":
            self._stack.set_visible_child_name("editor")
            self._list_btn_label.set_text("Notas")
        else:
            if not self.flush_save():
                return
            self._rebuild_notes_list()
            self._stack.set_visible_child_name("list")
            self._list_btn_label.set_text("Escrever")

    def _on_new_note(self, _btn: Gtk.Button) -> None:
        if not self.flush_save():
            return
        count = len(self.store.list_notes()) + 1
        note = self.store.create_note(title=f"Nota {count}", content="")
        self._load_note(note)
        if not self.store.last_save_succeeded:
            self._dirty = True
            self._show_save_error()
        self._stack.set_visible_child_name("editor")
        self._list_btn_label.set_text("Notas")
        self._text_view.grab_focus()

    def _on_request_delete(self, _btn: Gtk.Button) -> None:
        self._confirm_bar.set_visible(not self._confirm_bar.get_visible())

    def _on_confirm_delete(self, _btn: Gtk.Button) -> None:
        if not self.flush_save():
            return
        self._confirm_bar.set_visible(False)
        if self._current_note_id is None:
            return
        if self._save_timer_id:
            GLib.source_remove(self._save_timer_id)
            self._save_timer_id = 0
        self._dirty = False
        if not self.store.delete_note(self._current_note_id):
            if not self.store.last_save_succeeded:
                self._show_save_error()
            return
        next_note = self.store.ensure_active_note()
        self._load_note(next_note)
        if not self.store.last_save_succeeded:
            self._dirty = True
            self._show_save_error()
        if self._stack.get_visible_child_name() == "list":
            self._rebuild_notes_list()

    def _rebuild_notes_list(self) -> None:
        child = self._notes_list_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._notes_list_box.remove(child)
            child = nxt

        for note in self.store.list_notes():
            btn = Gtk.Button()
            btn.set_focus_on_click(False)
            btn.add_css_class("notes-list-row")
            if note.id == self._current_note_id:
                btn.add_css_class("notes-list-row-active")

            row_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            title_lbl = Gtk.Label(label=note.title or "Sem título")
            title_lbl.set_xalign(0)
            title_lbl.set_ellipsize(3)
            preview = note.content.strip().splitlines()[0] if note.content.strip() else "Nota vazia"
            prev_lbl = Gtk.Label(label=preview)
            prev_lbl.set_xalign(0)
            prev_lbl.set_ellipsize(3)
            prev_lbl.add_css_class("dim-label")
            row_box.append(title_lbl)
            row_box.append(prev_lbl)
            btn.set_child(row_box)
            btn.connect("clicked", self._on_select_note, note.id)
            self._notes_list_box.append(btn)

    def _on_select_note(self, _btn: Gtk.Button, note_id: str) -> None:
        if not self.flush_save():
            return
        note = self.store.get_note(note_id)
        if note is not None:
            self.store.set_active_note(note.id)
            if not self.store.last_save_succeeded:
                self._show_save_error()
                return
            self._load_note(note)
        self._stack.set_visible_child_name("editor")
        self._list_btn_label.set_text("Notas")

    def cleanup(self) -> None:
        """Flush pending edits when the popover closes."""
        self.flush_save()


def build_notes_popover(
    store: NotesStore,
    theme_mode: str,
    on_controller_created: Callable[[NotesPopoverController], None] | None = None,
) -> tuple[Gtk.Widget, Callable[[], None]]:
    """Build the Notes popover content and return (widget, cleanup_callback)."""
    controller = NotesPopoverController(store, theme_mode)
    if on_controller_created is not None:
        on_controller_created(controller)
    return controller.root, controller.cleanup
