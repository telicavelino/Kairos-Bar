"""Qt-native services that must keep running while Windows module dialogs are closed."""

from __future__ import annotations

import time
from PySide6.QtCore import QObject, QTimer, Signal

from kairos_bar.core.settings import Settings


class WindowsTimerService(QObject):
    changed = Signal(dict)
    notification = Signal(str, str)

    def __init__(self, settings: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        saved = settings.get("windows_timer_state", {})
        saved = saved if isinstance(saved, dict) else {}
        self.state = {
            "mode": str(saved.get("mode", "timer")),
            "segment": str(saved.get("segment", "timer")),
            "status": "paused" if int(saved.get("remaining", 0) or 0) > 0 else "idle",
            "remaining": max(0, int(saved.get("remaining", 0) or 0)),
            "deadline": 0.0,
            "focus_seconds": max(60, int(saved.get("focus_seconds", 25 * 60) or 25 * 60)),
            "break_seconds": max(60, int(saved.get("break_seconds", 5 * 60) or 5 * 60)),
            "cycles": max(0, int(saved.get("cycles", 0) or 0)),
        }
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._tick)
        self._persist_tick_count = 0

    def _persist(self) -> None:
        remaining = self._remaining()
        self.settings.set("windows_timer_state", {
            "mode": self.state["mode"],
            "segment": self.state["segment"],
            "remaining": remaining,
            "cycles": self.state["cycles"],
            "focus_seconds": self.state["focus_seconds"],
            "break_seconds": self.state["break_seconds"],
        })

    def _remaining(self) -> int:
        if self.state["status"] == "running":
            return max(0, int(self.state["deadline"] - time.monotonic()))
        return max(0, int(self.state["remaining"]))

    def _emit(self) -> None:
        self.state["remaining"] = self._remaining()
        self.changed.emit(dict(self.state))

    def start(self, seconds: int) -> None:
        self.state.update(mode="timer", segment="timer", status="running",
                          remaining=max(1, int(seconds)),
                          deadline=time.monotonic() + max(1, int(seconds)))
        self.timer.start()
        self._persist()
        self._emit()

    def start_pomodoro(self, focus_seconds: int = 1500, break_seconds: int = 300) -> None:
        self.state["focus_seconds"] = max(60, int(focus_seconds))
        self.state["break_seconds"] = max(60, int(break_seconds))
        self.state["cycles"] = 0
        self._start_segment("focus", self.state["focus_seconds"])

    def _start_segment(self, segment: str, seconds: int) -> None:
        self.state.update(mode="pomodoro", segment=segment, status="running",
                          remaining=seconds, deadline=time.monotonic() + seconds)
        self.timer.start()
        self._persist()
        self._emit()

    def pause(self) -> None:
        if self.state["status"] != "running":
            return
        self.state.update(status="paused", remaining=self._remaining(), deadline=0.0)
        self.timer.stop()
        self._persist()
        self._emit()

    def resume(self) -> None:
        if self.state["status"] != "paused" or self.state["remaining"] <= 0:
            return
        self.state.update(status="running", deadline=time.monotonic() + self.state["remaining"])
        self.timer.start()
        self._persist()
        self._emit()

    def reset(self) -> None:
        self.timer.stop()
        self.state.update(status="idle", remaining=0, deadline=0.0, mode="timer", segment="timer")
        self._persist()
        self._emit()

    def _tick(self) -> None:
        remaining = self._remaining()
        self.state["remaining"] = remaining
        self.changed.emit(dict(self.state))
        if remaining > 0:
            self._persist_tick_count += 1
            if self._persist_tick_count >= 40:
                self._persist_tick_count = 0
                self._persist()
            return
        self.timer.stop()
        if self.state["mode"] == "pomodoro":
            if self.state["segment"] == "focus":
                self.state["cycles"] += 1
                self.notification.emit("Foco concluído", "Está na hora de descansar.")
                self._start_segment("break", self.state["break_seconds"])
            else:
                self.notification.emit("Pausa concluída", "Está na hora de voltar ao foco.")
                self._start_segment("focus", self.state["focus_seconds"])
            return
        self.state.update(status="finished", remaining=0, deadline=0.0)
        self.notification.emit("Tempo concluído", "O temporizador terminou.")
        self._persist()
        self._emit()

    def shutdown(self) -> None:
        if self.state["status"] == "running":
            self.state.update(status="paused", remaining=self._remaining(), deadline=0.0)
            self.timer.stop()
            self._persist()
        self._emit()
