"""Centralized macOS-inspired motion system for Kairos Bar (non-Kai UI).

Provides consistent easing curves, durations, accessibility reduced-motion
detection, and safe cancellable open/close transitions for GTK4 popovers,
dock surfaces, and internal controls.
"""

from __future__ import annotations

import logging
import time
import weakref
from typing import Callable

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

LOGGER = logging.getLogger(__name__)

# Standard macOS-inspired durations (milliseconds).
DURATION_MICRO_MS = 110
DURATION_FAST_MS = 140
DURATION_MEDIUM_MS = 190
DURATION_PANEL_MS = 260

# CSS cubic-bezier curves tuned after macOS Sonoma / Sequoia / Tahoe motion.
EASE_MACOS_OPEN = "cubic-bezier(0.22, 1.0, 0.36, 1.0)"
EASE_MACOS_CLOSE = "cubic-bezier(0.32, 0.0, 0.67, 0.0)"
EASE_MACOS_STANDARD = "cubic-bezier(0.25, 0.1, 0.25, 1.0)"

# Track active popover timers/tick callbacks so rapid open/close never leaks.
_CLOSE_TIMERS: weakref.WeakKeyDictionary[Gtk.Widget, int] = weakref.WeakKeyDictionary()
_ENTER_TIMERS: weakref.WeakKeyDictionary[Gtk.Widget, int] = weakref.WeakKeyDictionary()
_ENTER_TICKS: weakref.WeakKeyDictionary[Gtk.Widget, int] = weakref.WeakKeyDictionary()
_HOOKED_POPOVERS: weakref.WeakSet[Gtk.Popover] = weakref.WeakSet()
_MANUAL_CLOSING: weakref.WeakSet[Gtk.Popover] = weakref.WeakSet()
_AUTOHIDE_CLOSED: list[tuple[float, Gtk.Widget | None]] = []
_AUTOHIDE_SWITCH_WINDOW_SECONDS = 0.65
_MAX_PENDING_AUTOHIDE_CLOSES = 16


def is_reduced_motion() -> bool:
    """Return True when system/GTK animations are disabled."""
    try:
        gtk_settings = Gtk.Settings.get_default()
        if gtk_settings is not None:
            if not bool(gtk_settings.get_property("gtk-enable-animations")):
                return True
    except (TypeError, ValueError, AttributeError):
        pass

    try:
        source = Gio.SettingsSchemaSource.get_default()
        if source is not None and source.lookup("org.gnome.desktop.interface", True) is not None:
            iface = Gio.Settings.new("org.gnome.desktop.interface")
            if not iface.get_boolean("enable-animations"):
                return True
    except (GLib.Error, TypeError, ValueError):
        pass

    return False


def effective_duration(duration_ms: int) -> int:
    """Return 0 when reduced motion is requested, otherwise the duration."""
    if is_reduced_motion():
        return 0
    return max(0, int(duration_ms))


def configure_revealer(revealer: Gtk.Revealer, duration_ms: int = DURATION_MEDIUM_MS) -> None:
    """Apply consistent macOS duration to a Gtk.Revealer."""
    revealer.set_transition_duration(effective_duration(duration_ms))


def configure_stack(stack: Gtk.Stack, duration_ms: int = DURATION_MEDIUM_MS) -> None:
    """Apply consistent macOS duration to a Gtk.Stack."""
    stack.set_transition_duration(effective_duration(duration_ms))


def _cancel_timer(table: weakref.WeakKeyDictionary, widget: Gtk.Widget) -> None:
    source_id = table.pop(widget, 0)
    if source_id:
        try:
            GLib.source_remove(source_id)
        except (TypeError, ValueError):
            pass


def _cancel_tick(widget: Gtk.Widget) -> None:
    tick_id = _ENTER_TICKS.pop(widget, 0)
    if tick_id:
        try:
            widget.remove_tick_callback(tick_id)
        except (TypeError, ValueError):
            pass


def _sync_popover_origin_class(popover: Gtk.Popover) -> None:
    if popover.get_position() == Gtk.PositionType.BOTTOM:
        popover.add_css_class("kairos-origin-top")
        popover.remove_css_class("kairos-origin-bottom")
    else:
        popover.add_css_class("kairos-origin-bottom")
        popover.remove_css_class("kairos-origin-top")


def is_popover_closing(popover: Gtk.Popover | None) -> bool:
    """Return True while a popover is playing its exit transition."""
    if popover is None or not isinstance(popover, Gtk.Popover):
        return False
    return popover in _CLOSE_TIMERS or popover.has_css_class("kairos-popover-closing")


def is_popover_open(popover: Gtk.Popover | None) -> bool:
    """Return True only when the popover is visible and not currently closing."""
    if popover is None:
        return False
    return bool(popover.get_visible()) and not is_popover_closing(popover)


def _start_enter_transition(popover: Gtk.Popover) -> None:
    _cancel_tick(popover)
    _cancel_timer(_ENTER_TIMERS, popover)
    _sync_popover_origin_class(popover)

    if is_reduced_motion():
        popover.remove_css_class("kairos-popover-entering")
        return

    popover.add_css_class("kairos-popover-entering")
    state = {"frames": 0}

    def on_tick(widget: Gtk.Widget, _clock: object) -> bool:
        if not widget.get_visible():
            _ENTER_TICKS.pop(widget, None)
            widget.remove_css_class("kairos-popover-entering")
            return GLib.SOURCE_REMOVE
        if not widget.get_mapped():
            return GLib.SOURCE_CONTINUE
        state["frames"] += 1
        # Wait one mapped frame so GSK commits the initial entering style
        # before removing the class to trigger the CSS transition.
        if state["frames"] < 2:
            return GLib.SOURCE_CONTINUE
        _ENTER_TICKS.pop(widget, None)
        widget.remove_css_class("kairos-popover-entering")
        return GLib.SOURCE_REMOVE

    _ENTER_TICKS[popover] = popover.add_tick_callback(on_tick)


def attach_popover_motion(popover: Gtk.Popover) -> None:
    """Attach safe, cancellable open/close animation hooks to a Gtk.Popover."""
    if not isinstance(popover, Gtk.Popover) or popover in _HOOKED_POPOVERS:
        return
    _HOOKED_POPOVERS.add(popover)
    popover.add_css_class("kairos-animated-popover")
    _sync_popover_origin_class(popover)

    def on_visible(widget: Gtk.Popover, _pspec: object) -> None:
        _cancel_timer(_CLOSE_TIMERS, widget)
        widget.remove_css_class("kairos-popover-closing")
        widget.set_can_target(True)

        if not widget.get_visible():
            _cancel_tick(widget)
            widget.remove_css_class("kairos-popover-entering")
            return

        _start_enter_transition(widget)

    def on_cleanup(widget: Gtk.Popover, *_args: object) -> None:
        _cancel_timer(_CLOSE_TIMERS, widget)
        _cancel_timer(_ENTER_TIMERS, widget)
        _cancel_tick(widget)
        widget.remove_css_class("kairos-popover-entering")
        widget.remove_css_class("kairos-popover-closing")
        widget.set_can_target(True)

    def on_closed(widget: Gtk.Popover) -> None:
        # Record every dismissal. The passthrough handler compares the released
        # button with this anchor: it ignores the original anchor click but
        # replays a click on a different taskbar button.
        _MANUAL_CLOSING.discard(widget)
        on_cleanup(widget)
        _record_autohide_close(widget.get_parent())

    popover.connect("notify::visible", on_visible)
    popover.connect("notify::position", lambda w, _p: _sync_popover_origin_class(w))
    popover.connect("closed", on_closed)
    popover.connect("destroy", on_cleanup)


def popup_popover(popover: Gtk.Popover) -> None:
    """Open a popover safely, reversing an in-progress close when necessary."""
    attach_popover_motion(popover)

    # A closing popover remains visible until its exit timer completes. If the
    # user clicks its anchor again during that interval, reverse the animation
    # in place instead of asking GTK/GDK to present an already-presented popup.
    # Reuse the existing native popup while it is visible; only call popup()
    # after GTK has completed the previous close and hidden the widget.
    was_visible = popover.get_visible()
    was_closing = (
        popover in _CLOSE_TIMERS
        or popover.has_css_class("kairos-popover-closing")
    )

    _MANUAL_CLOSING.discard(popover)
    _cancel_timer(_CLOSE_TIMERS, popover)
    popover.remove_css_class("kairos-popover-closing")
    popover.set_can_target(True)
    _sync_popover_origin_class(popover)

    if was_visible:
        # The native popup is already presented; only reverse its visual state.
        if was_closing and not is_reduced_motion():
            popover.add_css_class("kairos-popover-entering")
            _start_enter_transition(popover)
        return

    if not is_reduced_motion():
        popover.add_css_class("kairos-popover-entering")
    popover.popup()
    if popover.get_visible():
        _start_enter_transition(popover)


def popdown_popover(
    popover: Gtk.Popover,
    *,
    on_finished: Callable[[], None] | None = None,
) -> None:
    """Close a popover smoothly without blocking autohide or rapid reopening."""
    attach_popover_motion(popover)
    _cancel_timer(_CLOSE_TIMERS, popover)
    _cancel_timer(_ENTER_TIMERS, popover)
    _cancel_tick(popover)
    popover.remove_css_class("kairos-popover-entering")

    if not popover.get_visible():
        popover.remove_css_class("kairos-popover-closing")
        popover.set_can_target(True)
        if on_finished is not None:
            on_finished()
        return

    duration = effective_duration(DURATION_FAST_MS)
    if duration <= 0:
        _MANUAL_CLOSING.add(popover)
        # Pop down immediately; the closed signal performs final cleanup.
        popover.popdown()
        if on_finished is not None:
            on_finished()
        return

    _sync_popover_origin_class(popover)
    _MANUAL_CLOSING.add(popover)
    # Keep GTK autohide enabled while the popover is mapped. Toggling the
    # autohide property during native popup teardown can invalidate GdkPopup
    # on GTK 4.14. The anchor passthrough replays clicks on other bar buttons.
    popover.set_can_target(False)
    popover.add_css_class("kairos-popover-closing")

    def complete_close() -> bool:
        _CLOSE_TIMERS.pop(popover, None)
        popover.remove_css_class("kairos-popover-closing")
        popover.set_can_target(True)
        if popover.get_visible():
            # Keep autohide untouched during native teardown.
            popover.popdown()
        if on_finished is not None:
            on_finished()
        return GLib.SOURCE_REMOVE

    _CLOSE_TIMERS[popover] = GLib.timeout_add(duration, complete_close)


def animate_panel_entrance(panel: Gtk.Widget, position: str = "bottom") -> None:
    """Smoothly fade and slide the main dock panel on initial map."""
    if is_reduced_motion():
        return
    origin_cls = "kairos-panel-entering-top" if position == "top" else "kairos-panel-entering-bottom"
    panel.add_css_class("kairos-panel-animated")
    panel.add_css_class(origin_cls)

    def clear_enter() -> bool:
        _ENTER_TIMERS.pop(panel, None)
        panel.remove_css_class(origin_cls)
        return GLib.SOURCE_REMOVE

    _cancel_timer(_ENTER_TIMERS, panel)
    _ENTER_TIMERS[panel] = GLib.timeout_add(24, clear_enter)


def _find_clickable_button(widget: Gtk.Widget | None) -> Gtk.Button | None:
    current = widget
    while current is not None:
        if isinstance(current, Gtk.Button):
            return current
        current = current.get_parent()
    return None


def _record_autohide_close(parent: Gtk.Widget | None, *, now: float | None = None) -> None:
    """Remember recent autohide dismissals until the corresponding click arrives."""
    timestamp = time.monotonic() if now is None else float(now)
    cutoff = timestamp - _AUTOHIDE_SWITCH_WINDOW_SECONDS
    _AUTOHIDE_CLOSED[:] = [item for item in _AUTOHIDE_CLOSED if item[0] >= cutoff]
    _AUTOHIDE_CLOSED.append((timestamp, parent))
    if len(_AUTOHIDE_CLOSED) > _MAX_PENDING_AUTOHIDE_CLOSES:
        del _AUTOHIDE_CLOSED[:-_MAX_PENDING_AUTOHIDE_CLOSES]


def _consume_recent_autohide_closes(*, now: float | None = None) -> list[Gtk.Widget | None]:
    """Consume all recent dismissals so one pointer release is replayed once."""
    timestamp = time.monotonic() if now is None else float(now)
    recent = [
        parent
        for closed_at, parent in _AUTOHIDE_CLOSED
        if 0 <= timestamp - closed_at <= _AUTOHIDE_SWITCH_WINDOW_SECONDS
    ]
    _AUTOHIDE_CLOSED.clear()
    return recent


def _activate_switch_target(target: Gtk.Button) -> bool:
    """Activate a taskbar button even when GTK declines its activate action."""
    if not target.activate():
        target.emit("clicked")
    return GLib.SOURCE_REMOVE


def track_popover_autohide_close(popover: Gtk.Popover) -> None:
    """Record autohide dismissal on popovers that do not use motion hooks."""
    if not isinstance(popover, Gtk.Popover):
        return

    def on_closed(widget: Gtk.Popover) -> None:
        if widget not in _MANUAL_CLOSING:
            _record_autohide_close(widget.get_parent())

    popover.connect("closed", on_closed)


def install_popover_switch_passthrough(window: Gtk.Window) -> None:
    """Allow clicking another bar button while an autohide popover is open.

    GTK4 autohide popovers consume the pointer press that dismisses them, which
    would otherwise require a second click to open the target button's popover.
    """
    controller = Gtk.EventControllerLegacy()
    controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

    def on_event(_ctrl: Gtk.EventControllerLegacy, event: Gdk.Event | None) -> bool:
        if event is None or event.get_event_type() != Gdk.EventType.BUTTON_RELEASE:
            return False
        if hasattr(event, "get_button") and event.get_button() != 1:
            return False
        closed_parents = _consume_recent_autohide_closes()
        if not closed_parents:
            return False
        ok, x, y = event.get_position()
        if not ok:
            return False
        button = _find_clickable_button(window.pick(x, y, Gtk.PickFlags.DEFAULT))
        if (
            button is None
            or button in closed_parents
            or not button.get_sensitive()
            or not button.get_visible()
        ):
            return False
        GLib.idle_add(_activate_switch_target, button)
        return True

    controller.connect("event", on_event)
    window.add_controller(controller)
