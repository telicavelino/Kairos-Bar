"""GTK bridge and lifecycle for Kai's isolated neural worker.

The worker owns the neural objects and never reads or mutates GTK widgets.
Decoded motor names are delivered to the GTK thread through ``GLib.idle_add``.
Visual mapping remains deliberately outside this runtime pending review.
"""

from __future__ import annotations

import logging
import math
import os
from pathlib import Path
import threading
import time
from typing import Callable, Mapping

from gi.repository import GLib
from kairos_bar.core.xdg_paths import app_data_path


LOGGER = logging.getLogger(__name__)
TICK_SECONDS = 0.1
MAX_SIMULATION_STEP_MS = 400
SAVE_INTERVAL_SECONDS = 60.0
SUPPORTED_KAI_CHANNELS = frozenset({"POKE", "DRAG", "LONELY"})
_NO_PENDING_STATE = object()


def neural_state_path() -> Path:
    """Return Kai's private neural state location under the XDG data directory."""
    return app_data_path("kai", "brain-state.json", preserve_legacy=True)


class KaiBehaviorCoordinator:
    """Hold neural motor results behind active GTK utility-state overrides.

    The callback receives the latest raw motor name on the GTK thread. It does
    not imply a motor-to-expression mapping or mutate ``KaiState`` itself.
    """

    def __init__(
        self,
        on_neural_motor: Callable[[str | None], None],
        *,
        pending_motor_max_age: float = 3.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not math.isfinite(pending_motor_max_age) or pending_motor_max_age < 0:
            raise ValueError("pending_motor_max_age must be finite and non-negative")
        self._on_neural_motor = on_neural_motor
        self._pending_motor_max_age = pending_motor_max_age
        self._clock = clock
        self._owner_thread = threading.get_ident()
        self._utility_overrides: set[str] = set()
        self._latest_motor: str | None = None
        self._latest_motor_at: float | None = None
        self._has_latest_motor = False

    @property
    def utility_active(self) -> bool:
        return bool(self._utility_overrides)

    @property
    def latest_motor(self) -> str | None:
        return self._latest_motor if self._has_latest_motor else None

    def _assert_owner_thread(self) -> None:
        if threading.get_ident() != self._owner_thread:
            raise RuntimeError("Kai behavior coordinator must run on the GTK thread")

    def receive_neural_motor(self, motor: str | None) -> None:
        """Store the newest neural output, applying it only when utilities are idle."""
        self._assert_owner_thread()
        self._latest_motor = motor
        self._latest_motor_at = self._clock()
        self._has_latest_motor = True
        if not self._utility_overrides:
            self._on_neural_motor(motor)

    def set_utility_override(self, name: str, active: bool) -> None:
        """Track an independently named utility state (DnD, conversion, error)."""
        self._assert_owner_thread()
        was_active = bool(self._utility_overrides)
        if active:
            self._utility_overrides.add(name)
        else:
            self._utility_overrides.discard(name)
        if was_active and not self._utility_overrides and self._has_latest_motor:
            latest_is_fresh = (
                self._latest_motor_at is not None
                and self._clock() - self._latest_motor_at <= self._pending_motor_max_age
            )
            self._on_neural_motor(self._latest_motor if latest_is_fresh else None)


class KaiMotorDecoder:
    """Prefer a decoded emotional SAD motor over its competing CANTO decision."""

    def __init__(self, decoder=None) -> None:
        if decoder is None:
            from kairos_bar.core._vendor.pestinha.core.nervous_system import MotorDecoder

            decoder = MotorDecoder()
        self._decoder = decoder
        self.current: str | None = None

    def update(self, activity: Mapping[str, float], now: float | None = None):
        timestamp = time.monotonic() if now is None else float(now)
        previous = self.current
        motor, changed = self._decoder.update(activity, now=timestamp)
        # GLOOM can excite both SAD (emotion) and CANTO (decision). The
        # one-output decoder otherwise hides the emotional motor behind the
        # physical decision. Preserve the actual SAD firing when both compete.
        if motor == "CANTO" and activity.get("SAD", 0.0) >= self._decoder.threshold:
            self._decoder.current = "SAD"
            self._decoder.since = timestamp
            motor = "SAD"
            changed = previous != "SAD"
        self.current = motor
        return motor, changed


class KaiRuntime:
    """Run the original LIF network outside GTK and coalesce GTK deliveries."""

    def __init__(
        self,
        on_motor_state: Callable[[str | None], None],
        *,
        state_path: Path | None = None,
        brain_factory: Callable[[], object] | None = None,
        decoder_factory: Callable[[], object] | None = None,
        tick_seconds: float = TICK_SECONDS,
    ) -> None:
        if not math.isfinite(tick_seconds) or tick_seconds <= 0:
            raise ValueError("tick_seconds must be positive and finite")
        self._on_motor_state = on_motor_state
        self._state_path = state_path or neural_state_path()
        self._brain_factory = brain_factory
        self._decoder_factory = decoder_factory
        self._tick_seconds = tick_seconds

        self._condition = threading.Condition()
        self._active = False
        self._shutdown = False
        self._thread: threading.Thread | None = None
        self._latest_stimuli: dict[str, float] = {}
        self._generation = 0
        self._stopping = True
        self._pending_state: object | str | None = _NO_PENDING_STATE
        self._idle_source_id = 0
        self._error: str | None = None
        self._tick_count = 0
        self._cpu_seconds = 0.0

    @property
    def error(self) -> str | None:
        with self._condition:
            return self._error

    @property
    def tick_count(self) -> int:
        with self._condition:
            return self._tick_count

    @property
    def cpu_seconds(self) -> float:
        with self._condition:
            return self._cpu_seconds

    @property
    def worker_alive(self) -> bool:
        thread = self._thread
        return bool(thread and thread.is_alive())

    def start(self) -> bool:
        """Start or resume simulation when the Kai widget is mapped."""
        with self._condition:
            if self._shutdown or self._error is not None:
                return False
            if self._thread is not None and self._thread.is_alive():
                self._active = True
                self._condition.notify_all()
                return True
            self._active = True
            self._stopping = False
            self._generation += 1
            generation = self._generation
            self._thread = threading.Thread(
                target=self._run,
                args=(generation,),
                name="kai-neural-worker",
                daemon=False,
            )
            self._thread.start()
            return True

    def pause(self) -> None:
        """Pause neural stepping while the Kai widget is unmapped."""
        with self._condition:
            self._active = False
            self._condition.notify_all()

    def shutdown(self) -> None:
        """Request a clean worker exit; the GTK thread does not wait on simulation."""
        with self._condition:
            self._active = False
            self._shutdown = True
            self._stopping = True
            self._pending_state = _NO_PENDING_STATE
            idle_id = self._idle_source_id
            self._idle_source_id = 0
            thread = self._thread
            self._condition.notify_all()
        if idle_id:
            try:
                GLib.source_remove(idle_id)
            except GLib.Error:
                pass
        if thread is not None and thread.is_alive():
            # Shutdown is the one point where a bounded wait is preferable to
            # leaving a non-daemon worker keeping a closed GTK process alive.
            thread.join(timeout=2.0)
            if thread.is_alive():
                LOGGER.warning("Kai neural worker did not stop within 2 seconds")

    def wait_stopped(self, timeout: float | None = None) -> bool:
        """Wait for shutdown from tests or non-GTK callers."""
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout=timeout)
        return not thread.is_alive()

    def submit_stimuli(self, values: Mapping[str, float]) -> None:
        """Replace the single pending input vector; unsupported channels stay inactive."""
        safe: dict[str, float] = {}
        for name, raw_value in values.items():
            if name not in SUPPORTED_KAI_CHANNELS:
                continue
            try:
                value = float(raw_value)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value):
                continue
            value = min(1.0, max(0.0, value))
            if value > 0:
                safe[name] = value
        with self._condition:
            self._latest_stimuli = safe

    def _make_brain_and_decoder(self):
        if self._brain_factory is not None:
            brain = self._brain_factory()
            if self._decoder_factory is None:
                decoder = KaiMotorDecoder()
            else:
                decoder = self._decoder_factory()
            return brain, decoder

        # This network uses small matrix-vector products; OpenBLAS's default
        # large thread pool costs more than it saves here. Respect any explicit
        # user setting, otherwise keep the neural worker single-threaded.
        os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

        from kairos_bar.core._vendor.pestinha.core.nervous_system import LIFBrain

        return LIFBrain(seed=7), KaiMotorDecoder()

    def _run(self, generation: int) -> None:
        brain = None
        decoder = None
        last_step = time.monotonic()
        last_save = last_step
        try:
            brain, decoder = self._make_brain_and_decoder()
            try:
                brain.load(str(self._state_path))
            except (AttributeError, OSError, ValueError):
                LOGGER.info("Kai neural state could not be loaded; using fresh state")

            while True:
                with self._condition:
                    while not self._active and not self._shutdown:
                        self._condition.wait()
                    if self._shutdown or generation != self._generation:
                        break
                    self._condition.wait(timeout=self._tick_seconds)
                    if self._shutdown or generation != self._generation:
                        break
                    if not self._active:
                        continue
                    stimuli = dict(self._latest_stimuli)

                now = time.monotonic()
                dt_ms = max(
                    1,
                    min(
                        MAX_SIMULATION_STEP_MS,
                        round((now - last_step) * 1000.0),
                    ),
                )
                last_step = now
                cpu_before = time.thread_time()
                brain.stimulate(stimuli)
                brain.step(dt_ms)
                motor_state, changed = decoder.update(
                    brain.motor_activity(), now=now
                )
                cpu_used = time.thread_time() - cpu_before

                with self._condition:
                    self._tick_count += 1
                    self._cpu_seconds += cpu_used

                if changed:
                    self._queue_motor_state(motor_state, generation)

                if now - last_save >= SAVE_INTERVAL_SECONDS:
                    brain.save(str(self._state_path))
                    last_save = now
        except ModuleNotFoundError as error:
            message = f"neural runtime dependency unavailable: {error.name}"
            with self._condition:
                self._error = message
            LOGGER.warning("Kai neural runtime disabled: %s", message)
        except Exception as error:
            with self._condition:
                self._error = str(error)
            LOGGER.exception("Kai neural runtime stopped after an error")
        finally:
            if brain is not None:
                try:
                    brain.save(str(self._state_path))
                except Exception:
                    LOGGER.exception("Could not save Kai neural state")
            with self._condition:
                if generation == self._generation:
                    self._active = False
                    self._stopping = True
                    self._pending_state = _NO_PENDING_STATE

    def _queue_motor_state(self, motor_state: str | None, generation: int) -> None:
        with self._condition:
            if self._stopping or self._shutdown or generation != self._generation:
                return
            self._pending_state = motor_state
            if self._idle_source_id:
                return
            self._idle_source_id = GLib.idle_add(
                self._dispatch_motor_state, generation
            )

    def _dispatch_motor_state(self, generation: int) -> bool:
        with self._condition:
            self._idle_source_id = 0
            if self._stopping or self._shutdown or generation != self._generation:
                self._pending_state = _NO_PENDING_STATE
                return GLib.SOURCE_REMOVE
            motor_state = self._pending_state
            self._pending_state = _NO_PENDING_STATE
        if motor_state is not _NO_PENDING_STATE:
            self._on_motor_state(motor_state)
        return GLib.SOURCE_REMOVE
