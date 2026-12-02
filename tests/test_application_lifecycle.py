"""Application shutdown must close the dock and its background services."""

import unittest
from unittest.mock import call, patch

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, Gtk

from kairos_bar.core.application import KairosApplication


class _FakeWindow:
    def __init__(self):
        self.calls = []

    def shutdown(self):
        self.calls.append("shutdown")

    def close(self):
        self.calls.append("close")


class _FakeScheduler:
    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


class _FakeLockMonitor:
    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


class ApplicationLifecycleTests(unittest.TestCase):
    def test_application_shutdown_closes_window_and_stops_scheduler(self):
        with patch("kairos_bar.core.application.Settings", return_value=object()):
            application = KairosApplication()
        window = _FakeWindow()
        scheduler = _FakeScheduler()
        lock_monitor = _FakeLockMonitor()
        pending_probe = Gio.Cancellable()
        application._window = window
        application._holy_touch_scheduler = scheduler
        application._session_lock_monitor = lock_monitor
        application._notification_probe_cancellables["pending"] = pending_probe
        application._reminder_poll_source_id = 101
        application._flow_context_poll_source_id = 102
        application._holy_touch_dispatch_sources = {103}

        with (
            patch.object(Gtk.Application, "do_shutdown", autospec=True),
            patch("kairos_bar.core.application.GLib.source_remove") as remove_source,
        ):
            application.do_shutdown()

        self.assertEqual(window.calls, ["shutdown", "close"])
        self.assertTrue(scheduler.stopped)
        self.assertTrue(lock_monitor.stopped)
        self.assertTrue(pending_probe.is_cancelled())
        self.assertCountEqual(
            remove_source.call_args_list,
            [call(101), call(102), call(103)],
        )
        self.assertIsNone(application._window)
        self.assertIsNone(application._holy_touch_scheduler)
        self.assertIsNone(application._session_lock_monitor)


if __name__ == "__main__":
    unittest.main()
