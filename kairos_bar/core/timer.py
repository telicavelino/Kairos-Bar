"""Persistent countdown and Pomodoro timer, independent of its popover UI."""

from __future__ import annotations

import time
from typing import Callable

from gi.repository import Gio, GLib


DEFAULT_TIMER_STATE = {
    "mode": "timer",
    "segment": "focus",
    "status": "idle",
    "remaining": 0,
    "initial_seconds": 0,
    "deadline": 0,
    "focus_seconds": 25 * 60,
    "break_seconds": 5 * 60,
    "cycles": 0,
}


def format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes:02d}:{remainder:02d}"


class TimerService:
    """Keep time while the popover is closed; restore saved work paused."""

    def __init__(self, settings, application=None) -> None:
        self.settings = settings
        self.application = application
        self.state = {**DEFAULT_TIMER_STATE, **(settings.get("timer_state", {}) or {})}
        self._listeners: dict[int, Callable[[dict], None]] = {}
        self._next_listener_id = 1
        self._source_id = 0
        if self.state["status"] == "running":
            # A saved running timer is restored stopped. Do not resume or
            # advance a Pomodoro segment until the user explicitly continues.
            remaining = max(0, int(self.state.get("deadline", 0) - time.time()))
            self.state.update(
                status="paused" if remaining else "finished",
                remaining=remaining,
                deadline=0,
            )
            self._persist()

    def add_listener(self, callback: Callable[[dict], None]) -> int:
        listener_id = self._next_listener_id
        self._next_listener_id += 1
        self._listeners[listener_id] = callback
        callback(dict(self.state))
        return listener_id

    def remove_listener(self, listener_id: int) -> None:
        self._listeners.pop(listener_id, None)

    def start(self, seconds: int) -> None:
        self._start_segment("timer", "timer", max(1, int(seconds)))

    def start_pomodoro(self, focus_seconds: int, break_seconds: int) -> None:
        self.state["focus_seconds"] = max(60, int(focus_seconds))
        self.state["break_seconds"] = max(60, int(break_seconds))
        self.state["cycles"] = 0
        self._start_segment("pomodoro", "focus", self.state["focus_seconds"])

    def _start_segment(self, mode: str, segment: str, seconds: int) -> None:
        self.state.update(
            mode=mode,
            segment=segment,
            status="running",
            remaining=seconds,
            initial_seconds=seconds,
            deadline=time.time() + seconds,
        )
        self._persist()
        self._schedule()
        self._notify_listeners()

    def pause(self) -> None:
        if self.state["status"] != "running":
            return
        self.state["remaining"] = max(0, int(self.state["deadline"] - time.time()))
        self.state.update(status="paused", deadline=0)
        self._stop_source()
        self._persist()
        self._notify_listeners()

    def resume(self) -> None:
        if self.state["status"] != "paused":
            return
        self.state.update(
            status="running", deadline=time.time() + int(self.state["remaining"])
        )
        self._persist()
        self._schedule()
        self._notify_listeners()

    def reset(self) -> None:
        self._stop_source()
        initial = max(0, int(self.state.get("initial_seconds", 0)))
        if initial:
            self.state.update(
                status="paused",
                remaining=initial,
                deadline=0,
            )
        else:
            self.state.update(status="idle", remaining=0, deadline=0)
        self._persist()
        self._notify_listeners()

    def stop(self) -> None:
        self._stop_source()
        self.state.update(
            mode="timer",
            segment="timer",
            status="idle",
            remaining=0,
            initial_seconds=0,
            deadline=0,
            cycles=0,
        )
        self._persist()
        self._notify_listeners()

    def set_pomodoro_durations(self, focus_seconds: int, break_seconds: int) -> None:
        self.state["focus_seconds"] = max(60, int(focus_seconds))
        self.state["break_seconds"] = max(60, int(break_seconds))
        self._persist()
        self._notify_listeners()

    def _schedule(self) -> None:
        if not self._source_id:
            self._source_id = GLib.timeout_add_seconds(1, self._tick)

    def _stop_source(self) -> None:
        if self._source_id:
            GLib.source_remove(self._source_id)
            self._source_id = 0

    def shutdown(self) -> None:
        """Stop GTK ticks without changing the persisted timer state."""
        self._stop_source()
        self._listeners.clear()

    def _tick(self) -> bool:
        if self.state["status"] != "running":
            self._source_id = 0
            return GLib.SOURCE_REMOVE
        self.state["remaining"] = max(0, int(self.state["deadline"] - time.time()))
        if self.state["remaining"] == 0:
            self._source_id = 0
            self._finish_segment()
            return GLib.SOURCE_REMOVE
        self._notify_listeners()
        return GLib.SOURCE_CONTINUE

    def _finish_segment(self) -> None:
        finished = self.state.get("segment", "timer")
        self._send_notification(finished)
        if self.state["mode"] == "pomodoro":
            if finished == "focus":
                self.state["cycles"] = int(self.state.get("cycles", 0)) + 1
                self._start_segment(
                    "pomodoro", "break", int(self.state["break_seconds"])
                )
            else:
                self._start_segment(
                    "pomodoro", "focus", int(self.state["focus_seconds"])
                )
            return
        self.state.update(status="finished", remaining=0, deadline=0)
        self._persist()
        self._notify_listeners()

    def _send_notification(self, segment: str) -> None:
        if self.application is None:
            return
        title = "Tempo concluído"
        body = "O temporizador terminou."
        if self.state["mode"] == "pomodoro":
            if segment == "focus":
                title, body = "Foco concluído", "Está na hora de descansar."
            else:
                title, body = "Pausa concluída", "Está na hora de voltar ao foco."
        notification = Gio.Notification.new(title)
        notification.set_body(body)
        notification.set_icon(Gio.ThemedIcon.new("alarm-symbolic"))
        self.application.send_notification("kairos-timer", notification)

    def _persist(self) -> None:
        self.settings.set("timer_state", dict(self.state))

    def _notify_listeners(self) -> None:
        snapshot = dict(self.state)
        for callback in tuple(self._listeners.values()):
            callback(snapshot)
