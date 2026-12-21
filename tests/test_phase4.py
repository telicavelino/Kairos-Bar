from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GObject, Gtk, GLib

from kairos_bar.core.settings import Settings
from kairos_bar.core.kairos_flow import check_context_suggestion, get_profiles
from kairos_bar.interface.phase4 import (
    _item_due_at,
    _normalize_shortenable_url,
    _safe_calculate,
    _shorten_url_with_isgd,
    notify_due_reminders,
)
from kairos_bar.interface.phase5 import FLOW_MODULES, MODULE_ICONS


class FakeApplication:
    def __init__(self):
        self.sent = []

    def send_notification(self, notification_id, notification):
        self.sent.append((notification_id, notification))


class PhaseFourTests(unittest.TestCase):
    def test_notes_are_available_in_kairos_flow_profiles(self):
        self.assertEqual(FLOW_MODULES["notes"], "Notas")
        self.assertEqual(MODULE_ICONS["notes"], "notebook-pen-symbolic")

    def test_calculator_accepts_math_and_rejects_code(self):
        self.assertEqual(_safe_calculate("(12 + 4) / 2"), 8)
        for expression in ('__import__("os")', "2 ** 100000000"):
            with self.assertRaises((ValueError, SyntaxError)):
                _safe_calculate(expression)

    def test_calculator_rejects_nested_exponent_resource_exhaustion(self):
        for expression in ("9**9**9", "2**5000", "(2**100)**100"):
            with self.assertRaises(ValueError):
                _safe_calculate(expression)

    def test_url_shortener_accepts_public_http_urls(self):
        self.assertEqual(
            _normalize_shortenable_url("  https://example.com/path?q=1  "),
            "https://example.com/path?q=1",
        )
        self.assertEqual(
            _normalize_shortenable_url("http://example.com"),
            "http://example.com",
        )

    def test_url_shortener_rejects_invalid_or_private_urls(self):
        for value in (
            "", "example.com", "ftp://example.com/file",
            "http://localhost", "http://127.0.0.1",
            "http://192.168.1.20", "https://user:pass@example.com",
            "https://example.com/a b",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    _normalize_shortenable_url(value)

    def test_url_shortener_handles_isgd_response(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _size):
                return b"https://is.gd/abc123\n"

        with patch("kairos_bar.interface.phase4.urllib.request.urlopen", return_value=Response()):
            self.assertEqual(
                _shorten_url_with_isgd("https://example.com"),
                "https://is.gd/abc123",
            )

    def test_productivity_data_persists(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            settings = Settings(path)
            item = {"kind": "reminder", "date": "2030-01-02", "text": "Call home"}
            settings.set("productivity_items", [item])
            reloaded = Settings(path)
            self.assertEqual(reloaded.get("productivity_items"), [item])

    def test_legacy_calendar_item_becomes_scheduled_notification(self):
        due = _item_due_at({"kind": "event", "date": "2030-01-02", "text": "Meeting"})
        self.assertEqual(due.strftime("%Y-%m-%d %H:%M"), "2030-01-02 09:00")

    def test_due_reminders_are_sent_once_with_distinct_ids(self):
        due = (datetime.now().astimezone() - timedelta(minutes=1)).isoformat(
            timespec="minutes"
        )
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.values["notified_reminders"] = []
            settings.values["productivity_items"] = [
                {"id": "first", "kind": "reminder", "due_at": due, "text": "First"},
                {"id": "second", "kind": "reminder", "due_at": due, "text": "Second"},
            ]
            app = FakeApplication()
            notify_due_reminders(settings, app)
            notify_due_reminders(settings, app)
            self.assertEqual(len(app.sent), 2)
            self.assertEqual(
                len({notification_id for notification_id, _ in app.sent}), 2
            )

    def test_due_reminder_callback_is_called_once_with_local_event_data(self):
        due = (datetime.now().astimezone() - timedelta(minutes=1)).isoformat(
            timespec="minutes"
        )
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            settings.values["notified_reminders"] = []
            settings.values["productivity_items"] = [{
                "id": "reading-reminder",
                "kind": "reminder",
                "due_at": due,
                "text": "Ler o capítulo escolhido",
            }]
            events = []
            app = FakeApplication()
            notify_due_reminders(settings, app, on_due=events.append)
            notify_due_reminders(settings, app, on_due=events.append)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["id"], "reading-reminder")
            self.assertEqual(events[0]["text"], "Ler o capítulo escolhido")
            self.assertEqual(events[0]["source"], "productivity_reminders")

    def test_search_changed_is_instance_only(self):
        GObject.type_class_ref(Gtk.SearchEntry.__gtype__)
        signal_id = GObject.signal_lookup("search-changed", Gtk.SearchEntry)
        self.assertNotEqual(signal_id, 0)
        self.assertEqual(GObject.signal_query(signal_id).param_types, ())

    def test_calendar_is_not_in_default_modules(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            self.assertNotIn("calendar", settings.get("visible_modules", []))

    def test_flow_profiles_are_available_and_persisted(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            profiles = get_profiles(settings)
            self.assertEqual(len(profiles), 4)
            settings.set("flow_profiles", profiles)
            self.assertEqual(get_profiles(Settings(settings.path)), profiles)

    def test_context_suggestions_are_opt_in_and_not_repeated(self):
        class App:
            def __init__(self):
                self.sent = []

            def send_notification(self, notification_id, notification):
                self.sent.append((notification_id, notification))

        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder) / "settings.json")
            app = App()
            with patch(
                "kairos_bar.core.kairos_flow.active_x11_profile",
                return_value="Developer Mode",
            ):
                check_context_suggestion(settings, app)
                self.assertEqual(app.sent, [])
                settings.set("flow_context_suggestions", True)
                check_context_suggestion(settings, app)
                check_context_suggestion(settings, app)
                loop = GLib.MainLoop()
                GLib.timeout_add(100, lambda: (loop.quit(), GLib.SOURCE_REMOVE)[1])
                loop.run()
            self.assertEqual(len(app.sent), 1)


if __name__ == "__main__":
    unittest.main()
