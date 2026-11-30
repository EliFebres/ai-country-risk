"""The data half of the score: each scored indicator placed on its registry's fixed
`risk_scale` (0 at `zero_at`, 100 at `hundred_at`, linear between, clamped outside),
so a country's score never moves with another's data. `combine` blends it with the news half.

A missing indicator is left out of the ledger mean and counted, never filled in:
an absent number is absent, not average.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from backend.util import indicators
from backend.util.shapes import EconomicsIndicator, EconomicsLedger

__all__ = ["scale_value", "score_indicator", "ledger_data_scores", "SCORED_CODES"]

SCORED_CODES = tuple(
    code for code, spec in indicators.INDICATOR_REGISTRY.items() if spec.get("scored")
)

# Fail at import, not mid-run, if a scored indicator has no scale to be placed on.
for _code in SCORED_CODES:
    _scale = indicators.INDICATOR_REGISTRY[_code].get("risk_scale") or {}
    if "zero_at" not in _scale or "hundred_at" not in _scale or _scale["zero_at"] == _scale["hundred_at"]:
        raise RuntimeError(
            f"INDICATOR_REGISTRY[{_code!r}] is scored but has no usable risk_scale"
        )

#: A registry scale's `transform`, applied to the value before it is scaled.
_TRANSFORMS: dict[str | None, Callable[[float], float]] = {
    None: lambda x: x,
    "abs_from_2": lambda x: abs(x - 2.0),
}


def scale_value(code: str, value: float) -> dict[str, Any]:
    """Map one raw value onto its registry scale.

    Args:
        code: A scored registry code.
        value: The raw value.

    Returns:
        `value`, `scaled_input` (after the transform), `score` (0 to 100, 2 decimals)
        and `clamped`.

    Raises:
        KeyError: If `code` is not in the registry or has no `risk_scale`.
    """
    scale = indicators.INDICATOR_REGISTRY[code]["risk_scale"]
    x = _TRANSFORMS[scale.get("transform")](float(value))
    zero, hundred = float(scale["zero_at"]), float(scale["hundred_at"])
    raw = 100.0 * (x - zero) / (hundred - zero)
    return {
        "value": float(value),
        "scaled_input": round(x, 4),
        "score": round(max(0.0, min(100.0, raw)), 2),
        "clamped": raw < 0 or raw > 100,
    }


def score_indicator(entry: EconomicsIndicator | dict[str, Any]) -> dict[str, Any] | None:
    """Score one resolved economics-block entry.

    Args:
        entry: An indicator from the economics block (`code`, `value`, `period` are read).

    Returns:
        `code`, `ledger`, `period` and `scale_value`'s fields, or None when the code
        is unknown or unscored or the value is missing.
    """
    code = entry.get("code")
    spec = indicators.INDICATOR_REGISTRY.get(code)
    if not spec or not spec.get("scored") or entry.get("value") is None:
        return None
    return {
        "code": code,
        "ledger": spec["ledger"],
        "period": entry.get("period"),
        **scale_value(code, entry["value"]),
    }


def ledger_data_scores(ledgers: dict[str, EconomicsLedger] | dict[str, Any]) -> dict[str, Any]:
    """Return the data score for each ledger from a payload's economics block.

    Args:
        ledgers: ``economics["ledgers"]``: ``{ledger: {"indicators": [{"code",
            "value", "period", ...}]}}``.

    Returns:
        ``{"indicators": {code: {...}}, "data_scores": {ledger: float|None},
        "n_by_ledger": {ledger: int}, "unscored": [codes present but not
        scored]}``. The ledger score is the mean of its scored indicators, or
        None when none resolved.
    """
    scored: dict[str, dict[str, Any]] = {}
    unscored: list[str] = []
    data_scores: dict[str, float | None] = {}
    n_by_ledger: dict[str, int] = {}

    for ledger in indicators.LEDGERS:
        block = ledgers.get(ledger) or {}
        vals: list[float] = []
        for entry in block.get("indicators") or []:
            got = score_indicator(entry)
            if got is None:
                if entry.get("code") in indicators.INDICATOR_REGISTRY:
                    unscored.append(entry["code"])
                continue
            scored[got["code"]] = got
            vals.append(got["score"])
        n_by_ledger[ledger] = len(vals)
        data_scores[ledger] = round(sum(vals) / len(vals), 2) if vals else None

    return {
        "indicators": scored,
        "data_scores": data_scores,
        "n_by_ledger": n_by_ledger,
        "unscored": unscored,
    }
