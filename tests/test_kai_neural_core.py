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
EXPECTED_CORE_SHA256 = "337dcd89464e717e8dda081512f1728a19da5e241cc398182dd26858d0c1b82c"
VENDORED_HELPER_SHA256 = {
    "log.py": "3e909627eea1657d06165a68461ef5f0aead6bac8056a55f1183e2cc0291bdc9",
    "mathutil.py": "1f42b3cd97383b5ebb13beb2a61242625a4ba14cdea91e321fc846fdefff5732",
    "store.py": "e274b3c481eb5f752b6aaf87055323bec462603e63989e4ee6a07919a80091c7",
}


class NeuralCoreTests(unittest.TestCase):
    def test_vendored_core_matches_pinned_project_source(self):
        digest = hashlib.sha256(VENDORED_CORE.read_bytes()).hexdigest()
        self.assertEqual(digest, EXPECTED_CORE_SHA256)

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


    def test_active_synaptic_drive_matches_dense_reference(self):
        brain = LIFBrain(seed=7)
        rng = np.random.default_rng(71)
        for _ in range(100):
            brain.spikes[:] = rng.integers(0, 2, size=brain.N)
            brain.pre_gain[:] = rng.uniform(0.1, 1.0, size=brain.N)
            expected = (brain.spikes * brain.pre_gain) @ brain.W_lif
            np.testing.assert_allclose(brain._synaptic_drive(), expected, rtol=1e-12, atol=1e-12)

    def test_optimized_network_matches_dense_reference_over_time(self):
        optimized = LIFBrain(seed=7)
        dense = LIFBrain(seed=7)
        optimized.rng = np.random.default_rng(7)
        dense.rng = np.random.default_rng(7)
        dense._synaptic_drive = lambda: (dense.spikes * dense.pre_gain) @ dense.W_lif
        for tick in range(120):
            stimulus = ({"POKE": 0.8, "CARESS": 0.35} if tick < 12 else
                        {"DRAG": 0.65} if 35 <= tick < 48 else {})
            optimized.stimulate(stimulus)
            dense.stimulate(stimulus)
            optimized.step(100)
            dense.step(100)
            for name in ("v", "a", "ref", "spikes", "trace", "pre_gain", "pool_rate"):
                np.testing.assert_allclose(getattr(optimized, name), getattr(dense, name), rtol=1e-11, atol=1e-11)
            np.testing.assert_array_equal(optimized.pool_counts, dense.pool_counts)
            self.assertEqual(optimized.motor_activity(), dense.motor_activity())
        self.assertEqual(MotorDecoder().update(optimized.motor_activity(), now=1.0),
                         MotorDecoder().update(dense.motor_activity(), now=1.0))

    def test_compact_pool_aggregation_matches_dense_onehot_reference(self):
        brain = LIFBrain(seed=7)
        rng = np.random.default_rng(72)
        self.assertFalse(hasattr(brain, "onehot"))
        self.assertEqual(brain.neuron_pool.nbytes, brain.N * np.dtype(np.intp).itemsize)
        for _ in range(100):
            spikes = rng.integers(0, 2, size=brain.N).astype(float)
            expected = spikes @ np.eye(len(brain.pools))[brain.neuron_pool]
            active = np.flatnonzero(spikes)
            actual = (np.bincount(brain.neuron_pool[active], minlength=len(brain.pools))
                      if active.size else np.zeros(len(brain.pools)))
            np.testing.assert_array_equal(actual, expected)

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
