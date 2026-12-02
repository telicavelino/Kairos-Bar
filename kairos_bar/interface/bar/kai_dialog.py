"""GTK presentation layer for Kai's anchored message bubble."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from kairos_bar.core.kai_messages import KaiMessage, KaiMessageAction, KaiMessageQueue


class KaiDialog(Gtk.Popover):
    """A small, animated popover attached to Kai's moving DrawingArea."""

    WATCH_INTERVAL_MS = 200
    FADE_MS = 120

    def __init__(
        self,
        kai_widget: Gtk.Widget,
        queue: KaiMessageQueue,
        *,
        bar_position: str = "bottom",
        is_available: Callable[[], bool] | None = None,
        on_action: Callable[[KaiMessageAction, KaiMessage], None] | None = None,
    ) -> None:
        super().__init__()
        self._kai = kai_widget
        self._queue = queue
        self._is_available = is_available or (lambda: True)
        self._on_action = on_action
        self._shown_message_id: str | None = None
        self._timer_id = 0
        self._watch_id = 0
        self._close_id = 0
        self._remaining_ms: int | None = None
        self._deadline: float | None = None
        self._ignore_closed = False
        self._action_after_close: tuple[KaiMessageAction, KaiMessage] | None = None
        self._shutdown = False
        self._title_label: Gtk.Label | None = None
        self._body_label: Gtk.Label | None = None
        self._actions_row: Gtk.Box | None = None
        self._expression_token: str | None = None

        self.add_css_class("kai-dialog")
        self.set_parent(kai_widget)
        self.set_autohide(True)
        self.set_can_focus(True)
        self.set_has_arrow(True)
        self.set_position(
            Gtk.PositionType.TOP if bar_position == "bottom" else Gtk.PositionType.BOTTOM
        )
        self.set_offset(0, -4 if bar_position == "bottom" else 4)

        self._revealer = Gtk.Revealer()
        self._revealer.set_transition_type(Gtk.RevealerTransitionType.CROSSFADE)
        self._revealer.set_transition_duration(self.FADE_MS)
        self._card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self._card.add_css_class("kai-dialog-card")
        self._revealer.set_child(self._card)
        self.set_child(self._revealer)

        key_controller = Gtk.EventControllerKey()
        key_controller.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_controller)
        self.connect("closed", self._on_closed)

    @property
    def message_queue(self) -> KaiMessageQueue:
        return self._queue

    def enqueue(self, message: KaiMessage) -> bool:
        accepted = self._queue.enqueue(message)
        if accepted:
            self._ensure_watch()
            self._refresh()
        return accepted

    def dismiss_sources(self, sources: set[str] | frozenset[str]) -> int:
        previous = self._queue.current
        removed = self._queue.dismiss_sources(sources)
        if not removed:
            return 0
        current = self._queue.current
        if previous is not None and (current is None or current.id != previous.id):
            self._cancel_timeout(preserve=False)
            self._release_message_expression()
            self._release_kai_dialog_hold()
            self._shown_message_id = None
        self._refresh()
        return removed

    def update_position(self, bar_position: str) -> None:
        self.set_position(
            Gtk.PositionType.TOP if bar_position == "bottom" else Gtk.PositionType.BOTTOM
        )
        self.set_offset(0, -4 if bar_position == "bottom" else 4)

    def _ensure_watch(self) -> None:
        if not self._watch_id and not self._shutdown:
            self._watch_id = GLib.timeout_add(self.WATCH_INTERVAL_MS, self._watch)

    def _watch(self) -> bool:
        self._watch_id = 0
        if self._shutdown or (
            self._queue.current is None and self._queue.pending_count == 0
        ):
            return GLib.SOURCE_REMOVE
        self._refresh()
        self._ensure_watch()
        return GLib.SOURCE_REMOVE

    def _refresh(self) -> None:
        if self._shutdown:
            return
        available = bool(self._is_available())
        if available != self._queue.available:
            self._queue.set_available(available)
        if not available:
            self._suspend_visible_dialog()
            return

        message = self._queue.current
        if message is None:
            self._shown_message_id = None
            self._cancel_timeout(preserve=False)
            self._release_kai_dialog_hold()
            if self.get_visible():
                self._hide_without_dismissing()
            return

        if message.id != self._shown_message_id:
            self._populate(message)
        if not self.get_visible():
            self._revealer.set_reveal_child(True)
            self.popup()
        self._hold_kai_for_question(message)
        if message.id != self._shown_message_id:
            self._shown_message_id = message.id
        self._schedule_message_timeout(message)

    def _populate(self, message: KaiMessage) -> None:
        self._cancel_timeout(preserve=False)
        self._release_message_expression()
        self._shown_message_id = message.id
        self.set_autohide(not message.interactive)

        child = self._card.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self._card.remove(child)
            child = next_child

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label=message.title)
        title.add_css_class("kai-dialog-title")
        title.set_xalign(0)
        title.set_hexpand(True)
        title.set_ellipsize(3)
        self._title_label = title
        header.append(title)

        close = Gtk.Button.new_from_icon_name("x-symbolic")
        close.add_css_class("kai-dialog-close")
        close.set_focus_on_click(False)
        close.set_tooltip_text("Fechar mensagem")
        close.connect("clicked", lambda _button, msg=message: self._dismiss(msg))
        header.append(close)
        self._card.append(header)

        body = Gtk.Label(label=message.body)
        body.add_css_class("kai-dialog-body")
        body.set_xalign(0)
        body.set_wrap(True)
        body.set_max_width_chars(38)
        body.set_selectable(True)
        self._body_label = body
        self._card.append(body)

        if message.category.value == "BIBLE_VERSE":
            translation = Gtk.Label(label="Almeida (1911)")
            translation.add_css_class("kai-dialog-source")
            translation.set_xalign(0)
            self._card.append(translation)

        if message.actions:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
            row.add_css_class("kai-dialog-actions")
            row.set_halign(Gtk.Align.END)
            self._actions_row = row
            for action in message.actions:
                button = Gtk.Button(label=action.label)
                button.add_css_class("kai-dialog-action")
                button.set_focus_on_click(False)
                button.connect(
                    "clicked",
                    lambda _button, act=action, msg=message: self._activate_action(act, msg),
                )
                row.append(button)
            self._card.append(row)
        else:
            self._actions_row = None

        self._apply_message_expression(message)

        self._revealer.set_reveal_child(False)
        self._revealer.set_reveal_child(True)

    def _apply_message_expression(self, message: KaiMessage) -> None:
        animator = getattr(self._kai, "animator", None)
        if animator is None or not message.expression:
            return
        token = f"dialog:{message.id}"
        animator.set_behavior_expression(
            token,
            message.expression,
            message.expression_priority
            if message.expression_priority is not None
            else message.effective_priority,
            duration_ms=message.effective_duration_ms,
        )
        self._expression_token = token

    def _release_message_expression(self) -> None:
        if self._expression_token is None:
            return
        animator = getattr(self._kai, "animator", None)
        if animator is not None:
            animator.release_behavior_expression(self._expression_token)
        self._expression_token = None

    def _hold_kai_for_question(self, message: KaiMessage) -> None:
        if message.interactive and hasattr(self._kai, "hold_movement"):
            # Processing/receive have a higher existing movement priority and
            # continue to own Kai; this only prevents a casual idle walk.
            self._kai.hold_movement("dialog", priority=20)
        elif hasattr(self._kai, "release_movement"):
            self._kai.release_movement("dialog")

    def _schedule_message_timeout(self, message: KaiMessage) -> None:
        if not self.get_visible():
            return
        if self._timer_id and self._deadline is not None:
            if self._shown_message_id == message.id:
                return
        self._cancel_timeout(preserve=False)
        duration = message.effective_duration_ms
        if duration is None:
            return
        if self._remaining_ms is not None and self._shown_message_id == message.id:
            duration = self._remaining_ms
        self._remaining_ms = None
        self._deadline = GLib.get_monotonic_time() / 1_000 + duration
        self._timer_id = GLib.timeout_add(duration, self._expire, message.id)

    def _cancel_timeout(self, *, preserve: bool) -> None:
        if self._timer_id:
            GLib.source_remove(self._timer_id)
            self._timer_id = 0
        if preserve and self._deadline is not None:
            remaining = round((self._deadline - GLib.get_monotonic_time() / 1_000) * 1_000)
            self._remaining_ms = max(1, remaining)
        elif not preserve:
            self._remaining_ms = None
        self._deadline = None

    def _expire(self, message_id: str) -> bool:
        self._timer_id = 0
        self._deadline = None
        message = self._queue.current
        if message is not None and message.id == message_id:
            self._dismiss(message)
        return GLib.SOURCE_REMOVE

    def _dismiss(self, message: KaiMessage) -> None:
        if self._queue.current is None or self._queue.current.id != message.id:
            return
        self._cancel_timeout(preserve=False)
        self._release_message_expression()
        self._release_kai_dialog_hold()
        self._queue.dismiss_current(message.id)
        self._action_after_close = None
        self._close_and_refresh()

    def _activate_action(self, action: KaiMessageAction, message: KaiMessage) -> None:
        if self._queue.current is None or self._queue.current.id != message.id:
            return
        if action.name == "application" and self._on_action is not None:
            self._cancel_timeout(preserve=False)
            self._release_kai_dialog_hold()
            self._on_action(action, message)
            feedback = {
                "holy-touch-complete": "Resposta registada.",
                "holy-touch-not-yet": "Resposta registada.",
                "holy-touch-snooze": "Lembrete adiado por 10 minutos.",
                "holy-touch-favorite": "Estado de favorito atualizado.",
            }.get(action.target, "Ação concluída.")
            if self._title_label is not None:
                self._title_label.set_text("Registado")
            if self._body_label is not None:
                self._body_label.set_text(feedback)
                self._body_label.add_css_class("kai-dialog-feedback")
            if self._actions_row is not None:
                self._actions_row.set_visible(False)
            self._deadline = GLib.get_monotonic_time() / 1_000 + 1.4
            self._timer_id = GLib.timeout_add(1_400, self._expire, message.id)
            return
        self._cancel_timeout(preserve=False)
        self._release_message_expression()
        self._release_kai_dialog_hold()
        self._queue.dismiss_current(message.id)
        self._action_after_close = (action, message)
        self._close_and_refresh()

    def _close_and_refresh(self) -> None:
        if self.get_visible():
            self._ignore_closed = True
            self._revealer.set_reveal_child(False)
            if self._close_id:
                GLib.source_remove(self._close_id)
            self._close_id = GLib.timeout_add(self.FADE_MS, self._finish_close)
        else:
            if not self._finish_action():
                self._refresh()

    def _finish_close(self) -> bool:
        self._close_id = 0
        if self.get_visible():
            self.popdown()
        return GLib.SOURCE_REMOVE

    def _finish_action(self) -> bool:
        action = self._action_after_close
        self._action_after_close = None
        if action is not None and self._on_action is not None:
            GLib.idle_add(self._dispatch_action, *action)
            return True
        return False

    def _dispatch_action(self, action: KaiMessageAction, message: KaiMessage) -> bool:
        if not self._shutdown and self._on_action is not None:
            self._on_action(action, message)
        self._refresh()
        return GLib.SOURCE_REMOVE

    def _suspend_visible_dialog(self) -> None:
        if self.get_visible():
            self._cancel_timeout(preserve=True)
            self._ignore_closed = True
            self._revealer.set_reveal_child(False)
            if self._close_id:
                GLib.source_remove(self._close_id)
            self._close_id = GLib.timeout_add(self.FADE_MS, self._finish_close)

    def _hide_without_dismissing(self) -> None:
        self._cancel_timeout(preserve=True)
        self._release_kai_dialog_hold()
        self._ignore_closed = True
        self.popdown()

    def _on_closed(self, _popover: Gtk.Popover) -> None:
        if self._close_id:
            GLib.source_remove(self._close_id)
            self._close_id = 0
        if self._ignore_closed:
            self._ignore_closed = False
        else:
            self._queue.dismiss_current()
            self._cancel_timeout(preserve=False)
            self._release_message_expression()
            self._release_kai_dialog_hold()
        if not self._finish_action():
            self._refresh()

    def _release_kai_dialog_hold(self) -> None:
        if hasattr(self._kai, "release_movement"):
            self._kai.release_movement("dialog")

    def _on_key_pressed(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape and self._queue.current is not None:
            self._dismiss(self._queue.current)
            return True
        return False

    def shutdown(self) -> None:
        self._shutdown = True
        self._cancel_timeout(preserve=False)
        self._release_message_expression()
        for name in ("_watch_id", "_close_id"):
            source_id = getattr(self, name)
            if source_id:
                GLib.source_remove(source_id)
                setattr(self, name, 0)
        self._release_kai_dialog_hold()
        if self.get_visible():
            self.popdown()
        if self.get_parent() is not None:
            self.unparent()
