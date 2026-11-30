"""The forecast ledger, from the side of the memo and the export that read a grade.

On time, `-late` or ungraded; `-instrument` across a change of scorer, prompt or data half; a noise floor of at least one point; on-time rows only.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest

from backend.data_upsert import store
from backend.llm.forecast import export as forecast_export, grade as forecast_grade
from backend.llm.forecast import noise as forecast_noise, report as forecast_report

ORIGIN = dt.date(2026, 10, 4)


def _snap(d: dt.date, score: int, scorer: str = "gpt-6-luna@low") -> dict[str, Any]:
    """Return a snapshot on `d` scoring `score` everywhere, stamped with `scorer`."""
    return {"run_date": d, "score_12m": score, "scoring_params": f"{scorer};t=0", "prompt_version": "pv",
            **{f"{led}_score": score for led in ("friction", "order", "information", "edge")}}


@pytest.mark.parametrize("days_after_target, variant", [
    (0, "4w"), (7, "4w"),            # up to a week late is on time
    (8, "4w-late"), (45, "4w-late"),  # then a plumbing check
    (46, None),                       # then nothing
])
def test_a_horizon_is_graded_on_time_late_or_not_at_all(monkeypatch: pytest.MonkeyPatch, days_after_target: int, variant: str | None) -> None:
    target = ORIGIN + dt.timedelta(days=28)
    monkeypatch.setattr(store, "first_snapshot_on_or_after",
                        lambda iso2, d: _snap(target + dt.timedelta(days=days_after_target), 40))
    got = forecast_grade.matured("PT", ORIGIN, "4w")
    assert (got or {}).get("variant") == variant


def test_the_twelve_week_horizon_targets_84_days() -> None:
    seen = []

    def first(iso2: str, d: dt.date) -> None:
        seen.append(d)
        return None
    import unittest.mock as m
    with m.patch.object(store, "first_snapshot_on_or_after", first):
        assert forecast_grade.matured("PT", ORIGIN, "12w") is None
    assert seen == [ORIGIN + dt.timedelta(days=84)]


def _noise(rows: list[list[int]]) -> dict[str, Any]:
    """Return the noise floor over repeat rows with these `score_12m` spreads."""
    import unittest.mock as m
    diag = [{"model": "gpt-6-luna", "variant": "v", "payload": {"score_12m": s, "ledgers": {}, "n": len(s)}}
            for s in rows]
    with m.patch.object(store, "read_diagnostics", lambda kind=None, **kw: diag):
        return forecast_noise.noise_floor("gpt-6-luna")


@pytest.mark.parametrize("spreads, measured, in_use", [
    ([[40, 40, 40]], 0, 1),          # a deterministic scorer still gets one point
    ([[40, 40], [41, 41]], 0, 1),
    ([[40, 43], [40, 42], [40, 44]], 3, 3),   # a measured floor above one is used as measured
    ([], None, 1),                   # nothing measured: the minimum
])
def test_the_noise_floor_is_the_measured_spread_but_never_under_one_point(spreads: list[list[int]], measured: float, in_use: float) -> None:
    got = _noise(spreads)
    assert got["floor_12m"] == measured
    assert got["floor_in_use"] == in_use


@pytest.mark.parametrize("change, floor, direction", [
    (0, 1, "flat"), (1, 1, "flat"), (-1, 1, "flat"), (2, 1, "up"), (-2, 1, "down"), (3, 3, "flat"),
])
def test_a_change_within_the_floor_is_flat(change: float, floor: float, direction: str) -> None:
    outlook = {"run_date": ORIGIN, "horizon_4w": {"direction": direction, "score_low": 35, "score_high": 45,
                                                    "p_band": {"low": 0.1, "elevated": 0.8, "high": 0.1}}}
    got = forecast_grade.evaluate_one(outlook, "4w", _snap(ORIGIN + dt.timedelta(days=28), 40 + change),
                                     _snap(ORIGIN, 40), noise={"floor_in_use": floor}, days_late=0)
    assert got["realized"]["change"] == change
    assert got["direction_hit"] is True


class Ledger:
    """`snapshot_diagnostic` and the snapshots, in memory, at the store boundary."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, snapshots: list[dict[str, Any]]) -> None:
        self.diag: list[dict[str, Any]] = []
        self.snapshots = snapshots
        monkeypatch.setattr(store, "first_snapshot_on_or_after",
                            lambda iso2, d: next((s for s in sorted(self.snapshots, key=lambda s: s["run_date"])
                                                  if s["run_date"] >= d), None))
        monkeypatch.setattr(store, "write_diagnostic", lambda **row: self.diag.append(row))
        monkeypatch.setattr(store, "read_diagnostics",
                            lambda kind=None, **kw: [d for d in self.diag if kind is None or d["kind"] == kind])


def _outlook(d: dt.date = ORIGIN) -> dict[str, Any]:
    """Return a flat 35-45 outlook made on `d`."""
    h = {"direction": "flat", "score_low": 35, "score_high": 45, "p_band": {"low": 0.1, "elevated": 0.8, "high": 0.1}}
    return {"country_iso2": "PT", "run_date": d, "horizon_4w": h, "horizon_12w": h, "outlook_model": "m"}


def test_a_forecast_across_a_scorer_switch_is_graded_as_instrument(monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = Ledger(monkeypatch, [_snap(ORIGIN, 40, "gpt-4o"), _snap(ORIGIN + dt.timedelta(days=28), 41),
                                  _snap(ORIGIN + dt.timedelta(days=84), 41)])
    monkeypatch.setattr(forecast_grade, "instrument_offset", lambda iso2, d: {"score_12m": 2})
    counts = forecast_grade._evaluate_rows([_outlook()], noise={"floor_in_use": 1}, arm=None)
    assert sorted(d["variant"] for d in ledger.diag) == ["12w-instrument", "4w-instrument"]
    assert counts["instrument"] == 2
    assert ledger.diag[0]["payload"]["instrument_offset"] == {"score_12m": 2}


def test_a_same_scorer_forecast_is_graded_on_the_bare_horizon(monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = Ledger(monkeypatch, [_snap(ORIGIN, 40), _snap(ORIGIN + dt.timedelta(days=30), 41),
                                  _snap(ORIGIN + dt.timedelta(days=100), 41)])
    forecast_grade._evaluate_rows([_outlook()], noise={"floor_in_use": 1}, arm=None)
    assert sorted(d["variant"] for d in ledger.diag) == ["12w-late", "4w"]


VARIANTS = ["4w", "12w", "4w-late", "12w-late", "4w-instrument", "12w-instrument", "armA|4w", "armA|12w-late"]


@pytest.fixture
def graded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[dict[str, Any]]:
    """One graded row per variant, served by `read_diagnostics`."""
    rows = [{"kind": forecast_grade.EVAL_KIND, "variant": v, "country_iso2": "PT", "run_date": ORIGIN,
             "payload": {"horizon": v.split("|")[-1].split("-")[0], "range_hit": True, "range_width": 10,
                         "direction_hit": True, "direction_hit_within_noise": True, "abs_error_to_midpoint": 1.0,
                         "signed_error": 1.0, "brier": 0.1, "log_loss": 0.2, "ledger_direction_hits": {},
                         "days_late": 0, "realized": {"score_12m": 40, "band": "elevated", "change": 0},
                         "forecast": {"direction": "flat"}, "confidence": 0.5, "driver_ledgers": [],
                         "origin_score_12m": 40, "tag": v}} for v in VARIANTS]
    monkeypatch.setattr(store, "read_diagnostics", lambda kind=None, **kw: [r for r in rows if kind in (None, r["kind"])])
    return rows


def test_only_on_time_same_instrument_grades_reach_the_memo(monkeypatch: pytest.MonkeyPatch, graded: list[dict[str, Any]]) -> None:
    seen = {}
    monkeypatch.setattr(forecast_report, "systematic_errors",
                        lambda rows: seen.setdefault("rows", rows) and {"countries_clustered": []} or {"countries_clustered": []})
    monkeypatch.setattr(forecast_report, "_memo_text", lambda errors, aggregates: "memo")
    monkeypatch.setattr(store, "read_latest_artifact", lambda **kw: None)
    monkeypatch.setattr(store, "write_artifacts", lambda *a, **kw: 1)
    forecast_report.write_lessons(ORIGIN)
    assert sorted(r["variant"] for r in seen["rows"]) == ["12w", "4w"]


def test_only_on_time_same_instrument_grades_reach_the_export(monkeypatch: pytest.MonkeyPatch, graded: list[dict[str, Any]], tmp_path: Path) -> None:
    monkeypatch.setattr(store, "read_outlook", lambda iso2, d: {"run_date": d, "manifest": {"payload": {}}})
    path = forecast_export.export(ORIGIN, out_dir=tmp_path)
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert sorted(x["horizon"] for x in lines) == ["12w", "4w"]
    assert len(lines) == 2


def test_the_production_variants_are_exactly_the_two_bare_horizons() -> None:
    assert forecast_grade.PRODUCTION_VARIANTS == ("4w", "12w")
    assert not any(v in forecast_grade.PRODUCTION_VARIANTS for v in VARIANTS if v not in ("4w", "12w"))


@pytest.mark.parametrize("stamp", ["prompt_version", "data_version"])
def test_a_forecast_across_a_prompt_or_data_change_is_graded_as_instrument(monkeypatch: pytest.MonkeyPatch,
                                                                          stamp: str) -> None:
    origin = {**_snap(ORIGIN, 40), stamp: "old"}
    ledger = Ledger(monkeypatch, [origin, _snap(ORIGIN + dt.timedelta(days=28), 41),
                                  _snap(ORIGIN + dt.timedelta(days=84), 41)])
    monkeypatch.setattr(forecast_grade, "instrument_offset", lambda iso2, d: None)
    forecast_grade._evaluate_rows([_outlook()], noise={"floor_in_use": 1}, arm=None)
    assert sorted(d["variant"] for d in ledger.diag) == ["12w-instrument", "4w-instrument"]
    assert ledger.diag[0]["payload"][f"origin_{stamp}"] == "old"


def _scoring(s12: int) -> dict[str, Any]:
    """Return a stored scoring with `s12` everywhere."""
    return {"questions": {"F1": {}}, "score_12m": s12, "score_3m": s12, "data_scores": {}, "indicators": {},
            "ledger_ints": {led: s12 for led in ("friction", "order", "information", "edge")},
            "prompt_version": "pv", "data_version": "dv"}


@pytest.fixture
def repeat_week(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """A stored week for PT scoring 40, re-merged at 42; returns the diagnostics written."""
    from backend.llm import combine, reconstruct, scorer
    written: list[dict[str, Any]] = []
    monkeypatch.setattr(store, "read_snapshot", lambda iso2, d: {"manifest": {"scoring": _scoring(40)}})
    monkeypatch.setattr(store, "read_recent_snapshots", lambda iso2, before=None, limit=None: [])
    monkeypatch.setattr(store, "write_diagnostic", lambda **row: written.append(row))
    monkeypatch.setattr(store, "read_diagnostics", lambda kind=None, **kw: [w for w in written if w["kind"] == kind])
    monkeypatch.setattr(reconstruct, "rebuild_payload", lambda iso2, d, snapshot=None: {
        "payload": "bytes", "source": "stored", "article_ids": ["a1"], "country_label": "the country", "mode": "masked"})
    monkeypatch.setattr(scorer, "score_country", lambda **kw: {"violations": [], "answer": {}})
    monkeypatch.setattr(combine, "run_scoring", lambda call: (call(0), {"answer": {}, "merge": {"rule": "x"}})[1])
    monkeypatch.setattr(combine, "combine", lambda **kw: _scoring(42))
    return written


def test_a_production_repeat_stores_the_week_and_one_more_merge_as_a_repeat_row(repeat_week: list[dict[str, Any]]) -> None:
    got = forecast_noise.seed_production_repeats(["PT"], ORIGIN)
    assert got == [{"iso2": "PT", "stored_12m": 40, "repeat_12m": 42, "spread_12m": 2}]
    row = repeat_week[0]
    assert (row["kind"], row["variant"]) == ("repeat", "production-repeat")
    assert row["payload"]["score_12m"] == [40, 42] and row["payload"]["ledgers"]["order"] == [40, 42]
    assert forecast_noise.noise_floor(row["model"])["floor_12m"] == 2


def test_a_production_repeat_refuses_a_rebuilt_payload(repeat_week: list[dict[str, Any]],
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.llm import reconstruct
    monkeypatch.setattr(reconstruct, "rebuild_payload", lambda iso2, d, snapshot=None: {
        "payload": "bytes", "source": "rebuilt"})
    with pytest.raises(ValueError, match="not the stored bytes"):
        forecast_noise.seed_production_repeats(["PT"], ORIGIN)
    assert repeat_week == []
