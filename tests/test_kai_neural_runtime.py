"""Tests for GTK-thread delivery and utility priority in Kai's runtime."""

from __future__ import annotations

import threading
import time
import unittest
import importlib.util
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from gi.repository import GLib

from kairos_bar.interface.bar.kai import KaiAnimator, KaiState
from kairos_bar.interface.bar.kai_behavior import KaiBehavior
from kairos_bar.interface.bar.kai_runtime import (
    KaiBehaviorCoordinator,
    KaiRuntime,
    neural_state_path,
)


class _FakeBrain:
    instances: list["_FakeBrain"] = []

    def __init__(self) -> None:
        self.inputs: list[dict[str, float]] = []
        self.saved = False
        type(self).instances.append(self)

    def load(self, _path: str) -> bool:
        return False

    def stimulate(self, values: dict[str, float]) -> None:
        self.inputs.append(dict(values))

    def step(self, _dt_ms: int) -> None:
        return None

    def motor_activity(self) -> dict[str, float]:
        return {"WATCH": 7.0 if self.inputs and self.inputs[-1].get("DRAG") else 0.0}

    def save(self, _path: str) -> None:
        self.saved = True


class _FakeDecoder:
    def __init__(self) -> None:
        self.current = None

    def update(self, activity, now=None):
        del now
        candidate = "WATCH" if activity["WATCH"] >= 6.0 else None
        changed = candidate != self.current
        self.current = candidate
        return candidate, changed


class KaiNeuralRuntimeTests(unittest.TestCase):
    def test_state_path_uses_private_xdg_data_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"XDG_DATA_HOME": directory}):
                self.assertEqual(
                    neural_state_path(),
                    Path(directory) / "kairos-bar/kai/brain-state.json",
                )

    def test_latest_vector_is_bounded_and_result_is_dispatched_on_main_thread(self):
        _FakeBrain.instances.clear()
        delivered: list[tuple[str | None, int]] = []
        main_thread = threading.get_ident()

        runtime = KaiRuntime(
            lambda state: delivered.append((state, threading.get_ident())),
            brain_factory=_FakeBrain,
            decoder_factory=_FakeDecoder,
            tick_seconds=0.01,
        )
        runtime.submit_stimuli({"POKE": 0.2, "LONELY": 0.4, "INVENTED": 1.0})
        runtime.submit_stimuli({"DRAG": 4.0, "POKE": -2.0, "LONELY": 0.6})
        self.assertTrue(runtime.start())

        context = GLib.MainContext.default()
        deadline = time.monotonic() + 2.0
        while not delivered and time.monotonic() < deadline:
            if context.pending():
                context.iteration(False)
            else:
                time.sleep(0.005)

        runtime.shutdown()
        self.assertTrue(runtime.wait_stopped(timeout=2.0))

        self.assertTrue(delivered)
        self.assertEqual(delivered[0], ("WATCH", main_thread))
        self.assertTrue(_FakeBrain.instances[0].inputs)
        self.assertEqual(_FakeBrain.instances[0].inputs[0], {"DRAG": 1.0, "LONELY": 0.6})
        self.assertTrue(_FakeBrain.instances[0].saved)

    def test_sustained_inappropriate_content_channels_are_supported(self):
        from kairos_bar.interface.bar.kai_runtime import SUPPORTED_KAI_CHANNELS

        self.assertIn("LONELY", SUPPORTED_KAI_CHANNELS)

    def test_sad_motor_is_not_hidden_by_competing_canto_decision(self):
        from kairos_bar.core._vendor.pestinha.core.nervous_system import MotorDecoder
        from kairos_bar.interface.bar.kai_runtime import KaiMotorDecoder

        decoder = KaiMotorDecoder(MotorDecoder(min_dwell=0.0))
        activity = {name: 0.0 for name in ("CANTO", "SAD", "CHEER", "ANGRY", "SETTLE", "DROWSE", "WANDER", "WATCH", "STARTLE", "SENTAR", "FUGIR", "CARTAZ", "TRAVESSURA", "PAPEL", "ACEITAR")}
        activity["CANTO"] = 20.0
        activity["SAD"] = 8.0

        self.assertEqual(decoder.update(activity, now=1.0), ("SAD", True))
        self.assertEqual(decoder.current, "SAD")

    def test_utility_overrides_hold_latest_motor_until_all_finish(self):
        applied: list[str | None] = []
        coordinator = KaiBehaviorCoordinator(applied.append)

        coordinator.receive_neural_motor("WATCH")
        self.assertEqual(applied, ["WATCH"])

        coordinator.set_utility_override("drag", True)
        coordinator.set_utility_override("conversion", True)
        coordinator.receive_neural_motor("CHEER")
        coordinator.receive_neural_motor("DROWSE")
        self.assertEqual(applied, ["WATCH"])

        coordinator.set_utility_override("conversion", False)
        self.assertEqual(applied, ["WATCH"])
        coordinator.set_utility_override("drag", False)
        self.assertEqual(applied, ["WATCH", "DROWSE"])

    def test_stale_neural_result_is_not_replayed_after_utility(self):
        now = [0.0]
        applied: list[str | None] = []
        coordinator = KaiBehaviorCoordinator(
            applied.append,
            pending_motor_max_age=1.0,
            clock=lambda: now[0],
        )
        coordinator.set_utility_override("processing", True)
        coordinator.receive_neural_motor("CHEER")

        now[0] = 1.5
        coordinator.set_utility_override("processing", False)

        self.assertEqual(applied, [None])

    def test_processing_completion_and_rejection_keep_utility_priority(self):
        now = [0.0]
        state = KaiState()
        behavior = KaiBehavior(lambda expression: animator.show_neural_expression(expression))
        coordinator = KaiBehaviorCoordinator(
            behavior.receive_motor,
            pending_motor_max_age=3.0,
            clock=lambda: now[0],
        )
        animator = KaiAnimator(
            state, lambda: None, on_utility_override=coordinator.set_utility_override
        )
        animator.start()

        coordinator.receive_neural_motor("CHEER")
        self.assertEqual(state.expression, "happy")

        animator.begin_file_processing()
        coordinator.receive_neural_motor("SAD")
        self.assertEqual(state.expression, "interacting")

        animator.trigger_mouth_test(open_duration_ms=10_000)
        self.assertEqual(state.expression, "interacting")
        self.assertEqual(state.mouth_target, 0.0)  # processing outranks completion

        animator.trigger_expression("interacting", duration_ms=10_000)
        self.assertEqual(state.mouth_target, 0.0)  # processing also outranks interaction

        animator.trigger_rejected(duration_ms=10_000)
        self.assertEqual(state.expression, "rejected")
        animator.end_file_processing()
        self.assertEqual(state.expression, "rejected")  # rejection outranks processing

        # Force the timed utilities to finish; the fresh neural result resumes.
        animator._on_revert_to_neutral()
        self.assertEqual(state.expression, "melancholic")
        self.assertEqual(state.mouth_target, 0.0)

        # Start another operation and finish it. Completion owns the display
        # until its timer ends, then the fresh neural result is applied.
        animator.begin_file_processing()
        coordinator.receive_neural_motor("CHEER")
        animator.trigger_mouth_test(open_duration_ms=10_000)
        animator.end_file_processing()
        self.assertEqual(state.expression, "interacting")
        self.assertEqual(state.mouth_target, 1.0)

        animator._on_close_mouth()
        self.assertEqual(state.expression, "happy")
        animator.stop()

    def test_animator_keeps_utility_expression_until_its_override_ends(self):
        applied: list[str | None] = []
        coordinator = KaiBehaviorCoordinator(applied.append)
        state = KaiState()
        animator = KaiAnimator(
            state,
            lambda: None,
            on_utility_override=coordinator.set_utility_override,
        )
        animator.start()
        animator.start_drag_hover()
        animator.trigger_rejected(duration_ms=10_000)
        animator.end_drag_hover()

        self.assertEqual(state.expression, "rejected")
        coordinator.receive_neural_motor("WATCH")
        self.assertEqual(applied, [])

        animator._on_revert_to_neutral()
        self.assertEqual(state.expression, "neutral")
        self.assertEqual(applied, ["WATCH"])
        animator.stop()

    def test_drag_override_has_no_priority_gap_when_replacing_temporary_state(self):
        applied: list[str | None] = []
        coordinator = KaiBehaviorCoordinator(applied.append)
        animator = KaiAnimator(
            KaiState(), lambda: None,
            on_utility_override=coordinator.set_utility_override,
        )
        animator.start()
        animator.trigger_rejected(duration_ms=10_000)
        coordinator.receive_neural_motor("WATCH")

        animator.start_drag_hover()

        self.assertEqual(applied, [])
        self.assertTrue(coordinator.utility_active)
        animator.stop()

    @unittest.skipUnless(
        importlib.util.find_spec("numpy"),
        "NumPy is provided by the isolated neural test environment",
    )
    def test_original_brain_runs_in_worker_and_persists_on_shutdown(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "brain-state.json"
            runtime = KaiRuntime(lambda _state: None, state_path=path, tick_seconds=0.02)
            runtime.submit_stimuli({"POKE": 1.0})
            self.assertTrue(runtime.start())

            deadline = time.monotonic() + 2.0
            context = GLib.MainContext.default()
            while runtime.tick_count < 4 and time.monotonic() < deadline:
                if context.pending():
                    context.iteration(False)
                else:
                    time.sleep(0.005)

            runtime.shutdown()
            self.assertTrue(runtime.wait_stopped(timeout=2.0))
            self.assertGreaterEqual(runtime.tick_count, 4)
            self.assertGreater(runtime.cpu_seconds, 0.0)
            self.assertTrue(path.is_file())

    def test_missing_numpy_disables_only_the_neural_worker(self):
        def missing_dependency():
            raise ModuleNotFoundError("numpy", name="numpy")

        runtime = KaiRuntime(lambda _state: None, brain_factory=missing_dependency)
        self.assertTrue(runtime.start())
        self.assertTrue(runtime.wait_stopped(timeout=2.0))
        self.assertEqual(runtime.error, "neural runtime dependency unavailable: numpy")
        self.assertFalse(runtime.start())

    def test_expired_click_pulse_is_submitted_as_empty_latest_vector(self):
        _FakeBrain.instances.clear()
        delivered: list[str | None] = []
        runtime = KaiRuntime(
            delivered.append,
            brain_factory=_FakeBrain,
            decoder_factory=_FakeDecoder,
            tick_seconds=0.01,
        )
        runtime.submit_stimuli({"POKE": 1.0})
        self.assertTrue(runtime.start())
        deadline = time.monotonic() + 2.0
        while (
            (not _FakeBrain.instances or not _FakeBrain.instances[0].inputs)
            and time.monotonic() < deadline
        ):
            time.sleep(0.002)
        self.assertTrue(_FakeBrain.instances)
        self.assertTrue(_FakeBrain.instances[0].inputs)
        self.assertEqual(_FakeBrain.instances[0].inputs[0], {"POKE": 1.0})

        # This is the same update scheduled by KaiWidget after its 200 ms pulse.
        runtime.submit_stimuli({})
        deadline = time.monotonic() + 1.0
        while len(_FakeBrain.instances[0].inputs) < 2 and time.monotonic() < deadline:
            time.sleep(0.005)
        runtime.shutdown()
        self.assertTrue(runtime.wait_stopped(timeout=2.0))

        self.assertGreaterEqual(len(_FakeBrain.instances[0].inputs), 2)
        self.assertEqual(_FakeBrain.instances[0].inputs[0], {"POKE": 1.0})
        self.assertEqual(_FakeBrain.instances[0].inputs[-1], {})

    def test_pause_stops_steps_and_start_resumes_same_worker(self):
        _FakeBrain.instances.clear()
        runtime = KaiRuntime(
            lambda _state: None,
            brain_factory=_FakeBrain,
            decoder_factory=_FakeDecoder,
            tick_seconds=0.01,
        )
        self.assertTrue(runtime.start())
        deadline = time.monotonic() + 1.0
        while runtime.tick_count < 2 and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertGreaterEqual(runtime.tick_count, 2)

        runtime.pause()
        time.sleep(0.04)  # allow any in-flight tick to finish
        paused_at = runtime.tick_count
        time.sleep(0.06)
        self.assertEqual(runtime.tick_count, paused_at)
        self.assertTrue(runtime.worker_alive)

        self.assertTrue(runtime.start())
        deadline = time.monotonic() + 1.0
        while runtime.tick_count == paused_at and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertGreater(runtime.tick_count, paused_at)
        self.assertEqual(len(_FakeBrain.instances), 1)
        runtime.shutdown()
        self.assertTrue(runtime.wait_stopped(timeout=2.0))


if __name__ == "__main__":
    unittest.main()
