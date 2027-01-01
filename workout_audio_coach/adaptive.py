from __future__ import annotations

import math
from dataclasses import dataclass

MIN_REST_SECONDS: float = 10.0
MAX_REST_SECONDS: float = 300.0
MAX_EXTRA_SECONDS: float = 60.0


@dataclass(frozen=True)
class AdaptiveRestRule:
    """Single RPE-to-rest-delta rule covering an inclusive RPE range."""

    rpe_min: int
    rpe_max: int
    delta_seconds: float
    label: str


ADAPTIVE_REST_RULES: tuple[AdaptiveRestRule, ...] = (
    AdaptiveRestRule(rpe_min=1, rpe_max=2, delta_seconds=-30, label="easy"),
    AdaptiveRestRule(rpe_min=3, rpe_max=4, delta_seconds=-15, label="easy"),
    AdaptiveRestRule(rpe_min=5, rpe_max=6, delta_seconds=0, label="steady"),
    AdaptiveRestRule(rpe_min=7, rpe_max=8, delta_seconds=15, label="hard"),
    AdaptiveRestRule(rpe_min=9, rpe_max=9, delta_seconds=30, label="brutal"),
    AdaptiveRestRule(rpe_min=10, rpe_max=10, delta_seconds=45, label="brutal"),
)


@dataclass(frozen=True)
class RestAdjustment:
    """Result of applying adaptive rest rules and clamping to a base rest duration."""

    rpe: int
    base_seconds: float
    adjusted_seconds: float
    delta_seconds: float
    label: str
    cue: str


_KEY_TO_RPE: dict[str, int] = {
    "1": 1,
    "2": 2,
    "3": 3,
    "4": 4,
    "5": 5,
    "6": 6,
    "7": 7,
    "8": 8,
    "9": 9,
    "0": 10,
}


def _rule_for_rpe(rpe: int) -> AdaptiveRestRule:
    for rule in ADAPTIVE_REST_RULES:
        if rule.rpe_min <= rpe <= rule.rpe_max:
            return rule
    raise ValueError(f"RPE must be an integer between 1 and 10, got {rpe!r}")


def _format_seconds(seconds: float) -> str:
    formatted = f"{seconds:.6f}".rstrip("0").rstrip(".")
    if formatted == "0" and seconds != 0:
        return f"{seconds:g}"
    return formatted


def _build_cue(label: str, actual_delta: float, planned_delta: float) -> str:
    if actual_delta > 0:
        amount = _format_seconds(actual_delta)
        unit = "second" if amount == "1" else "seconds"
        return f"That was {label}, taking {amount} extra {unit} of rest."
    if actual_delta < 0:
        amount = _format_seconds(-actual_delta)
        unit = "second" if amount == "1" else "seconds"
        return f"That was {label}, cutting {amount} {unit} of rest."
    if planned_delta == 0:
        return "Steady effort, keeping rest as planned."
    return f"That was {label}, keeping rest as planned."


def adjust_rest(base_seconds: float, rpe: int) -> RestAdjustment:
    """Compute adjusted rest duration and spoken cue for a base duration and RPE 1..10."""
    if isinstance(rpe, bool) or type(rpe) is not int or not 1 <= rpe <= 10:
        raise ValueError(f"RPE must be an integer between 1 and 10, got {rpe!r}")

    if isinstance(base_seconds, bool) or not isinstance(base_seconds, int | float):
        raise ValueError(f"base_seconds must be a non-negative finite number, got {base_seconds!r}")

    base = float(base_seconds)
    if not math.isfinite(base) or base < 0:
        raise ValueError(f"base_seconds must be a non-negative finite number, got {base_seconds!r}")
    if base == 0.0:
        base = 0.0

    rule = _rule_for_rpe(rpe)
    floor_seconds = min(MIN_REST_SECONDS, base)
    ceiling_seconds = max(base, min(MAX_REST_SECONDS, base + MAX_EXTRA_SECONDS))
    adjusted_seconds = min(ceiling_seconds, max(floor_seconds, base + rule.delta_seconds))
    delta_seconds = adjusted_seconds - base
    if delta_seconds == 0.0:
        delta_seconds = 0.0

    cue = _build_cue(rule.label, delta_seconds, rule.delta_seconds)
    return RestAdjustment(
        rpe=rpe,
        base_seconds=base,
        adjusted_seconds=adjusted_seconds,
        delta_seconds=delta_seconds,
        label=rule.label,
        cue=cue,
    )


def rpe_from_key(key: str) -> int | None:
    """Map key press '1'..'9' to 1..9, '0' to 10, and anything else to None."""
    return _KEY_TO_RPE.get(key)


def adaptive_rules_payload() -> dict[str, object]:
    """Return a JSON-serializable payload describing adaptive rest rules and bounds."""
    return {
        "rules": [
            {
                "rpe_min": rule.rpe_min,
                "rpe_max": rule.rpe_max,
                "delta_seconds": rule.delta_seconds,
                "label": rule.label,
            }
            for rule in ADAPTIVE_REST_RULES
        ],
        "min_rest_seconds": MIN_REST_SECONDS,
        "max_rest_seconds": MAX_REST_SECONDS,
        "max_extra_seconds": MAX_EXTRA_SECONDS,
    }
