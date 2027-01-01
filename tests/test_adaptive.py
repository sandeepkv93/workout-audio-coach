from __future__ import annotations

import json
import math
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any, cast, get_args

from workout_audio_coach import adaptive, config


class AdaptiveRulesAndAdjustmentTests(unittest.TestCase):
    def test_constants_and_rules_cover_1_to_10_exactly_once(self) -> None:
        self.assertEqual(adaptive.MIN_REST_SECONDS, 10.0)
        self.assertEqual(adaptive.MAX_REST_SECONDS, 300.0)
        self.assertEqual(adaptive.MAX_EXTRA_SECONDS, 60.0)
        self.assertIsInstance(adaptive.ADAPTIVE_REST_RULES, tuple)

        covered: list[int] = []
        for rule in adaptive.ADAPTIVE_REST_RULES:
            self.assertIsInstance(rule, adaptive.AdaptiveRestRule)
            covered.extend(range(rule.rpe_min, rule.rpe_max + 1))

        self.assertEqual(sorted(covered), list(range(1, 11)))

    def test_dataclasses_are_frozen(self) -> None:
        rule = adaptive.ADAPTIVE_REST_RULES[0]
        adjustment = adaptive.adjust_rest(60.0, 9)
        with self.assertRaises(FrozenInstanceError):
            cast(Any, rule).delta_seconds = 0
        with self.assertRaises(FrozenInstanceError):
            cast(Any, adjustment).adjusted_seconds = 0.0

    def test_every_rpe_at_base_60_matches_table(self) -> None:
        expected = {
            1: (-30.0, 30.0, "easy"),
            2: (-30.0, 30.0, "easy"),
            3: (-15.0, 45.0, "easy"),
            4: (-15.0, 45.0, "easy"),
            5: (0.0, 60.0, "steady"),
            6: (0.0, 60.0, "steady"),
            7: (15.0, 75.0, "hard"),
            8: (15.0, 75.0, "hard"),
            9: (30.0, 90.0, "brutal"),
            10: (45.0, 105.0, "brutal"),
        }
        for rpe, (exp_delta, exp_adjusted, exp_label) in expected.items():
            with self.subTest(rpe=rpe):
                result = adaptive.adjust_rest(60.0, rpe)
                self.assertEqual(result.rpe, rpe)
                self.assertEqual(result.base_seconds, 60.0)
                self.assertEqual(result.delta_seconds, exp_delta)
                self.assertEqual(result.adjusted_seconds, exp_adjusted)
                self.assertEqual(result.label, exp_label)

    def test_band_boundaries(self) -> None:
        boundaries = [
            (2, 3, -30.0, -15.0, "easy", "easy"),
            (4, 5, -15.0, 0.0, "easy", "steady"),
            (6, 7, 0.0, 15.0, "steady", "hard"),
            (8, 9, 15.0, 30.0, "hard", "brutal"),
            (9, 10, 30.0, 45.0, "brutal", "brutal"),
        ]
        for low_rpe, high_rpe, low_delta, high_delta, low_label, high_label in boundaries:
            with self.subTest(low_rpe=low_rpe, high_rpe=high_rpe):
                low = adaptive.adjust_rest(60.0, low_rpe)
                high = adaptive.adjust_rest(60.0, high_rpe)
                self.assertEqual((low.delta_seconds, low.label), (low_delta, low_label))
                self.assertEqual((high.delta_seconds, high.label), (high_delta, high_label))

    def test_floor_clamp(self) -> None:
        clamped = adaptive.adjust_rest(30.0, 1)
        self.assertEqual(clamped.adjusted_seconds, 10.0)
        self.assertEqual(clamped.delta_seconds, -20.0)

        short_base = adaptive.adjust_rest(8.0, 1)
        self.assertEqual(short_base.adjusted_seconds, 8.0)
        self.assertEqual(short_base.delta_seconds, 0.0)

        zero_base = adaptive.adjust_rest(0.0, 1)
        self.assertEqual(zero_base.adjusted_seconds, 0.0)
        self.assertEqual(zero_base.delta_seconds, 0.0)

    def test_ceiling_clamp(self) -> None:
        near_max = adaptive.adjust_rest(280.0, 10)
        self.assertEqual(near_max.adjusted_seconds, 300.0)
        self.assertEqual(near_max.delta_seconds, 20.0)

        above_max = adaptive.adjust_rest(400.0, 10)
        self.assertEqual(above_max.adjusted_seconds, 400.0)
        self.assertEqual(above_max.delta_seconds, 0.0)

        base_60_rpe_10 = adaptive.adjust_rest(60.0, 10)
        self.assertEqual(base_60_rpe_10.adjusted_seconds, 105.0)
        self.assertEqual(base_60_rpe_10.delta_seconds, 45.0)

    def test_cue_text_matches_actual_post_clamp_change(self) -> None:
        brutal = adaptive.adjust_rest(60.0, 9)
        self.assertEqual(brutal.cue, "That was brutal, taking 30 extra seconds of rest.")

        easy = adaptive.adjust_rest(60.0, 3)
        self.assertEqual(easy.cue, "That was easy, cutting 15 seconds of rest.")

        steady = adaptive.adjust_rest(60.0, 5)
        self.assertEqual(steady.cue, "Steady effort, keeping rest as planned.")

        partial_floor = adaptive.adjust_rest(30.0, 1)
        self.assertIn("20", partial_floor.cue)
        self.assertNotIn("30", partial_floor.cue)
        self.assertEqual(partial_floor.cue, "That was easy, cutting 20 seconds of rest.")

        partial_ceiling = adaptive.adjust_rest(280.0, 10)
        self.assertIn("20", partial_ceiling.cue)
        self.assertNotIn("45", partial_ceiling.cue)
        self.assertEqual(partial_ceiling.cue, "That was brutal, taking 20 extra seconds of rest.")

        clamped_zero_easy = adaptive.adjust_rest(8.0, 1)
        self.assertEqual(clamped_zero_easy.delta_seconds, 0.0)
        self.assertNotIn("cutting", clamped_zero_easy.cue.lower())
        self.assertNotIn("extra", clamped_zero_easy.cue.lower())
        self.assertNotIn("30", clamped_zero_easy.cue)
        self.assertIn("keeping", clamped_zero_easy.cue.lower())

        clamped_zero_brutal = adaptive.adjust_rest(400.0, 10)
        self.assertEqual(clamped_zero_brutal.delta_seconds, 0.0)
        self.assertNotIn("cutting", clamped_zero_brutal.cue.lower())
        self.assertNotIn("extra", clamped_zero_brutal.cue.lower())
        self.assertNotIn("45", clamped_zero_brutal.cue)
        self.assertIn("keeping", clamped_zero_brutal.cue.lower())

    def test_validation_rejects_invalid_rpe_and_base(self) -> None:
        invalid_rpes: list[object] = [0, 11, -1, True, False, 5.5, "7", None]
        for bad_rpe in invalid_rpes:
            with self.subTest(bad_rpe=bad_rpe), self.assertRaises(ValueError):
                adaptive.adjust_rest(60.0, cast(int, bad_rpe))

        invalid_bases: list[float] = [-1.0, -0.1, math.nan, math.inf, -math.inf]
        for bad_base in invalid_bases:
            with self.subTest(bad_base=bad_base), self.assertRaises(ValueError):
                adaptive.adjust_rest(bad_base, 5)

    def test_rpe_from_key(self) -> None:
        for digit in range(1, 10):
            self.assertEqual(adaptive.rpe_from_key(str(digit)), digit)
        self.assertEqual(adaptive.rpe_from_key("0"), 10)
        for bad_key in ("q", " ", "", "10", " 1", "a", "\n"):
            with self.subTest(bad_key=bad_key):
                self.assertIsNone(adaptive.rpe_from_key(bad_key))

    def test_adaptive_rules_payload_is_json_serializable_and_complete(self) -> None:
        payload = adaptive.adaptive_rules_payload()
        encoded = json.dumps(payload)
        decoded = json.loads(encoded)

        self.assertEqual(decoded["min_rest_seconds"], adaptive.MIN_REST_SECONDS)
        self.assertEqual(decoded["max_rest_seconds"], adaptive.MAX_REST_SECONDS)
        self.assertEqual(decoded["max_extra_seconds"], adaptive.MAX_EXTRA_SECONDS)

        rules = decoded["rules"]
        self.assertEqual(
            rules,
            [
                {"rpe_min": 1, "rpe_max": 2, "delta_seconds": -30, "label": "easy"},
                {"rpe_min": 3, "rpe_max": 4, "delta_seconds": -15, "label": "easy"},
                {"rpe_min": 5, "rpe_max": 6, "delta_seconds": 0, "label": "steady"},
                {"rpe_min": 7, "rpe_max": 8, "delta_seconds": 15, "label": "hard"},
                {"rpe_min": 9, "rpe_max": 9, "delta_seconds": 30, "label": "brutal"},
                {"rpe_min": 10, "rpe_max": 10, "delta_seconds": 45, "label": "brutal"},
            ],
        )

        covered: list[int] = []
        for entry in rules:
            covered.extend(range(entry["rpe_min"], entry["rpe_max"] + 1))
        self.assertEqual(sorted(covered), list(range(1, 11)))


class ConfigAdaptiveSurfaceTests(unittest.TestCase):
    def test_workout_config_adaptive_rest_defaults_false(self) -> None:
        cfg = config.WorkoutConfig(
            reps=10,
            sets=3,
            rep_gap=1.0,
            set_gap=30.0,
            output_file=None,
            output_format=None,
            language="en",
            cache_dir=Path("cache"),
            use_cache=True,
            countdown=3,
            announce_rest=True,
            set_start_gap=1.0,
            preview=True,
            script_file=None,
            tts_attempts=3,
            tts_initial_backoff=1.0,
        )
        self.assertFalse(cfg.adaptive_rest)

        cfg_enabled = config.WorkoutConfig(
            reps=10,
            sets=3,
            rep_gap=1.0,
            set_gap=30.0,
            output_file=None,
            output_format=None,
            language="en",
            cache_dir=Path("cache"),
            use_cache=True,
            countdown=3,
            announce_rest=True,
            set_start_gap=1.0,
            preview=True,
            script_file=None,
            tts_attempts=3,
            tts_initial_backoff=1.0,
            adaptive_rest=True,
        )
        self.assertTrue(cfg_enabled.adaptive_rest)

    def test_step_kind_includes_rpe(self) -> None:
        self.assertIn("rpe", get_args(config.StepKind))

    def test_workout_step_rest_base_seconds_default_and_equality(self) -> None:
        step_default = config.WorkoutStep(spoken_text="Rest", gap_after=30.0, kind="rest")
        step_with_base = config.WorkoutStep(
            spoken_text="Rest",
            gap_after=30.0,
            kind="rest",
            rest_base_seconds=30.0,
        )
        self.assertIsNone(step_default.rest_base_seconds)
        self.assertEqual(step_with_base.rest_base_seconds, 30.0)
        self.assertEqual(step_default, step_with_base)
