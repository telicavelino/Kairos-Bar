"""Tests for the motor-to-expression translation layer."""

from __future__ import annotations

import threading
import unittest

from kairos_bar.interface.bar.kai_behavior import (
    KaiBehavior,
    MOTOR_EXPRESSIONS,
    NON_VISUAL_MOTORS,
)


class KaiBehaviorTests(unittest.TestCase):
    def test_each_visual_motor_has_the_approved_expression(self):
        for motor, expression in MOTOR_EXPRESSIONS.items():
            with self.subTest(motor=motor):
                resolution = KaiBehavior.resolve_motor(motor)
                self.assertEqual(resolution.expression, expression)
                self.assertEqual(resolution.kind, "emotion")

    def test_no_motor_is_idle_and_non_visual_motors_are_suppressed(self):
        idle = KaiBehavior.resolve_motor(None)
        self.assertEqual((idle.expression, idle.kind), ("neutral", "idle"))

        self.assertEqual(KaiBehavior.resolve_motor("WANDER").expression, "neutral")
        for motor in NON_VISUAL_MOTORS:
            with self.subTest(motor=motor):
                resolution = KaiBehavior.resolve_motor(motor)
                self.assertEqual(resolution.expression, "neutral")
                self.assertEqual(resolution.kind, "non_visual")

    def test_unknown_motors_do_not_invent_visual_behaviors(self):
        resolution = KaiBehavior.resolve_motor("FLY_AROUND")
        self.assertEqual((resolution.expression, resolution.kind), ("neutral", "unknown"))

    def test_transitions_return_to_neutral_and_duplicate_motor_is_not_replayed(self):
        applied: list[str] = []
        behavior = KaiBehavior(applied.append)

        behavior.receive_motor("CHEER")
        behavior.receive_motor("CHEER")
        behavior.receive_motor(None)

        self.assertEqual(applied, ["happy", "neutral"])
        self.assertEqual(behavior.latest_resolution.kind, "idle")

    def test_utility_release_can_reapply_the_same_still_current_motor(self):
        applied: list[str] = []
        behavior = KaiBehavior(applied.append)
        behavior.receive_motor("WATCH")
        behavior.invalidate_visual_state()
        behavior.receive_motor("WATCH")

        self.assertEqual(applied, ["attentive", "attentive"])

    def test_mapping_rejects_calls_outside_its_owner_thread(self):
        behavior = KaiBehavior(lambda _expression: None)
        errors: list[str] = []

        def call_from_worker():
            try:
                behavior.receive_motor("CHEER")
            except RuntimeError as error:
                errors.append(str(error))

        worker = threading.Thread(target=call_from_worker)
        worker.start()
        worker.join(timeout=1.0)

        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, ["Kai behavior mapping must run on the owner thread"])


if __name__ == "__main__":
    unittest.main()
