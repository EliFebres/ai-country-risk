"""Replay stored weeks through another model, from the database alone (`replay`).

Each country's weeks run in date order, carrying the replay's own answers forward, so the series
is that model's own; results go only to `snapshot_diagnostic`, never to `risk_snapshot`.

    python -m backend.main replay --model gpt-6-luna --params none --countries US PT \
        --from 2026-11-07 --to 2026-11-09 [--cap-usd 1] [--role scorer|gate] [--project-only]
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import statistics as st
from collections.abc import Sequence
from typing import Any

from backend.util import env
env.load()

from backend.data_upsert import store
from backend.llm import combine, instrument, client, scorer, reconstruct
from backend.llm import gate as gate_mod
from backend.llm.scorer_payload import count_tokens
from backend.util import roster, db, usage
from backend.util.shapes import ScorerCall, ScoringResult

__all__ = ["run_replay", "KIND", "GATE_KIND", "LEGACY_PARAMS"]

logger = logging.getLogger(__name__)

KIND = "replay"
GATE_KIND = "replay-gate"
#: The only rows a replay may write: `snapshot_diagnostic` of these kinds
#: (`--kind replay` or `rescore` for the scorer, `replay-gate` for the gate).
DIAGNOSTIC_KINDS = (KIND, "rescore", GATE_KIND)
#: The `--params` value for the legacy request shape: temperature 0, seed 42, no effort.
LEGACY_PARAMS = "gpt4o"
CALLS_PER_MERGE = 4.2      # the vote rule's measured mean, for the cost projection
OUTPUT_TOKENS_PER_CALL = 1500


def spec_for(model: str, params: str) -> client.ModelSpec:
    """Return the request shape a `--params` value names.

    Args:
        model: The model id.
        params: A reasoning effort (`none`, `low`, ...) or `LEGACY_PARAMS`; it is also the
            rows' variant, so two efforts of one model sit side by side.

    Returns:
        The model spec.
    """
    if params == LEGACY_PARAMS:
        return client.ModelSpec(model)
    return client.ModelSpec(model, reasoning_effort=params)


def _run_dates(iso2: str, from_date: dt.date, to_date: dt.date) -> list[dt.date]:
    """The country's stored weeks in `[from_date, to_date]`, oldest first."""
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT run_date FROM risk_snapshot WHERE country_iso2 = %s AND run_date BETWEEN %s AND %s "
                        "ORDER BY run_date", (iso2, from_date, to_date))
            return [r[0] for r in cur.fetchall()]
    finally:
        conn.close()


def _own_history(iso2: str, spec: client.ModelSpec, variant: str, before: dt.date,
                 kind: str = KIND) -> list[dict[str, Any]]:
    """The replay's earlier weeks, newest first, in the shape carry-forward reads."""
    rows = store.read_diagnostics(kind=kind, variant=variant, country_iso2=iso2)
    own = [r for r in rows if r["model"] == spec.model and r["run_date"] < before and (r["payload"] or {}).get("scoring")]
    return [{"run_date": r["run_date"], "evidence_coverage": None, "manifest": {"scoring": r["payload"]["scoring"]}}
            for r in sorted(own, key=lambda r: r["run_date"], reverse=True)]


def _diff(stored: ScoringResult, now: ScoringResult) -> dict[str, Any]:
    """Stored scoring against the replay's: questions, ledgers, composites, flags."""
    sq, nq = stored.get("questions") or {}, now.get("questions") or {}
    questions = []
    for q in instrument.QUESTION_IDS:
        a, b = (sq.get(q) or {}), (nq.get(q) or {})
        if a.get("level") != b.get("level") or bool(a.get("carried")) != bool(b.get("carried")):
            questions.append({"question": q, "stored": a.get("level"), "stored_carried": bool(a.get("carried")),
                              "now": b.get("level"), "now_carried": bool(b.get("carried"))})
    deltas = [x["now"] - x["stored"] for x in questions if None not in (x["now"], x["stored"])]
    sl, nl = stored.get("ledger_ints") or {}, now.get("ledger_ints") or {}
    sf, nf = stored.get("condition_flags") or {}, now.get("condition_flags") or {}
    return {
        "score_12m": {"stored": stored.get("score_12m"), "now": now.get("score_12m"),
                      "delta": now.get("score_12m") - stored.get("score_12m")},
        "score_3m": {"stored": stored.get("score_3m"), "now": now.get("score_3m"),
                     "delta": now.get("score_3m") - stored.get("score_3m")},
        "ledgers": {led: {"stored": sl.get(led), "now": nl.get(led), "delta": nl.get(led) - sl.get(led)}
                    for led in ("friction", "order", "information", "edge") if led in sl and led in nl},
        "questions": questions, "questions_differing": len(questions),
        "level_mean_abs_delta": round(st.mean(abs(d) for d in deltas), 2) if deltas else 0.0,
        "null_where_stored_answered": sum(1 for x in questions if x["now"] is None and x["stored"] is not None),
        "answered_where_stored_null": sum(1 for x in questions if x["now"] is not None and x["stored"] is None),
        "flags_differing": sorted(k for k in set(sf) | set(nf) if sf.get(k) != nf.get(k)),
        # A week stored before the two readings existed has neither: its side reads None.
        "conflict": {"stored": _conflict_text(stored.get("conflict")), "now": _conflict_text(now.get("conflict")),
                "points": (now.get("conflict") or {}).get("points", 0)},
        "investability": {"stored": (stored.get("investability") or {}).get("status"),
                          "now": (now.get("investability") or {}).get("status")},
    }


def _conflict_text(conflict: dict[str, Any] | None) -> str | None:
    """A conflict reading in a few words (`major home +30`), or None when there is no reading."""
    if not conflict or conflict.get("scale") is None:
        return None
    if not conflict["scale"]:
        return "none"
    return f"{conflict.get('name')} {conflict.get('theatre')} +{conflict.get('points', 0)}"


def _print_week(iso2: str, d: dt.date, diff: dict[str, Any], source: str, prompt_mismatch: bool) -> None:
    """Print one replayed week's result: scores and ledgers stored -> now, the questions changed."""
    led = " ".join(f"{k[:3]} {v['stored']}->{v['now']} ({v['delta']:+d})" for k, v in diff["ledgers"].items())
    qs = ", ".join(f"{x['question']} {x['stored']}{'c' if x['stored_carried'] else ''}->{x['now']}{'c' if x['now_carried'] else ''}"
                   for x in diff["questions"])
    s12, s3 = diff["score_12m"], diff["score_3m"]
    print(f"[replay] {iso2} {d}: 12m {s12['stored']}->{s12['now']} ({s12['delta']:+d}) | 3m {s3['stored']}->{s3['now']} "
          f"({s3['delta']:+d}) | {led} | {diff['questions_differing']} q changed"
          + (f": {qs}" if qs else "")
          + f" | conflict {diff['conflict']['now'] or 'no reading'} | investability {diff['investability']['now'] or 'no reading'}"
          + f" | input {source}"
          + (" | PROMPT DIFFERS from the stored week's" if prompt_mismatch else ""))


def _print_series(iso2: str, rows: list[dict[str, Any]]) -> None:
    """Stored and replayed `score_12m` side by side, with week-to-week moves."""
    print(f"\n[replay] {iso2}: stored vs replayed series")
    print(f"  {'run_date':<12}{'stored':>8}{'move':>7}{'replay':>8}{'move':>7}{'delta':>7}")
    prev_s = prev_n = None
    for r in rows:
        s, n = r["stored_12m"], r["now_12m"]
        ms = f"{s - prev_s:+d}" if prev_s is not None else ""
        mn = f"{n - prev_n:+d}" if prev_n is not None else ""
        print(f"  {str(r['run_date']):<12}{s:>8}{ms:>7}{n:>8}{mn:>7}{n - s:>+7d}")
        prev_s, prev_n = s, n


def _replay_scorer(iso2: str, dates: Sequence[dt.date], spec: client.ModelSpec, variant: str,
                   meter: usage.Meter, cap_usd: float, project_only: bool,
                   kind: str = KIND) -> list[dict[str, Any]]:
    """Project the cost, then re-score each week and store it; return the series, stored vs now."""
    prepared = _prepare_scorer_weeks(iso2, dates)

    tokens = sum(count_tokens(scorer.sent_bytes(b["payload"]))["tokens"] for _, _, _, b in prepared)
    prompt_tokens = count_tokens(instrument.prompt_for(instrument.MASKED_COUNTRY_LABEL, "2026-01-01"))["tokens"]
    usage.project(f"replay {iso2} scorer {spec.tag()}", model=spec.model,
                  calls=int(len(prepared) * CALLS_PER_MERGE) or 1,
                  input_tokens_per_call=(tokens // max(len(prepared), 1)) + prompt_tokens,
                  output_tokens_per_call=OUTPUT_TOKENS_PER_CALL, cap_usd=cap_usd)
    if project_only:
        return []

    series = []
    for d, snapshot, stored, built in prepared:
        point = _replay_scorer_week(iso2, d, snapshot, stored, built, spec, variant, meter, cap_usd, kind)
        if point is not None:
            series.append(point)
    if series:
        _print_series(iso2, series)
    return series


def _prepare_scorer_weeks(iso2: str, dates: Sequence[dt.date]) -> list[tuple[dt.date, dict[str, Any],
                                                                              ScoringResult, dict[str, Any]]]:
    """Each week's snapshot, stored scoring and rebuilt input; weeks without either are skipped."""
    prepared = []
    for d in dates:
        snapshot = store.read_snapshot(iso2, d)
        stored = (snapshot.get("manifest") or {}).get("scoring") or {}
        if not stored.get("questions"):
            logger.warning(f"[replay] {iso2} {d}: skipped, an older instrument with no manifest.scoring")
            continue
        built = reconstruct.rebuild_payload(iso2, d, snapshot=snapshot)
        if not built.get("payload"):
            logger.warning(f"[replay] {iso2} {d}: skipped, the input could not be rebuilt: "
                           + "; ".join(c["detail"] for c in built["checks"] if not c["ok"]))
            continue
        failed = [c["check"] for c in built["checks"] if not c["ok"]]
        if failed:
            logger.warning(f"[replay] {iso2} {d}: rebuilt input fails {failed}; replaying it anyway, "
                           f"recorded as unverified")
        prepared.append((d, snapshot, stored, built))
    return prepared


def _replay_scorer_week(iso2: str, d: dt.date, snapshot: dict[str, Any], stored: ScoringResult,
                        built: dict[str, Any], spec: client.ModelSpec, variant: str, meter: usage.Meter,
                        cap_usd: float, kind: str) -> dict[str, Any] | None:
    """Re-score one week, store its row (or its failure), print it; None when it failed."""
    payload, ids = built["payload"], built["article_ids"]
    masked = built["mode"] == "masked"
    prompt_mismatch = snapshot.get("prompt_version") != instrument.PROMPT_VERSION
    calls: list[dict[str, Any]] = []
    started = dt.datetime.now(dt.timezone.utc)

    def call(i: int) -> ScorerCall:
        """One scorer call, recorded and metered; the vote rule decides how many."""
        got = scorer.score_country(
            iso2=iso2, payload=payload, article_ids=ids, spec=spec, meter=meter, run_date=d,
            country_label=built["country_label"], masked=masked,
        )
        calls.append({"i": i, "failed": got["failed"], "answer": got["answer"], "raw": got["raw"],
                      "violations": got["violations"], "counts": got["counts"], "meta": got["meta"]})
        meter.check(cap_usd)
        return got

    try:
        result = combine.run_scoring(call)
    except usage.BudgetExhausted:
        raise
    except Exception as exc:
        logger.error(f"[replay] {iso2} {d}: FAILED {str(exc)[:160]}")
        store.write_diagnostic(country_iso2=iso2, run_date=d, kind=kind, model=spec.model, variant=variant,
                               payload={"status": "failed", "error": str(exc)[:300], "calls": calls,
                                        "request": spec.params(), "source": built["source"]})
        return None
    data = {"data_scores": stored.get("data_scores") or {}, "indicators": stored.get("indicators") or {},
            "unscored": stored.get("unscored_indicators") or [],
            "n_by_ledger": stored.get("n_indicators_by_ledger") or {}}
    violations = [v for c in calls for v in c["violations"]]
    counts: dict[str, int] = {}
    for c in calls:
        for k, v in (c.get("counts") or {}).items():
            counts[k] = counts.get(k, 0) + v
    scoring = combine.combine(answer=result["answer"], data=data, article_ids=ids, run_date=d,
                              history=_own_history(iso2, spec, variant, d, kind),
                              validation={"violations": violations, "counts": counts})
    diff = _diff(stored, scoring)
    row = {
        "status": "ok", "request": spec.params(), "prompt_version": instrument.PROMPT_VERSION,
        "stored_prompt_version": snapshot.get("prompt_version"), "prompt_mismatch": prompt_mismatch,
        "source": built["source"], "input_sha256": built["sent_sha256"], "input_checks": built["checks"],
        "stored_model": snapshot.get("scoring_model"), "merge": result["merge"], "calls": calls,
        "scoring": scoring, "diff": diff,
        "seconds": round((dt.datetime.now(dt.timezone.utc) - started).total_seconds(), 1),
        "response_models": sorted({str(c["meta"].get("response_model")) for c in calls}),
    }
    row["request_stamp"] = spec.stamp()
    store.write_diagnostic(country_iso2=iso2, run_date=d, kind=kind, model=spec.model, variant=variant, payload=row)
    _print_week(iso2, d, diff, built["source"], prompt_mismatch)
    return {"run_date": d, "stored_12m": stored["score_12m"], "now_12m": scoring["score_12m"], "diff": diff}


def _replay_gate(iso2: str, dates: Sequence[dt.date], spec: client.ModelSpec, variant: str,
                 meter: usage.Meter, cap_usd: float, project_only: bool) -> list[dict[str, Any]]:
    """Project the cost, then re-classify each week's stored pool and store the label agreement."""
    name = roster.COUNTRY_NAME_BY_ISO2.get(iso2, iso2)
    out = []
    prepared = []
    for d in dates:
        snapshot = store.read_snapshot(iso2, d)
        census = (snapshot.get("manifest") or {}).get("census") or {}
        labels = (census.get("articles") or {}).get("gate_labels") or []
        if not labels:
            logger.warning(f"[replay] {iso2} {d}: skipped, no candidate pool in the census")
            continue
        # The latest stored version of each URL: approximate for a URL stored more than once.
        rows = store.read_articles(g.get("url") for g in labels)
        items = []
        for g in labels:
            a = rows.get(g.get("url")) or {}
            items.append({"publisher_link": g["url"], "title": a.get("title") or "", "source": a.get("publisher") or "",
                          "text": a.get("body") or "", "snippet": a.get("abstract") or "", "themes": g.get("themes") or [],
                          "page_published_at": a.get("page_published_at") or a.get("published_at")})
        prepared.append((d, snapshot, labels, items, (census.get("versions") or {}).get("gate_input_mode") or gate_mod.DEFAULT_INPUT_MODE))

    calls = sum(len(items) for _, _, _, items, _ in prepared)
    usage.project(f"replay {iso2} gate {spec.tag()}", model=spec.model, calls=calls or 1,
                  input_tokens_per_call=4200, output_tokens_per_call=130, cap_usd=cap_usd)
    if project_only:
        return []
    for d, snapshot, labels, items, input_mode in prepared:
        verdicts = gate_mod.classify(items, name, iso2, spec=spec, input_mode=input_mode, run_date=d,
                                      meter=meter, use_cache=False)
        meter.check(cap_usd)
        per_url = {}
        agree = {"label": 0, "test": 0, "ledger": 0}
        for g, it in zip(labels, items):
            v = verdicts.get(gate_mod.relevance_key(it, iso2, input_mode)) or {}
            per_url[g["url"]] = {"stored": {k: g.get(k) for k in ("label", "test", "ledger")},
                                 "now": {k: v.get(k) for k in ("label", "test", "ledger")}, "failed": not v}
            for k in agree:
                agree[k] += (g.get(k) or "") == (v.get(k) or "")
        row = {"status": "ok", "request": spec.params(), "stored_model": snapshot.get("gate_model"),
               "input_mode": input_mode, "candidates": len(labels), "failed_calls": sum(1 for p in per_url.values() if p["failed"]),
               "agreement": agree, "relevant_stored": sum(1 for g in labels if g.get("label") == "relevant"),
               "relevant_now": sum(1 for p in per_url.values() if p["now"]["label"] == "relevant"),
               "per_url": per_url}
        store.write_diagnostic(country_iso2=iso2, run_date=d, kind=GATE_KIND, model=spec.model, variant=variant, payload=row)
        print(f"[replay] {iso2} {d} gate: {len(labels)} candidates, label agreement {agree['label']}/{len(labels)}, "
              f"test {agree['test']}, ledger {agree['ledger']}; relevant {row['relevant_stored']} stored -> "
              f"{row['relevant_now']} now; {row['failed_calls']} failed")
        out.append(row)
    return out


def run_replay(*, model: str, params: str = "none", countries: Sequence[str], from_date: str, to_date: str,
               cap_usd: float = 1.0, role: str = "scorer", project_only: bool = False,
               kind: str = KIND) -> dict[str, Any]:
    """Replay every stored week of `countries` in `[from_date, to_date]` through `model`.

    Everything runs under `db.restricted`: a production table write raises, and so does
    a diagnostic of any kind but `DIAGNOSTIC_KINDS`.

    Args:
        model: The model id to replay through.
        params: A reasoning effort or `LEGACY_PARAMS`; also the rows' variant.
        countries: ISO2 codes, any case.
        from_date: The first week, ISO format.
        to_date: The last week, ISO format.
        cap_usd: The metered spend ceiling for the whole replay.
        role: `scorer` (the scorer's input, rebuilt or stored) or `gate` (the stored pool).
        project_only: Print the cost projection and call nothing.
        kind: The scorer rows' kind, `replay` or `rescore`.

    Returns:
        ``{"spec", "variant", "role", "per_country": {iso2: [...]}, "spend_usd"}``.

    Raises:
        ValueError: If a date is not ISO format or `from_date` is after `to_date`.
        usage.BudgetExhausted: If the spend reaches `cap_usd`.
    """
    with db.restricted("replay", diagnostics=DIAGNOSTIC_KINDS):
        return _replay(model=model, params=params, countries=countries, from_date=from_date, to_date=to_date,
                       cap_usd=cap_usd, role=role, project_only=project_only, kind=kind)


def _replay(*, model: str, params: str, countries: Sequence[str], from_date: str, to_date: str,
            cap_usd: float, role: str, project_only: bool, kind: str) -> dict[str, Any]:
    """`run_replay`'s body, inside the restriction."""
    spec = spec_for(model, params)
    if spec.reasons:
        # Replaying the production model keeps the production scorer's headroom for reasoning tokens.
        prod = client.spec_for("scorer")
        if prod.model == spec.model:
            spec = spec.with_effort(spec.reasoning_effort, budget=prod.reasoning_budget)
    usage.price_of(spec.model)
    first, last = dt.date.fromisoformat(from_date), dt.date.fromisoformat(to_date)
    if first > last:
        raise ValueError(f"--from must not be after --to, got --from {first} --to {last}")
    db.announce()
    logger.info(f"[replay] {role} through {spec.tag()} ({json.dumps(spec.params())}) for {list(countries)} "
                f"from {first} to {last}; results to snapshot_diagnostic "
                f"kind={kind if role == 'scorer' else GATE_KIND} variant={params}")
    meter = usage.Meter()
    out: dict[str, Any] = {"spec": spec.params(), "variant": params, "role": role, "per_country": {}}
    for iso2 in [c.upper() for c in countries]:
        dates = _run_dates(iso2, first, last)
        if not dates:
            logger.info(f"[replay] {iso2}: no stored weeks between {first} and {last}")
            continue
        if role == "scorer":
            out["per_country"][iso2] = _replay_scorer(iso2, dates, spec, params, meter, cap_usd, project_only, kind)
        else:
            out["per_country"][iso2] = _replay_gate(iso2, dates, spec, params, meter, cap_usd, project_only)
    out["spend_usd"] = round(meter.spend_usd, 4)
    print(meter.summary())
    return out
