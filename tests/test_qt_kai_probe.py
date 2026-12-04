"""Optional offscreen tests for the PySide6 proof adapter."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest


QT_AVAILABLE = importlib.util.find_spec("PySide6") is not None
if QT_AVAILABLE:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication


def _process_until(app, predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.003)
    app.processEvents()
    return bool(predicate())


@unittest.skipUnless(QT_AVAILABLE, "PySide6 is not installed on this host")
class QtKaiProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_qt_dispatcher_delivers_runtime_motor_on_owner_thread(self):
        from kairos_bar.core.kai_runtime import KaiRuntime
        from kairos_bar.interface.qt.dispatcher import QtOwnerThreadDispatcher

        class Brain:
            def __init__(self):
                self.received = []

            def load(self, _path):
                return False

            def stimulate(self, values):
                self.received.append(dict(values))

            def step(self, _dt_ms):
                pass

            def motor_activity(self):
                return {"WATCH": 7.0 if self.received[-1].get("POKE") else 0.0}

            def save(self, _path):
                pass

        class Decoder:
            def __init__(self):
                self.current = None

            def update(self, activity, now=None):
                del now
                candidate = "WATCH" if activity["WATCH"] >= 6.0 else None
                changed = candidate != self.current
                self.current = candidate
                return candidate, changed

        dispatcher = QtOwnerThreadDispatcher()
        delivered = []
        owner_thread = threading.get_ident()
        with tempfile.TemporaryDirectory() as directory:
            runtime = KaiRuntime(
                lambda motor: delivered.append((motor, threading.get_ident())),
                state_path=Path(directory) / "brain-state.json",
                dispatcher=dispatcher,
                brain_factory=Brain,
                decoder_factory=Decoder,
                tick_seconds=0.01,
            )
            runtime.submit_stimuli({"POKE": 0.8})
            self.assertTrue(runtime.start())
            self.assertTrue(
                _process_until(self.app, lambda: bool(delivered)),
                "neural worker did not deliver an output through Qt",
            )
            self.assertEqual(delivered[0], ("WATCH", owner_thread))

            runtime.request_shutdown()
            dispatcher.close()
            self.assertTrue(runtime.wait_stopped(timeout=2.0))
            self.app.processEvents()
            self.assertEqual(delivered, [("WATCH", owner_thread)])

    def test_probe_window_stops_timers_and_drops_updates_after_close(self):
        from kairos_bar.interface.qt.probe_window import QtKaiProbeWindow

        class RuntimeStub:
            def __init__(self, _callback, *, state_path, dispatcher):
                self.state_path = state_path
                self.dispatcher = dispatcher
                self.started = False
                self.shutdown_requested = False
                self.error = None
                self.tick_count = 0

            def start(self):
                self.started = True
                return True

            def pause(self):
                self.started = False

            def submit_stimuli(self, _values):
                pass

            def request_shutdown(self):
                self.shutdown_requested = True

            def wait_stopped(self, timeout=None):
                del timeout
                return True

        window = QtKaiProbeWindow(runtime_factory=RuntimeStub)
        late_updates = []
        window.show()
        self.app.processEvents()
        self.assertTrue(window.runtime.started)
        window._dispatcher.post(lambda: late_updates.append("delivered"))

        window.close()
        self.app.processEvents()
        if window._cleanup_thread is not None:
            window._cleanup_thread.join(timeout=2.0)

        self.assertTrue(window.runtime.shutdown_requested)
        self.assertFalse(window.animator.running)
        self.assertFalse(window._stimulus_timer.isActive())
        self.assertFalse(window._status_timer.isActive())
        self.assertEqual(late_updates, [])

    def test_file_drag_motion_retargets_kai_to_the_pointer(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        calls = []
        fake_window = SimpleNamespace(
            _last_activity_at=0.0,
            movement=SimpleNamespace(
                request=lambda *args, **kwargs: calls.append((args, kwargs)) or True
            ),
            _file_drag_active=True,
            _has_local_file_urls=lambda _event: True,
            _file_drag_target_x=lambda _event=None: 123.0,
        )
        mime = SimpleNamespace(
            hasUrls=lambda: True,
            urls=lambda: [SimpleNamespace(isLocalFile=lambda: True)],
        )
        accepted = []
        event = SimpleNamespace(
            mimeData=lambda: mime,
            position=lambda: object(),
            acceptProposedAction=lambda: accepted.append(True),
            ignore=lambda: self.fail("local file drag must be accepted"),
        )

        KairosBarWindow.dragMoveEvent(fake_window, event)

        self.assertEqual(calls, [(("drag", 123.0), {"running": True})])
        self.assertEqual(accepted, [True])

    def test_file_drag_mode_reconfigures_and_restores_collision_lane(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        calls = []
        fake = SimpleNamespace(
            _file_drag_active=False,
            _configure_movement=lambda: calls.append(fake._file_drag_active),
        )
        KairosBarWindow._set_file_drag_active(fake, True)
        KairosBarWindow._set_file_drag_active(fake, True)
        KairosBarWindow._set_file_drag_active(fake, False)

        self.assertEqual(calls, [True, False])
        self.assertFalse(fake._file_drag_active)


    def test_drag_timer_advances_motion_without_polling_native_cursor(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        requests = []
        positions = []
        movement = SimpleNamespace(
            configured=True,
            request=lambda *args, **kwargs: requests.append((args, kwargs)) or True,
            advance=lambda _elapsed: 37.0,
            owner="drag",
            moving=True,
        )
        content = SimpleNamespace(height=lambda: 56)
        canvas = SimpleNamespace(
            width=lambda: 64,
            height=lambda: 42,
            move=lambda x, y: positions.append((x, y)),
        )
        fake = SimpleNamespace(
            _closing=False,
            _movement_last_tick=time.monotonic() - 0.02,
            movement=movement,
            _file_drag_active=True,
            _pending_received_files=None,
            _system_idle_seconds=lambda: None,
            _last_activity_at=time.monotonic(),
            idle_movement_policy=SimpleNamespace(
                is_due=lambda *_args: False,
                choose_target=lambda *_args: None,
            ),
            _last_move_at=time.monotonic(),
            centralWidget=lambda: content,
            canvas=canvas,
            _speech_popover=SimpleNamespace(isVisible=lambda: False),
        )

        KairosBarWindow._advance_movement(fake)

        self.assertEqual(requests, [])
        self.assertEqual(positions, [(37, 7)])

    def test_qt_move_to_x_uses_linux_style_arrival_callback(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        calls = []
        movement = SimpleNamespace(
            moving=True,
            request=lambda *args, **kwargs: calls.append((args, kwargs)) or True,
        )
        fake = SimpleNamespace(
            movement=movement,
            _movement_arrival_callback=None,
            _schedule_movement_arrival=lambda: calls.append("arrival-scheduled"),
        )
        callback = lambda: calls.append("arrived")

        accepted = KairosBarWindow.move_to_x(
            fake, "receive", 125.0, running=True, on_arrival=callback
        )

        self.assertTrue(accepted)
        self.assertEqual(calls[0][0], ("receive", 125.0))
        self.assertIs(fake._movement_arrival_callback, callback)
        self.assertNotIn("arrival-scheduled", calls)

    def test_qt_move_to_x_schedules_immediate_arrival_once(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        calls = []
        movement = SimpleNamespace(
            moving=False,
            request=lambda *_args, **_kwargs: True,
        )
        fake = SimpleNamespace(
            movement=movement,
            _movement_arrival_callback=None,
            _schedule_movement_arrival=lambda: calls.append("scheduled"),
        )
        callback = lambda: None

        self.assertTrue(KairosBarWindow.move_to_x(
            fake, "receive", 40.0, on_arrival=callback
        ))
        self.assertEqual(calls, ["scheduled"])

    def test_received_popover_close_releases_receive_like_linux(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        calls = []
        popover = SimpleNamespace(conversion_requested=False)
        fake = SimpleNamespace(
            _kai_popover=popover,
            animator=SimpleNamespace(close_mouth=lambda: calls.append("mouth-closed")),
            release_movement=lambda owner: calls.append(("released", owner)) or True,
        )

        KairosBarWindow._on_received_popover_closed(fake, popover)

        self.assertIsNone(fake._kai_popover)
        self.assertEqual(calls, ["mouth-closed", ("released", "receive")])

    def test_abandoned_file_drag_always_releases_hover_and_movement(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        calls = []
        watchdog = SimpleNamespace(
            isActive=lambda: True,
            stop=lambda: calls.append("watchdog-stopped"),
        )
        fake = SimpleNamespace(
            _file_drag_active=True,
            _file_drag_watchdog=watchdog,
            _stop_file_drag_watchdog=lambda: calls.append("watchdog-stopped"),
            animator=SimpleNamespace(
                end_drag_hover=lambda: calls.append("mouth-closed")
            ),
            movement=SimpleNamespace(
                release=lambda owner: calls.append(("released", owner)) or True
            ),
            _configure_movement=lambda: calls.append("lane-restored"),
            _set_file_drag_active=lambda active: (
                setattr(fake, "_file_drag_active", bool(active)),
                calls.append("lane-restored"),
            ),
        )

        KairosBarWindow._cancel_file_drag(fake)

        self.assertFalse(fake._file_drag_active)
        self.assertEqual(
            calls,
            ["watchdog-stopped", "mouth-closed", ("released", "drag"), "lane-restored"],
        )

    def test_drag_watchdog_is_disabled_under_wine(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        calls = []
        fake = SimpleNamespace(
            _running_under_wine=True,
            _file_drag_watchdog=SimpleNamespace(
                isActive=lambda: False,
                start=lambda: calls.append("started"),
            ),
        )
        KairosBarWindow._start_file_drag_watchdog(fake)
        self.assertEqual(calls, [])

    def test_drag_watchdog_cancels_when_physical_button_is_released(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        calls = []
        fake = SimpleNamespace(
            _file_drag_active=True,
            _native_drag_button_down=lambda: False,
            _cancel_file_drag=lambda: calls.append("cancelled"),
            _stop_file_drag_watchdog=lambda: calls.append("watchdog-stopped"),
        )
        KairosBarWindow._check_file_drag_lifecycle(fake)
        self.assertEqual(calls, ["cancelled"])

    def test_drag_watchdog_keeps_live_physical_drag_active(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.bar_window import KairosBarWindow

        calls = []
        fake = SimpleNamespace(
            _file_drag_active=True,
            _native_drag_button_down=lambda: True,
            _cancel_file_drag=lambda: calls.append("cancelled"),
            _stop_file_drag_watchdog=lambda: calls.append("watchdog-stopped"),
        )
        KairosBarWindow._check_file_drag_lifecycle(fake)
        self.assertEqual(calls, [])

    def test_converter_outcomes_distinguish_cancel_from_failure(self):
        from types import SimpleNamespace
        from kairos_bar.interface.qt.file_converter import QtFileConverterDialog

        dialog = QtFileConverterDialog()
        dialog.conversion_attempted = True
        dialog._conversion_finished(RuntimeError("Conversão cancelada."))
        self.assertTrue(dialog.conversion_cancelled)
        self.assertFalse(dialog.conversion_failed)
        self.assertFalse(dialog.conversion_succeeded)

        failed = QtFileConverterDialog()
        failed.conversion_attempted = True
        failed._conversion_finished(SimpleNamespace(
            success=False, output_path=None, error_message="Falha no conversor."
        ))
        self.assertFalse(failed.conversion_cancelled)
        self.assertTrue(failed.conversion_failed)

        succeeded = QtFileConverterDialog()
        succeeded._conversion_finished(SimpleNamespace(
            success=True, output_path="/tmp/output.pdf", error_message=None
        ))
        self.assertTrue(succeeded.conversion_succeeded)
        self.assertFalse(succeeded.conversion_failed)

    def test_cancelled_file_operation_releases_drag_and_processing_mouth(self):
        from kairos_bar.core.kai_state import KaiState
        from kairos_bar.interface.qt.kai_widget import KaiQtAnimator

        state = KaiState()
        animator = KaiQtAnimator(state, lambda: None)
        animator.start()
        animator.start_drag_hover()
        self.assertEqual(state.mouth_target, 1.0)

        animator.end_drag_hover()
        # Dismissing the received-files popover also forces the mouth closed.
        state.mouth_target = 1.0
        animator.close_mouth()
        self.assertEqual(state.mouth_target, 0.0)
        animator.begin_file_processing()
        animator.end_file_processing()

        self.assertEqual(state.mouth_target, 0.0)
        self.assertNotIn("drag", animator._utility_tokens)
        self.assertNotIn("processing", animator._utility_tokens)
        self.assertNotIn("completion", animator._utility_tokens)
        animator.stop()

    def test_qpainter_canvas_renders_the_existing_green_face(self):
        from kairos_bar.core.kai_state import KaiConfig, KaiState
        from kairos_bar.interface.qt.kai_widget import KaiCanvas

        app = self.app
        canvas = KaiCanvas(KaiState(), KaiConfig(eye_size=42, eye_spacing=26), lambda: None)
        canvas.resize(220, 110)
        canvas.show()
        app.processEvents()
        image = QImage(220, 110, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        canvas.render(painter, QPoint())
        painter.end()
        canvas.close()

        green_pixels = sum(
            1
            for y in range(image.height())
            for x in range(image.width())
            if image.pixelColor(x, y).name().lower() == "#1db954"
        )
        self.assertGreater(green_pixels, 100)


if __name__ == "__main__":
    unittest.main()
