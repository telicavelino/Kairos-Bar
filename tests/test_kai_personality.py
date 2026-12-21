"""Deterministic offline personality, local memory and intentional petting."""

from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from kairos_bar.core.kai_personality import (
    KAI_SPEECH_BANK,
    KaiPersonality,
    KaiPersonalityMemory,
    KaiPettingTracker,
)


LUANDA = ZoneInfo("Africa/Luanda")


class _Settings:
    def __init__(self, enabled=True):
        self.values = {"holy_touch_enabled": enabled}

    def get(self, key, default=None):
        return self.values.get(key, default)


class KaiPersonalityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "kai" / "personality.json"
        self.now = datetime(2026, 11, 27, 18, 30, tzinfo=LUANDA)
        self.settings = _Settings()
        self.memory = KaiPersonalityMemory(self.path)
        self.personality = KaiPersonality(
            self.settings, memory=self.memory, now=lambda: self.now
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_bible_absence_days_are_persistent_and_use_local_calendar_dates(self):
        self.assertEqual(self.personality.bible_absence_days(), 0)
        self.memory.update(
            bible_last_read_date=(self.now.date() - timedelta(days=1)).isoformat()
        )
        self.assertEqual(self.personality.bible_absence_days(), 1)
        self.memory.update(
            bible_last_read_date=(self.now.date() - timedelta(days=4)).isoformat()
        )
        self.assertEqual(self.personality.bible_absence_days(), 4)
        self.personality.on_bible_read()
        self.assertEqual(self.personality.bible_absence_days(), 0)

    def test_first_install_without_bible_history_does_not_assume_absence(self):
        self.assertIsNone(self.personality.check_daily_absence())
        self.assertEqual(self.memory.snapshot()["bible_open_count"], 0)

    def test_religious_behavior_is_disabled_without_explicit_opt_in(self):
        self.settings.values["holy_touch_enabled"] = False
        self.assertIsNone(self.personality.check_daily_absence())
        self.assertEqual(self.personality.on_bible_opened(), ())
        response = self.personality.handle_event("petting_confirmed")
        self.assertFalse(response.refuse_petting)
        self.assertEqual(self.memory.snapshot()["bible_open_count"], 0)

    def test_absence_progression_uses_local_calendar_days_and_daily_cooldown(self):
        self.memory.update(bible_last_read_date=(self.now.date() - timedelta(days=1)).isoformat())
        message = self.personality.check_daily_absence()
        self.assertEqual(message.body, KAI_SPEECH_BANK[20])
        self.assertEqual(message.expression, "attentive")
        self.assertIn("explicit Bible reading", message.condition)
        self.assertIsNone(self.personality.check_daily_absence())

        self.now += timedelta(days=1)
        message = self.personality.check_daily_absence()
        self.assertEqual(message.body, KAI_SPEECH_BANK[21])
        self.assertEqual(message.expression, "attentive")

    def test_all_seven_absence_days_use_their_own_context_and_expression(self):
        self.memory.update(bible_last_read_date=self.now.date().isoformat())
        for day in range(1, 8):
            self.now += timedelta(days=1)
            message = self.personality.check_daily_absence()
            self.assertEqual(message.body, KAI_SPEECH_BANK[19 + day])
            self.assertEqual(message.expression, "attentive" if day < 3 else "melancholic")
            self.assertIsNone(self.personality.check_daily_absence())

    def test_seventh_day_prompt_enters_quiet_period_then_weekly_nudge(self):
        self.memory.update(bible_last_read_date=(self.now.date() - timedelta(days=7)).isoformat())
        message = self.personality.check_daily_absence()
        self.assertEqual(message.body, KAI_SPEECH_BANK[26])
        self.assertEqual(message.expression, "melancholic")
        self.assertIsNone(self.personality.check_daily_absence())

        self.now += timedelta(days=4)
        weekly = self.personality.check_daily_absence()
        self.assertEqual(weekly.body, KAI_SPEECH_BANK[27])
        self.assertEqual(weekly.expression, "melancholic")
        self.assertIsNone(self.personality.check_daily_absence())

    def test_bible_popover_surprise_uses_last_opened_date_not_last_read_date(self):
        self.memory.update(bible_last_opened_date=(self.now.date() - timedelta(days=1)).isoformat())
        self.assertEqual(self.personality.bible_open_absence_days(), 1)
        self.memory.update(bible_last_opened_date=self.now.date().isoformat())
        self.assertEqual(self.personality.bible_open_absence_days(), 0)

    def test_open_count_persists_without_claiming_reading_or_emitting_milestones(self):
        self.assertEqual(self.personality.on_bible_opened(), ())
        for _ in range(9):
            self.assertEqual(self.personality.on_bible_opened(), ())
        self.assertEqual(self.memory.snapshot()["bible_open_count"], 10)
        self.assertEqual(self.memory.snapshot()["satisfaction_points"], 10)
        self.assertEqual(self.memory.snapshot()["bible_last_read_date"], "")

    def test_each_completed_bible_reading_interval_adds_one_satisfaction_point(self):
        self.personality.on_bible_opened()
        self.assertEqual(self.memory.snapshot()["satisfaction_points"], 1)

        self.personality.on_bible_read()
        self.assertEqual(self.memory.snapshot()["satisfaction_points"], 2)
        self.now += timedelta(minutes=3)
        self.personality.on_bible_read()
        self.assertEqual(self.memory.snapshot()["satisfaction_points"], 3)
        self.assertEqual(self.memory.snapshot()["bible_read_count"], 2)

    def test_bible_reading_intervals_do_not_award_points_when_holy_touch_is_disabled(self):
        self.settings.values["holy_touch_enabled"] = False
        self.personality.on_bible_read()
        self.assertEqual(self.memory.snapshot()["satisfaction_points"], 0)

    def test_many_bible_module_openings_never_emit_reading_speech(self):
        for _ in range(50):
            self.assertEqual(self.personality.on_bible_opened(), ())
        self.assertEqual(self.memory.snapshot()["bible_open_count"], 50)
        self.assertEqual(self.memory.snapshot()["satisfaction_points"], 50)
        self.assertEqual(self.memory.snapshot()["bible_read_count"], 0)

    def test_opening_streak_no_longer_claims_a_reading_streak(self):
        self.memory.update(bible_open_count=3)
        for _ in range(7):
            messages = self.personality.on_bible_opened()
            self.now += timedelta(days=1)
        self.assertEqual(messages, ())
        self.assertEqual(self.memory.snapshot()["bible_read_count"], 0)

    def test_explicit_read_after_absence_clears_escalation_and_welcomes_back(self):
        self.memory.update(
            bible_last_read_date=(self.now.date() - timedelta(days=4)).isoformat(),
            bible_open_count=2,
        )
        self.personality.check_daily_absence()
        welcome = self.personality.on_bible_read()
        self.assertIn(welcome.body, KAI_SPEECH_BANK[10:20])
        state = self.memory.snapshot()
        self.assertEqual(state["last_absence_prompt_date"], "")
        self.assertEqual(state["silence_until_date"], "")

    def test_petting_speech_is_not_gated_by_bible_activity(self):
        response = self.personality.handle_event("petting_confirmed")
        self.assertFalse(response.refuse_petting)
        self.assertIn(response.message.body, KAI_SPEECH_BANK[30:40])

        self.now = self.now.replace(hour=17)
        response = self.personality.handle_event("petting_confirmed")
        self.assertFalse(response.refuse_petting)

        self.now = self.now.replace(hour=19)
        self.personality.on_bible_opened()
        response = self.personality.handle_event("petting_confirmed")
        self.assertFalse(response.refuse_petting)

    def test_speech_cooldowns_survive_restart(self):
        self.now = self.now.replace(hour=16)
        response = self.personality.handle_event("petting_confirmed")
        self.assertIn(response.message.body, KAI_SPEECH_BANK[30:34])
        restored = KaiPersonalityMemory(self.path)
        next_personality = KaiPersonality(self.settings, memory=restored, now=lambda: self.now)
        self.assertIsNone(next_personality.handle_event("petting_confirmed").message)

    def test_petting_stage_speeches_are_contextual_and_have_cooldowns(self):
        self.now = self.now.replace(hour=16)
        first = self.personality.handle_event("petting_confirmed")
        repeated = self.personality.handle_event(
            "petting_confirmed", {"repeated": True}
        )
        short = self.personality.handle_event("petting_short")
        prolonged = self.personality.handle_event("petting_prolonged")
        self.assertIn(first.message.body, KAI_SPEECH_BANK[30:34])
        self.assertIsNone(repeated.message)
        self.assertIn(short.message.body, KAI_SPEECH_BANK[34:37])
        self.assertIn(prolonged.message.body, KAI_SPEECH_BANK[37:40])
        self.assertEqual(prolonged.message.expression, "happy")
        self.assertIsNone(self.personality.handle_event("petting_prolonged").message)

    def test_petting_notification_occurs_only_each_fourteenth_unique_stroke(self):
        for number in range(1, 14):
            response = self.personality.handle_event(
                "petting_confirmed", {"event_id": f"pet-{number}"}
            )
            self.assertIsNone(response.notification, f"unexpected notification at {number}")
        self.assertEqual(self.memory.snapshot()["valid_petting_count"], 13)

        # Re-delivery of the same GTK event must not advance the counter.
        self.assertIsNone(self.personality.handle_event(
            "petting_confirmed", {"event_id": "pet-13"}
        ).notification)
        self.assertEqual(self.memory.snapshot()["valid_petting_count"], 13)

        fourteenth = self.personality.handle_event(
            "petting_confirmed", {"event_id": "pet-14"}
        )
        self.assertEqual(
            fourteenth.notification,
            ("kai-petting-cycle-1", "Kai", "Obrigado pelo carinho! Já recebi 14 carinhos."),
        )
        self.assertEqual(self.memory.snapshot()["valid_petting_count"], 0)
        self.assertIsNone(self.personality.handle_event(
            "petting_confirmed", {"event_id": "pet-14"}
        ).notification)

        restored_memory = KaiPersonalityMemory(self.path)
        restored = KaiPersonality(self.settings, memory=restored_memory, now=lambda: self.now)
        for number in range(15, 28):
            self.assertIsNone(restored.handle_event(
                "petting_confirmed", {"event_id": f"pet-{number}"}
            ).notification)
        second_cycle = restored.handle_event(
            "petting_confirmed", {"event_id": "pet-28"}
        )
        self.assertEqual(second_cycle.notification[0], "kai-petting-cycle-2")
        self.assertEqual(restored_memory.snapshot()["valid_petting_count"], 0)

    def test_pull_milestones_are_exact_persistent_and_independent_of_petting(self):
        for number in range(1, 7):
            self.assertIsNone(self.personality.handle_event(
                "manual_drag_completed", {"event_id": f"drag-{number}"}
            ).message)
        for number in range(1, 14):
            self.assertIsNone(self.personality.handle_event(
                "petting_confirmed", {"event_id": f"stroke-{number}"}
            ).notification)

        seventh_pull = self.personality.handle_event(
            "manual_drag_completed", {"event_id": "drag-7"}
        ).message
        self.assertEqual(seventh_pull.body, "Gostas muito, né?")
        self.assertIsNone(seventh_pull.expression)
        self.assertEqual(self.memory.snapshot()["manual_drag_completed_count"], 7)
        self.assertEqual(self.memory.snapshot()["valid_petting_count"], 13)
        self.assertIsNone(self.personality.handle_event(
            "manual_drag_completed", {"event_id": "drag-7"}
        ).message)

        petting_notification = self.personality.handle_event(
            "petting_confirmed", {"event_id": "stroke-14"}
        ).notification
        self.assertIsNotNone(petting_notification)
        self.assertEqual(self.memory.snapshot()["manual_drag_completed_count"], 7)

        restored_memory = KaiPersonalityMemory(self.path)
        restored = KaiPersonality(self.settings, memory=restored_memory, now=lambda: self.now)
        for number in range(8, 14):
            self.assertIsNone(restored.handle_event(
                "manual_drag_completed", {"event_id": f"drag-{number}"}
            ).message)
        fourteenth_pull = restored.handle_event(
            "manual_drag_completed", {"event_id": "drag-14"}
        ).message
        self.assertEqual(
            fourteenth_pull.body,
            "Então Jesus disse: Amarás o teu próximo como a ti mesmo.",
        )
        self.assertEqual(fourteenth_pull.expression, "rejected")
        self.assertEqual(fourteenth_pull.expression_priority, 60)
        self.assertEqual(restored_memory.snapshot()["manual_drag_completed_count"], 14)
        self.assertEqual(restored_memory.snapshot()["valid_petting_count"], 0)

    def test_flow_operation_responses_keep_utility_priorities_above_personality(self):
        success = self.personality.handle_event("operation_success").message
        failure = self.personality.handle_event("operation_failure").message
        self.assertEqual(success.effective_priority, 80)
        self.assertEqual(success.expression_priority, 70)
        self.assertEqual(failure.effective_priority, 100)
        self.assertEqual(failure.expression_priority, 100)

    def test_corrupt_memory_recovers_and_next_write_repairs_file(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{broken", encoding="utf-8")
        recovered = KaiPersonalityMemory(self.path)
        self.assertEqual(recovered.snapshot()["bible_open_count"], 0)
        recovered.update(bible_open_count=3)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["bible_open_count"], 3)


class KaiPettingTrackerTests(unittest.TestCase):
    def test_unconfirmed_hover_or_brief_pass_is_not_counted_as_petting(self):
        tracker = KaiPettingTracker()
        tracker.enter(2, 2, now=10.0)
        self.assertIsNone(tracker.tick(now=10.9))
        self.assertFalse(tracker.leave())
        self.assertFalse(tracker.active)

        tracker.enter(2, 2, now=20.0)
        tracker.move(30, 2, 60)
        self.assertIsNone(tracker.tick(now=20.49))
        self.assertFalse(tracker.leave())

    def test_intentional_strokes_wait_half_second_before_confirmation(self):
        tracker = KaiPettingTracker()
        tracker.enter(2, 2, now=10.0)
        tracker.move(16, 2, 32)
        self.assertIsNone(tracker.tick(now=10.49))
        self.assertEqual(tracker.tick(now=10.5), "confirmed")
        self.assertAlmostEqual(tracker.direction, 0.0, delta=1.0)
        self.assertEqual(tracker.tick(now=11.21), "short")
        self.assertEqual(tracker.tick(now=14.1), "prolonged")
        self.assertIsNone(tracker.tick(now=15.0))
        self.assertTrue(tracker.leave())

    def test_repeated_pet_gesture_is_detected_within_short_window(self):
        tracker = KaiPettingTracker()
        tracker.enter(0, 0, now=1.0)
        tracker.move(12, 0, 24)
        self.assertEqual(tracker.tick(now=2.0), "confirmed")
        tracker.leave()
        tracker.enter(0, 0, now=3.0)
        tracker.move(12, 0, 24)
        self.assertEqual(tracker.tick(now=4.0), "repeated")


if __name__ == "__main__":
    unittest.main()
