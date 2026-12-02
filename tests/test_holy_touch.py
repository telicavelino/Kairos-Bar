from __future__ import annotations

import tempfile
import json
import sqlite3
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from kairos_bar.core.holy_touch import (
    LocalBibleProvider,
    TRANSLATION_NAME,
    BibleSourceUnavailable,
    HolyTouchScheduler,
    record_walk_action,
    set_daily_activity,
    snooze_walk,
    toggle_favorite,
    valid_time,
)
from kairos_bar.core.settings import Settings


class FakeProvider:
    ready = True

    def __init__(self):
        self.calls = 0

    def fetch_random_passage(self):
        self.calls += 1
        return {
            "id": f"alm1911:PSA.23.1-6:{self.calls}",
            "translation": TRANSLATION_NAME,
            "reference": "Salmos 23:1-6",
            "text": "Passagem completa de teste.",
            "source": "Project Gutenberg #62383",
            "book_id": "PSA",
            "chapter": 23,
        }


class HolyTouchTests(unittest.TestCase):
    def settings(self, folder):
        settings = Settings(Path(folder) / "settings.json")
        settings.set("holy_touch_enabled", True)
        return settings

    def test_first_settings_start_uses_defaults_without_touching_other_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "kairos-bar" / "settings.json"
            settings = Settings(path)

            self.assertEqual(settings.get("holy_touch_verse_history"), [])
            self.assertEqual(settings.get("holy_touch_verse_favorites"), [])
            self.assertIn("holy_touch", settings.get("visible_modules", []))
            self.assertFalse(path.exists())

    def test_time_validation(self):
        self.assertTrue(valid_time("00:00"))
        self.assertTrue(valid_time("23:59"))
        self.assertFalse(valid_time("24:00"))
        self.assertFalse(valid_time("8:30"))

    def test_legacy_settings_expose_holy_touch_once_without_readding_after_hide(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(json.dumps({"visible_modules": ["media", "timer"]}), encoding="utf-8")
            settings = Settings(path)
            self.assertIn("holy_touch", settings.get("visible_modules"))
            settings.set("visible_modules", ["media", "timer"])
            reloaded = Settings(path)
            self.assertNotIn("holy_touch", reloaded.get("visible_modules"))

    def test_default_daily_verse_times_and_no_duplicate_notification(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            local_now = datetime.now().astimezone().replace(hour=6, minute=5, second=0, microsecond=0)
            provider = FakeProvider()
            sent = []
            scheduler = HolyTouchScheduler(settings, sent.append, provider=provider)
            first = scheduler.dispatch_due(local_now)
            second = scheduler.dispatch_due(local_now)
            self.assertEqual([event["kind"] for event in first], ["verse"])
            self.assertEqual(second, [])
            self.assertEqual(provider.calls, 1)
            self.assertEqual(len(sent), 1)
            self.assertEqual(len(settings.get("holy_touch_verse_history")), 1)

    def test_all_four_default_verse_slots_fire_at_their_local_times(self):
        for hour in (0, 6, 12, 18):
            with self.subTest(hour=hour), tempfile.TemporaryDirectory() as folder:
                settings = self.settings(folder)
                settings.set("holy_touch_daily_walk_enabled", False)
                now = datetime.now().astimezone().replace(hour=hour, minute=5, second=0, microsecond=0)
                events = HolyTouchScheduler(
                    settings, lambda _event: None, provider=FakeProvider()
                ).dispatch_due(now)
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["kind"], "verse")

    def test_18h_verse_catches_up_later_the_same_local_day_once(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            settings.set("holy_touch_verse_slots", [{"time": "18:00", "enabled": True}])
            settings.set("holy_touch_daily_walk_enabled", False)
            now = datetime.now().astimezone().replace(hour=23, minute=45, second=0, microsecond=0)
            scheduler = HolyTouchScheduler(
                settings, lambda _event: None, provider=FakeProvider()
            )
            first = scheduler.dispatch_due(now)
            self.assertEqual(len(first), 1)
            self.assertEqual(first[0]["key"], f"verse:{now.date().isoformat()}:18:00")
            self.assertEqual(
                [item["key"] for item in settings.get("holy_touch_pending_verse_notifications")],
                [first[0]["key"]],
            )
            self.assertEqual(scheduler.dispatch_due(now + timedelta(minutes=1)), [])

    def test_18h_verse_does_not_catch_up_after_its_local_day_or_without_opt_in(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            settings.set("holy_touch_verse_slots", [{"time": "18:00", "enabled": True}])
            settings.set("holy_touch_daily_walk_enabled", False)
            scheduler = HolyTouchScheduler(
                settings, lambda _event: None, provider=FakeProvider()
            )
            next_day_early = datetime.now().astimezone().replace(
                hour=0, minute=5, second=0, microsecond=0
            )
            self.assertEqual(scheduler.dispatch_due(next_day_early), [])
            settings.set("holy_touch_enabled", False)
            today_late = next_day_early.replace(hour=23, minute=45)
            self.assertEqual(scheduler.dispatch_due(today_late), [])

    def test_three_daily_walk_slots_fire_independently_in_local_time(self):
        for hour in (9, 15, 21):
            with self.subTest(hour=hour), tempfile.TemporaryDirectory() as folder:
                settings = self.settings(folder)
                settings.set("holy_touch_verses_enabled", False)
                now = datetime.now().astimezone().replace(hour=hour, minute=5, second=0, microsecond=0)
                events = HolyTouchScheduler(settings, lambda _event: None).dispatch_due(now)
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["kind"], "walk")

    def test_custom_time_and_individual_slot_toggle(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            settings.set("holy_touch_verse_slots", [{"time": "07:30", "enabled": True}])
            settings.set("holy_touch_daily_walk_enabled", False)
            now = datetime.now().astimezone().replace(hour=7, minute=35, second=0, microsecond=0)
            sent = []
            scheduler = HolyTouchScheduler(settings, sent.append, provider=FakeProvider())
            self.assertEqual([event["kind"] for event in scheduler.dispatch_due(now)], ["verse"])

            settings.set("holy_touch_verse_slots", [{"time": "07:30", "enabled": False}])
            next_day = now + timedelta(days=1)
            sent.clear()
            self.assertEqual(scheduler.dispatch_due(next_day), [])

    def test_master_off_preserves_preferences_and_suppresses_notifications(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            settings.set("holy_touch_enabled", False)
            settings.set("holy_touch_verse_favorites", [{"id": "fav"}])
            sent = []
            scheduler = HolyTouchScheduler(settings, sent.append, provider=FakeProvider())
            due = datetime.now().astimezone().replace(hour=9, minute=5, second=0, microsecond=0)
            self.assertEqual(scheduler.dispatch_due(due), [])
            self.assertEqual(sent, [])
            self.assertEqual(settings.get("holy_touch_verse_favorites"), [{"id": "fav"}])

    def test_walk_actions_and_activities_are_separate_and_persist(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            now = datetime.now().astimezone()
            key = f"walk:{now.date().isoformat()}:09:00"
            record_walk_action(settings, key, "complete", now)
            record_walk_action(settings, key + ":second", "not_yet", now)
            set_daily_activity(settings, "reading", True, now.date().isoformat())
            reloaded = Settings(settings.path)
            day = reloaded.get("holy_touch_activity")[now.date().isoformat()]
            self.assertEqual(day["reminders"][key], "complete")
            self.assertEqual(day["reminders"][key + ":second"], "not_yet")
            self.assertTrue(day["reading"])
            self.assertFalse(day["meditation"])

    def test_snooze_is_persisted_and_fires_once(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            now = datetime.now().astimezone()
            key = f"walk:{now.date().isoformat()}:09:00"
            settings.set("holy_touch_verse_slots", [])
            settings.set("holy_touch_walk_slots", [])
            snooze_walk(settings, key, now=now)
            snooze_walk(settings, key, now=now)
            self.assertEqual(len(settings.get("holy_touch_snoozes")), 1)
            sent = []
            scheduler = HolyTouchScheduler(settings, sent.append, provider=FakeProvider())
            event = scheduler.dispatch_due(now + timedelta(minutes=11))
            self.assertEqual(event, [{
                "kind": "walk",
                "key": key,
                "snoozed": True,
                "snooze_due_at": (now + timedelta(minutes=10)).isoformat(timespec="seconds"),
            }])
            self.assertEqual(settings.get("holy_touch_snoozes"), [])

    def test_repeated_snoozes_have_distinct_message_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            settings.set("holy_touch_verse_slots", [])
            settings.set("holy_touch_walk_slots", [])
            start = datetime.now().astimezone().replace(microsecond=0)
            key = f"walk:{start.date().isoformat()}:09:00"
            scheduler = HolyTouchScheduler(settings, lambda _event: None, provider=FakeProvider())

            snooze_walk(settings, key, now=start)
            first = scheduler.dispatch_due(start + timedelta(minutes=11))[0]
            snooze_walk(settings, key, now=start + timedelta(minutes=11))
            second = scheduler.dispatch_due(start + timedelta(minutes=22))[0]

            first_id = f"holy-touch-walk:{key}:snooze:{first['snooze_due_at']}"
            second_id = f"holy-touch-walk:{key}:snooze:{second['snooze_due_at']}"
            self.assertNotEqual(first_id, second_id)

    def test_favorites_toggle_and_history_persist(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            verse = {"id": "v1", "reference": "Salmos 23:1-6"}
            self.assertTrue(toggle_favorite(settings, verse))
            self.assertFalse(toggle_favorite(settings, verse))
            self.assertEqual(settings.get("holy_touch_verse_favorites"), [])

    def test_bundled_almeida_database_is_valid_and_public_domain_edition(self):
        provider = LocalBibleProvider()
        self.assertTrue(provider.ready)
        connection = sqlite3.connect(provider.database_path)
        try:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM books").fetchone()[0], 66)
            self.assertEqual(connection.execute("SELECT COUNT(DISTINCT book_id || ':' || chapter) FROM verses").fetchone()[0], 1189)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM verses").fetchone()[0], 31104)
            metadata = dict(connection.execute("SELECT key, value FROM metadata"))
            self.assertEqual(metadata["translation"], TRANSLATION_NAME)
            self.assertEqual(metadata["source_file_sha256"], "bf9c6053bfb441d117a2a128d4edec9fbe935f415bc8f7bf4e1f3f9121790215")
            self.assertIn("Project Gutenberg eBook #62383", metadata["source"])
        finally:
            connection.close()

    def test_local_provider_returns_reference_translation_and_historical_text(self):
        provider = LocalBibleProvider()
        with patch("kairos_bar.core.holy_touch.random.choice", return_value=("PSA", 23, 1, 6)):
            passage = provider.fetch_random_passage()
        self.assertEqual(passage["translation"], "Almeida (1911)")
        self.assertEqual(passage["reference"], "Salmos 23:1–6")
        self.assertIn("O Senhor é o meu pastor", passage["text"])
        self.assertEqual(passage["source_url"], "https://www.gutenberg.org/ebooks/62383")

    def test_local_context_reads_complete_chapter(self):
        chapter = LocalBibleProvider().fetch_chapter("PSA", 23)
        self.assertEqual(chapter["book_name"], "Salmos")
        self.assertEqual(chapter["chapter"], 23)
        self.assertEqual(len(chapter["verses"]), 6)
        self.assertTrue(chapter["verses"][0][1].startswith("O Senhor é o meu pastor"))

    def test_missing_local_database_is_reported_without_network_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = LocalBibleProvider(Path(folder) / "missing.sqlite")
            self.assertFalse(provider.ready)
            with self.assertRaises(BibleSourceUnavailable):
                provider.fetch_random_passage()

    def test_legacy_bible_migration_preserves_history_favorites_and_old_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            history = [
                {"id": "old", "translation": "NTLH", "text": "legacy text"},
                {"id": "local", "translation": "Almeida (1911)", "text": "local text"},
                {"id": "unlabelled", "text": "older record without translation metadata"},
                "unparsed legacy record",
            ]
            favorites = [
                {"id": "old-favorite", "translation": "ARC", "text": "legacy text"},
                {"id": "local-favorite", "translation": "Almeida (1911)", "text": "local favorite"},
            ]
            path.write_text(json.dumps({
                "holy_touch_translation": "NTLH",
                "appearance_mode": "dark",
                "bar_width": 1200,
                "holy_touch_verse_history": history,
                "holy_touch_verse_favorites": favorites,
            }), encoding="utf-8")
            settings = Settings(path)
            self.assertEqual(settings.get("holy_touch_translation"), "NTLH")
            self.assertEqual(settings.get("appearance_mode"), "dark")
            self.assertEqual(settings.get("bar_width"), 1200)
            self.assertEqual(settings.get("holy_touch_verse_history"), history)
            self.assertEqual(settings.get("holy_touch_verse_favorites"), favorites)
            persisted = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(persisted["holy_touch_local_bible_migrated"])
            self.assertEqual(persisted["holy_touch_translation"], "NTLH")
            self.assertEqual(persisted["appearance_mode"], "dark")
            self.assertEqual(persisted["bar_width"], 1200)
            self.assertEqual(persisted["holy_touch_verse_history"], history)
            self.assertEqual(persisted["holy_touch_verse_favorites"], favorites)

            restarted = Settings(path)
            self.assertEqual(restarted.get("holy_touch_verse_history"), history)
            self.assertEqual(restarted.get("holy_touch_verse_favorites"), favorites)


    def test_restart_keeps_fired_ledger_and_preferences(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder)
            now = datetime.now().astimezone().replace(hour=15, minute=5, second=0, microsecond=0)
            settings.set("holy_touch_verse_slots", [])
            settings.set("holy_touch_walk_slots", [{"time": "15:00", "enabled": True}])
            scheduler = HolyTouchScheduler(settings, lambda _event: None, provider=FakeProvider())
            scheduler.dispatch_due(now)
            restarted = Settings(settings.path)
            sent = []
            scheduler_after_restart = HolyTouchScheduler(restarted, sent.append, provider=FakeProvider())
            scheduler_after_restart.dispatch_due(now)
            self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
