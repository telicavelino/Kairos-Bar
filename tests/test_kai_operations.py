from __future__ import annotations

import threading
import time
import unittest
import sys
from unittest.mock import patch

from kairos_bar.interface.bar.kai_files import KaiFileInfo, KaiFileType
from kairos_bar.interface.bar.kai_operations import KaiOperation, KaiOperationManager, KaiOperationStatus
from kairos_bar.interface.bar.kai_converters import (
    ConversionResult, ConversionCancelled, _run_cancellable,
)


class KaiOperationCancellationTests(unittest.TestCase):
    def test_cancel_current_cancels_pending_batch_and_never_starts_next(self):
        info = KaiFileInfo("source.mp4", KaiFileType.VIDEO, ".mp4", "video/mp4", 10, "Vídeo")
        first = KaiOperation.new(info, "MKV", "/tmp")
        second = KaiOperation.new(info, "MKV", "/tmp")
        started = threading.Event()

        def slow_convert(*_args, cancel_event=None, **_kwargs):
            started.set()
            while cancel_event is not None and not cancel_event.wait(0.01):
                pass
            return ConversionResult(False, None, "cancelled", ".mp4", "MKV")

        manager = KaiOperationManager()
        with patch("kairos_bar.interface.bar.kai_converters.VideoConverter.convert", side_effect=slow_convert):
            manager.submit(first)
            manager.submit(second)
            self.assertTrue(started.wait(1))
            manager.cancel_current()
            worker = manager._current_thread
            if worker is not None:
                worker.join(2)
            self.assertEqual(first.status, KaiOperationStatus.CANCELLED)
            self.assertEqual(second.status, KaiOperationStatus.CANCELLED)
            self.assertFalse(manager.has_active)

    def test_cancellable_runner_stops_a_long_running_child(self):
        event = threading.Event()
        timer = threading.Timer(0.1, event.set)
        timer.start()
        try:
            with self.assertRaises(ConversionCancelled):
                _run_cancellable(
                    [sys.executable, "-c", "import subprocess,time; subprocess.Popen(['sleep','30']); time.sleep(30)"],
                    timeout=10,
                    cancel_event=event,
                )
        finally:
            timer.cancel()

    def test_shutdown_rejects_new_operations(self):
        info = KaiFileInfo("source.png", KaiFileType.IMAGE, ".png", "image/png", 10, "Imagem")
        manager = KaiOperationManager()
        manager.shutdown()
        operation = KaiOperation.new(info, "JPEG", "/tmp")
        manager.submit(operation)
        self.assertEqual(operation.status, KaiOperationStatus.CANCELLED)


if __name__ == "__main__":
    unittest.main()
