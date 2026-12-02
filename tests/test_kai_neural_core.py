"""Isolated checks for the vendored Pestinha neural core."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

from kairos_bar.core._vendor.pestinha.core.nervous_system import (
    LIFBrain,
    MotorDecoder,
)


VENDORED_CORE = (
    Path(__file__).resolve().parents[1]
    / "kairos_bar/core/_vendor/pestinha/core/nervous_system.py"
)
ORIGINAL_CORE_SHA256 = "7e1ea085d0f0cb07792e58a7d7e38331a106cc533c4bc3e7426c7f464bd2b22a"
VENDORED_HELPER_SHA256 = {
    "log.py": "3e909627eea1657d06165a68461ef5f0aead6bac8056a55f1183e2cc0291bdc9",
    "mathutil.py": "1f42b3cd97383b5ebb13beb2a61242625a4ba14cdea91e321fc846fdefff5732",
    "store.py": "e274b3c481eb5f752b6aaf87055323bec462603e63989e4ee6a07919a80091c7",
}


class NeuralCoreTests(unittest.TestCase):
    def test_vendored_core_is_byte_identical_to_audited_source(self):
        digest = hashlib.sha256(VENDORED_CORE.read_bytes()).hexdigest()
        self.assertEqual(digest, ORIGINAL_CORE_SHA256)

    def test_minimal_vendored_helpers_are_byte_identical_to_audited_source(self):
        helper_dir = VENDORED_CORE.parents[1]
        self.assertEqual(
            {
                filename: hashlib.sha256((helper_dir / filename).read_bytes()).hexdigest()
                for filename in VENDORED_HELPER_SHA256
            },
            VENDORED_HELPER_SHA256,
        )

    def test_seed_seven_preserves_network_invariants(self):
        brain = LIFBrain(seed=7)

        self.assertEqual(brain.N, 470)
        self.assertEqual(brain.n_synapses, 15_939)
        self.assertEqual(len(brain.sensory_names), 30)
        self.assertEqual(sum(pool["group"] == "inter" for pool in brain.pools), 10)
        self.assertEqual(sum(pool["group"] == "motor" for pool in brain.pools), 15)

    def test_original_simulation_runs_and_returns_finite_motor_rates(self):
        brain = LIFBrain(seed=7)
        brain.stimulate({"POKE": 0.7})
        brain.step(100)

        activity = brain.motor_activity()
        self.assertEqual(set(activity), set(brain.motor_names))
        self.assertEqual(brain.time_ms, 100)
        self.assertTrue(all(math.isfinite(rate) and rate >= 0 for rate in activity.values()))

    def test_motor_decoder_retains_threshold_hysteresis_dwell_and_startle_priority(self):
        brain = LIFBrain(seed=7)
        decoder = MotorDecoder()
        activity = {name: 0.0 for name in brain.motor_names}

        self.assertEqual(decoder.update(activity, now=0.0), (None, False))
        activity["WATCH"] = 7.0
        self.assertEqual(decoder.update(activity, now=0.1), ("WATCH", True))

        activity["CHEER"] = 9.0
        activity["WATCH"] = 5.0
        self.assertEqual(decoder.update(activity, now=0.5), ("WATCH", False))
        self.assertEqual(decoder.update(activity, now=1.31), ("CHEER", True))

        activity["STARTLE"] = 6.0
        self.assertEqual(decoder.update(activity, now=1.32), ("STARTLE", True))

    def test_real_click_and_drag_channels_reach_original_motor_decoder(self):
        for channel, active_ticks, expected_motor in (
            ("POKE", 2, "CHEER"),
            ("DRAG", 10, "WANDER"),
        ):
            with self.subTest(channel=channel):
                brain = LIFBrain(seed=7)
                # The original network intentionally uses separate entropy for
                # its neural noise; fix only the test stream for reproducibility.
                brain.rng = np.random.default_rng(7)
                decoder = MotorDecoder()
                decoded_states = []
                for tick in range(1, 16):
                    stimulus = {channel: 1.0} if tick <= active_ticks else {}
                    brain.stimulate(stimulus)
                    brain.step(100)
                    decoded, _changed = decoder.update(
                        brain.motor_activity(), now=tick / 10.0
                    )
                    decoded_states.append(decoded)
                self.assertIn(expected_motor, decoded_states)

    def test_learning_is_explicit_and_original_save_load_persists_it(self):
        brain = LIFBrain(seed=7)
        brain.stimulate({"CARESS": 0.8})
        brain.step(100)
        self.assertFalse(brain.learned.any())

        brain.learn(reward=1.0, dt_s=1.0, rate=0.1)
        self.assertTrue(brain.learned.any())
        learned = brain.learned.copy()

        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "brain-state.json"
            brain.save(state_path)
            restored = LIFBrain(seed=7)
            self.assertTrue(restored.load(state_path))
            self.assertEqual(
                [[round(float(value), 6) for value in row] for row in restored.learned],
                [[round(float(value), 6) for value in row] for row in learned],
            )

    def test_vendored_neural_import_has_no_qt_dependency(self):
        loaded_qt = [
            name
            for name in sys.modules
            if name == "PySide6"
            or name.startswith("PySide6.")
            or name == "PyQt6"
            or name.startswith("PyQt6.")
            or name == "PyQt5"
            or name.startswith("PyQt5.")
        ]
        self.assertEqual(loaded_qt, [])


if __name__ == "__main__":
    unittest.main()
