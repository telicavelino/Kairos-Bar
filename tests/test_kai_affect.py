"""Tests for Kai's continuous affect engine."""

from __future__ import annotations

import math
import unittest

from kairos_bar.core.kai_affect import KaiAffectEngine, MOTOR_AFFECT_VECTORS


class FakeClock:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class KaiAffectEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.engine = KaiAffectEngine(clock=self.clock)

    def test_uses_audited_pestinha_motor_vectors(self):
        self.assertEqual(MOTOR_AFFECT_VECTORS["CHEER"], (0.9, 0.8))
        self.assertEqual(MOTOR_AFFECT_VECTORS["ANGRY"], (-0.9, 0.9))
        self.assertEqual(MOTOR_AFFECT_VECTORS["SAD"], (-0.9, -0.6))
        self.assertEqual(MOTOR_AFFECT_VECTORS["SETTLE"], (0.6, -0.45))
        self.assertEqual(MOTOR_AFFECT_VECTORS["DROWSE"], (0.0, -0.8))
        self.assertEqual(MOTOR_AFFECT_VECTORS["WATCH"], (0.0, 0.3))
        self.assertEqual(MOTOR_AFFECT_VECTORS["WANDER"], (0.25, 0.55))

    def test_motor_changes_target_but_not_affect_instantly(self):
        self.engine.receive_motor("CHEER")
        self.assertEqual(self.engine.target_valence, 0.9)
        self.assertEqual(self.engine.target_arousal, 0.8)
        self.assertEqual(self.engine.valence, 0.0)
        self.assertEqual(self.engine.arousal, 0.0)
        self.assertEqual(self.engine.expression, "calm")

    def test_valence_and_arousal_follow_exponential_smoothing(self):
        self.engine.receive_motor("CHEER")
        self.clock.advance(5.0)
        state = self.engine.advance()
        expected_k = 1.0 - math.exp(-1.0)
        self.assertAlmostEqual(state.valence, 0.9 * expected_k)
        self.assertAlmostEqual(state.arousal, 0.8 * expected_k)
        self.assertEqual(state.expression, "calm")  # dwell has not elapsed

    def test_expression_transition_obeys_minimum_dwell(self):
        self.engine.receive_motor("CHEER")
        self.clock.advance(5.0)
        self.engine.advance()  # starts the happy candidate
        self.clock.advance(1.49)
        self.assertEqual(self.engine.advance().expression, "calm")
        self.clock.advance(0.02)
        self.assertEqual(self.engine.advance().expression, "happy")

    def test_urgent_transition_can_bypass_dwell(self):
        self.engine.set_target(-0.9, 0.9)
        self.clock.advance(20.0)
        self.engine.advance()  # candidate is angry, but dwell is pending
        self.assertEqual(self.engine.expression, "calm")
        self.assertEqual(self.engine.advance(urgent=True).expression, "angry" )

    def test_neutral_or_unknown_motor_does_not_erase_current_target(self):
        self.engine.receive_motor("CHEER")
        self.engine.receive_motor(None)
        self.engine.receive_motor("NOT_A_MOTOR")
        self.assertEqual(self.engine.target_valence, 0.9)
        self.assertEqual(self.engine.target_arousal, 0.8)

    def test_non_neural_stimulus_can_set_a_new_affect_target(self):
        self.engine.receive_motor("ANGRY")
        self.engine.set_target(0.4, -0.2)
        self.assertIsNone(self.engine.motor)
        self.assertEqual(self.engine.target_valence, 0.4)
        self.assertEqual(self.engine.target_arousal, -0.2)

    def test_stimulus_accumulates_without_replacing_the_current_target(self):
        self.engine.receive_motor("ANGRY")
        self.engine.apply_stimulus(0.2, -0.1)
        self.assertEqual(self.engine.target_valence, -0.7)
        self.assertEqual(self.engine.target_arousal, 0.8)

    def test_drowse_has_a_sleepy_identity_while_low_arousal(self):
        self.engine.receive_motor("DROWSE")
        self.clock.advance(10.0)
        self.engine.advance()  # start the sleepy candidate
        self.clock.advance(1.51)
        self.assertEqual(self.engine.advance().expression, "sleepy" )

    def test_values_are_clamped_and_invalid_configuration_is_rejected(self):
        self.engine.set_target(4.0, -4.0)
        self.assertEqual(self.engine.target_valence, 1.0)
        self.assertEqual(self.engine.target_arousal, -1.0)
        with self.assertRaises(ValueError):
            KaiAffectEngine(clock=self.clock, tau=0)
        with self.assertRaises(ValueError):
            KaiAffectEngine(clock=self.clock, dwell=-1)
        with self.assertRaises(ValueError):
            self.engine.set_target(float("nan"), 0.0)


if __name__ == "__main__":
    unittest.main()
