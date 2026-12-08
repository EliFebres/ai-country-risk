"""The weekly quality report (`report`, and the end of every `etl`): state, then what changed.

State is every country's funnel, printed every week; flags compare each country with its own
recent median, except a schema violation, flagged always. It reads the record, not the run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
from collections.abc import Sequence
from statistics import median
from typing import Any

from backend.data_fetching import curated_loader
from backend.data_upsert import store
from backend.util import indicators as indicators_mod, roster as roster_mod, db, provenance

__all__ = ["collect", "flags_for", "run_report"]

logger = logging.getLogger(__name__)


# How far a measure may fall against a country's own baseline before it is a break, not a quiet week.
LEDGER_DROP = 1 / 3          # indicators resolved in any one ledger
POOL_DROP = 1 / 2            # candidates after dedupe
PASS_RATE_DROP = 1 / 2       # share of the pool clearing the gate

# How many prior runs make the baseline.
BASELINE_RUNS = 4


def _manifest_state(manifest: dict[str, Any]) -> dict[str, Any]:
    """Pull the comparable measures out of one run's manifest."""
    census = (manifest or {}).get("census") or {}
    articles = census.get("articles") or {}
    indicators = census.get("indicators") or {}
    deduped = articles.get("after_dedupe", 0) or 0
    passed = articles.get("passed_gate", 0) or 0
    return {
        "fetched": articles.get("fetched", 0) or 0,
        "after_dedupe": deduped,
        "passed_gate": passed,
        "pass_rate": (passed / deduped) if deduped else 0.0,
        "selected": articles.get("selected", 0) or 0,
        "budget": articles.get("budget", 20) or 20,
        "per_ledger_selected": articles.get("per_ledger_selected") or {},
        "body_status": articles.get("body_status") or {},
        "body_quality": articles.get("body_quality") or {},
        "digests_failed": articles.get("digests_failed", 0) or 0,
        "digests_truncated_retry": articles.get("digests_truncated_retry", 0) or 0,
        "resolved_by_ledger": indicators.get("resolved_by_ledger") or {},
        "expected_by_ledger": indicators.get("expected_by_ledger") or {},
        "empty_ledgers": indicators.get("empty_ledgers") or [],
        "schema_violations": (census.get("versions") or {}).get("schema_violations", 0),
    }


def collect(run_date: dt.date) -> list[dict[str, Any]]:
    """Return the state of every roster country on `run_date`, with its own baseline.

    Args:
        run_date: The week reported on.

    Returns:
        One row per roster country: `scored`, `state`, `coverage`, the prior
        `BASELINE_RUNS` weeks' states as `history`, and this and last week's instrument.
    """
    rows: list[dict[str, Any]] = []
    for entry in roster_mod.COUNTRY_ROSTER:
        iso2 = entry["iso2"]
        snapshot = store.read_snapshot(iso2, run_date)
        if not snapshot:
            rows.append({"iso2": iso2, "name": entry["name"], "scored": False,
                         "state": None, "history": [], "coverage": None})
            continue

        recent = store.read_recent_snapshots(iso2, before=run_date, limit=BASELINE_RUNS)
        history = [_manifest_state(h["manifest"]) for h in recent]
        previous = recent[0] if recent else None
        rows.append({
            "iso2": iso2,
            "name": entry["name"],
            "scored": True,
            "state": _manifest_state(snapshot.get("manifest") or {}),
            "coverage": snapshot.get("evidence_coverage"),
            "coverage_components": snapshot.get("coverage_components"),
            "history": history,
            "instrument": _instrument(iso2, snapshot),
            "previous_instrument": _instrument(iso2, previous) if previous else None,
            "readings": _readings(snapshot),
            "previous_readings": _readings(previous) if previous else None,
        })
    return rows


def _readings(snapshot: dict[str, Any]) -> dict[str, Any]:
    """A row's conflict points, its conflict in words, and whether it carries the investability badge."""
    conflict = (((snapshot.get("manifest") or {}).get("scoring")) or {}).get("conflict") or {}
    return {"conflict_points": conflict.get("points", 0) or 0,
            "conflict": f"{conflict.get('name')} {conflict.get('theatre')}" if conflict.get("points") else "none",
            "badge": bool(snapshot.get("restricted_badge"))}


def _instrument(iso2: str, snapshot: dict[str, Any]) -> dict[str, Any]:
    """What scored a row: the params stamp, the prompt, and the models the API
    said it answered as (from the `scorer-calls` diagnostic, where kept)."""
    calls = store.read_diagnostics(kind="scorer-calls", country_iso2=iso2, run_date=snapshot.get("run_date"))
    answered = sorted({(c.get("meta") or {}).get("response_model")
                       for row in calls for c in ((row.get("payload") or {}).get("calls") or [])
                       if (c.get("meta") or {}).get("response_model")})
    return {"scoring_params": snapshot.get("scoring_params"), "prompt_version": snapshot.get("prompt_version"),
            "data_version": snapshot.get("data_version"), "response_models": answered}


def _baseline(history: Sequence[dict[str, Any]], path: str, ledger: str = "") -> float | None:
    """Median of a measure across a country's recent runs, or None."""
    values = []
    for h in history:
        v = h.get(path)
        if ledger:
            v = (v or {}).get(ledger)
        if v is not None:
            values.append(v)
    return median(values) if values else None


def flags_for(row: dict[str, Any], consecutive_failures: int = 0) -> list[str]:
    """Return what changed for one country, one printed line per flag.

    Args:
        row: The country's row from `collect`.
        consecutive_failures: How many runs in a row the country failed; 2 or more is a flag.

    Returns:
        The flags: a schema violation and an instrument change always, the drops against
        the country's own baseline only when it has history.
    """
    out: list[str] = []
    iso2 = row["iso2"]

    if consecutive_failures >= 2:
        out.append(f"{iso2}: failed {consecutive_failures} runs in a row")

    if not row["scored"]:
        return out

    # The one absolute flag: a defect in the answer is not a change, so it fires on a first run too.
    state = row["state"]
    violations = state.get("schema_violations") or 0
    if violations > 0:
        out.append(f"{iso2}: {violations} schema violation(s) in the scorer's answer")

    out += _instrument_flags(iso2, row)
    out += _reading_flags(iso2, row)

    history = row["history"]
    if not history:
        return out   # first run: nothing else to compare against

    out += _history_flags(iso2, state, history)
    return out


def _instrument_flags(iso2: str, row: dict[str, Any]) -> list[str]:
    """A change of scorer, prompt, data half or answering model since last week: a step that is not the country's."""
    out: list[str] = []
    # The model the API says it answered as is the only sign of a model moving under the same id.
    now_i, prev_i = row.get("instrument") or {}, row.get("previous_instrument") or {}
    if prev_i:
        if now_i.get("scoring_params") != prev_i.get("scoring_params"):
            out.append(f"{iso2}: scorer changed: {prev_i.get('scoring_params')} -> {now_i.get('scoring_params')}")
        if now_i.get("prompt_version") != prev_i.get("prompt_version"):
            out.append(f"{iso2}: prompt_version changed: {str(prev_i.get('prompt_version'))[:12]} -> "
                       f"{str(now_i.get('prompt_version'))[:12]}")
        if now_i.get("data_version") != prev_i.get("data_version"):
            out.append(f"{iso2}: data_version changed: {str(prev_i.get('data_version'))[:12]} -> "
                       f"{str(now_i.get('data_version'))[:12]}")
        if (now_i.get("response_models") and prev_i.get("response_models")
                and now_i["response_models"] != prev_i["response_models"]):
            out.append(f"{iso2}: the API answered as {now_i['response_models']}, last week "
                       f"{prev_i['response_models']}")
    return out


def _reading_flags(iso2: str, row: dict[str, Any]) -> list[str]:
    """A change in the conflict points or the investability badge since last week: both come from the news alone."""
    out: list[str] = []
    now, prev = row.get("readings") or {}, row.get("previous_readings")
    if not now or prev is None:
        return out
    if now["conflict_points"] != prev["conflict_points"]:
        out.append(f"{iso2}: conflict points {prev['conflict_points']} -> {now['conflict_points']} "
                   f"({prev['conflict']} -> {now['conflict']})")
    if now["badge"] != prev["badge"]:
        out.append(f"{iso2}: UNINVESTABLE badge {'appeared' if now['badge'] else 'disappeared'}")
    return out


def _history_flags(iso2: str, state: dict[str, Any], history: Sequence[dict[str, Any]]) -> list[str]:
    """Drops against the country's own recent median: a ledger's indicators, the pool, the pass rate."""
    out: list[str] = []
    for ledger in indicators_mod.LEDGERS:
        base = _baseline(history, "resolved_by_ledger", ledger)
        now = (state["resolved_by_ledger"] or {}).get(ledger, 0)
        if base is None or base <= 0:
            continue    # always been zero here; that is state, not change
        if now == 0:
            out.append(
                f"{iso2}: ledger '{ledger}' resolved nothing, against a recent "
                f"median of {base:g}"
            )
        elif now < base * (1 - LEDGER_DROP):
            out.append(
                f"{iso2}: ledger '{ledger}' resolved {now} indicators, against a "
                f"recent median of {base:g}"
            )

    base_pool = _baseline(history, "after_dedupe")
    if base_pool and state["after_dedupe"] < base_pool * POOL_DROP:
        out.append(
            f"{iso2}: pool fell to {state['after_dedupe']} from a recent median "
            f"of {base_pool:g}"
        )

    base_rate = _baseline(history, "pass_rate")
    if base_rate and state["pass_rate"] < base_rate * PASS_RATE_DROP:
        out.append(
            f"{iso2}: gate pass rate fell to {state['pass_rate']:.0%} from a "
            f"recent median of {base_rate:.0%}"
        )

    return out


def _format(rows: Sequence[dict[str, Any]], run_date: dt.date) -> list[str]:
    """The report's title and state table, one line per country."""
    lines = [
        "",
        f"=== Weekly quality report — {run_date} ===",
        "",
        f"{'':<4} {'pool':>5} {'pass':>5} {'sel':>7} {'ind':>7} {'cov':>4}  "
        f"{'bodies':<28} ledgers with no articles",
    ]
    for row in rows:
        if not row["scored"]:
            lines.append(f"{row['iso2']:<4} {'—':>5} {'—':>5} {'not scored':>7}")
            continue
        s = row["state"]
        resolved = sum((s["resolved_by_ledger"] or {}).values())
        expected = sum((s["expected_by_ledger"] or {}).values())
        no_articles = [
            led for led in indicators_mod.LEDGERS
            if not (s["per_ledger_selected"] or {}).get(led)
        ]
        bodies = ", ".join(f"{k}:{v}" for k, v in sorted(s["body_status"].items()))
        lines.append(
            f"{row['iso2']:<4} {s['after_dedupe']:>5} {s['pass_rate']:>4.0%} "
            f"{s['selected']:>3}/{s['budget']:<3} {resolved:>3}/{expected:<3} "
            f"{row['coverage'] or 0:>4}  {bodies:<28} "
            f"{', '.join(no_articles) or '—'}"
        )
    return lines


def run_report(run_date: dt.date | None = None) -> dict[str, Any]:
    """Print the report, record it in `run_ledger`, and return it.

    The printed lines are the command's output and, inside `etl`, the end of the run log.

    Args:
        run_date: The week reported on, default the latest scored.

    Returns:
        ``{"run_date", "rows", "flags"}``.
    """
    db.announce()
    today = dt.datetime.now(dt.timezone.utc).date()
    print(completeness_line(today))
    for line in curated_loader.edition_warnings(today):
        print(line)
    run_date = run_date or store_latest_run_date()
    if run_date is None:
        print("[report] no scored runs to report on")
        return {"run_date": None, "rows": [], "flags": []}

    rows = collect(run_date)
    scored = [r for r in rows if r["scored"]]
    all_flags: list[str] = []
    for row in rows:
        all_flags.extend(flags_for(row))

    for line in _format(rows, run_date):
        print(line)

    _print_totals(rows, scored)
    _print_flags(all_flags, scored)

    try:
        store.write_ledger(
            job_type="report", run_date=run_date, status="ok",
            git_sha=provenance.git_sha(),
            detail={"countries_scored": len(scored), "flags": all_flags},
        )
    except Exception as exc:
        logger.warning(f"[report] could not record the report: {exc}")

    return {"run_date": run_date, "rows": rows, "flags": all_flags}


def _print_totals(rows: Sequence[dict[str, Any]], scored: Sequence[dict[str, Any]]) -> None:
    """Print the totals under the table: countries scored, coverage, defects, walls caught."""
    print("")
    print(f"[report] {len(scored)}/{len(rows)} countries scored")
    if scored:
        covs = [r["coverage"] or 0 for r in scored]
        print(f"[report] coverage: min {min(covs)}, median "
              f"{median(covs):g}, max {max(covs)}")
        violations = sum(r["state"]["schema_violations"] or 0 for r in scored)
        failures = sum(r["state"]["digests_failed"] for r in scored)
        retries = sum(r["state"]["digests_truncated_retry"] for r in scored)
        print(f"[report] schema violations {violations} | digest failures "
              f"{failures} | truncated retries {retries}")
        # Per country, how many bodies were a paywall or a registration form rather than the article.
        caught = {
            r["iso2"]: {q: n for q, n in (r["state"]["body_quality"] or {}).items()
                        if q in ("partial", "not_article")}
            for r in scored
        }
        caught = {k: v for k, v in caught.items() if v}
        total = sum(sum(v.values()) for v in caught.values())
        print(f"[report] walls caught by the digest: {total}"
              + (f" — {caught}" if caught else ""))


def _print_flags(all_flags: Sequence[str], scored: Sequence[dict[str, Any]]) -> None:
    """Print the flags block, or NO FLAGS; last and hard to skip, since an unread alarm is the failure."""
    print("")
    if all_flags:
        print("!" * 72)
        print(f"!! {len(all_flags)} FLAG(S) — a defect in an answer, or a change "
              f"against a country's own history")
        print("!" * 72)
        for flag in all_flags:
            print(f"!! {flag}")
        print("!" * 72)
    else:
        first_run = all(not r["history"] for r in scored)
        print("=" * 72)
        print("== NO FLAGS" + (" — first run for every country, so state only, "
                               "nothing to compare against" if first_run else ""))
        print("=" * 72)


def completeness_line(today: dt.date) -> str:
    """Return the report's first line: days since the last week every country was scored.

    First because it says whether the rest describes the product or a partial run of it.

    Args:
        today: The date counted from.

    Returns:
        The line, or one saying no complete week exists or the record was unreadable.
    """
    from backend.data_upsert import feeds

    roster = [c["iso2"] for c in roster_mod.COUNTRY_ROSTER]
    try:
        last = feeds.read_last_complete_week(roster)
    except Exception as exc:  # noqa: BLE001
        return f"[report] last complete week: unreadable ({exc})"
    if last is None:
        return f"[report] last complete week: none yet (no date with all {len(roster)} scored)"
    days = (today - last).days
    return (f"[report] {days} day{'s' if days != 1 else ''} since the last complete week "
            f"({last}, {len(roster)}/{len(roster)} scored)")


def store_latest_run_date() -> dt.date | None:
    """Return the date of the most recent run that produced scores.

    Returns:
        The latest `risk_snapshot` run date, or None if nothing is scored.
    """
    from backend.data_upsert import feeds

    return feeds.read_latest_snapshot_date()


def main() -> None:
    """The module's own command line: `--date` picks the week."""
    from backend.util import env, log

    log.configure()
    env.load()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", default="", help="run date, default the latest scored")
    args = ap.parse_args()
    run_report(dt.date.fromisoformat(args.date) if args.date else None)


if __name__ == "__main__":
    main()
