"""Persist and deliver the 18:00 verse according to native lock state."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import gi
gi.require_version("Gio", "2.0")
from gi.repository import GLib

from kairos_bar.core.application import KairosApplication
from kairos_bar.core.settings import Settings


class _LockMonitor:
    def __init__(self, ready=True, locked=False):
        self.ready = ready
        self.locked = locked
        self.connection = None


class _ProbeConnection:
    def __init__(self):
        self.calls = []

    def call(self, *args):
        self.calls.append(args)

    def call_finish(self, result):
        return result


class HolyTouchLockDeliveryTests(unittest.TestCase):
    def make_application(self, settings):
        with patch("kairos_bar.core.application.Settings", return_value=settings):
            application = KairosApplication()
        application.messages = []
        application.notifications = []
        application._queue_kai_message = application.messages.append
        application.send_notification = lambda key, notice: application.notifications.append((key, notice))
        application._probe_notification_service = (
            lambda event, *, from_pending: application._send_holy_touch_notification(
                event, from_pending=from_pending, service_checked=True
            )
        )
        return application

    @staticmethod
    def evening_verse(key="verse:2026-11-27:18:00"):
        return {
            "kind": "verse",
            "key": key,
            "verse": {
                "id": "alm1911:PSA.23.1-6:2026-11-27",
                "reference": "Salmos 23:1–6",
                "text": "O Senhor é o meu pastor.",
                "source_url": "https://www.gutenberg.org/ebooks/62383",
            },
        }

    def test_locked_verse_is_saved_and_delivered_once_after_unlock(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.set("holy_touch_enabled", True)
            app = self.make_application(settings)
            app._session_lock_monitor = _LockMonitor(ready=True, locked=True)
            event = self.evening_verse()

            app._send_holy_touch_notification(event)
            app._send_holy_touch_notification(event)
            pending = settings.get("holy_touch_pending_verse_notifications")
            self.assertEqual([item["key"] for item in pending], [event["key"]])
            self.assertEqual(app.notifications, [])
            self.assertEqual(app.messages, [])

            app._session_lock_monitor.locked = False
            app._on_session_lock_changed(False)
            self.assertEqual(settings.get("holy_touch_pending_verse_notifications"), [])
            self.assertEqual(len(app.notifications), 1)
            self.assertEqual(len(app.messages), 1)
            self.assertIn("Salmos 23:1–6", app.messages[0].body)
            self.assertIn("holy-touch-verse-verse-", app.notifications[0][0])

            app._on_session_lock_changed(False)
            self.assertEqual(len(app.notifications), 1)
            self.assertEqual(len(app.messages), 1)

    def test_initial_unknown_state_queues_until_monitor_resolves(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.set("holy_touch_enabled", True)
            app = self.make_application(settings)
            app._session_lock_monitor = _LockMonitor(ready=False, locked=None)
            event = self.evening_verse()

            app._send_holy_touch_notification(event)
            self.assertEqual(len(settings.get("holy_touch_pending_verse_notifications")), 1)
            self.assertEqual(app.notifications, [])
            app._session_lock_monitor.ready = True
            app._session_lock_monitor.locked = False
            app._on_session_lock_changed(False)
            self.assertEqual(len(app.notifications), 1)
            self.assertEqual(settings.get("holy_touch_pending_verse_notifications"), [])

    def test_ready_but_unknown_lock_state_does_not_flush_pending_verse(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.set("holy_touch_enabled", True)
            app = self.make_application(settings)
            app._session_lock_monitor = _LockMonitor(ready=True, locked=None)
            event = self.evening_verse()
            app._store_pending_evening_verse(event)

            app._on_session_lock_changed(None)
            app._flush_pending_evening_verses()

            self.assertEqual(len(settings.get("holy_touch_pending_verse_notifications")), 1)
            self.assertEqual(app.notifications, [])
            self.assertEqual(app.messages, [])

    def test_missing_lock_monitor_keeps_pending_verse(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.set("holy_touch_enabled", True)
            app = self.make_application(settings)
            event = self.evening_verse()
            app._store_pending_evening_verse(event)

            app._flush_pending_evening_verses()

            self.assertEqual(len(settings.get("holy_touch_pending_verse_notifications")), 1)
            self.assertEqual(app.notifications, [])

    def test_opt_out_clears_pending_verse_without_delivery(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.set("holy_touch_enabled", True)
            app = self.make_application(settings)
            event = self.evening_verse()
            app._store_pending_evening_verse(event)
            settings.set("holy_touch_enabled", False)
            app._flush_pending_evening_verses()
            self.assertEqual(settings.get("holy_touch_pending_verse_notifications"), [])
            self.assertEqual(app.notifications, [])
            self.assertEqual(app.messages, [])

    def test_notification_service_error_keeps_evening_verse_pending(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.set("holy_touch_enabled", True)
            app = self.make_application(settings)
            app._session_lock_monitor = _LockMonitor(ready=True, locked=False)
            app.send_notification = lambda *_args: (_ for _ in ()).throw(
                RuntimeError("notification service unavailable")
            )

            app._send_holy_touch_notification(
                self.evening_verse(), service_checked=True
            )
            self.assertEqual(len(settings.get("holy_touch_pending_verse_notifications")), 1)
            self.assertEqual(app.messages, [])

    def test_absent_notification_owner_is_probed_async_and_event_stays_pending(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.set("holy_touch_enabled", True)
            app = self.make_application(settings)
            app._probe_notification_service = KairosApplication._probe_notification_service.__get__(app)
            monitor = _LockMonitor(ready=True, locked=False)
            monitor.connection = _ProbeConnection()
            app._session_lock_monitor = monitor
            event = self.evening_verse()

            app._send_holy_touch_notification(event)
            self.assertEqual(app.notifications, [])
            callback, user_data = monitor.connection.calls[0][-2:]
            callback(monitor.connection, GLib.Variant("(b)", (False,)), user_data)
            self.assertEqual(len(settings.get("holy_touch_pending_verse_notifications")), 1)
            self.assertEqual(app.notifications, [])

            app._flush_pending_evening_verses()
            callback, user_data = monitor.connection.calls[1][-2:]
            callback(monitor.connection, GLib.Variant("(b)", (True,)), user_data)
            self.assertEqual(len(app.notifications), 1)
            self.assertEqual(len(app.messages), 1)
            self.assertEqual(settings.get("holy_touch_pending_verse_notifications"), [])


if __name__ == "__main__":
    unittest.main()
