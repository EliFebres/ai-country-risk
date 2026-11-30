"""One country's census per run: what the registry promised against what reached the
model, stored in the manifest so the quality report can compare it with the country's
own recent runs. `evidence_coverage` is computed here, never asked of the model.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Any

from backend.util import indicators
from backend.util.hashing import content_hash
from backend.util.shapes import Article, Census, Economics, GateResult, PoolReport

__all__ = [
    "COVERAGE_WEIGHTS",
    "BODY_DEPTH",
    "build_census",
    "evidence_coverage",
    "payload_fingerprint",
    "format_census",
]


# How much of an article the model actually got. A headline is not the
# reporting, and coverage should not pretend otherwise.
BODY_DEPTH = {
    "full": 1.0,
    "clipped": 0.85,
    "digest-only": 0.5,
    "title-only": 0.1,
}

# Indicator resolution carries the most weight because it is the half of the
# payload that does not depend on a given week being newsworthy. Freshness is
# smallest because an annual series is *supposed* to be old.
COVERAGE_WEIGHTS = {
    "article_volume": 0.30,
    "body_depth": 0.20,
    "indicator_resolution": 0.35,
    "freshness": 0.15,
}

# A run whose per-ledger resolution falls this far below the country's own
# recent median is a source break rather than a quiet week.
ALARM_DROP = 0.5


def payload_fingerprint(
    economics: Economics | dict[str, Any], selected: Sequence[Article] | Sequence[dict[str, Any]]
) -> str:
    """Hash the evidence, so two runs can be compared for having read the same thing.

    Tells a score that moved because the country moved from one that moved because the model did.

    Args:
        economics: The economics block (resolved codes, periods and vintages are hashed).
        selected: The selected articles, in order (their URLs are hashed).

    Returns:
        The content hash.
    """
    parts: list[str] = []
    for ledger in indicators.LEDGERS:
        for ind in economics["ledgers"][ledger]["indicators"]:
            parts.append(f"{ind['code']}@{ind['period']}~{ind['as_of']}")
    parts.append("|")
    for a in selected:
        parts.append(a.get("publisher_link") or a.get("link") or "")
    return content_hash("\n".join(parts))


def evidence_coverage(
    economics: Economics | dict[str, Any],
    selected: Sequence[Article] | Sequence[dict[str, Any]],
    *,
    budget: int,
) -> dict[str, Any]:
    """Compute evidence coverage, 0 to 100, from article volume, body depth, resolution and freshness.

    Computed, never authored: a model asked to self-report it gave 80 for twenty articles and for six.

    Args:
        economics: The economics block.
        selected: The selected articles.
        budget: The article budget; 0 gives a volume of 0.

    Returns:
        `{"evidence_coverage", "components", "weights"}`, so the number can be argued with.
    """
    res = economics["resolution"]

    volume = min(len(selected) / budget, 1.0) if budget else 0.0

    if selected:
        depth = sum(
            BODY_DEPTH.get(a.get("body_status", "title-only"), 0.1) for a in selected
        ) / len(selected)
    else:
        depth = 0.0

    # Per ledger, so one empty ledger costs a quarter of this component however many the others resolved.
    per_ledger = []
    for ledger in indicators.LEDGERS:
        expected = res["expected_by_ledger"].get(ledger, 0)
        resolved = res["resolved_by_ledger"].get(ledger, 0)
        per_ledger.append((resolved / expected) if expected else 0.0)
    indicator_resolution = sum(per_ledger) / len(per_ledger) if per_ledger else 0.0

    resolved_all = [
        ind
        for ledger in indicators.LEDGERS
        for ind in economics["ledgers"][ledger]["indicators"]
    ]
    if resolved_all:
        fresh = sum(1 for i in resolved_all if not i["stale_for_its_cadence"])
        freshness = fresh / len(resolved_all)
    else:
        freshness = 0.0

    components = {
        "article_volume": round(volume, 4),
        "body_depth": round(depth, 4),
        "indicator_resolution": round(indicator_resolution, 4),
        "freshness": round(freshness, 4),
    }
    value = round(
        100 * sum(components[k] * w for k, w in COVERAGE_WEIGHTS.items())
    )
    return {
        "evidence_coverage": int(value),
        "components": components,
        "weights": dict(COVERAGE_WEIGHTS),
    }


def build_census(
    iso2: str,
    as_of: dt.date,
    *,
    economics: Economics | dict[str, Any],
    pool_report: PoolReport | dict[str, Any],
    gate: GateResult | dict[str, Any],
    digests: dict[str, int],
    versions: dict[str, Any],
    budget: int,
    schema_violations: int = 0,
) -> Census:
    """Assemble one country's census row for this run.

    Args:
        iso2: The country's ISO2 code.
        as_of: The run date.
        economics: The economics block.
        pool_report: The pool report, with the keys assemble adds after selection.
        gate: The selection.
        digests: Digest tallies (`generated`, `cached`, `truncated_retry`, `failed`).
        versions: Every version stamp; pipeline adds to it later.
        budget: The article budget.
        schema_violations: How many schema violations to record.

    Returns:
        The census; its key order reaches the stored manifest.
    """
    selected = gate["selected"]
    res = economics["resolution"]

    status_mix, quality_mix = _body_mix(selected)

    coverage = evidence_coverage(economics, selected, budget=budget)

    return {
        "country_iso2": iso2,
        "as_of": as_of,
        "payload_fingerprint": payload_fingerprint(economics, selected),
        "evidence_coverage": coverage["evidence_coverage"],
        "coverage_components": {
            "components": coverage["components"],
            "weights": coverage["weights"],
        },
        "indicators": {
            "expected_by_ledger": res["expected_by_ledger"],
            "resolved_by_ledger": res["resolved_by_ledger"],
            "empty_ledgers": res["empty_ledgers"],
            "by_source": res["by_source"],
            "dropped": res["dropped"],
            "as_of_schemes": res["as_of_schemes"],
            "series": res.get("series", []),
            "editions_behind": res.get("editions_behind", []),
        },
        "articles": {
            "fetched": pool_report.get("fetched", 0),
            "stale_republications": pool_report.get("stale_republications", 0),
            "after_dedupe": pool_report.get("after_dedupe", 0),
            "per_theme_fetched": pool_report.get("per_theme", {}),
            "passed_gate": gate["counts"]["eligible"],
            "selected": gate["counts"]["selected"],
            "budget": budget,
            "rejected_by_label": gate["counts"]["rejected_by_label"],
            # Every candidate's verdict, not just the rejections, so the gate's judgements can be sampled.
            "gate_labels": gate.get("gate_labels", []),
            "per_theme_selected": gate["per_theme"],
            "per_ledger_selected": gate["per_ledger"],
            "body_status": status_mix,
            "body_quality": quality_mix,
            "digests_generated": digests.get("generated", 0),
            "digests_cached": digests.get("cached", 0),
            "digests_clipped": status_mix.get("clipped", 0),
            "digests_truncated_retry": digests.get("truncated_retry", 0),
            "digests_failed": digests.get("failed", 0),
            "duplicate_slots": pool_report.get("duplicate_slots", 0),
            "query_name": pool_report.get("query_name"),
            # What selection did after the first cut: spillover sent, drops and refills, pool exhaustion.
            "selection": pool_report.get("selection", {}),
        },
        # Gazetteer hits in the masked text, regenerations and code replacements (reported, never failed).
        "mask": pool_report.get("mask", {}),
        "versions": {**versions, "schema_violations": schema_violations},
    }


def _body_mix(selected: Sequence[dict[str, Any]]) -> tuple[dict[str, int], dict[str, int]]:
    """Return the selected articles' body-status counts and their digests' body-quality counts."""
    status_mix: dict[str, int] = {}
    quality_mix: dict[str, int] = {}
    for a in selected:
        key = a.get("body_status", "title-only")
        status_mix[key] = status_mix.get(key, 0) + 1
        # `partial` and `not_article` are walls the digest caught; `unassessed` a body none vouched for.
        if (a.get("text") or "").strip():
            q = a.get("body_quality") or "unassessed"
            quality_mix[q] = quality_mix.get(q, 0) + 1
    return status_mix, quality_mix


def format_census(census: Census | dict[str, Any]) -> str:
    """Render the census as the lines a run logs.

    Args:
        census: A census from `build_census`.

    Returns:
        The lines, joined by newlines.
    """
    ind = census["indicators"]
    art = census["articles"]
    lines = [
        f"[census] {census['country_iso2']} {census['as_of']}  "
        f"coverage={census['evidence_coverage']}  "
        f"fingerprint={(census['payload_fingerprint'] or '')[:12]}",
        f"[census]   indicators resolved {ind['resolved_by_ledger']} "
        f"of {ind['expected_by_ledger']}  dates={ind['as_of_schemes']}",
        f"[census]   articles fetched={art['fetched']} deduped={art['after_dedupe']} "
        f"passed={art['passed_gate']} selected={art['selected']}/{art['budget']} "
        f"rejected={art['rejected_by_label']}",
        f"[census]   bodies {art['body_status']}  quality {art.get('body_quality', {})}  digests "
        f"{art['digests_generated']} new / {art['digests_cached']} cached / "
        f"{art['digests_truncated_retry']} truncated-retry",
        f"[census]   per-theme selected {art['per_theme_selected']}  "
        f"per-ledger {art['per_ledger_selected']}",
    ]
    if ind.get("series"):
        lines.append(
            "[census]   series period/fetched: "
            + ", ".join(f"{s['code']} {s['period']}/{s['fetched'] or 'unrecorded'}" for s in ind["series"])
        )
    for b in ind.get("editions_behind") or []:
        lines.append(f"[census]   EDITION BEHIND: {b['code']} holds {b['edition']}, the latest is {b['expected']}")
    if ind["dropped"]:
        lines.append(
            "[census]   dropped: "
            + ", ".join(f"{d['code']} ({d['reason']})" for d in ind["dropped"])
        )
    if ind["empty_ledgers"]:
        lines.append(
            f"[census]   LEDGER WITH NO INDICATORS: {', '.join(ind['empty_ledgers'])}"
        )
    return "\n".join(lines)
