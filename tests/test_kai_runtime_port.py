"""Characterize neural worker delivery behind a toolkit-neutral port."""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from kairos_bar.core.kai_runtime import KaiRuntime


class _QueueDispatcher:
    def __init__(self) -> None:
        self.callbacks: OrderedDict[int, object] = OrderedDict()
        self.next_handle = 1

    def post(self, callback):
        handle = self.next_handle
        self.next_handle += 1
        self.callbacks[handle] = callback
        return handle

    def cancel(self, handle):
        self.callbacks.pop(handle, None)

    def dispatch_pending(self):
        pending = list(self.callbacks.items())
        self.callbacks.clear()
        for _handle, callback in pending:
            callback()


class _Brain:
    instance = None

    def __init__(self):
        type(self).instance = self
        self.received = []
        self.saved = False

    def load(self, _path):
        return False

    def stimulate(self, values):
        self.received.append(dict(values))

    def step(self, _dt_ms):
        pass

    def motor_activity(self):
        return {"WATCH": 7.0 if self.received[-1].get("DRAG") else 0.0}

    def save(self, _path):
        self.saved = True


class _Decoder:
    def __init__(self):
        self.current = None

    def update(self, activity, now=None):
        del now
        candidate = "WATCH" if activity["WATCH"] >= 6.0 else None
        changed = candidate != self.current
        self.current = candidate
        return candidate, changed


class KaiRuntimePortTests(unittest.TestCase):
    def test_worker_uses_injected_dispatcher_and_delivers_only_on_owner_thread(self):
        dispatcher = _QueueDispatcher()
        delivered = []
        owner_thread = threading.get_ident()
        with tempfile.TemporaryDirectory() as directory:
            runtime = KaiRuntime(
                lambda state: delivered.append((state, threading.get_ident())),
                state_path=Path(directory) / "brain-state.json",
                dispatcher=dispatcher,
                brain_factory=_Brain,
                decoder_factory=_Decoder,
                tick_seconds=0.01,
            )
            runtime.submit_stimuli({"DRAG": 3.0, "POKE": 0.5, "UNKNOWN": 1.0})
            self.assertTrue(runtime.start())
            deadline = time.monotonic() + 2.0
            while not dispatcher.callbacks and time.monotonic() < deadline:
                time.sleep(0.002)
            self.assertTrue(dispatcher.callbacks, "worker did not post to injected dispatcher")
            dispatcher.dispatch_pending()
            runtime.shutdown()
            self.assertTrue(runtime.wait_stopped(timeout=2.0))

        self.assertEqual(delivered, [("WATCH", owner_thread)])
        self.assertEqual(_Brain.instance.received[0], {"DRAG": 1.0, "POKE": 0.5})
        self.assertTrue(_Brain.instance.saved)

    def test_shutdown_cancels_pending_owner_thread_callback(self):
        dispatcher = _QueueDispatcher()
        delivered = []
        with tempfile.TemporaryDirectory() as directory:
            runtime = KaiRuntime(
                delivered.append,
                state_path=Path(directory) / "brain-state.json",
                dispatcher=dispatcher,
                brain_factory=_Brain,
                decoder_factory=_Decoder,
                tick_seconds=0.01,
            )
            runtime.submit_stimuli({"DRAG": 1.0})
            self.assertTrue(runtime.start())
            deadline = time.monotonic() + 2.0
            while not dispatcher.callbacks and time.monotonic() < deadline:
                time.sleep(0.002)
            self.assertTrue(dispatcher.callbacks)
            runtime.shutdown()
            self.assertTrue(runtime.wait_stopped(timeout=2.0))
            dispatcher.dispatch_pending()
        self.assertEqual(delivered, [])

    def test_request_shutdown_is_nonblocking_and_cancels_queued_delivery(self):
        dispatcher = _QueueDispatcher()
        delivered = []
        with tempfile.TemporaryDirectory() as directory:
            runtime = KaiRuntime(
                delivered.append,
                state_path=Path(directory) / "brain-state.json",
                dispatcher=dispatcher,
                brain_factory=_Brain,
                decoder_factory=_Decoder,
                tick_seconds=0.01,
            )
            runtime.submit_stimuli({"DRAG": 1.0})
            self.assertTrue(runtime.start())
            deadline = time.monotonic() + 2.0
            while not dispatcher.callbacks and time.monotonic() < deadline:
                time.sleep(0.002)
            self.assertTrue(dispatcher.callbacks)

            worker = runtime._thread
            self.assertIsNotNone(worker)
            with patch.object(worker, "join", wraps=worker.join) as join:
                runtime.request_shutdown()
                join.assert_not_called()

            self.assertTrue(runtime.wait_stopped(timeout=2.0))
            dispatcher.dispatch_pending()
        self.assertEqual(delivered, [])


if __name__ == "__main__":
    unittest.main()
