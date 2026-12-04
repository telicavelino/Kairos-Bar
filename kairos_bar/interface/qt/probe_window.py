"""Standalone Qt proof window for the shared Kai runtime and face model."""

from __future__ import annotations

from pathlib import Path
import tempfile
import threading
from typing import Callable

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from kairos_bar.core.kai_behavior import KaiBehavior
from kairos_bar.core.kai_runtime import KaiBehaviorCoordinator, KaiRuntime
from kairos_bar.core.kai_state import KaiConfig, KaiState
from kairos_bar.core.kai_stimuli import KaiStimuli
from kairos_bar.interface.qt.dispatcher import QtOwnerThreadDispatcher
from kairos_bar.interface.qt.kai_widget import KaiCanvas, KaiQtAnimator


def _wait_for_runtime_shutdown(runtime, state_directory, finished_signal) -> None:
    """Wait and clean proof data off the UI thread, then signal completion."""
    try:
        runtime.wait_stopped(timeout=None)
    finally:
        try:
            state_directory.cleanup()
        finally:
            finished_signal.emit()


class QtKaiProbeWindow(QMainWindow):
    """A normal, independent Qt window used only to validate the Kai adapter."""

    shutdown_finished = Signal()
    _cleanup_complete = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        runtime_factory: Callable[..., object] = KaiRuntime,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Kairos Bar — Qt Kai proof")
        self.setMinimumSize(360, 260)
        self.resize(440, 340)

        self._state_directory = tempfile.TemporaryDirectory(prefix="kairos-qt-proof-")
        self._state_path = Path(self._state_directory.name) / "brain-state.json"
        self._dispatcher = QtOwnerThreadDispatcher()
        self.state = KaiState()
        self.config = KaiConfig(eye_size=42, eye_spacing=26)
        self.stimuli = KaiStimuli()
        self._closing = False
        self._started = False
        self._runtime_paused = False
        self._cleanup_thread: threading.Thread | None = None
        self._cleanup_signaled = False
        self._last_hint = "Click Kai to send a POKE stimulus."

        self._status_label = QLabel(self._last_hint)
        self._status_label.setWordWrap(True)
        self._motor_label = QLabel("Motor: waiting for the first neural update")
        self._motor_label.setWordWrap(True)

        self.canvas = KaiCanvas(
            self.state,
            self.config,
            self._send_poke,
        )
        self.animator = KaiQtAnimator(
            self.state,
            self.canvas.update,
            on_utility_override=self._set_utility_override,
            parent=self,
        )
        self.behavior = KaiBehavior(self.animator.show_neural_expression)
        self.behavior_coordinator = KaiBehaviorCoordinator(self._apply_neural_motor)
        self.runtime = runtime_factory(
            self.behavior_coordinator.receive_neural_motor,
            state_path=self._state_path,
            dispatcher=self._dispatcher,
        )

        poke_button = QPushButton("Send POKE")
        poke_button.clicked.connect(self._send_poke)
        self._runtime_button = QPushButton("Pause worker")
        self._runtime_button.clicked.connect(self._toggle_runtime)
        button_row = QHBoxLayout()
        button_row.addWidget(poke_button)
        button_row.addWidget(self._runtime_button)

        layout = QVBoxLayout()
        layout.addWidget(self.canvas, 1)
        layout.addLayout(button_row)
        layout.addWidget(self._motor_label)
        layout.addWidget(self._status_label)
        central = QWidget(self)
        central.setLayout(layout)
        self.setCentralWidget(central)

        self._stimulus_timer = QTimer(self)
        self._stimulus_timer.setInterval(50)
        self._stimulus_timer.timeout.connect(self._submit_stimulus_snapshot)
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(150)
        self._status_timer.timeout.connect(self._refresh_runtime_status)
        self._cleanup_poll_timer = QTimer(self)
        self._cleanup_poll_timer.setInterval(20)
        self._cleanup_poll_timer.timeout.connect(self._poll_cleanup_thread)
        self._cleanup_complete.connect(self._mark_cleanup_complete)

    @property
    def closing(self) -> bool:
        return self._closing

    def showEvent(self, event) -> None:  # noqa: N802 - Qt virtual method name
        super().showEvent(event)
        if not self._started:
            self._start_runtime()

    def _start_runtime(self) -> None:
        if self._closing or self._started:
            return
        self._started = True
        self.animator.start()
        self._stimulus_timer.start()
        self._status_timer.start()
        if not self.runtime.start():
            self._last_hint = "Neural worker could not start; see the status below."
            self._status_label.setText(self._last_hint)
        self._refresh_runtime_status()

    def _toggle_runtime(self) -> None:
        if self._closing:
            return
        if not self._started:
            self._start_runtime()
            return
        if self._runtime_paused:
            self.runtime.start()
            self._runtime_paused = False
            self._runtime_button.setText("Pause worker")
            self._last_hint = "Worker resumed."
        else:
            self.runtime.pause()
            self._runtime_paused = True
            self._runtime_button.setText("Resume worker")
            self._last_hint = "Worker paused."
        self._refresh_runtime_status()

    def _send_poke(self) -> None:
        if self._closing:
            return
        self.stimuli.record_click()
        self._last_hint = "POKE pulse sent; waiting for the neural runtime."
        self._submit_stimulus_snapshot()
        self._status_label.setText(self._last_hint)

    def _submit_stimulus_snapshot(self) -> None:
        if not self._closing and self._started:
            self.runtime.submit_stimuli(self.stimuli.snapshot())

    def _set_utility_override(self, name: str, active: bool) -> None:
        if not self._closing:
            self.behavior_coordinator.set_utility_override(name, active)

    def _apply_neural_motor(self, motor: str | None) -> None:
        if self._closing:
            return
        resolution = self.behavior.receive_motor(motor)
        shown_motor = resolution.motor or "idle"
        self._motor_label.setText(
            f"Motor: {shown_motor} · expression: {resolution.expression}"
        )

    def _refresh_runtime_status(self) -> None:
        if self._closing:
            return
        error = getattr(self.runtime, "error", None)
        ticks = getattr(self.runtime, "tick_count", 0)
        if error:
            detail = f"Worker disabled: {error}"
        else:
            detail = f"Worker ticks: {ticks} · {self._last_hint}"
        self._status_label.setText(detail)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt virtual method name
        if not self._closing:
            self._closing = True
            self._stimulus_timer.stop()
            self._status_timer.stop()
            self.animator.stop()
            # Close delivery before returning to Qt's event loop. Any already
            # queued dispatcher signal becomes a no-op; no UI callback can run
            # after this point.
            self.runtime.request_shutdown()
            self._dispatcher.close()
            self._cleanup_thread = threading.Thread(
                target=_wait_for_runtime_shutdown,
                args=(self.runtime, self._state_directory, self._cleanup_complete),
                name="kai-qt-proof-cleanup",
                daemon=False,
            )
            self._cleanup_thread.start()
            self._cleanup_poll_timer.start()
        event.accept()

    def _mark_cleanup_complete(self) -> None:
        self._cleanup_signaled = True

    def _poll_cleanup_thread(self) -> None:
        thread = self._cleanup_thread
        if self._cleanup_signaled and (thread is None or not thread.is_alive()):
            self._cleanup_poll_timer.stop()
            self.shutdown_finished.emit()
