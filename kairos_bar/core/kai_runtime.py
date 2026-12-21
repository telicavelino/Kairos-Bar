"""UI-independent worker lifecycle for Kai's original neural runtime.

The worker owns neural objects and never reads or mutates UI state. Decoded
motors are delivered through an injected owner-thread dispatcher.
"""

from __future__ import annotations

import logging
import math
import os
from pathlib import Path
import threading
import time
from typing import Callable, Mapping, Protocol


LOGGER = logging.getLogger(__name__)
TICK_SECONDS = 0.1
MAX_SIMULATION_STEP_MS = 400
SAVE_INTERVAL_SECONDS = 60.0
SUPPORTED_KAI_CHANNELS = frozenset({"POKE", "DRAG", "LONELY"})
_NO_PENDING_STATE = object()


class KaiMotorDecoder:
    """Prefer an emotional SAD output when it competes with CANTO."""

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
        if motor == "CANTO" and activity.get("SAD", 0.0) >= self._decoder.threshold:
            self._decoder.current = "SAD"
            self._decoder.since = timestamp
            motor = "SAD"
            changed = previous != "SAD"
        self.current = motor
        return motor, changed


class OwnerThreadDispatcher(Protocol):
    """Schedule callbacks on the UI owner thread without naming a toolkit."""

    def post(self, callback: Callable[[], None]) -> object: ...

    def cancel(self, handle: object) -> None: ...


class KaiBehaviorCoordinator:
    """Hold neural motor results behind active utility-state overrides.

    The callback receives the latest raw motor name on the owner thread. It does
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
            raise RuntimeError("Kai behavior coordinator must run on the owner thread")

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


class KaiRuntime:
    """Run the original LIF network off-thread and coalesce owner delivery."""

    def __init__(
        self,
        on_motor_state: Callable[[str | None], None],
        *,
        state_path: Path,
        dispatcher: OwnerThreadDispatcher,
        brain_factory: Callable[[], object] | None = None,
        decoder_factory: Callable[[], object] | None = None,
        tick_seconds: float = TICK_SECONDS,
    ) -> None:
        if not math.isfinite(tick_seconds) or tick_seconds <= 0:
            raise ValueError("tick_seconds must be positive and finite")
        self._on_motor_state = on_motor_state
        self._state_path = Path(state_path)
        self._dispatcher = dispatcher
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
        self._delivery_handle: object | None = None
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
        """Start or resume simulation when the host view becomes active."""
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
        """Pause neural stepping while the host view is inactive."""
        with self._condition:
            self._active = False
            self._condition.notify_all()

    def shutdown(self) -> None:
        """Request shutdown and wait briefly for the worker, for non-UI callers."""
        self.request_shutdown()
        thread = self._thread
        if thread is not None and thread.is_alive():
            # The UI should use request_shutdown() and wait from a cleanup
            # thread; this bounded wait is retained for existing callers/tests.
            thread.join(timeout=2.0)
            if thread.is_alive():
                LOGGER.warning("Kai neural worker did not stop within 2 seconds")

    def request_shutdown(self) -> None:
        """Signal worker/dispatcher shutdown without joining on the caller thread."""
        with self._condition:
            self._active = False
            self._shutdown = True
            self._stopping = True
            self._pending_state = _NO_PENDING_STATE
            delivery_handle = self._delivery_handle
            self._delivery_handle = None
            self._condition.notify_all()
        if delivery_handle is not None:
            try:
                self._dispatcher.cancel(delivery_handle)
            except Exception:
                pass

    def wait_stopped(self, timeout: float | None = None) -> bool:
        """Wait for shutdown from tests or non-UI callers."""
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
                from kairos_bar.core._vendor.pestinha.core.nervous_system import MotorDecoder

                decoder = KaiMotorDecoder(MotorDecoder())
            else:
                decoder = self._decoder_factory()
            return brain, decoder

        # This network uses small matrix-vector products; OpenBLAS's default
        # large thread pool costs more than it saves here. Respect any explicit
        # user setting, otherwise keep the neural worker single-threaded.
        os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

        from kairos_bar.core._vendor.pestinha.core.nervous_system import (
            LIFBrain,
            MotorDecoder,
        )

        return LIFBrain(seed=7), KaiMotorDecoder(MotorDecoder())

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
            if self._delivery_handle is not None:
                return
            self._delivery_handle = self._dispatcher.post(
                lambda: self._dispatch_motor_state(generation)
            )

    def _dispatch_motor_state(self, generation: int) -> None:
        with self._condition:
            self._delivery_handle = None
            if self._stopping or self._shutdown or generation != self._generation:
                self._pending_state = _NO_PENDING_STATE
                return
            motor_state = self._pending_state
            self._pending_state = _NO_PENDING_STATE
        if motor_state is not _NO_PENDING_STATE:
            self._on_motor_state(motor_state)
