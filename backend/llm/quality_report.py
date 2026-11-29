"""
The weekly quality report: state, then what changed.

Runs at the end of every `etl` and standalone as `main.py report`. It reads the
record rather than the run, so it works on a week that finished hours ago and
cannot be fooled by a variable the run happened to be holding.

**State and flags are separate, and that is the whole design.**

State is what each country looks like: the article funnel, the pass rate, the
per-ledger counts, the body mix, indicators resolved, coverage. Taiwan's zeros
appear in every single report, because state that is always the same is still
information and somebody reading the table should see the gap.

Flags are what *changed*, measured against that country's own recent median
rather than an absolute floor. Taiwan resolving zero raises nothing, because
Taiwan always resolved zero. Taiwan resolving zero after resolving five would.
An absolute threshold cannot tell those apart, and an alarm that fires every
week stops being read — which is the failure this is built against, so the
flags print last, in a block that is hard to skip.

The one exception is a schema violation, which is flagged whenever it happens,
history or not: it is a defect in the answer a score was made from, and a first
run can have one. Otherwise the first run has no history and reports state only.
"""

from __future__ import annotations

import argparse
import datetime as dt
from statistics import median
from typing import Any, Dict, List, Optional, Sequence

from backend.data_upsert import store
from backend.util import indicators as indicators_mod, roster as roster_mod, db, provenance

__all__ = ["collect", "flags_for", "run_report"]


# How far a measure may fall against a country's own baseline before it is a
# break rather than a quiet week.
LEDGER_DROP = 1 / 3          # indicators resolved in any one ledger
POOL_DROP = 1 / 2            # candidates after dedupe
PASS_RATE_DROP = 1 / 2       # share of the pool clearing the gate

# How many prior runs make the baseline.
BASELINE_RUNS = 4


def _manifest_state(manifest: Dict[str, Any]) -> Dict[str, Any]:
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


def collect(run_date: dt.date) -> List[Dict[str, Any]]:
    """State for every country scored on `run_date`, with its own baseline."""
    rows: List[Dict[str, Any]] = []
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
        })
    return rows


def _instrument(iso2: str, snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """What scored a row: the params stamp, the prompt, and the models the API
    said it answered as (from the `scorer-calls` diagnostic, where kept)."""
    calls = store.read_diagnostics(kind="scorer-calls", country_iso2=iso2, run_date=snapshot.get("run_date"))
    answered = sorted({(c.get("meta") or {}).get("response_model")
                       for row in calls for c in ((row.get("payload") or {}).get("calls") or [])
                       if (c.get("meta") or {}).get("response_model")})
    return {"scoring_params": snapshot.get("scoring_params"), "prompt_version": snapshot.get("prompt_version"),
            "response_models": answered}


def _baseline(history: Sequence[Dict[str, Any]], path: str, ledger: str = "") -> Optional[float]:
    """Median of a measure across a country's recent runs, or None."""
    values = []
    for h in history:
        v = h.get(path)
        if ledger:
            v = (v or {}).get(ledger)
        if v is not None:
            values.append(v)
    return median(values) if values else None


def flags_for(row: Dict[str, Any], consecutive_failures: int = 0) -> List[str]:
    """What changed for one country. Empty on a first run."""
    out: List[str] = []
    iso2 = row["iso2"]

    if consecutive_failures >= 2:
        out.append(f"{iso2}: failed {consecutive_failures} runs in a row")

    if not row["scored"]:
        return out

    # The one absolute flag. A schema violation is a defect in the answer the
    # score was made from, not a change against history, so it fires on a first
    # run too: HK's week one printed "NO FLAGS" with ten articles unscored.
    state = row["state"]
    violations = state.get("schema_violations") or 0
    if violations > 0:
        out.append(f"{iso2}: {violations} schema violation(s) in the scorer's answer")

    # An instrument change between weeks is a step in the series that is not
    # the country's. gpt-6-luna has no dated snapshot, so the model the API
    # says it answered as is the only sign of a change under the same id.
    now_i, prev_i = row.get("instrument") or {}, row.get("previous_instrument") or {}
    if prev_i:
        if now_i.get("scoring_params") != prev_i.get("scoring_params"):
            out.append(f"{iso2}: scorer changed: {prev_i.get('scoring_params')} -> {now_i.get('scoring_params')}")
        if now_i.get("prompt_version") != prev_i.get("prompt_version"):
            out.append(f"{iso2}: prompt_version changed: {str(prev_i.get('prompt_version'))[:12]} -> "
                       f"{str(now_i.get('prompt_version'))[:12]}")
        if (now_i.get("response_models") and prev_i.get("response_models")
                and now_i["response_models"] != prev_i["response_models"]):
            out.append(f"{iso2}: the API answered as {now_i['response_models']}, last week "
                       f"{prev_i['response_models']}")

    history = row["history"]
    if not history:
        return out   # first run: nothing else to compare against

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


def _format(rows: Sequence[Dict[str, Any]], run_date: dt.date) -> List[str]:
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


def run_report(run_date: Optional[dt.date] = None) -> Dict[str, Any]:
    """Print the report, record it, and return it.

    Returns:
        ``{"run_date", "rows", "flags"}``.
    """
    db.announce()
    print(completeness_line(dt.datetime.now(dt.timezone.utc).date()))
    run_date = run_date or store_latest_run_date()
    if run_date is None:
        print("[report] no scored runs to report on")
        return {"run_date": None, "rows": [], "flags": []}

    rows = collect(run_date)
    scored = [r for r in rows if r["scored"]]
    all_flags: List[str] = []
    for row in rows:
        all_flags.extend(flags_for(row))

    for line in _format(rows, run_date):
        print(line)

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
        # The walls the digest caught, per country, so a run says how many
        # bodies were a paywall or a registration form rather than the article.
        caught = {
            r["iso2"]: {q: n for q, n in (r["state"]["body_quality"] or {}).items()
                        if q in ("partial", "not_article")}
            for r in scored
        }
        caught = {k: v for k, v in caught.items() if v}
        total = sum(sum(v.values()) for v in caught.values())
        print(f"[report] walls caught by the digest: {total}"
              + (f" — {caught}" if caught else ""))

    # Flags last, and hard to skip. An alarm nobody reads is the failure mode
    # this whole report is built against.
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

    try:
        store.write_ledger(
            job_type="report", run_date=run_date, status="ok",
            git_sha=provenance.git_sha(),
            detail={"countries_scored": len(scored), "flags": all_flags},
        )
    except Exception as exc:
        print(f"[report] could not record the report: {exc}")

    return {"run_date": run_date, "rows": rows, "flags": all_flags}


def completeness_line(today: dt.date) -> str:
    """The report's first line: days since the last week every country was scored.

    First because it is the one number that says whether the rest of the report
    describes the product or a partial run of it.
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


def store_latest_run_date() -> Optional[dt.date]:
    """The most recent run that produced scores."""
    from backend.data_upsert import feeds

    return feeds.read_latest_snapshot_date()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", default="", help="run date, default the latest scored")
    args = ap.parse_args()
    run_report(dt.date.fromisoformat(args.date) if args.date else None)


if __name__ == "__main__":
    main()
