"""The model benchmark, run before switching the scorer's or the gate's model: the scorer
(`scorer_bench`) and the gate (`gate_bench`) against `fixtures/baseline.json`, one report
under `reports/`, a projection over `--cap-usd` refused before any call, no database.

    python -m backend.main benchmark --model <id> [--effort <level>] [--gate-effort <level>]
                                     [--cap-usd 1.0] [--project-only]
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from backend.benchmark import gate_bench, scorer_bench
from backend.llm import client, models
from backend.util import db, usage

HERE = Path(__file__).resolve().parent
BASELINE = HERE / "fixtures" / "baseline.json"
REPORTS = HERE / "reports"
#: Calls per merge in the projection: 3 to 7, 5.3 for gpt-6-luna@low.
PROJECT_CALLS_PER_MERGE = 5


class DatabaseForbidden(RuntimeError):
    """Something inside the benchmark tried to open a database connection."""


@contextmanager
def no_database() -> Iterator[list[str]]:
    """Make every way of connecting raise, and production and diagnostic writes refuse.

    A caller deep inside may swallow the raise (a gate call that fails is logged
    and skipped), so the benchmark also refuses to report when any attempt was made.

    Yields:
        The list of connection attempts, empty if none.
    """
    import psycopg2

    attempts: list[str] = []

    def refuse(*args: Any, **kwargs: Any) -> None:
        """Record the attempt and raise, in place of a connect."""
        attempts.append("connect")
        raise DatabaseForbidden("the benchmark never opens a database connection")

    saved = db.connect, psycopg2.connect
    db.connect = psycopg2.connect = refuse
    try:
        with db.restricted("benchmark"):
            yield attempts
    finally:
        db.connect, psycopg2.connect = saved


def specs(model: str, effort: str | None, gate_effort: str | None) -> dict[str, client.ModelSpec]:
    """Return the production scorer and gate specs with the candidate's model and effort.

    Args:
        model: The candidate model id.
        effort: The scorer's reasoning effort, and the gate's unless ``gate_effort`` is given.
        gate_effort: The gate's reasoning effort, or None to use ``effort``.

    Returns:
        ``{"scorer": spec, "gate": spec}``.

    Raises:
        SystemExit: If an effort is not one of ``models.REASONING_EFFORTS``.
        KeyError: If the model has no price (from `usage.price_of`).
    """
    for e in (effort, gate_effort):
        if e is not None and e not in models.REASONING_EFFORTS:
            raise SystemExit(f"benchmark: unknown effort {e!r}; one of {', '.join(models.REASONING_EFFORTS)}")
    usage.price_of(model)                       # an unpriced model fails before anything else
    return {"scorer": replace(client.spec_for("scorer"), model=model, reasoning_effort=effort),
            "gate": replace(client.spec_for("gate"), model=model,
                            reasoning_effort=effort if gate_effort is None else gate_effort)}


def project(model: str, baseline: dict[str, Any]) -> float:
    """Print and return the projected cost of one benchmark.

    Args:
        model: The candidate model id, which sets the prices.
        baseline: The baseline file; its scorer tokens per call size the scorer half.

    Returns:
        The projected spend in USD, scorer and gate together.
    """
    by_country = baseline["scorer"]["tokens_per_call"]["mean_by_country"]
    n = len(scorer_bench.COUNTRIES)
    scorer = usage.project(
        "benchmark scorer", model=model, calls=n * scorer_bench.MERGES * PROJECT_CALLS_PER_MERGE,
        input_tokens_per_call=max(v["input"] for v in by_country.values()),
        output_tokens_per_call=max(v["output"] for v in by_country.values()))
    gate = usage.project("benchmark gate", model=model, calls=60,
                         input_tokens_per_call=gate_bench.EST_INPUT_TOKENS,
                         output_tokens_per_call=gate_bench.EST_OUTPUT_TOKENS)
    return scorer + gate


def _report_path(model: str, effort: str | None, gate_effort: str | None, today: dt.date) -> Path:
    """The next free ``reports/<model>_<effort>[_gate-<effort>]_<date>[-n].json``."""
    tag = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{model}_{effort or 'default'}"
                 + (f"_gate-{gate_effort}" if gate_effort is not None else "") + f"_{today.isoformat()}")
    path, n = REPORTS / f"{tag}.json", 2
    while path.exists():
        path, n = REPORTS / f"{tag}-{n}.json", n + 1
    return path


def summary_lines(report: dict[str, Any]) -> list[str]:
    """Return the report's summary as Markdown lines: a heading, a blank line, then one bullet per measure.

    Args:
        report: The benchmark report, as `run_benchmark` writes it.

    Returns:
        The lines, without newlines.
    """
    s, g = report["scorer"], report["gate"]
    sb, gb = s["baseline"], g["baseline"]

    def verdict(ok: bool) -> str:
        """PASS or FAIL."""
        return "PASS" if ok else "FAIL"

    return [
        f"# Benchmark: {report['scorer_spec']['model']} (scorer effort {report['scorer_spec']['reasoning_effort']}, "
        f"gate effort {report['gate_spec']['reasoning_effort']}), {report['date']}",
        "",
        f"- Scorer, worst score_12m SD over 5 merges: {s['worst_sd']} (baseline {sb['worst_sd']}, line 1.0) "
        f"{verdict(s['worst_sd_pass'])}",
        f"- Face validity (medians): {s['face_validity']['order']} {verdict(s['face_validity']['pass'])}",
        f"- Quote rule: {s['quote_rule']['quote_nulled']}/{s['quote_rule']['nonnull_raw_levels']} = "
        f"{s['quote_rule']['rate']} (baseline {sb['quote_rule']['rate']}, line 0.15) {verdict(s['quote_rule']['pass'])}",
        f"- Failed calls: {s['failed_calls']} of {s['calls']}; failed merges {s['failed_merges']}",
        f"- Questions agreeing with the reference (of 16): {s['questions_agreeing']}",
        f"- score_12m median minus reference median: {s['delta_12m']}",
        f"- Gate, all 60: agree {g['all']['agree']} (baseline {gb['all']['agree']}); 46 non-examples: agree "
        f"{g['not_examples']['agree']} (baseline {gb['not_examples']['agree']}), recall "
        f"{g['not_examples']['recall_relevant']} (baseline {gb['not_examples']['recall_relevant']:.3f}) "
        f"{verdict(g['no_worse_than_baseline'])}",
        f"- Cost: ${report['cost']['actual_usd']:.4f} (projected ${report['cost']['projected_usd']:.4f}; "
        f"scorer ${s['cost_usd']:.4f}, gate ${g['cost_usd']:.4f})",
        f"- Overall: {verdict(report['pass'])}",
    ]


def run_benchmark(model: str, effort: str | None = None, gate_effort: str | None = None,
                  cap_usd: float = 1.0, project_only: bool = False,
                  today: dt.date | None = None) -> Path | None:
    """Benchmark a candidate model, write its report and print the summary.

    Args:
        model: The candidate model id.
        effort: The scorer's reasoning effort, and the gate's unless ``gate_effort`` is given.
        gate_effort: The gate's reasoning effort.
        cap_usd: The spend cap, for the projection and the meter.
        project_only: Print the projection and stop before any call.
        today: The date stamped on the report and the gate's run date; today if None.

    Returns:
        The report's path, or None with ``project_only``.

    Raises:
        usage.BudgetExhausted: If the projection, or the metered spend, is over ``cap_usd``.
        DatabaseForbidden: If something tried to open a database connection.
    """
    today = today or dt.date.today()
    spec = specs(model, effort, gate_effort)
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    projected = project(model, baseline)
    if projected > cap_usd:
        raise usage.BudgetExhausted(f"benchmark: projected ${projected:.4f} is over the ${cap_usd:.2f} cap "
                                    f"(raise --cap-usd to run it)")
    if project_only:
        return None

    meter = usage.Meter()
    try:
        with no_database() as attempts:
            scorer = scorer_bench.run(spec["scorer"], meter, cap_usd, baseline["scorer"])
            gate = gate_bench.run(spec["gate"], meter, cap_usd, today, baseline["gate"])
    finally:
        print(meter.summary())
    if attempts:
        raise DatabaseForbidden(f"the benchmark tried to open a database connection {len(attempts)} time(s)")

    report = {
        "date": today.isoformat(), "scorer_spec": spec["scorer"].params(), "gate_spec": spec["gate"].params(),
        "scorer": scorer, "gate": gate,
        "cost": {"projected_usd": round(projected, 4), "actual_usd": round(meter.spend_usd, 4),
                 "calls": meter.calls, "input_tokens": meter.input_tokens, "output_tokens": meter.output_tokens,
                 "reasoning_tokens": meter.reasoning_tokens, "cached_input_tokens": meter.cached_input_tokens},
        "pass": scorer["pass"] and gate["no_worse_than_baseline"],
    }
    path = _report_path(model, effort, gate_effort, today)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    lines = summary_lines(report)
    path.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[2:]))
    print(f"[benchmark] report: {path}")
    return path
