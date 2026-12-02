"""
The outlook's own commands: outlooks for every stored week of the test set,
one prompt variant for one country-week, and the identifiability probe.

    python -m backend.llm.outlook.backfill backfill [--dry-run] [--limit N] [--no-arms]
    python -m backend.llm.outlook.backfill arm --variant memo+anchors --country PT
    python -m backend.llm.outlook.backfill probe --country PT [--date 2026-11-09]
"""

from __future__ import annotations

import argparse
import datetime as dt
import time
from collections.abc import Sequence
from typing import Any

from backend.data_upsert import store
from backend.llm import client
from backend.llm.forecast import grade as forecast_grade, noise as forecast_noise
from backend.llm.forecast import report as forecast_report
from backend.llm.outlook import instrument as outlook_instrument
from backend.llm.outlook.assemble import assemble_outlook_payload
from backend.llm.outlook.run import (
    OUTLOOK_MODEL, OUTLOOK_VARIANTS, OUTPUT_TOKENS_PER_CALL, PRODUCTION_VARIANT, _system_prompt, run, run_week,
)
from backend.util import roster, db, gazetteer, provenance, usage

__all__ = [
    "backfill", "probe",
]


#: The identifiability probe's model with its request parameters, from `models.MODELS`.
PROBE_SPEC = client.spec_for("probe")


# --- the backfill -----------------------------------------------------------


def _stored_pairs(countries: Sequence[str]) -> list[tuple[dt.date, str]]:
    """Every stored (run date, country) of `countries`, oldest first, then in the order given."""
    rows = store.read_roster_scores()
    pairs = sorted({(r["run_date"], r["country_iso2"]) for r in rows if r["country_iso2"] in countries})
    order = {c: i for i, c in enumerate(countries)}
    return sorted(pairs, key=lambda p: (p[0], order[p[1]]))


def _measure(pairs: list[tuple[dt.date, str]], dates: list[dt.date],
             dry_run: bool) -> list[tuple[dt.date, str, int]]:
    """Assemble a sample of the country-weeks and print each one's payload size."""
    # Every country-week when dry; otherwise one from each end of the record.
    sample = pairs if dry_run else sorted({pairs[0], *[p for p in pairs if p[0] == dates[-1]]})
    measured: list[tuple[dt.date, str, int]] = []
    for d, c in sample:
        try:
            a = assemble_outlook_payload(c, d)
            measured.append((d, c, a["payload_tokens"]))
            print(f"[measure] {c} {d}: {a['payload_tokens']} payload tokens, "
                  f"{len(a['open_item_ids'])} open items, calendar {a['manifest']['calendar']}, "
                  f"{len(a['manifest']['redactions'])} redacted strings")
        except gazetteer.MaskLeak as exc:
            print(f"[measure] {c} {d}: MASK LEAK {exc}")
    return measured


def _run_pairs(pairs: list[tuple[dt.date, str]], meter: usage.Meter, *, cap_usd: float,
               limit: int | None, arms: bool, force: bool) -> list[dict[str, Any]]:
    """Run each country-week's outlook week in order, one outcome line each; a failed week does not stop the rest."""
    outcomes: list[dict[str, Any]] = []
    done = 0
    for d, c in pairs:
        t0 = time.monotonic()
        try:
            week = run_week(c, d, meter=meter, arms=arms, force=force)
            res = week["outlook"]
            outcomes.append({"iso2": c, "run_date": d.isoformat(), "ok": res["failed"] is None,
                             "skipped": res["skipped"], "violations": len(res["violations"]),
                             "tokens": res["payload_tokens"], "usd": round(res["cost_usd"], 4),
                             "seconds": round(time.monotonic() - t0, 1)})
        except gazetteer.MaskLeak as exc:
            print(f"[backfill] {c} {d}: MASK LEAK, skipped: {exc}")
            outcomes.append({"iso2": c, "run_date": d.isoformat(), "ok": False, "error": str(exc)[:300]})
        except Exception as exc:  # one week's failure must not stop the record from building
            print(f"[backfill] {c} {d}: ERROR {exc}")
            outcomes.append({"iso2": c, "run_date": d.isoformat(), "ok": False, "error": str(exc)[:300]})
        meter.check(cap_usd)
        done += 1
        if limit and done >= limit:
            print(f"[backfill] stopping after {done} country-weeks (--limit)")
            break
    return outcomes


def backfill(
    countries: Sequence[str] | None = None, *,
    cap_usd: float = 8.0, dry_run: bool = False, limit: int | None = None,
    arms: bool = True, force: bool = False,
) -> dict[str, Any]:
    """Write outlooks for every stored week of the test set, oldest first, then grade and report.

    Nothing leaks from the future: each week is assembled from rows dated on or
    before it, and its watch list is run so carried items build up as they would have live.

    Args:
        countries: The iso2 codes to backfill; the test set when None.
        cap_usd: The spend cap: the projection refuses above it and the meter stops the run there.
        dry_run: Measure the payloads and project the cost; call nothing.
        limit: Stop after this many country-weeks.
        arms: Also run the diagnostic prompt variants.
        force: Rewrite weeks that already have an outlook.

    Returns:
        ``{"pairs": 0}`` with nothing stored; ``{"pairs", "measured", "projected_usd"}``
        when dry; else ``{"pairs", "outcomes", "spend_usd", "evaluated"}``.

    Raises:
        RuntimeError: If no sampled country-week could be assembled.
        usage.BudgetExhausted: If the projection or the metered spend exceeds `cap_usd`.
    """
    db.announce()
    countries = list(countries or roster.TEST_SET)
    loaded = forecast_noise.load_step5e_repeats()
    print(f"[backfill] repeat rows available for the noise floor: {loaded}")
    pairs = _stored_pairs(countries)
    if not pairs:
        print("[backfill] no stored snapshots for the test set; nothing to do")
        return {"pairs": 0}
    dates = sorted({d for d, _ in pairs})
    print(f"[backfill] {len(pairs)} country-weeks over {len(dates)} run dates: "
          f"{', '.join(d.isoformat() for d in dates)}")

    # Measure before projecting, so the cost is known before anything is paid for.
    measured = _measure(pairs, dates, dry_run)
    if not measured:
        raise RuntimeError("no country-week could be assembled")
    from backend.llm.scorer_payload import count_tokens
    prompt_tokens = int(count_tokens(_system_prompt(dates[-1], forecast_noise.noise_floor(), PRODUCTION_VARIANT))["tokens"]) + 50
    per_call = max(t for _, _, t in measured) + prompt_tokens
    calls = len(pairs) * (len(OUTLOOK_VARIANTS) if arms else 1)
    projected = usage.project("outlook backfill", model=OUTLOOK_MODEL, calls=calls,
                              input_tokens_per_call=per_call, output_tokens_per_call=OUTPUT_TOKENS_PER_CALL,
                              cap_usd=cap_usd)
    if dry_run:
        return {"pairs": len(pairs), "measured": measured, "projected_usd": projected}

    meter = usage.Meter()
    started = dt.datetime.now(dt.timezone.utc)
    outcomes = _run_pairs(pairs, meter, cap_usd=cap_usd, limit=limit, arms=arms, force=force)

    evaluated = forecast_grade.run(dates[-1])
    forecast_report.report()
    print(meter.summary())
    paid = [o for o in outcomes if o.get("ok") and not o.get("skipped")]
    if paid:
        print(f"[backfill] mean cost per outlook call ${sum(o['usd'] for o in paid) / len(paid):.4f} "
              f"over {len(paid)} paid production calls; projected ${projected:.4f} for {calls} calls")
    try:
        store.write_ledger(job_type="outlook-backfill", run_date=dates[-1], status="ok",
                           started_at=started, finished_at=dt.datetime.now(dt.timezone.utc),
                           git_sha=provenance.git_sha(), input_tokens=meter.input_tokens,
                           output_tokens=meter.output_tokens, spend_usd=round(meter.spend_usd, 6),
                           detail={"pairs": len(pairs), "outcomes": outcomes, "evaluated": evaluated,
                                   "projected_usd": round(projected, 4)})
    except Exception as exc:
        print(f"[backfill] ledger not recorded: {exc}")
    return {"pairs": len(pairs), "outcomes": outcomes, "spend_usd": meter.spend_usd, "evaluated": evaluated}


# --- the identifiability probe ---------------------------------------------


def _same_country(guess: str, name: str, iso2: str) -> bool:
    """Whether a probe's guess names the subject: its name, or a gazetteer name, alias or code."""
    g = guess.strip().lower()
    terms = {t.lower() for t, k in gazetteer.terms_for(iso2) if k in ("name", "alias", "code")}
    return g == name.lower() or g in terms or any(t in g for t in terms if len(t) > 3)


def probe(iso2: str, run_date: dt.date | None = None) -> dict[str, Any]:
    """Ask a model which country an assembled, masked outlook payload is about.

    The verdict is printed and returned, never stored: it measures the masking, not the country.

    Args:
        iso2: The country whose payload is probed.
        run_date: The week; the country's latest stored snapshot when None.

    Returns:
        ``{"iso2", "run_date", "verdict", ...}``: on success also the top guess, every
        guess, its reason, the payload tokens and the spend; on a failed call the error.

    Raises:
        LookupError: If the country has no snapshot on the week.
        gazetteer.MaskLeak: If a country term survives redaction.
    """
    run_date = run_date or max(r["run_date"] for r in store.read_snapshot_series(iso2))
    assembled = assemble_outlook_payload(iso2, run_date)
    meter = usage.Meter()
    result = client.structured_call(
        system=outlook_instrument.PROBE_PROMPT, user=assembled["serialized"], schema=outlook_instrument.PROBE_SCHEMA,
        spec=PROBE_SPEC, meter=meter, max_tokens=client.max_tokens_for("probe"),
    )
    if result["failed"]:
        print(f"[probe] {iso2} {run_date}: FAILED {result['failed']}")
        return {"iso2": iso2, "run_date": run_date.isoformat(), "verdict": "failed", "error": result["failed"]}
    parsed = result["parsed"] or {}
    name = roster.COUNTRY_NAME_BY_ISO2.get(iso2, iso2)
    guesses = sorted(parsed.get("guesses") or [], key=lambda g: -g.get("probability", 0))
    top = guesses[0] if guesses else None
    correct = bool(top) and _same_country(top["country"], name, iso2)
    verdict = ("not enough to tell" if not parsed.get("enough_to_tell") or not top
               else "identified" if correct and top["probability"] >= 0.5
               else "wrong" if not correct else "identified (under 0.5)")
    reason = (top or {}).get("reason", "")
    print(f"[probe] {iso2} {run_date}: {verdict}; top guess {top and top['country']} "
          f"p={top and top['probability']}; reason: {reason[:160]}; ${meter.spend_usd:.4f}")
    return {"iso2": iso2, "run_date": run_date.isoformat(), "verdict": verdict, "top": top,
            "guesses": guesses, "reason": reason, "payload_tokens": assembled["payload_tokens"],
            "spend_usd": round(meter.spend_usd, 4)}


# --- entry point ------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> None:
    """Parse the command line and run `backfill`, one `arm` or the `probe`.

    Args:
        argv: The arguments after the module name; `sys.argv[1:]` when None.
    """
    from backend.util import env, log

    log.configure()
    env.load()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backfill", help="outlooks for every stored week of the test set, oldest first")
    b.add_argument("--dry-run", action="store_true", help="assemble and project the cost; call nothing")
    b.add_argument("--limit", type=int, default=None, help="stop after N country-weeks")
    b.add_argument("--no-arms", action="store_true", help="skip the diagnostic prompt variants")
    b.add_argument("--force", action="store_true", help="rewrite weeks that already have an outlook")
    b.add_argument("--cap", type=float, default=8.0, help="spend cap in USD")
    b.add_argument("--countries", default="", help="comma-separated iso2 list, default the test set")
    a = sub.add_parser("arm", help="run one prompt variant for one country-week into snapshot_diagnostic")
    a.add_argument("--variant", required=True, choices=sorted(OUTLOOK_VARIANTS))
    a.add_argument("--country", required=True)
    a.add_argument("--date", default="")
    p = sub.add_parser("probe", help="the identifiability probe on an assembled outlook payload")
    p.add_argument("--country", required=True)
    p.add_argument("--date", default="")
    args = ap.parse_args(argv)

    if args.cmd == "backfill":
        countries = [c.strip().upper() for c in args.countries.split(",") if c.strip()] or None
        backfill(countries, cap_usd=args.cap, dry_run=args.dry_run, limit=args.limit,
                 arms=not args.no_arms, force=args.force)
    elif args.cmd == "arm":
        db.announce()
        when = dt.date.fromisoformat(args.date) if args.date else max(
            r["run_date"] for r in store.read_snapshot_series(args.country.upper()))
        run(args.country.upper(), when, variant=args.variant)
    elif args.cmd == "probe":
        db.announce()
        probe(args.country.upper(), dt.date.fromisoformat(args.date) if args.date else None)


if __name__ == "__main__":
    main()
