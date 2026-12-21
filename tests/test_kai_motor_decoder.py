"""Regression tests for the Windows port of Kai's audited motor decoder."""
from __future__ import annotations
import unittest
from kairos_bar.core.kai_runtime import KaiMotorDecoder

class FakeDecoder:
    threshold = 0.5
    def __init__(self, result):
        self.result = result
        self.current = None
        self.since = 0.0
    def update(self, activity, *, now):
        return self.result, self.result != self.current

class KaiMotorDecoderTests(unittest.TestCase):
    def test_sad_wins_when_canto_competes_with_confirmed_sad(self):
        base = FakeDecoder("CANTO")
        decoder = KaiMotorDecoder(base)
        motor, changed = decoder.update({"SAD": 0.8}, now=12.0)
        self.assertEqual(motor, "SAD")
        self.assertTrue(changed)
        self.assertEqual(base.current, "SAD")
        self.assertEqual(base.since, 12.0)

    def test_other_motor_is_preserved(self):
        decoder = KaiMotorDecoder(FakeDecoder("CHEER"))
        self.assertEqual(decoder.update({"CHEER": 0.9}, now=1.0), ("CHEER", True))

    def test_canto_is_preserved_without_sad_threshold(self):
        decoder = KaiMotorDecoder(FakeDecoder("CANTO"))
        self.assertEqual(decoder.update({"SAD": 0.49}, now=1.0), ("CANTO", True))

if __name__ == "__main__":
    unittest.main()
