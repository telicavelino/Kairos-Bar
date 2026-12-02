"""Session lock signal handling without locking the live desktop in tests."""

import unittest
from unittest.mock import patch

import gi

gi.require_version("Gio", "2.0")
from gi.repository import GLib

from kairos_bar.core.session_lock import SessionLockMonitor, _ENDPOINTS


class _FakeConnection:
    def __init__(self):
        self.subscriptions = []
        self.unsubscribed = []
        self.pending_calls = []

    def signal_subscribe(self, *args):
        self.subscriptions.append(args)
        return len(self.subscriptions)

    def signal_unsubscribe(self, subscription):
        self.unsubscribed.append(subscription)

    def call(self, *args):
        self.pending_calls.append(args)

    def call_finish(self, result):
        if isinstance(result, Exception):
            raise result
        return result


class _FailSecondSubscriptionConnection(_FakeConnection):
    def signal_subscribe(self, *args):
        if len(self.subscriptions) == 1:
            raise RuntimeError("test subscription failure")
        return super().signal_subscribe(*args)


class SessionLockMonitorTests(unittest.TestCase):
    def test_initial_state_query_and_unlock_signal_publish_only_changes(self):
        connection = _FakeConnection()
        observed = []
        monitor = SessionLockMonitor(observed.append, connection=connection)
        self.assertTrue(monitor.start())
        self.assertEqual(len(connection.subscriptions), 2)
        self.assertEqual(len(connection.pending_calls), 1)

        callback = connection.pending_calls[0][-2]
        user_data = connection.pending_calls[0][-1]
        callback(connection, GLib.Variant("(b)", (True,)), user_data)
        self.assertTrue(monitor.ready)
        self.assertTrue(monitor.locked)
        self.assertEqual(observed, [True])

        endpoint = _ENDPOINTS[0]
        monitor._on_active_changed(
            connection,
            endpoint.service,
            endpoint.path,
            endpoint.interface,
            "ActiveChanged",
            GLib.Variant("(b)", (False,)),
            endpoint,
        )
        self.assertFalse(monitor.locked)
        self.assertEqual(observed, [True, False])

        # Duplicate service signals do not cause duplicate unlock deliveries.
        monitor._on_active_changed(
            connection,
            endpoint.service,
            endpoint.path,
            endpoint.interface,
            "ActiveChanged",
            GLib.Variant("(b)", (False,)),
            endpoint,
        )
        self.assertEqual(observed, [True, False])
        monitor.stop()
        self.assertEqual(connection.unsubscribed, [1, 2])

    def test_signal_received_during_initial_query_wins_over_stale_snapshot(self):
        connection = _FakeConnection()
        observed = []
        monitor = SessionLockMonitor(observed.append, connection=connection)
        monitor.start()
        callback, user_data = connection.pending_calls[0][-2:]
        endpoint = _ENDPOINTS[0]
        monitor._on_active_changed(
            connection,
            endpoint.service,
            endpoint.path,
            endpoint.interface,
            "ActiveChanged",
            GLib.Variant("(b)", (False,)),
            endpoint,
        )
        callback(connection, GLib.Variant("(b)", (True,)), user_data)
        self.assertFalse(monitor.locked)
        self.assertEqual(observed, [False])
        monitor.stop()

    def test_falls_back_to_freedesktop_screensaver_when_gnome_query_fails(self):
        connection = _FakeConnection()
        observed = []
        monitor = SessionLockMonitor(observed.append, connection=connection)
        monitor.start()
        first_callback, first_data = connection.pending_calls[0][-2:]
        failure = GLib.Error.new_literal(
            GLib.quark_from_string("test-dbus"), "service unavailable", 1
        )
        first_callback(connection, failure, first_data)
        self.assertEqual(len(connection.pending_calls), 2)
        second_callback, second_data = connection.pending_calls[1][-2:]
        second_callback(connection, GLib.Variant("(b)", (False,)), second_data)
        self.assertEqual(monitor.active_endpoint, "org.freedesktop.ScreenSaver")
        self.assertFalse(monitor.locked)
        self.assertEqual(observed, [False])
        monitor.stop()

    def test_malformed_lock_signal_is_ignored(self):
        observed = []
        monitor = SessionLockMonitor(observed.append, connection=_FakeConnection())
        monitor._on_active_changed(
            None, "", "", "", "ActiveChanged", GLib.Variant("(s)", ("locked",)), None
        )
        self.assertEqual(observed, [])

    def test_partial_subscription_failure_unsubscribes_before_fallback(self):
        connection = _FailSecondSubscriptionConnection()
        observed = []
        monitor = SessionLockMonitor(observed.append, connection=connection)
        self.assertFalse(monitor.start())
        self.assertTrue(monitor.ready)
        self.assertIsNone(monitor.locked)
        self.assertEqual(observed, [None])
        self.assertEqual(connection.unsubscribed, [1])
        monitor.stop()

    def test_unavailable_session_bus_is_optional_and_schedules_recovery(self):
        observed = []
        monitor = SessionLockMonitor(observed.append)
        with (
            patch(
                "kairos_bar.core.session_lock.Gio.bus_get_sync",
                side_effect=OSError("session bus is not ready"),
            ),
            patch(
                "kairos_bar.core.session_lock.GLib.timeout_add_seconds",
                return_value=77,
            ) as schedule,
            patch("kairos_bar.core.session_lock.GLib.source_remove") as remove_source,
        ):
            self.assertFalse(monitor.start())
            monitor.stop()
        self.assertTrue(monitor.ready)
        self.assertIsNone(monitor.locked)
        self.assertEqual(observed, [None])
        schedule.assert_called_once()
        remove_source.assert_called_once_with(77)


if __name__ == "__main__":
    unittest.main()
