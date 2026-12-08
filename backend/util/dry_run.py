"""`etl --dry-run`: the whole weekly run against a local stand-in seeded from production, one report per country.

Production is read once, through read-only connections, to seed the stand-in (`util.shadow`); the week then
runs inside `db.shadow(...)`, so every write lands in the stand-in. The World Bank panels are rebuilt in a
temporary copy. The reports go to `backend/data/reports/dry-run/<date>/`, one JSON per country and a summary.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import pathlib
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from backend.data_fetching import curated_loader, panel_reader, panel_writer, panels
from backend.llm import combine, data_score, scorer_payload
from backend.util import db, indicators, paths, roster as roster_mod, shadow

logger = logging.getLogger(__name__)

__all__ = ["REPORT_DIR", "run"]

#: Where the reports go, one folder per run date.
REPORT_DIR = paths.DATA_DIR / "reports" / "dry-run"


@contextmanager
def _panel_root(root: pathlib.Path) -> Iterator[None]:
    """Point the run's panel stage and the panel reader at `root` for the block."""
    from backend.util import pipeline

    saved = pipeline.PROCESSED_DATA, panel_reader.DATA_DIR
    pipeline.PROCESSED_DATA = panel_reader.DATA_DIR = root
    try:
        yield
    finally:
        pipeline.PROCESSED_DATA, panel_reader.DATA_DIR = saved


def _seed(today: dt.date) -> tuple[Any, dict[str, int], dict[str, Any]]:
    """Build the stand-in and copy production into it through one read-only connection.

    Returns:
        The DuckDB connection, rows copied per table, and production's schema drift.
    """
    import duckdb

    from backend.data_upsert import schema

    con = duckdb.connect()
    shadow.create_tables(con)
    with db.read_only():
        source = db.connect()
        try:
            with source.cursor() as cur:
                drift = schema.drift(cur)
            counts = shadow.seed(con, source, today=today)
        finally:
            source.rollback()
            source.close()
    return con, counts, drift


def _data_before(iso2: str, today: dt.date) -> dict[str, Any]:
    """The data half as the instrument before this step read it: the panel on disk, annual inflation."""
    try:
        panel = panel_reader.panel_values(iso2, lookback=10)
    except FileNotFoundError:
        panel = {}
    econ = scorer_payload.build_economics_block(panel, curated_loader.load_for_country(iso2), today=today)
    ds = data_score.ledger_data_scores(econ["ledgers"])
    code = indicators.INFLATION_SOURCE_RULE["code"]
    infl = next((i for led in econ["ledgers"].values() for i in led["indicators"] if i["code"] == code), None)
    return {"data_scores": ds["data_scores"],
            "inflation": None if infl is None else {k: infl[k] for k in ("value", "period", "source")}}


def _rows(con: Any, sql: str, params: list[Any]) -> list[dict[str, Any]]:
    """Run a read on the stand-in and return dict rows, JSON decoded."""
    res = con.execute(sql, params)
    cols = [d[0] for d in res.description]
    out = []
    for r in res.fetchall():
        row = dict(zip(cols, r))
        for k, v in row.items():
            if isinstance(v, str) and v[:1] in "{[":
                try:
                    row[k] = json.loads(v)
                except ValueError:
                    pass
        out.append(row)
    return out


def _report(con: Any, iso2: str, run_date: dt.date, before: dict[str, Any],
            panel_reason: str | None, root: pathlib.Path) -> dict[str, Any]:
    """One country's report, read from the stand-in after the week ran."""
    snap = _rows(con, "SELECT * FROM risk_snapshot WHERE country_iso2 = ? AND run_date = ?", [iso2, run_date])
    ledger = _rows(con, "SELECT status, spend_usd, error FROM run_ledger WHERE job_type = 'etl' AND "
                        "country_iso2 = ? AND run_date = ? ORDER BY started_at", [iso2, run_date])
    out: dict[str, Any] = {"iso2": iso2, "run_date": run_date.isoformat(),
                           "etl": ledger[-1] if ledger else None,
                           "panel": {"rebuild_reason": panel_reason,
                                     "fetched_after": str(panel_writer.read_fetched(root, iso2))},
                           "before": before}
    if not snap:
        out["scored"] = False
        return out
    s = snap[0]
    m = s["manifest"]
    scoring, census = m["scoring"], m["census"]
    code = indicators.INFLATION_SOURCE_RULE["code"]
    infl = next((i for i in m.get("indicators", []) if i["code"] == code), None)
    try:
        data_only = combine.composite_12m({k: {"score": v} for k, v in (scoring.get("data_scores") or {}).items()})
    except ValueError:
        data_only = {}
    watch = _rows(con, "SELECT shown_rank, kind, question, due_date, importance, title FROM watch_item "
                       "WHERE country_iso2 = ? AND shown_rank IS NOT NULL ORDER BY shown_rank", [iso2])
    outlook = _rows(con, "SELECT horizon_4w, horizon_12w FROM country_outlook WHERE country_iso2 = ? AND run_date = ?",
                    [iso2, run_date])
    out.update({
        "scored": True,
        "score_12m": s["score_12m"], "score_3m": s["score_3m"],
        # What the conflict added, the composite before it, and the badge the news put beside the score.
        "conflict": scoring.get("conflict"), "investability": scoring.get("investability"),
        "restricted_badge": s.get("restricted_badge"),
        "data_only_12m": data_only.get("score_12m"),
        "ledgers": {k: {"score": v.get("score"), "data": v.get("data"), "news": v.get("news")}
                    for k, v in (scoring.get("ledgers") or {}).items()},
        "data_half": {"before": before["data_scores"], "after": scoring.get("data_scores")},
        "inflation": {"before": before["inflation"],
                      "after": None if infl is None else {
                          "value": (scoring.get("indicators") or {}).get(code, {}).get("value"),
                          "period": infl["period"], "source": infl.get("source")}},
        "indicators_resolved": sum((census["indicators"]["resolved_by_ledger"] or {}).values()),
        "series": census["indicators"].get("series"),
        "editions_behind": census["indicators"].get("editions_behind"),
        "articles_selected": census["articles"]["selected"],
        "mask": {k: v for k, v in (census.get("mask") or {}).items() if k != "terms"},
        "schema_violations": (census.get("versions") or {}).get("schema_violations"),
        "stamps": {k: s.get(k) for k in ("prompt_version", "data_version", "scoring_params", "git_sha")},
        "watch_top5": [{k: (str(v) if k == "due_date" and v is not None else v) for k, v in w.items()}
                       for w in watch],
        "outlook": outlook[0] if outlook else None,
    })
    return out


def run(only: list[str] | None = None, out_dir: pathlib.Path | None = None) -> pathlib.Path:
    """Run the week as `etl` would, against a stand-in, and write one report per country.

    Args:
        only: ISO-2 codes to run, or None for the whole roster.
        out_dir: Where to write; None for `REPORT_DIR/<date>`.

    Returns:
        The folder the reports were written to.
    """
    from backend.util import pipeline

    today = dt.datetime.now(dt.timezone.utc).date()
    codes = [c["iso2"] for c in roster_mod.COUNTRY_ROSTER if not only or c["iso2"] in {x.upper() for x in only}]
    logger.info(f"[dry-run] seeding a local stand-in from production (read-only) for {codes}")
    con, counts, drift = _seed(today)
    logger.info(f"[dry-run] rows copied: {counts}")
    if drift:
        logger.info(f"[dry-run] production's schema differs from schema.py (bootstrap would reconcile): {drift}")

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dry-run-panels-"))
    root = tmp / "wb_panel_wide"
    if paths.PANEL_DIR.exists():
        shutil.copytree(paths.PANEL_DIR, root)
    try:
        before = {iso2: _data_before(iso2, today) for iso2 in codes}
        reasons = {iso2: panels.rebuild_reason(root, iso2, today) for iso2 in codes}
        with db.shadow(con), _panel_root(root):
            pipeline.run_etl(only=only)
            run_dates = [r[0] for r in con.execute("SELECT DISTINCT run_date FROM risk_snapshot WHERE run_date >= ?",
                                                   [today]).fetchall()]
        run_date = max(run_dates) if run_dates else today
        folder = out_dir or REPORT_DIR / run_date.isoformat()
        folder.mkdir(parents=True, exist_ok=True)
        reports = {iso2: _report(con, iso2, run_date, before[iso2], reasons[iso2], root) for iso2 in codes}
        spend = con.execute("SELECT sum(spend_usd) FROM run_ledger WHERE job_type = 'run' AND run_date = ? "
                            "AND status <> 'running'", [run_date]).fetchone()[0]
        summary = {"run_date": run_date.isoformat(), "countries": codes, "seeded_rows": counts,
                   "production_schema_drift": drift, "edition_warnings": curated_loader.edition_warnings(run_date),
                   "spend_usd": spend, "scored": sum(r.get("scored", False) for r in reports.values())}
        for iso2, rep in reports.items():
            (folder / f"{iso2}.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
        (folder / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        con.close()
    logger.info(f"[dry-run] reports in {folder}")
    return folder
