from __future__ import annotations

import io
import unittest
from pathlib import Path

from workout_audio_coach import adaptive, config, live, timeline


def _make_config(*, adaptive_rest: bool) -> config.WorkoutConfig:
    return config.WorkoutConfig(
        reps=1,
        sets=2,
        rep_gap=0.0,
        set_gap=60.0,
        output_file=None,
        output_format=None,
        language="en",
        cache_dir=Path("cache"),
        use_cache=False,
        countdown=0,
        announce_rest=True,
        set_start_gap=0.0,
        preview=False,
        script_file=None,
        tts_attempts=1,
        tts_initial_backoff=0.1,
        tts_backend="tone",
        live=True,
        live_silent=True,
        adaptive_rest=adaptive_rest,
    )


def _single_rest_plan(
    base_seconds: float,
    *,
    announce_rest: bool = True,
    set_rest_base_on_rest: bool = True,
) -> list[config.WorkoutStep]:
    rest_step = config.WorkoutStep(
        spoken_text="Rest" if announce_rest else None,
        gap_after=base_seconds,
        kind="rest" if announce_rest else "silence",
        section="Rest",
        rest_base_seconds=base_seconds if set_rest_base_on_rest else None,
    )
    return [
        config.WorkoutStep(spoken_text="Set 1", gap_after=0.0, kind="set", section="Set 1"),
        config.WorkoutStep(
            spoken_text="Rate your effort from 1 to 10",
            gap_after=0.0,
            kind="rpe",
            section="Rest",
            rest_base_seconds=base_seconds,
        ),
        rest_step,
        config.WorkoutStep(spoken_text="Set 2", gap_after=0.0, kind="set", section="Set 2"),
    ]


class AdaptiveLiveCoachTests(unittest.TestCase):
    def _run_with_schedule(
        self,
        cfg: config.WorkoutConfig,
        plan: list[config.WorkoutStep],
        keys_by_tick: dict[int, str],
        *,
        tick_seconds: float = 1.0,
    ) -> tuple[live.LiveCoachResult, str, list[float]]:
        out = io.StringIO()
        now = [0.0]
        sleeps: list[float] = []
        poll_count = [0]

        def fake_sleep(dt: float) -> None:
            sleeps.append(dt)
            now[0] += dt

        def key_reader() -> str | None:
            tick = poll_count[0]
            poll_count[0] += 1
            return keys_by_tick.get(tick)

        result = live.run_live_coach(
            cfg,
            plan,
            silent=True,
            output_stream=out,
            sleep_fn=fake_sleep,
            clock_fn=lambda: now[0],
            key_reader=key_reader,
            tick_seconds=tick_seconds,
        )
        return result, out.getvalue(), sleeps

    def test_rpe_9_extends_60s_rest_to_90s_and_prints_cue(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)
        # With tick_seconds=1.0, tick 5 happens after exactly 5.0s elapsed in rest.
        result, rendered, sleeps = self._run_with_schedule(cfg, plan, {5: "9"}, tick_seconds=1.0)

        self.assertTrue(result.completed)
        self.assertEqual(result.steps_completed, len(plan))
        self.assertEqual(result.steps_skipped, 0)
        self.assertAlmostEqual(sum(sleeps), 90.0, places=6)
        self.assertAlmostEqual(result.elapsed_seconds, 90.0, places=3)

        expected_cue = adaptive.adjust_rest(60.0, 9).cue
        self.assertIn("Rate your effort 1-10 (keys 1-9, 0 = 10) during rest:", rendered)
        self.assertIn(f"RPE 9: {expected_cue} Rest now 90s total.", rendered)
        self.assertIn("[1-9, 0=10] Rate RPE", rendered)

    def test_digit_0_means_rpe_10_plus_45s(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)
        result, rendered, sleeps = self._run_with_schedule(cfg, plan, {3: "0"}, tick_seconds=1.0)

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 105.0, places=6)
        expected_cue = adaptive.adjust_rest(60.0, 10).cue
        self.assertIn(f"RPE 10: {expected_cue} Rest now 105s total.", rendered)

    def test_digit_2_cuts_30s_from_60s_rest(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)
        result, rendered, sleeps = self._run_with_schedule(cfg, plan, {4: "2"}, tick_seconds=1.0)

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 30.0, places=6)
        expected_cue = adaptive.adjust_rest(60.0, 2).cue
        self.assertIn(f"RPE 2: {expected_cue} Rest now 30s total.", rendered)

    def test_floor_clamp_30s_rest_rated_1_ends_at_10s(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(30.0)
        result, rendered, sleeps = self._run_with_schedule(cfg, plan, {2: "1"}, tick_seconds=1.0)

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 10.0, places=6)
        expected_cue = adaptive.adjust_rest(30.0, 1).cue
        self.assertIn(f"RPE 1: {expected_cue} Rest now 10s total.", rendered)

    def test_cut_below_already_elapsed_finishes_rest_immediately(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)
        # Rate 2 (target 30s) after 35s have already elapsed in rest.
        result, rendered, sleeps = self._run_with_schedule(cfg, plan, {35: "2"}, tick_seconds=1.0)

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 35.0, places=6)
        expected_cue = adaptive.adjust_rest(60.0, 2).cue
        self.assertIn(f"RPE 2: {expected_cue} Rest now 30s total.", rendered)

    def test_no_digit_runs_base_rest_unchanged_without_cue(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)
        result, rendered, sleeps = self._run_with_schedule(cfg, plan, {}, tick_seconds=1.0)

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 60.0, places=6)
        self.assertIn("Rate your effort 1-10 (keys 1-9, 0 = 10) during rest:", rendered)
        self.assertNotIn("  RPE ", rendered)

    def test_second_digit_in_same_rest_is_ignored(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)
        result, rendered, sleeps = self._run_with_schedule(
            cfg, plan, {2: "9", 5: "2"}, tick_seconds=1.0
        )

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 90.0, places=6)
        self.assertEqual(rendered.count("  RPE "), 1)
        self.assertIn("  RPE 9:", rendered)
        self.assertNotIn("  RPE 2:", rendered)

    def test_pause_excludes_paused_time_from_elapsed_for_adjustment(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)
        # Ticks 0..4: 5s unpaused elapsed.
        # Tick 5: pause -> ticks 5..29 sleep 25s while paused.
        # Tick 30: resume -> sleeps 1s (6s unpaused elapsed).
        # Tick 31: press "2" (RPE 2 -> adjusted 30s).
        # If paused time had been counted as elapsed (31s), rest would end at tick 31.
        # Since paused time is excluded, remaining is 30 - 6 = 24s, so total clock is 25 + 30 = 55s.
        result, rendered, sleeps = self._run_with_schedule(
            cfg, plan, {5: " ", 30: " ", 31: "2"}, tick_seconds=1.0
        )

        self.assertTrue(result.completed)
        self.assertIn("[PAUSED]", rendered)
        self.assertIn("[RESUMED]", rendered)
        self.assertAlmostEqual(sum(sleeps), 55.0, places=6)
        self.assertAlmostEqual(result.elapsed_seconds, 55.0, places=3)
        self.assertIn("RPE 2:", rendered)

    def test_rating_while_paused_excludes_paused_time_and_stays_paused(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)
        # Ticks 0..4: 5s unpaused.
        # Tick 5: pause.
        # Tick 15: rate "2" while paused (10s paused so far, elapsed_in_rest still 5s -> rem=25s).
        # Tick 25: resume (20s paused total). Then 25s unpaused -> total clock = 20 + 30 = 50s.
        result, rendered, sleeps = self._run_with_schedule(
            cfg, plan, {5: " ", 15: "2", 25: " "}, tick_seconds=1.0
        )

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 50.0, places=6)
        self.assertIn("RPE 2:", rendered)

    def test_skip_and_quit_still_work_during_adaptive_rest(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)

        # Skip after rating
        skip_result, skip_rendered, skip_sleeps = self._run_with_schedule(
            cfg, plan, {2: "9", 5: "n"}, tick_seconds=1.0
        )
        self.assertTrue(skip_result.completed)
        self.assertEqual(skip_result.steps_skipped, 1)
        self.assertEqual(skip_result.steps_completed, len(plan) - 1)
        self.assertAlmostEqual(sum(skip_sleeps), 5.0, places=6)
        self.assertIn("RPE 9:", skip_rendered)
        self.assertIn("Workout finished", skip_rendered)

        # Quit during adaptive rest
        quit_result, quit_rendered, quit_sleeps = self._run_with_schedule(
            cfg, plan, {2: "9", 4: "q"}, tick_seconds=1.0
        )
        self.assertFalse(quit_result.completed)
        self.assertAlmostEqual(sum(quit_sleeps), 4.0, places=6)
        self.assertIn("Workout stopped", quit_rendered)

    def test_silence_rest_and_fallback_when_rest_base_seconds_is_none(self) -> None:
        cfg = _make_config(adaptive_rest=True)

        silence_plan = _single_rest_plan(60.0, announce_rest=False)
        res_s, out_s, sleeps_s = self._run_with_schedule(
            cfg, silence_plan, {2: "9"}, tick_seconds=1.0
        )
        self.assertTrue(res_s.completed)
        self.assertAlmostEqual(sum(sleeps_s), 90.0, places=6)
        self.assertIn("RPE 9:", out_s)

        fallback_plan = _single_rest_plan(60.0, set_rest_base_on_rest=False)
        res_f, out_f, sleeps_f = self._run_with_schedule(
            cfg, fallback_plan, {2: "9"}, tick_seconds=1.0
        )
        self.assertTrue(res_f.completed)
        self.assertAlmostEqual(sum(sleeps_f), 90.0, places=6)
        self.assertIn("RPE 9:", out_f)

    def test_multiple_rests_rate_independently(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = [
            config.WorkoutStep(spoken_text="Set 1", gap_after=0.0, kind="set", section="Set 1"),
            config.WorkoutStep(
                spoken_text="Rate your effort from 1 to 10",
                gap_after=0.0,
                kind="rpe",
                section="Rest 1",
                rest_base_seconds=60.0,
            ),
            config.WorkoutStep(
                spoken_text="Rest",
                gap_after=60.0,
                kind="rest",
                section="Rest 1",
                rest_base_seconds=60.0,
            ),
            config.WorkoutStep(spoken_text="Set 2", gap_after=0.0, kind="set", section="Set 2"),
            config.WorkoutStep(
                spoken_text="Rate your effort from 1 to 10",
                gap_after=0.0,
                kind="rpe",
                section="Rest 2",
                rest_base_seconds=60.0,
            ),
            config.WorkoutStep(
                spoken_text="Rest",
                gap_after=60.0,
                kind="rest",
                section="Rest 2",
                rest_base_seconds=60.0,
            ),
            config.WorkoutStep(spoken_text="Set 3", gap_after=0.0, kind="set", section="Set 3"),
        ]
        # Rest 1 starts at tick 0 -> press "9" at tick 2 -> Rest 1 lasts 90 ticks (0..89).
        # Rest 2 starts at tick 90 -> press "2" at tick 92 -> Rest 2 lasts 30 ticks (90..119).
        result, rendered, sleeps = self._run_with_schedule(
            cfg, plan, {2: "9", 92: "2"}, tick_seconds=1.0
        )

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 120.0, places=6)
        self.assertIn("RPE 9:", rendered)
        self.assertIn("RPE 2:", rendered)

    def test_adaptive_off_ignores_digits_keeps_header_unchanged_and_sleeps_base(self) -> None:
        cfg = _make_config(adaptive_rest=False)
        plan = _single_rest_plan(60.0)
        result, rendered, sleeps = self._run_with_schedule(
            cfg, plan, {1: "9", 3: "2", 5: "0"}, tick_seconds=1.0
        )

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 60.0, places=6)
        lines = rendered.splitlines()
        self.assertEqual(lines[1], "Controls: [Space] Pause/Resume  [N] Skip step  [Q] Quit")
        self.assertNotIn("Rate your effort 1-10 (keys 1-9, 0 = 10) during rest:", rendered)
        self.assertNotIn("  RPE ", rendered)

    def test_digit_keys_ignored_on_non_rest_steps_when_adaptive_on(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = [
            config.WorkoutStep(spoken_text="1", gap_after=3.0, kind="rep", section="Set 1"),
            config.WorkoutStep(spoken_text="2", gap_after=0.0, kind="rep", section="Set 1"),
        ]
        result, rendered, sleeps = self._run_with_schedule(cfg, plan, {1: "9"}, tick_seconds=1.0)

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 3.0, places=6)
        self.assertNotIn("  RPE ", rendered)

    def test_default_tick_size_and_ignored_non_digit_before_rating(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = _single_rest_plan(60.0)
        # With default tick_seconds=0.1, tick 50 is at 5.0s elapsed.
        # An unrelated key "x" at tick 10 must not consume the rating slot.
        result, rendered, sleeps = self._run_with_schedule(
            cfg, plan, {10: "x", 50: "5", 60: "9"}, tick_seconds=0.1
        )

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 60.0, places=6)
        self.assertEqual(rendered.count("  RPE "), 1)
        expected_cue = adaptive.adjust_rest(60.0, 5).cue
        self.assertIn(f"RPE 5: {expected_cue} Rest now 60s total.", rendered)

    def test_cadence_mode_rest_accounts_for_spoken_duration(self) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = [
            config.WorkoutStep(
                spoken_text="Rate your effort from 1 to 10",
                gap_after=0.0,
                kind="rpe",
                section="Rest",
                rest_base_seconds=60.0,
            ),
            config.WorkoutStep(
                spoken_text="Rest",
                gap_after=60.0,
                target_interval=60.0,
                kind="rest",
                section="Rest",
                rest_base_seconds=60.0,
            ),
        ]
        spoken = timeline.estimate_spoken_duration("Rest")
        result, rendered, sleeps = self._run_with_schedule(cfg, plan, {5: "9"}, tick_seconds=1.0)

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 90.0 - spoken, places=6)
        self.assertIn("RPE 9:", rendered)

    def test_cadence_mode_rest_without_rest_base_seconds_falls_back_to_target_interval(
        self,
    ) -> None:
        cfg = _make_config(adaptive_rest=True)
        plan = [
            config.WorkoutStep(
                spoken_text="Rate your effort from 1 to 10",
                gap_after=0.0,
                kind="rpe",
                section="Rest",
            ),
            config.WorkoutStep(
                spoken_text="Rest",
                gap_after=60.0,
                target_interval=60.0,
                kind="rest",
                section="Rest",
            ),
        ]
        spoken = timeline.estimate_spoken_duration("Rest")
        result, rendered, sleeps = self._run_with_schedule(cfg, plan, {5: "9"}, tick_seconds=1.0)

        self.assertTrue(result.completed)
        self.assertAlmostEqual(sum(sleeps), 90.0 - spoken, places=6)
        expected_cue = adaptive.adjust_rest(60.0, 9).cue
        self.assertIn(f"RPE 9: {expected_cue} Rest now 90s total.", rendered)


if __name__ == "__main__":
    unittest.main()
