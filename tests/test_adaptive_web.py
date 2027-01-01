from __future__ import annotations

import json
import re
import unittest
from dataclasses import replace
from typing import cast

from workout_audio_coach import cli, planner, web
from workout_audio_coach.adaptive import adaptive_rules_payload


class AdaptiveWebPlayerTests(unittest.TestCase):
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
