"""Behavior contracts captured before the Windows/Qt interface migration."""

from __future__ import annotations

import tempfile
from pathlib import Path
import os
import subprocess
import sys
import unittest

import numpy as np

from kairos_bar.core.kai_behavior import (
    MOTOR_EXPRESSIONS,
    NON_VISUAL_MOTORS,
    KaiBehavior,
)
from kairos_bar.core.kai_expression_priority import (
    KAI_UTILITY_PRIORITIES,
    KaiExpressionPriority,
)
from kairos_bar.core.kai_movement import KaiIdleMovementPolicy, KaiMovement
from kairos_bar.core.kai_personality import KaiPersonalityMemory
from kairos_bar.core.kai_state import EYE_SHAPES, KaiConfig, KaiState
from kairos_bar.core.kai_stimuli import KaiStimuli
from kairos_bar.core._vendor.pestinha.core.nervous_system import LIFBrain, MotorDecoder


class KaiCharacterizationTests(unittest.TestCase):
    """Stable observable rules shared by the GTK baseline and future Qt port."""

    def test_gtk_compatibility_imports_are_the_same_domain_objects(self):
        from kairos_bar.interface.bar.kai_behavior import KaiBehavior as LegacyBehavior
        from kairos_bar.interface.bar.kai_movement import KaiMovement as LegacyMovement

        self.assertIs(LegacyBehavior, KaiBehavior)
        self.assertIs(LegacyMovement, KaiMovement)

    def test_domain_import_graph_does_not_load_gtk_qt_or_cairo(self):
        project = Path(__file__).resolve().parents[1]
        check = (
            "import sys; "
            "import kairos_bar.core.kai_state, kairos_bar.core.kai_behavior, "
            "kairos_bar.core.kai_expression_priority, kairos_bar.core.kai_movement, "
            "kairos_bar.core.kai_runtime, "
            "kairos_bar.core.kai_stimuli, kairos_bar.core.diagnostics, "
            "kairos_bar.core.backdrop; "
            "assert not any(name in ('gi', 'PySide6') or name.startswith(('gi.', 'PySide6.', 'cairo')) "
            "for name in sys.modules), [name for name in sys.modules if name in ('gi', 'PySide6') "
            "or name.startswith(('gi.', 'PySide6.', 'cairo'))]"
        )
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run(
            [sys.executable, "-c", check],
            cwd=project,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_expression_catalog_and_unknown_fallback_are_stable(self):
        self.assertEqual(
            tuple(EYE_SHAPES),
            (
                "neutral", "rejected", "interacting", "drag_hover", "surprised",
                "attentive", "happy", "calm", "sleepy", "frustrated", "melancholic",
            ),
        )
        state = KaiState()
        self.assertEqual(state.expression, "neutral")
        self.assertEqual(state.target_shape, EYE_SHAPES["neutral"])
        state.set_expression("frustrated")
        self.assertEqual(state.target_shape, EYE_SHAPES["frustrated"])
        state.set_expression("not-an-expression")
        self.assertEqual((state.expression, state.target_shape), ("neutral", EYE_SHAPES["neutral"]))
        self.assertEqual(KaiConfig(), KaiConfig(64, 42, 16, 10))

    def test_motor_mapping_preserves_visual_and_suppressed_categories(self):
        self.assertEqual(
            {motor: KaiBehavior.resolve_motor(motor).expression for motor in MOTOR_EXPRESSIONS},
            MOTOR_EXPRESSIONS,
        )
        self.assertEqual(KaiBehavior.resolve_motor(None).kind, "idle")
        for motor in sorted(NON_VISUAL_MOTORS | {"WANDER"}):
            with self.subTest(motor=motor):
                resolution = KaiBehavior.resolve_motor(motor)
                self.assertEqual(resolution.expression, "neutral")
                self.assertEqual(resolution.kind, "non_visual")
        unknown = KaiBehavior.resolve_motor("UNSEEN_MOTOR")
        self.assertEqual((unknown.expression, unknown.kind), ("neutral", "unknown"))

    def test_real_poke_and_drag_have_the_original_timestamped_vectors(self):
        stimuli = KaiStimuli()
        stimuli.record_click(now=10.0, intensity=0.35)
        stimuli.set_file_dragging(True)
        self.assertEqual(stimuli.snapshot(now=10.1), {"POKE": 0.35, "DRAG": 1.0})
        self.assertEqual(stimuli.snapshot(now=10.2), {"DRAG": 1.0})
        stimuli.set_file_dragging(False)
        self.assertEqual(stimuli.snapshot(now=10.21), {})

    def test_utility_override_holds_newest_motor_until_all_overrides_end(self):
        now = [100.0]
        delivered: list[str | None] = []
        from kairos_bar.core.kai_runtime import KaiBehaviorCoordinator

        coordinator = KaiBehaviorCoordinator(delivered.append, clock=lambda: now[0])
        coordinator.receive_neural_motor("WATCH")
        coordinator.set_utility_override("drag", True)
        coordinator.set_utility_override("conversion", True)
        coordinator.receive_neural_motor("CHEER")
        coordinator.receive_neural_motor("DROWSE")
        coordinator.set_utility_override("conversion", False)
        self.assertEqual(delivered, ["WATCH"])
        coordinator.set_utility_override("drag", False)
        self.assertEqual(delivered, ["WATCH", "DROWSE"])

    def test_utility_visual_priorities_and_tie_breaking_are_stable(self):
        self.assertEqual(
            KAI_UTILITY_PRIORITIES,
            {"rejected": 100, "processing": 90, "drag": 90, "completion": 70, "temporary": 50},
        )
        arbitration = KaiExpressionPriority()
        arbitration.set("temporary", "happy", KAI_UTILITY_PRIORITIES["temporary"])
        arbitration.set("completion", "interacting", KAI_UTILITY_PRIORITIES["completion"])
        arbitration.set("processing", "interacting", KAI_UTILITY_PRIORITIES["processing"])
        arbitration.set("drag", "drag_hover", KAI_UTILITY_PRIORITIES["drag"])
        self.assertEqual(arbitration.current.expression, "drag_hover")
        arbitration.set("rejected", "rejected", KAI_UTILITY_PRIORITIES["rejected"])
        self.assertEqual(arbitration.current.expression, "rejected")
        arbitration.remove("rejected")
        self.assertEqual(arbitration.current.expression, "drag_hover")
        arbitration.remove("drag")
        self.assertEqual(arbitration.current.expression, "interacting")
        arbitration.remove("processing")
        self.assertEqual(arbitration.current.expression, "interacting")
        arbitration.remove("completion")
        self.assertEqual(arbitration.current.expression, "happy")

    def test_expiry_is_a_domain_decision_using_supplied_monotonic_time(self):
        arbitration = KaiExpressionPriority()
        arbitration.set("timed", "surprised", 60, expires_at=25.0)
        arbitration.set("persistent", "interacting", 90)
        self.assertEqual(arbitration.expired_tokens(24.999), ())
        self.assertEqual(arbitration.expired_tokens(25.0), ("timed",))
        self.assertEqual(arbitration.next_expiry, 25.0)

    def test_memory_round_trip_preserves_speech_music_and_cooldown_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "kai" / "personality.json"
            memory = KaiPersonalityMemory(path)
            memory.update(
                cooldowns={"bank:64": 1_800.0},
                recent_speech=[{"id": "bank:64", "at": 1_700.0}],
                music_history={
                    "artists": {"Kairos Test Artist": 3},
                    "tracks": {"test-track": {"plays": 2, "title": "Test", "artists": ["Kairos Test Artist"]}},
                    "transitions": {"test-track->next": 1},
                    "sequence": [{"track_key": "test-track", "status": "Playing"}],
                    "last_track_key": "test-track",
                    "last_counted_track_key": "test-track",
                    "last_playlist_name": "local-test",
                    "last_status": "Playing",
                    "last_played_at": 1_700.0,
                },
            )
            restored = KaiPersonalityMemory(path).snapshot()
            self.assertEqual(restored["cooldowns"], {"bank:64": 1_800.0})
            self.assertEqual(restored["recent_speech"][0]["id"], "bank:64")
            self.assertEqual(restored["music_history"]["artists"], {"Kairos Test Artist": 3})
            self.assertEqual(restored["music_history"]["last_status"], "Playing")

    def test_seeded_idle_movement_keeps_target_and_pause_deterministic(self):
        movement = KaiMovement()
        movement.configure(1000, 60, [(400, 80)], clearance=2)
        first = KaiIdleMovementPolicy(seed=7)
        second = KaiIdleMovementPolicy(seed=7)
        self.assertEqual(first.choose_target(movement), 590.2463059638526)
        self.assertEqual(second.choose_target(movement), 590.2463059638526)
        self.assertEqual(first.pause_seconds(), 5.5792939856926935)
        self.assertEqual(second.pause_seconds(), 5.5792939856926935)

    def test_seeded_original_neural_outputs_remain_a_characterization_vector(self):
        expected = {
            "POKE": [None] + ["CHEER"] * 12 + [None, None],
            "DRAG": [None] * 5 + ["WANDER"] * 10,
        }
        for channel, active_ticks in (("POKE", 2), ("DRAG", 10)):
            with self.subTest(channel=channel):
                brain = LIFBrain(seed=7)
                brain.rng = np.random.default_rng(7)
                decoder = MotorDecoder()
                outputs = []
                for tick in range(1, 16):
                    brain.stimulate({channel: 1.0} if tick <= active_ticks else {})
                    brain.step(100)
                    output, _changed = decoder.update(
                        brain.motor_activity(), now=tick / 10.0
                    )
                    outputs.append(output)
                self.assertEqual(outputs, expected[channel])


if __name__ == "__main__":
    unittest.main()
