from __future__ import annotations

import json
import re
import unittest
from dataclasses import replace
from typing import cast

from workout_audio_coach import cli, planner, web
from workout_audio_coach.adaptive import adaptive_rules_payload


class AdaptiveWebPlayerTests(unittest.TestCase):
    @staticmethod
    def steps(payload: dict[str, object]) -> list[dict[str, object]]:
        return cast(list[dict[str, object]], payload["steps"])

    @staticmethod
    def presets(payload: dict[str, object]) -> list[dict[str, object]]:
        return cast(list[dict[str, object]], payload["presets"])

    def render(self, adaptive_rest: bool) -> str:
        args = cli.create_parser().parse_args(
            ["--reps", "2", "--sets", "1", "--rep-gap", "1", "--set-gap", "5", "--preview"]
        )
        config = replace(cli.build_config(args), adaptive_rest=adaptive_rest)
        return web.render_workout_html(config, planner.build_workout_plan(config))

    def payload_from(self, content: str) -> dict[str, object]:
        match = re.search(
            r'<script id="workout-data" type="application/json">(.*?)</script>',
            content,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        assert match is not None
        payload = cast(dict[str, object], json.loads(match.group(1)))
        self.assertIsInstance(payload, dict)
        return payload

    def test_adaptive_export_has_rpe_controls_and_rules_payload(self) -> None:
        content = self.render(True)
        payload = self.payload_from(content)

        self.assertIn('id="rpe-panel"', content)
        self.assertIn('id="rpe-buttons"', content)
        self.assertIn("for (let rpe = 1; rpe <= 10; rpe++)", content)
        self.assertIs(payload["adaptive_rest"], True)
        self.assertEqual(payload["adaptive_rules"], adaptive_rules_payload())

    def test_default_export_keeps_adaptive_rest_off_and_includes_rules(self) -> None:
        content = self.render(False)
        payload = self.payload_from(content)

        self.assertIs(payload["adaptive_rest"], False)
        self.assertEqual(payload["adaptive_rules"], adaptive_rules_payload())
        self.assertTrue(all(step["rest_base_seconds"] is None for step in self.steps(payload)))

    def test_adaptive_steps_export_base_and_silent_rest_is_supported(self) -> None:
        args = cli.create_parser().parse_args(
            ["--reps", "2", "--sets", "2", "--rep-gap", "1", "--set-gap", "30", "--preview"]
        )
        config = replace(cli.build_config(args), adaptive_rest=True, announce_rest=False)
        content = web.render_workout_html(config, planner.build_workout_plan(config))
        payload = self.payload_from(content)
        rests = [step for step in self.steps(payload) if step["rest_base_seconds"] is not None]
        self.assertTrue(rests)
        self.assertTrue(any(step["kind"] == "silence" for step in rests))
        self.assertIn("step?.rest_base_seconds != null", content)
        self.assertIn("step.rest_base_seconds ?? step.duration_seconds", content)

    def test_preset_plans_follow_export_adaptive_setting(self) -> None:
        adaptive = self.payload_from(self.render(True))
        regular = self.payload_from(self.render(False))
        self.assertTrue(
            any(
                step["kind"] == "rpe"
                for preset in self.presets(adaptive)
                for step in cast(list[dict[str, object]], preset["steps"])
            )
        )
        self.assertFalse(
            any(
                step["kind"] == "rpe"
                for preset in self.presets(regular)
                for step in cast(list[dict[str, object]], preset["steps"])
            )
        )

    def test_javascript_adjusts_live_timer_formats_cues_and_clamps_ring(self) -> None:
        content = self.render(True)
        self.assertIn("state.remaining + (adjusted - base)", content)
        self.assertIn("seconds.toFixed(6)", content)
        self.assertIn("Math.max(0, Math.min(1, 1 - state.remaining", content)
        enter_step = content.split("function enterStep(idx)", 1)[1].split(
            "function jumpTo(idx)", 1
        )[0]
        self.assertLess(
            enter_step.index("const resumingRatedRest"),
            enter_step.index("if (!resumingRatedRest) state.remaining"),
        )

    def test_javascript_uses_payload_rules_without_embedded_delta_table(self) -> None:
        content = self.render(True)
        script = content.split("<script>", 1)[1].split("</script>", 1)[0]

        self.assertIn("data.adaptive_rules", script)
        self.assertIn("rules.rules.find", script)
        self.assertNotIn("-30", script)
        self.assertNotIn("-15", script)
        self.assertNotIn("delta_seconds: 15", script)


if __name__ == "__main__":
    unittest.main()
