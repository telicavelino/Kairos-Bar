import unittest

from kairos_bar.interface.bar.kai_movement import (
    KaiIdleMovementPolicy,
    KaiMovement,
    calculate_free_segments,
)


class KaiMovementTests(unittest.TestCase):
    def make_movement(self, obstacles=()):
        movement = KaiMovement()
        movement.configure(1000, 60, list(obstacles), clearance=0)
        return movement

    def test_free_segments_subtract_full_kai_bounds_from_obstacles(self):
        segments = calculate_free_segments(
            500, 40, [(100, 30), (132, 20)], clearance=0
        )
        self.assertEqual(len(segments), 2)
        self.assertEqual((segments[0].start, segments[0].end), (0, 60))
        self.assertEqual((segments[1].start, segments[1].end), (152, 460))

    def test_move_left_and_right_stays_inside_its_free_segment(self):
        movement = self.make_movement()
        start = movement.x
        self.assertTrue(movement.request("drag", 100, running=True))
        self.advance_until_stopped(movement)
        left = movement.x
        self.assertLess(left, start)
        self.assertTrue(movement.request("drag", 900, running=True))
        self.advance_until_stopped(movement)
        self.assertGreater(movement.x, left)
        self.assertLessEqual(movement.x, 940)

    def test_accelerates_brakes_and_does_not_overshoot(self):
        movement = self.make_movement()
        movement.request("drag", 900, running=True)
        movement.advance(0.02)
        early_speed = abs(movement.velocity)
        self.assertGreater(early_speed, 0)
        for _ in range(1000):
            movement.advance(0.016)
            if abs(movement.target_x - movement.x) < 80:
                break
        braking_speed = abs(movement.velocity)
        self.assertLess(braking_speed, movement.RUN_SPEED)
        self.advance_until_stopped(movement)
        self.assertAlmostEqual(movement.x, 900, places=2)
        self.assertEqual(movement.velocity, 0)

    def test_file_drag_can_follow_across_the_entire_bar_and_runs_faster(self):
        movement = self.make_movement([(450, 100)])
        self.assertGreater(len(movement.segments), 1)

        # File-drag mode temporarily removes toolbar obstacles.
        movement.configure(1000, 60, [], clearance=0)
        self.assertEqual(len(movement.segments), 1)
        self.assertTrue(movement.request("file_drag", 900, running=True))
        for _ in range(16):
            movement.advance(0.016)

        self.assertGreater(movement.x, 600)
        self.assertEqual(movement.target_x, 900)
        self.assertLessEqual(movement.x, 900)

        # Leaving file-drag mode restores the normal collision boundaries.
        movement.configure(1000, 60, [(450, 100)], clearance=0)
        self.assertGreater(len(movement.segments), 1)
        self.assertTrue(
            any(segment.contains(movement.x) for segment in movement.segments)
        )

    def test_run_is_faster_than_normal_motion(self):
        normal = self.make_movement()
        running = self.make_movement()
        normal.request("drag", 900, running=False)
        running.request("receive", 900, running=True)
        for _ in range(20):
            normal.advance(0.016)
            running.advance(0.016)
        self.assertGreater(running.x - 470, normal.x - 470)

    def test_obstacle_splits_route_and_target_is_clamped_to_current_region(self):
        movement = self.make_movement([(450, 100)])
        starting_segment = next(
            segment for segment in movement.segments if segment.contains(movement.x)
        )
        movement.request("receive", 900, running=True)
        self.advance_until_stopped(movement)
        self.assertTrue(starting_segment.contains(movement.x))
        self.assertFalse(
            movement.x < 550 and movement.x + movement.kai_width > 450
        )

    def test_owner_priority_prevents_simultaneous_controllers(self):
        movement = self.make_movement()
        movement.hold("processing")
        before = movement.target_x
        self.assertFalse(movement.request("drag", 0, running=True))
        self.assertEqual(movement.target_x, before)
        self.assertTrue(movement.release("processing"))
        self.assertEqual(movement.owner, "rest")

    def test_bible_refusal_motion_yields_to_file_receive_and_processing(self):
        movement = self.make_movement()
        self.assertTrue(movement.request("petting_refusal", 100, running=True))
        self.assertEqual(movement.owner, "petting_refusal")
        self.assertTrue(movement.request("drag", 900, running=True))
        self.assertEqual(movement.owner, "drag")
        self.assertFalse(movement.request("petting_refusal", 100, running=True))
        self.assertEqual(movement.owner, "drag")
        self.assertTrue(movement.request("receive", 700, running=True))
        self.assertEqual(movement.owner, "receive")
        self.assertTrue(movement.request("processing", 500, running=True))
        self.assertEqual(movement.owner, "processing")

    def test_release_returns_to_nearest_reachable_rest_position(self):
        movement = self.make_movement()
        home = movement._rest_x
        movement.request("receive", 100, running=True)
        self.advance_until_stopped(movement)
        self.assertTrue(movement.release("receive"))
        self.advance_until_stopped(movement)
        self.assertAlmostEqual(movement.x, home, places=2)

    def test_manual_drag_has_low_priority_and_spring_returns_inside_free_region(self):
        movement = self.make_movement([(450, 100)])
        home = movement._rest_x
        active_segment = next(
            segment for segment in movement.segments if segment.contains(movement.x)
        )
        self.assertTrue(movement.request("manual_drag", movement.x, running=True))
        for target in (620, 720, 820, 860):
            self.assertTrue(movement.request("manual_drag", target, running=True))
            movement.advance(0.016)
        self.assertTrue(movement.request("drag", movement.x, running=True))
        # A file DnD takes control immediately; the lower-priority manual drag
        # cannot reacquire it while the utility interaction is active.
        self.assertFalse(movement.request("manual_drag", 700, running=True))
        self.assertEqual(movement.owner, "drag")

        movement.release("drag")
        self.advance_until_stopped(movement)
        self.assertTrue(active_segment.contains(movement.x))
        self.assertAlmostEqual(movement.x, home, places=1)

    def test_manual_drag_release_uses_damped_return_not_a_teleport(self):
        movement = self.make_movement()
        home = movement._rest_x
        self.assertTrue(movement.request("manual_drag", movement.x, running=True))
        for target in (520, 570, 620, 670, 720):
            movement.request("manual_drag", target, running=True)
            for _ in range(8):
                movement.advance(0.016)
        start = movement.x
        self.assertGreater(start, home + 20)
        movement.release("manual_drag")
        self.assertTrue(movement.returning)
        self.assertNotAlmostEqual(movement.x, home)
        lowest_x = movement.x
        for _ in range(1_000):
            if not movement.moving:
                break
            lowest_x = min(lowest_x, movement.advance(0.016))
        self.assertLess(lowest_x, home)
        self.assertLess(home - lowest_x, 20.0)
        self.assertAlmostEqual(movement.x, home, places=1)
        self.assertFalse(movement.returning)

    def test_resize_recomputes_bounds_and_never_keeps_invalid_old_x(self):
        movement = self.make_movement()
        movement.request("drag", 100, running=True)
        self.advance_until_stopped(movement)
        movement.configure(400, 60, [(0, 250)], clearance=0)
        self.assertGreaterEqual(movement.x, 250)
        self.assertTrue(
            any(segment.contains(movement.x) for segment in movement.segments)
        )

    def test_no_safe_region_disables_motion_instead_of_crossing_obstacles(self):
        movement = KaiMovement()
        movement.configure(100, 80, [(0, 100)], clearance=2)
        self.assertFalse(movement.configured)
        self.assertFalse(movement.request("receive", 50, running=True))
        self.assertFalse(movement.moving)

    def test_disappearing_safe_region_stops_the_animation_clock(self):
        movement = self.make_movement()
        movement.request("drag", 900, running=True)
        movement.advance(0.05)
        movement.configure(100, 80, [(0, 100)], clearance=2)
        self.assertFalse(movement.configured)
        self.assertFalse(movement.moving)
        self.assertEqual(movement.advance(0.05), movement.x)

    def test_idle_policy_waits_for_sustained_inactivity_and_cooldown(self):
        policy = KaiIdleMovementPolicy(seed=7)
        self.assertFalse(policy.is_due(89, 0, -500))
        self.assertFalse(policy.is_due(180, 0, 1))
        self.assertTrue(policy.is_due(180, 0, 0))
        self.assertFalse(policy.is_due(float("nan"), 0, 0))
        pause = policy.pause_seconds()
        self.assertGreaterEqual(pause, policy.PAUSE_MIN_SECONDS)
        self.assertLessEqual(pause, policy.PAUSE_MAX_SECONDS)

    def test_idle_target_is_deterministic_and_stays_in_current_free_segment(self):
        first = self.make_movement([(450, 100)])
        second = self.make_movement([(450, 100)])
        policies = (KaiIdleMovementPolicy(seed=17), KaiIdleMovementPolicy(seed=17))
        targets = [policy.choose_target(movement) for policy, movement in zip(policies, (first, second))]
        self.assertEqual(targets[0], targets[1])
        target = targets[0]
        self.assertIsNotNone(target)
        active = next(segment for segment in first.segments if segment.contains(first.x))
        self.assertTrue(active.contains(target))
        self.assertGreaterEqual(abs(target - first.x), policies[0].MIN_TRAVEL_DISTANCE)
        self.assertLessEqual(abs(target - first.x), policies[0].MAX_TRAVEL_DISTANCE)
        first.request("wander", target, priority=KaiMovement.PRIORITIES["wander"])
        self.advance_until_stopped(first)
        self.assertTrue(active.contains(first.x))

    def test_idle_policy_skips_narrow_or_unavailable_safe_region(self):
        policy = KaiIdleMovementPolicy(seed=7)
        narrow = KaiMovement()
        narrow.configure(100, 70, [], clearance=0)
        self.assertIsNone(policy.choose_target(narrow))
        unavailable = KaiMovement()
        unavailable.configure(100, 80, [(0, 100)], clearance=2)
        self.assertIsNone(policy.choose_target(unavailable))

    def test_cancel_stops_owner_in_place_and_higher_priority_motion_preempts_wander(self):
        movement = self.make_movement()
        start = movement.x
        self.assertTrue(movement.request("wander", 700, priority=1))
        movement.advance(0.08)
        interrupted_at = movement.x
        self.assertGreater(interrupted_at, start)
        self.assertTrue(movement.cancel("wander"))
        self.assertFalse(movement.moving)
        self.assertEqual(movement.advance(0.5), interrupted_at)
        self.assertTrue(movement.request("wander", 700, priority=1))
        self.assertTrue(movement.request("processing", 400, running=True))
        self.assertEqual(movement.owner, "processing")
        self.assertFalse(movement.cancel("wander"))

    @staticmethod
    def advance_until_stopped(movement):
        for _ in range(2000):
            if not movement.moving:
                return
            movement.advance(0.016)
        raise AssertionError("movement did not settle")


if __name__ == "__main__":
    unittest.main()
