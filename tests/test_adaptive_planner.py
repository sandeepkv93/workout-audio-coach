from __future__ import annotations

import argparse
import unittest
from pathlib import Path
from unittest import mock

from workout_audio_coach import adaptive, cli, config, localization, planner, routines

StepTuple = tuple[
    str | None,
    float,
    float | None,
    config.StepKind,
    str | None,
    float | None,
]


def _step_tuples(plan: list[config.WorkoutStep]) -> list[StepTuple]:
    return [
        (
            step.spoken_text,
            step.gap_after,
            step.target_interval,
            step.kind,
            step.section,
            step.rest_base_seconds,
        )
        for step in plan
    ]


def _make_config(
    *,
    reps: int = 5,
    sets: int = 3,
    rep_gap: float = 1.5,
    set_gap: float = 30.0,
    countdown: int = 3,
    announce_rest: bool = True,
    timing_mode: config.TimingMode = "gap",
    rest_warnings: tuple[int, ...] = (),
    routine: routines.WorkoutRoutine | None = None,
    adaptive_rest: bool | None = None,
) -> config.WorkoutConfig:
    kwargs: dict[str, object] = {}
    if adaptive_rest is not None:
        kwargs["adaptive_rest"] = adaptive_rest
    return config.WorkoutConfig(
        reps=reps,
        sets=sets,
        rep_gap=rep_gap,
        set_gap=set_gap,
        output_file=None,
        output_format=None,
        language="en",
        cache_dir=Path("cache"),
        use_cache=True,
        countdown=countdown,
        announce_rest=announce_rest,
        set_start_gap=1.0,
        preview=True,
        script_file=None,
        tts_attempts=3,
        tts_initial_backoff=1.0,
        timing_mode=timing_mode,
        rest_warnings=rest_warnings,
        routine=routine,
        **kwargs,  # type: ignore[arg-type]
    )


def _sample_routine_with_circuits() -> routines.WorkoutRoutine:
    return routines.WorkoutRoutine(
        name="Mixed Strength & Circuits",
        exercises=(
            routines.ExerciseSpec(name="Push-ups", sets=2, reps=8, rep_gap=1.0, set_gap=25.0),
            routines.ExerciseSpec(name="Plank", sets=2, duration=20.0, set_gap=15.0),
        ),
        circuits=(
            routines.CircuitSpec(
                name="Circuit A",
                rounds=2,
                exercise_gap=10.0,
                round_gap=40.0,
                exercises=(
                    routines.ExerciseSpec(name="Jumping Jacks", duration=20.0),
                    routines.ExerciseSpec(name="Squats", reps=10, rep_gap=1.0),
                ),
            ),
            routines.CircuitSpec(
                name="Circuit B",
                rounds=2,
                exercise_gap=12.0,
                round_gap=35.0,
                exercises=(
                    routines.ExerciseSpec(name="Burpees", duration=15.0),
                    routines.ExerciseSpec(name="Lunges", reps=8, rep_gap=1.0),
                ),
            ),
        ),
        exercise_gap=30.0,
        countdown=3,
        announce_rest=True,
        rest_warnings=(10, 3, 2, 1),
    )


class AdaptivePlannerOffByDefaultTests(unittest.TestCase):
    def test_sets_and_reps_plan_identical_when_adaptive_rest_omitted_vs_false(self) -> None:
        cfg_omitted = _make_config(
            reps=4,
            sets=3,
            set_gap=45.0,
            rest_warnings=(10, 3, 2, 1),
            adaptive_rest=None,
        )
        cfg_false = _make_config(
            reps=4,
            sets=3,
            set_gap=45.0,
            rest_warnings=(10, 3, 2, 1),
            adaptive_rest=False,
        )

        self.assertFalse(cfg_omitted.adaptive_rest)
        plan_omitted = planner.build_workout_plan(cfg_omitted)
        plan_false = planner.build_workout_plan(cfg_false)

        self.assertEqual(_step_tuples(plan_omitted), _step_tuples(plan_false))
        self.assertEqual(
            planner.format_workout_plan(cfg_omitted, plan_omitted),
            planner.format_workout_plan(cfg_false, plan_false),
        )
        self.assertNotIn("rpe", [step.kind for step in plan_omitted])
        self.assertTrue(all(step.rest_base_seconds is None for step in plan_omitted))

    def test_routine_with_circuit_identical_when_adaptive_rest_omitted_vs_false(self) -> None:
        routine = _sample_routine_with_circuits()
        cfg_omitted = _make_config(
            routine=routine,
            rest_warnings=(10, 3, 2, 1),
            adaptive_rest=None,
        )
        cfg_false = _make_config(
            routine=routine,
            rest_warnings=(10, 3, 2, 1),
            adaptive_rest=False,
        )

        plan_omitted = planner.build_workout_plan(cfg_omitted)
        plan_false = planner.build_workout_plan(cfg_false)

        self.assertEqual(_step_tuples(plan_omitted), _step_tuples(plan_false))
        self.assertEqual(
            planner.format_workout_plan(cfg_omitted, plan_omitted),
            planner.format_workout_plan(cfg_false, plan_false),
        )
        self.assertNotIn("rpe", [step.kind for step in plan_omitted])


class AdaptivePlannerEnabledTests(unittest.TestCase):
    def test_every_rest_block_has_rpe_prompt_and_unsplit_rest(self) -> None:
        cfg = _make_config(
            reps=3,
            sets=3,
            set_gap=45.0,
            countdown=0,
            rest_warnings=(10, 3, 2, 1),
            adaptive_rest=True,
        )
        plan = planner.build_workout_plan(cfg)

        rpe_indices = [idx for idx, step in enumerate(plan) if step.kind == "rpe"]
        rest_indices = [idx for idx, step in enumerate(plan) if step.kind == "rest"]

        self.assertEqual(len(rpe_indices), 2)
        self.assertEqual(len(rest_indices), 2)
        self.assertEqual(len(rpe_indices), len(rest_indices))
        self.assertNotIn("10 seconds left", [step.spoken_text for step in plan])
        self.assertNotIn("3", [step.spoken_text for step in plan if step.kind == "countdown"])

        for rpe_idx, rest_idx in zip(rpe_indices, rest_indices, strict=True):
            self.assertEqual(rest_idx, rpe_idx + 1)
            prompt = plan[rpe_idx]
            rest_step = plan[rest_idx]
            self.assertEqual(prompt.spoken_text, "Rate your effort from 1 to 10")
            self.assertEqual(prompt.gap_after, 0.0)
            self.assertIsNone(prompt.target_interval)
            self.assertEqual(prompt.rest_base_seconds, 45.0)
            self.assertEqual(prompt.section, rest_step.section)

            self.assertEqual(rest_step.spoken_text, "Rest")
            self.assertEqual(rest_step.gap_after, 45.0)
            self.assertIsNone(rest_step.target_interval)
            self.assertEqual(rest_step.rest_base_seconds, 45.0)

        # Final set has no trailing rest or RPE prompt before completion.
        self.assertEqual(plan[-1].kind, "complete")
        self.assertEqual(plan[-2].kind, "rep")
        self.assertEqual(plan[-2].spoken_text, "3")

    def test_routine_and_circuits_thread_adaptive_rest_to_all_rest_sites(self) -> None:
        routine = _sample_routine_with_circuits()
        cfg = _make_config(
            routine=routine,
            rest_warnings=(10, 3, 2, 1),
            adaptive_rest=True,
        )
        plan = planner.build_workout_plan(cfg)

        # Expected rest blocks and their base durations:
        # 1. Push-ups set 1->2: 25s
        # 2. Transition Push-ups -> Plank: 30s
        # 3. Plank set 1->2: 15s
        # 4. Transition Plank -> Circuit A: 30s
        # 5. Circuit A Round 1 Jumping Jacks -> Squats: 10s
        # 6. Circuit A Round 1 -> Round 2: 40s
        # 7. Circuit A Round 2 Jumping Jacks -> Squats: 10s
        # 8. Transition Circuit A -> Circuit B: 30s
        # 9. Circuit B Round 1 Burpees -> Lunges: 12s
        # 10. Circuit B Round 1 -> Round 2: 35s
        # 11. Circuit B Round 2 Burpees -> Lunges: 12s
        expected_bases = [25.0, 30.0, 15.0, 30.0, 10.0, 40.0, 10.0, 30.0, 12.0, 35.0, 12.0]

        rpe_steps = [step for step in plan if step.kind == "rpe"]
        rest_steps = [step for step in plan if step.kind == "rest"]
        self.assertEqual(len(rpe_steps), len(expected_bases))
        self.assertEqual(len(rest_steps), len(expected_bases))

        for idx, step in enumerate(plan):
            if step.kind == "rpe":
                self.assertLess(idx + 1, len(plan))
                self.assertEqual(plan[idx + 1].kind, "rest")
                self.assertEqual(step.section, plan[idx + 1].section)
                self.assertEqual(step.rest_base_seconds, plan[idx + 1].rest_base_seconds)

        self.assertEqual([step.rest_base_seconds for step in rpe_steps], expected_bases)
        self.assertEqual([step.gap_after for step in rest_steps], expected_bases)
        self.assertNotIn("10 seconds left", [step.spoken_text for step in plan])

    def test_announce_rest_false_uses_silence_with_rpe_prompt(self) -> None:
        cfg = _make_config(
            reps=2,
            sets=2,
            set_gap=30.0,
            countdown=0,
            announce_rest=False,
            rest_warnings=(10, 3, 2, 1),
            adaptive_rest=True,
        )
        plan = planner.build_workout_plan(cfg)

        rpe_indices = [idx for idx, step in enumerate(plan) if step.kind == "rpe"]
        silence_indices = [idx for idx, step in enumerate(plan) if step.kind == "silence"]
        self.assertEqual(len(rpe_indices), 1)
        self.assertEqual(len(silence_indices), 1)
        self.assertEqual(silence_indices[0], rpe_indices[0] + 1)

        prompt = plan[rpe_indices[0]]
        silence_step = plan[silence_indices[0]]
        self.assertEqual(prompt.spoken_text, "Rate your effort from 1 to 10")
        self.assertEqual(prompt.gap_after, 0.0)
        self.assertEqual(prompt.rest_base_seconds, 30.0)
        self.assertEqual(prompt.section, "Rest after Set 1")

        self.assertIsNone(silence_step.spoken_text)
        self.assertEqual(silence_step.kind, "silence")
        self.assertEqual(silence_step.gap_after, 30.0)
        self.assertIsNone(silence_step.target_interval)
        self.assertEqual(silence_step.rest_base_seconds, 30.0)
        self.assertEqual(silence_step.section, "Rest after Set 1")

    def test_cadence_mode_sets_target_interval_on_rest_and_silence(self) -> None:
        phrases = localization.get_phrase_pack("en")
        announced = planner.build_rest_steps(
            20.0,
            announce_rest=True,
            phrases=phrases,
            rest_warnings=(10, 3, 2, 1),
            timing_mode="cadence",
            section="Rest after Set 1",
            adaptive_rest=True,
        )
        self.assertEqual(len(announced), 2)
        self.assertIsNone(announced[0].target_interval)
        self.assertEqual(announced[1].kind, "rest")
        self.assertEqual(announced[1].target_interval, 20.0)
        self.assertEqual(announced[1].rest_base_seconds, 20.0)

        silent = planner.build_rest_steps(
            20.0,
            announce_rest=False,
            phrases=phrases,
            rest_warnings=(10, 3, 2, 1),
            timing_mode="cadence",
            section="Rest after Set 1",
            adaptive_rest=True,
        )
        self.assertEqual(len(silent), 2)
        self.assertIsNone(silent[0].target_interval)
        self.assertEqual(silent[1].kind, "silence")
        self.assertEqual(silent[1].target_interval, 20.0)
        self.assertEqual(silent[1].rest_base_seconds, 20.0)

    def test_zero_duration_rest_emits_no_rpe_prompt(self) -> None:
        phrases = localization.get_phrase_pack("en")
        for announce_rest in (True, False):
            with self.subTest(announce_rest=announce_rest):
                off_steps = planner.build_rest_steps(
                    0.0,
                    announce_rest=announce_rest,
                    phrases=phrases,
                    section="Rest after Set 1",
                    adaptive_rest=False,
                )
                on_steps = planner.build_rest_steps(
                    0.0,
                    announce_rest=announce_rest,
                    phrases=phrases,
                    section="Rest after Set 1",
                    adaptive_rest=True,
                )
                self.assertEqual(_step_tuples(on_steps), _step_tuples(off_steps))
                self.assertNotIn("rpe", [step.kind for step in on_steps])


class AdaptivePlannerCLITests(unittest.TestCase):
    def test_parser_adaptive_rest_flag_default_and_enabled(self) -> None:
        parser = cli.create_parser()
        base_args = [
            "--reps",
            "8",
            "--sets",
            "3",
            "--rep-gap",
            "2",
            "--set-gap",
            "30",
            "--preview",
        ]

        default_args = parser.parse_args(base_args)
        self.assertFalse(default_args.adaptive_rest)
        default_cfg = cli.build_config(default_args)
        self.assertFalse(default_cfg.adaptive_rest)

        enabled_args = parser.parse_args([*base_args, "--adaptive-rest"])
        self.assertTrue(enabled_args.adaptive_rest)
        enabled_cfg = cli.build_config(enabled_args)
        self.assertTrue(enabled_cfg.adaptive_rest)

    def test_build_config_defaults_adaptive_rest_false_when_missing_from_namespace(self) -> None:
        args = argparse.Namespace(
            reps=10,
            sets=3,
            rep_gap=1.0,
            set_gap=30.0,
            output_file=None,
            format=None,
            language="en",
            cache_dir=Path("cache"),
            no_cache=False,
            countdown=3,
            announce_rest=True,
            set_start_gap=1.0,
            preview=True,
            script_file=None,
            tts_attempts=3,
            tts_backoff=1.0,
        )
        cfg = cli.build_config(args)
        self.assertFalse(cfg.adaptive_rest)

    def test_parser_help_documents_adaptive_rest_rules(self) -> None:
        help_text = " ".join(cli.create_parser().format_help().split())
        self.assertIn("--adaptive-rest", help_text)
        for rule in adaptive.ADAPTIVE_REST_RULES:
            rpe_range = (
                str(rule.rpe_min)
                if rule.rpe_min == rule.rpe_max
                else f"{rule.rpe_min}-{rule.rpe_max}"
            )
            if rule.delta_seconds < 0:
                expected_band = f"{rpe_range} cut {-rule.delta_seconds:g}s"
            elif rule.delta_seconds > 0:
                expected_band = f"{rpe_range} add {rule.delta_seconds:g}s"
            else:
                expected_band = f"{rpe_range} keep"
            self.assertIn(expected_band, help_text)

        min_rest = f"{adaptive.MIN_REST_SECONDS:g}s"
        max_rest = f"{adaptive.MAX_REST_SECONDS:g}s"
        max_extra = f"{adaptive.MAX_EXTRA_SECONDS:g}s"
        self.assertIn(f"floor min({min_rest}, base)", help_text)
        self.assertIn(f"ceiling max(base, min({max_rest}, base+{max_extra}))", help_text)

    def test_parser_help_updates_when_adaptive_constants_change(self) -> None:
        custom_rules = (
            adaptive.AdaptiveRestRule(rpe_min=1, rpe_max=5, delta_seconds=-25, label="easy"),
            adaptive.AdaptiveRestRule(rpe_min=6, rpe_max=10, delta_seconds=50, label="brutal"),
        )
        with (
            mock.patch.object(cli, "ADAPTIVE_REST_RULES", custom_rules),
            mock.patch.object(cli, "MIN_REST_SECONDS", 12.0),
            mock.patch.object(cli, "MAX_REST_SECONDS", 240.0),
            mock.patch.object(cli, "MAX_EXTRA_SECONDS", 75.0),
        ):
            help_text = " ".join(cli.create_parser().format_help().split())

        self.assertIn("1-5 cut 25s", help_text)
        self.assertIn("6-10 add 50s", help_text)
        self.assertIn("floor min(12s, base)", help_text)
        self.assertIn("ceiling max(base, min(240s, base+75s))", help_text)


if __name__ == "__main__":
    unittest.main()
