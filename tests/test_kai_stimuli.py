"""Tests for directly observed Kai interaction stimuli."""

from __future__ import annotations

import math
import unittest

from kairos_bar.core.kai_stimuli import KaiStimuli


class KaiStimuliTests(unittest.TestCase):
    def test_no_events_means_no_stimulation(self):
        stimuli = KaiStimuli()
        self.assertEqual(stimuli.snapshot(now=10.0), {})

    def test_real_click_is_a_bounded_poke_pulse(self):
        stimuli = KaiStimuli()
        stimuli.record_click(now=10.0, intensity=4.0)

        self.assertEqual(stimuli.snapshot(now=10.1), {"POKE": 1.0})
        self.assertEqual(stimuli.snapshot(now=10.21), {})

    def test_click_intensity_is_preserved_within_network_range(self):
        stimuli = KaiStimuli()
        stimuli.record_click(now=2.0, intensity=0.35)
        self.assertEqual(stimuli.snapshot(now=2.1), {"POKE": 0.35})

    def test_reset_clears_click_and_drag_inputs(self):
        stimuli = KaiStimuli()
        stimuli.record_click(now=2.0)
        stimuli.set_file_dragging(True)
        stimuli.reset()
        self.assertEqual(stimuli.snapshot(now=2.1), {})

    def test_drag_channel_tracks_only_the_real_drag_state(self):
        stimuli = KaiStimuli()
        stimuli.set_file_dragging(True)
        self.assertEqual(stimuli.snapshot(now=1.0), {"DRAG": 1.0})
        stimuli.set_file_dragging(False)
        self.assertEqual(stimuli.snapshot(now=1.1), {})

    def test_inappropriate_content_is_a_sustained_neural_channel(self):
        stimuli = KaiStimuli()
        stimuli.set_inappropriate_content(0.35)
        self.assertEqual(stimuli.snapshot(now=1.0), {"LONELY": 0.35})
        stimuli.set_inappropriate_content(4.0)
        self.assertEqual(stimuli.snapshot(now=1.1), {"LONELY": 1.0})
        stimuli.set_inappropriate_content(0.0)
        stimuli.set_inappropriate_content_final(True)
        self.assertEqual(stimuli.snapshot(now=1.2), {"LONELY": 1.0})
        stimuli.set_inappropriate_content_final(False)
        self.assertEqual(stimuli.snapshot(now=1.3), {})

    def test_reset_clears_inappropriate_content_channel(self):
        stimuli = KaiStimuli()
        stimuli.set_inappropriate_content(0.8)
        stimuli.set_inappropriate_content_final(True)
        stimuli.reset()
        self.assertEqual(stimuli.snapshot(now=1.0), {})

    def test_invalid_numeric_values_are_rejected(self):
        stimuli = KaiStimuli()
        with self.assertRaises(ValueError):
            stimuli.record_click(now=1.0, intensity=math.nan)
        with self.assertRaises(ValueError):
            stimuli.snapshot(now=math.inf)


if __name__ == "__main__":
    unittest.main()
