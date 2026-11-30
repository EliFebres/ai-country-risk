"""Prove every guard can fail: break it, run the suite, expect a failure.

Each mutation breaks one guard in a copy of the git-tracked tree; one the suite does not catch is a missing test.

    python backend/testing/mutate.py            # every mutation
    python backend/testing/mutate.py -k quote   # those whose guard matches
"""

# The working tree is never written: the tracked files (never `backend/.env` or anything untracked) are
# copied once to a temporary directory, each mutation is applied there, the suite runs with `-x`, and the
# file is restored before the next. The report is printed and written to the system temp folder; the
# recorded results are in docs/testing.md.

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# (guard, file, old, new). Raw strings where the source holds a backslash.
MUTATIONS = [
    # --- the validator ---------------------------------------------------
    ("quote: at least 4 words", "backend/llm/validate.py",
     "if len(qw) < QUOTE_MIN_WORDS:", "if len(qw) < 1:"),
    ("quote: a substring of a cited article", "backend/llm/validate.py",
     "        if q in nt:\n            return True", "        if True:\n            return True"),
    ("quote: normalisation straightens quotes and dashes", "backend/llm/validate.py",
     '.translate(_CURLY).lower()', '.lower()'),
    ("quote: the check runs on every level", "backend/llm/validate.py",
     "if level is not None and texts is not None:", "if False:"),
    ("title-only evidence nulls the level", "backend/llm/validate.py",
     "if level is not None and evidence and all(aid in headline_only for aid in evidence):", "if False:"),
    ("evidence must be ids that were sent", "backend/llm/validate.py",
     "if text in known and text not in evidence:", "if isinstance(text, str) and text not in evidence:"),
    ("a level with no evidence is null", "backend/llm/validate.py",
     "if level is not None and not evidence:", "if False:"),
    # (The ten-character check beside it is implied by the pattern; removing
    # it alone is an equivalent mutant and is not listed.)
    ("event date: strict ISO, the schema's pattern", "backend/llm/validate.py",
     "if not isinstance(raw, str) or len(raw.strip()) != 10 or not _EVENT_DATE_RE.fullmatch(raw.strip()):",
     "if not isinstance(raw, str) or len(raw.strip()) != 10:"),
    ("event date: written in its article", "backend/llm/validate.py",
     'elif texts is not None and not date_in_text(when, texts.get(aid, "")):', "elif False:"),
    ("event date: within the 90-day horizon", "backend/llm/validate.py",
     "elif when > run_date + horizon:", "elif when > run_date + horizon + horizon:"),
    ("event date: after the run date", "backend/llm/validate.py",
     "elif when <= run_date:", "elif when < run_date:"),
    ("event: not a routine deadline", "backend/llm/validate.py",
     'elif is_routine_deadline(str(ev.get("event") or "")):', "elif False:"),
    ("outlook: due date inside the horizon", "backend/llm/outlook/validate.py",
     "if due is not None and not (run_date < due <= horizon_end):", "if False:"),

    # --- the scoring rule --------------------------------------------------
    ("Rule A: a null takes the ledger's data score", "backend/llm/combine.py",
     "            elif fill is not None:\n                items[qid] = fill", "            elif False:\n                pass"),
    ("edge never enters the composite", "backend/llm/combine.py",
     'weights = {k: v for k, v in S["composite_weights"].items() if v > 0}',
     'weights = {k: v if v > 0 else 0.2 for k, v in S["composite_weights"].items()}'),
    ("score_3m: events capped at +/-9", "backend/llm/combine.py",
     '"delta": int(_clamp(total, -S["event_cap"], S["event_cap"])),', '"delta": int(total),'),

    # --- the vote ----------------------------------------------------------
    ("vote: a final tie takes the upper middle", "backend/llm/combine.py",
     "                level = answered[len(answered) // 2]", "                level = answered[(len(answered) - 1) // 2]"),
    ("vote: a tie extends the vote", "backend/llm/combine.py",
     "            else:\n                tied.append(qid)", "            else:\n                level = leaders[0]"),
    ("vote: three answers are needed", "backend/llm/combine.py",
     "        if len(answered) >= need:", "        if len(answered) >= 1:"),
    ("vote: an event needs a majority of calls", "backend/llm/combine.py",
     "if len(callers[key]) * 2 > k:", "if len(callers[key]) * 2 >= k:"),
    ("vote: a flag needs a majority", "backend/llm/combine.py",
     "flags[name] = c[True] > c[False]", "flags[name] = c[True] >= c[False]"),

    # --- the data half ---------------------------------------------------------
    ("risk_scale: clamped at both ends", "backend/llm/data_score.py",
     '"score": round(max(0.0, min(100.0, raw)), 2),', '"score": round(raw, 2),'),
    ("unscored series never score", "backend/llm/data_score.py",
     'if not spec or not spec.get("scored") or entry.get("value") is None:',
     'if not spec or entry.get("value") is None or not spec.get("risk_scale"):'),
    ("the 5-year age limit", "backend/llm/scorer_payload.py",
     "if max_age and isinstance(latest_year, int) and today.year - latest_year > max_age:", "if False:"),
    ("as_of: never after the run date", "backend/llm/scorer_payload.py",
     "    if as_of > today:", "    if False:"),
    ("as_of: capped at first seen", "backend/util/vintage.py",
     "if seen is not None and seen < estimate:", "if False:"),
    ("inflation: the IMF month only when strictly after the annual year", "backend/llm/scorer_payload.py",
     'if annual is not None and not month_end > vintage.period_end(annual["period"], "A"):',
     'if annual is not None and not month_end >= vintage.period_end(annual["period"], "A"):'),
    ("inflation: a month not over is not scored", "backend/llm/scorer_payload.py",
     "    if month_end > today:\n        return None", "    if False:\n        return None"),
    ("inflation: the newest IMF month is taken", "backend/llm/scorer_payload.py",
     'row = max(monthly, key=lambda r: vintage.period_end(r["as_of"], "M"))', "row = monthly[0]"),
    ("inflation: the economics block reads the IMF rows", "backend/llm/scorer_payload.py",
     'if code == indicators.INFLATION_SOURCE_RULE["code"] and recent:',
     'if code == indicators.INFLATION_SOURCE_RULE["code"] and recent and False:'),
    ("inflation: the stored history keeps its annual vintage", "backend/data_fetching/panels.py",
     'dated = ind.get("annual") or ind', "dated = ind"),
    ("the outlook steps a monthly period in months", "backend/llm/outlook/blocks.py",
     "return (y1 - y0) * 12 + (m1 - m0)", "return y1 - y0"),
    ("data_version: a stamped field", "backend/data_upsert/schema.py",
     '    "prompt_version",\n    "data_version",', '    "prompt_version",'),
    ("the quality report flags a data_version change", "backend/llm/quality_report.py",
     'if now_i.get("data_version") != prev_i.get("data_version"):', "if False:"),
    ("editions: a stored edition behind the latest warns", "backend/data_fetching/curated_loader.py",
     'if stored is None or stored < ed["expected"]:', "if stored is None:"),
    ("editions: the next edition warns from its due date", "backend/data_fetching/curated_loader.py",
     "elif due is not None and today >= due:", "elif due is not None and today > due:"),
    ("editions: the census names a series behind", "backend/llm/scorer_payload.py",
     'and entry["period"] + edition["period_offset"] < edition["expected"]:', "and False:"),
    ("editions: the quality report prints the warnings", "backend/llm/quality_report.py",
     "    for line in curated_loader.edition_warnings(today):\n        print(line)",
     "    for line in []:\n        print(line)"),
    ("dry run: inside the stand-in every connection is the stand-in", "backend/util/db.py",
     "    if stand_in is not None:", "    if False:"),
    ("dry run: production is read through a read-only session", "backend/util/dry_run.py",
     "    with db.read_only():\n        source = db.connect()", "    if True:\n        source = db.connect()"),
    ("repeat: only a week's stored bytes are re-merged", "backend/llm/forecast/noise.py",
     'if not built.get("payload") or built["source"] != "stored":', 'if not built.get("payload"):'),
    ("PISA: each domain is read from its own column", "backend/data_fetching/curated_build.py",
     'maths = float(frame.iloc[i, PISA_COLUMNS["mathematics"]])', "maths = float(frame.iloc[i, 1])"),
    ("panels: one fetched over 90 days ago is rebuilt", "backend/data_fetching/panels.py",
     "if age > PANEL_MAX_AGE_DAYS:", "if age > PANEL_MAX_AGE_DAYS * 100:"),
    ("panels: one with no recorded fetch date is rebuilt", "backend/data_fetching/panels.py",
     'if fetched is None:\n        return "no recorded fetch date"', 'if False:\n        return "no recorded fetch date"'),
    ("panels: a rebuild records its fetch date", "backend/data_fetching/panel_writer.py",
     '"fetched_at": (fetched or dt.datetime.now(dt.timezone.utc).date()).isoformat(),',
     '"fetched_at": "2000-01-01",'),

    # --- the gate and selection -------------------------------------------------
    ("gate label: an exclusion beats any test", "backend/llm/gate.py",
     'if verdict.get("exclusion") == "none" and verdict.get("test") not in (None, "none"):',
     'if verdict.get("test") not in (None, "none"):'),
    ("T5: at most two selected", "backend/llm/selection.py",
     "if t5 >= t5_cap and not", "if t5 >= t5_cap + 10 and not"),
    ("wall: under 500 characters is a headline", "backend/llm/digest.py",
     "return bool(body) and len(body) < WALL_MIN_CHARS", "return False"),
    ("thin pool: under 15 fetches page two", "backend/llm/assemble.py",
     'if settled["selection"]["selected"] < THIN_POOL_MIN:', "if False:"),
    ("story check: every id answered", "backend/llm/stories.py",
     "    if missing or unknown:", "    if unknown:"),
    ("story check: three rounds at most", "backend/llm/settle.py",
     "            if pass_no > story_rounds:", "            if pass_no > story_rounds + 5:"),

    # --- masking -------------------------------------------------------------
    ("assert_clean raises on a leak", "backend/util/gazetteer.py",
     "    if leaks:\n        shown", "    if False:\n        shown"),
    ("gazetteer: currency symbols", "backend/util/gazetteer.py",
     'out += [(t, "symbol") for t in g.get("symbols", [])]', "pass"),
    ("gazetteer: demonyms", "backend/util/gazetteer.py",
     'out += [(t, "demonym") for t in g.get("demonyms", [])]', "pass"),
    ("gazetteer: cities", "backend/util/gazetteer.py",
     'out += [(t, "city") for t in g.get("cities", [])]', "pass"),
    ("gazetteer: other countries' names", "backend/util/gazetteer.py",
     'out += [(t, "other_country") for t in og.get("names", []) + og.get("aliases", [])]', "pass"),
    ("gazetteer: a money letter needs a digit", "backend/util/gazetteer.py",
     r'tail = r"(?=\s?\d)" if term in _NEEDS_DIGIT else ""', 'tail = ""'),
    ("gazetteer: the dollar phrases are exempt", "backend/util/gazetteer.py",
     'def _strip_exempt(text: str, iso2: str) -> str:\n', 'def _strip_exempt(text: str, iso2: str) -> str:\n    return text\n'),
    ("masking: a leak left after regeneration is redacted", "backend/llm/masking.py",
     '            if hits:\n                mask["replaced_by_code"]', '            if False:\n                mask["replaced_by_code"]'),
    ("masked payload: no publisher", "backend/llm/scorer_payload.py",
     '            **({} if masked and not masked_publishers else {"publisher": a.get("source")}),\n            "published"',
     '            **{"publisher": a.get("source")},\n            "published"'),
    ("published watch title: no bracket", "backend/llm/watch.py",
     'filled = _SPACE.sub(" ", filled.replace("[", "").replace("]", "")).strip()', "filled = filled"),

    ("masking: another country's article opens with its relation", "backend/llm/prompts/masked_digest.txt",
     " If the article is mainly about a country other than the one it was retrieved for,", ""),

    # --- the caches ------------------------------------------------------------
    ("gate cache key: the model", "backend/llm/gate.py",
     r'f"{RELEVANCE_PROMPT_VERSION}\n{EXPOSURE_CARDS_VERSION}\n{model}\n{input_mode}"',
     r'f"{RELEVANCE_PROMPT_VERSION}\n{EXPOSURE_CARDS_VERSION}\n{input_mode}"'),
    ("gate cache key: the input mode", "backend/llm/gate.py",
     r'f"{RELEVANCE_PROMPT_VERSION}\n{EXPOSURE_CARDS_VERSION}\n{model}\n{input_mode}"',
     r'f"{RELEVANCE_PROMPT_VERSION}\n{EXPOSURE_CARDS_VERSION}\n{model}"'),
    ("digest cache key: the model", "backend/llm/digest.py",
     r'return content_hash(f"{DIGEST_PROMPT_VERSION}\n{spec.tag()}")', 'return content_hash(DIGEST_PROMPT_VERSION)'),
    ("masked digest cache key: the model", "backend/llm/masking.py",
     r'return content_hash(f"{MASKED_DIGEST_PROMPT_VERSION}\n{spec.tag()}")', 'return content_hash(MASKED_DIGEST_PROMPT_VERSION)'),
    ("rewrite cache key: the model", "backend/llm/masking.py",
     r'return content_hash(f"{REWRITE_PROMPT_VERSION}\n{spec.tag()}")', 'return content_hash(REWRITE_PROMPT_VERSION)'),
    ("artifact lookup: masked and named never cross", "backend/data_upsert/store.py",
     "(kind, version, mode, country_iso2, wanted),", '(kind, version, "named", country_iso2, wanted),'),

    # --- stamps and safety -------------------------------------------------------
    ("a stamp refuses a different value", "backend/data_upsert/store.py",
     "if new is not None and new != existing:", "if False:"),
    ("an empty stamp does not erase a stored one", "backend/data_upsert/store.py",
     'f"{c} = COALESCE({table}.{c}, EXCLUDED.{c})" if c in stamped else', 'f"{c} = EXCLUDED.{c}" if c in stamped else'),
    ("schema drift refuses bootstrap", "backend/data_upsert/schema.py",
     "            if drifted:", "            if False:"),
    ("db: an empty DATABASE_URL fails before connecting", "backend/util/db.py",
     "    if not url:\n        raise DatabaseNotConfigured(", "    if False:\n        raise DatabaseNotConfigured("),
    ("db: restricted refuses an unlisted diagnostic kind", "backend/util/db.py",
     "    if r is not None and kind not in r.diagnostics:", "    if False:"),
    ("the same-day guard", "backend/util/pipeline.py",
     'if store.read_snapshot(c["iso2"], run_as_of):', "if False:"),
    ("db: restricted refuses production writes", "backend/util/db.py",
     "    if r is not None:\n        raise WriteRefused(", "    if False:\n        raise WriteRefused("),
    ("db: replay runs restricted", "backend/llm/replay.py",
     '    with db.restricted("replay", diagnostics=DIAGNOSTIC_KINDS):\n        return _replay(',
     '    if True:\n        return _replay('),
    ("readonly-role: the proof fails on an allowed write", "backend/data_upsert/readonly_role.py",
     "                        passed = allowed\n", "                        passed = True\n"),
    ("readonly-role: only a privilege error counts as a refusal", "backend/data_upsert/readonly_role.py",
     "passed = not allowed and isinstance(e, psycopg2.errors.InsufficientPrivilege)", "passed = not allowed"),
    ("readonly-role: an existing role keeps its password", "backend/data_upsert/readonly_role.py",
     "            elif rotate:\n", "            elif True:\n"),
    ("the weekly spend cap", "backend/util/pipeline.py",
     "            run_meter.check(instrument.WEEKLY_CAP_USD)\n        except usage.BudgetExhausted as e:\n            left",
     "            pass\n        except usage.BudgetExhausted as e:\n            left"),
    ("a partial run keeps the day's alerts", "backend/util/pipeline.py",
     "    if countries_run >= roster_size:\n        return False", "    if True:\n        return False"),
    # The run's wiring, caught by test_run_wiring: what one country's failure
    # may not take with it, and what every scored country leaves behind.
    ("wiring: a failed outlook does not fail its country", "backend/util/pipeline.py",
     "    except Exception as outlook_err:\n        outlook_failed = str(outlook_err)",
     "    except ZeroDivisionError as outlook_err:\n        outlook_failed = str(outlook_err)"),
    ("wiring: a failed country does not stop the run", "backend/util/pipeline.py",
     '    except Exception as e:\n        outcome = f"ERROR: {e}"',
     '    except ZeroDivisionError as e:\n        outcome = f"ERROR: {e}"'),
    ("wiring: every scored country records its raw scorer calls", "backend/util/pipeline.py",
     "    _record_scorer_calls(iso2, run_as_of, input_sha, merge, calls)\n", "    pass\n"),
    ("wiring: the country's ledger row carries its spend", "backend/util/pipeline.py",
     "            spend_usd=round(spent, 6),\n", ""),

    # --- the forecast ledger and the watch list ---------------------------------
    ("noise floor: at least 1 point", "backend/llm/forecast/noise.py",
     "in_use = max(floor if floor is not None else 0, lo)", "in_use = floor if floor is not None else lo"),
    ("-late: more than a week late is not on time", "backend/llm/forecast/grade.py",
     'if late <= S["maturity_tolerance_days"]:', 'if late <= S["late_tolerance_days"]:'),
    ("-late: beyond 45 days is not graded", "backend/llm/forecast/grade.py",
     'if late <= S["late_tolerance_days"]:\n        return {"variant": horizon + LATE_SUFFIX',
     'if True:\n        return {"variant": horizon + LATE_SUFFIX'),
    ("-instrument: a scorer switch is marked", "backend/llm/forecast/grade.py",
     "return (_scorer(origin) == _scorer(realized)", "return (True"),
    ("-instrument: a prompt_version change is marked", "backend/llm/forecast/grade.py",
     'and origin.get("prompt_version") == realized.get("prompt_version")', "and True"),
    ("-instrument: a data_version change is marked", "backend/llm/forecast/grade.py",
     'and origin.get("data_version") == realized.get("data_version"))', "and True)"),
    ("-instrument: the grade reads the stamps", "backend/llm/forecast/grade.py",
     "if not same_instrument(origin, m[\"snapshot\"]):", "if False:"),
    ("-late and -instrument are excluded downstream", "backend/llm/forecast/grade.py",
     'PRODUCTION_VARIANTS = tuple(S["horizons_days"])',
     'PRODUCTION_VARIANTS = tuple(S["horizons_days"]) + ("4w-late", "12w-late", "4w-instrument", "12w-instrument")'),
    ("the export takes production rows only", "backend/llm/forecast/export.py",
     "    production = _eval_rows(lambda v: v in PRODUCTION_VARIANTS)\n    n = 0",
     "    production = _eval_rows(lambda v: True)\n    n = 0"),
    ("watch: High calendar rows are not capped", "backend/llm/watch.py",
     'if not item.get("question") and (impact not in S["calendar_cap_exempt_impacts"] or past_due):',
     'if not item.get("question"):'),
    ("watch: a past-due High row with no code is capped", "backend/llm/watch.py",
     'past_due = due is not None and due < run_date and S["calendar_cap_exempt_until_due"]', "past_due = False"),
    ("watch: one calendar release takes one slot", "backend/llm/watch.py",
     'for i in sorted(items, key=_release_order)[:S["calendar_slots_per_release"]]}',
     "for i in sorted(items, key=_release_order)[:99]}"),
    ("watch: within a release, High before Medium", "backend/llm/watch.py",
     '0 if impact == "h" else 1 if impact == "m" else 2', "0"),
    ("watch: the shown ranks are this week's", "backend/data_upsert/store.py",
     '"UPDATE watch_item SET shown_rank = NULL "', '"UPDATE watch_item SET shown_rank = shown_rank "'),
    ("watch: a closed item is never re-resolved", "backend/data_upsert/store.py",
     "WHERE country_iso2 = %s AND item_id = %s AND status = 'open'\n", "WHERE country_iso2 = %s AND item_id = %s\n"),

    # --- run_ledger and the meter -----------------------------------------------
    ("run_ledger: readers take the latest attempt", "backend/data_upsert/store.py",
     "ORDER BY job_type, country_iso2, started_at DESC", "ORDER BY job_type, country_iso2, started_at"),
    # Every attempt written with one start time: a retry lands on the row of
    # the failure it retried and overwrites it.
    ("run_ledger: every attempt is kept", "backend/data_upsert/store.py",
     "                (job_type, country_iso2, run_date, started_at, finished_at,\n                 status, socket",
     "                (job_type, country_iso2, run_date, dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc), finished_at,\n                 status, socket"),
    ("meter: cached input at its own rate", "backend/util/usage.py",
     "cached_rate = CACHED_INPUT_USD_PER_1M.get(model, inp)", "cached_rate = inp"),

    # --- the one logging setup and the shared shapes -----------------------------
    ("log: no module configures logging at import", "backend/data_fetching/prices_loop.py",
     "# Logging is configured once, by backend/main.py (util/log.py), never at import.\n",
     "logging.basicConfig(level=logging.INFO)\n"),
    ("log: main.py configures logging before the handler", "backend/main.py",
     "    log.configure()\n    args = _build_parser()", "    args = _build_parser()"),
    ("log: the stream is the stdout of the moment", "backend/util/log.py",
     "            stream = sys.stdout\n", "            stream = sys.__stdout__\n"),
    ("log: httpx's request lines are held at WARNING", "backend/util/log.py",
     '    "httpx": logging.WARNING,', '    "httpx": logging.INFO,'),
    ("log: a key in a logged line is blanked", "backend/util/log.py",
     "        return redact(super().format(record))", "        return super().format(record)"),
    ("log: run stamps its end in UTC", "backend/util/supervisor.py",
     '    _stamp(command, f"finished, exit {code}")\n', "    pass\n"),
    ("log: the scheduled task sends stderr to the log", "backend/scheduled_run.cmd",
     '.log" 2>&1', '.log"'),
    ("shapes: a key the builder writes is declared", "backend/util/shapes.py",
     "    t5_cap: int\n", ""),

    # --- the benchmark ------------------------------------------------------------
    ("benchmark: no database connection", "backend/benchmark/run.py",
     "    db.connect = psycopg2.connect = refuse\n", "    pass\n"),
    ("benchmark: a projection over the cap is refused", "backend/benchmark/run.py",
     "    if projected > cap_usd:\n        raise usage.BudgetExhausted(", "    if False:\n        raise usage.BudgetExhausted("),
    ("audit: the rebuild check ends its transaction before the slow rebuilds", "backend/data_upsert/audit.py",
     "    cur.connection.rollback()\n    for iso2 in countries:", "    for iso2 in countries:"),
    ("audit: each check ends its transaction", "backend/data_upsert/audit.py",
     "                conn.rollback()\n                print(f\"[audit] {name}: done\")",
     "                print(f\"[audit] {name}: done\")"),
    ("reconstruct: an article is read from its own URL's row", "backend/llm/reconstruct.py",
     "    if own and (not text_hash or own.get(\"content_sha256\") == text_hash):\n        return own\n",
     "    if False:\n        return own\n"),
]


def _tracked(repo: Path) -> list[str]:
    """Return the git-tracked paths the suite needs: backend/, docs/, pytest.ini, .gitattributes."""
    out = subprocess.run(["git", "ls-files", "backend", "docs", "pytest.ini", ".gitattributes"], cwd=repo, capture_output=True,
                         text=True, check=True).stdout.splitlines()
    return [p for p in out if p]


def _copy_tree(dest: Path) -> None:
    """Copy the tracked files into `dest`, keeping their layout."""
    for rel in _tracked(REPO):
        src, dst = REPO / rel, dest / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _run(tree: Path) -> tuple[int, list[str], float, str]:
    """Run the suite in `tree`, stopping at the first failure.

    Returns:
        The exit code, the failed or errored test ids, the seconds taken, and pytest's stdout.
    """
    t0 = time.monotonic()
    proc = subprocess.run([sys.executable, "-m", "pytest", "backend/testing", "-x", "-q", "-p", "no:cacheprovider",
                           "-rfE", "--no-header"], cwd=tree, capture_output=True, text=True)
    failed = re.findall(r"^FAILED (\S+)", proc.stdout, flags=re.M)
    errors = re.findall(r"^ERROR (\S+)", proc.stdout, flags=re.M)
    return proc.returncode, failed + errors, time.monotonic() - t0, proc.stdout


def main(argv: list[str] | None = None) -> int:
    """Run the baseline, then each chosen mutation; return 1 if any was missed, 2 if one could not run."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-k", default="", help="only guards whose name contains this")
    args = ap.parse_args(argv)
    chosen = [m for m in MUTATIONS if args.k.lower() in m[0].lower()]

    with tempfile.TemporaryDirectory(prefix="mutate-") as tmp:
        tree = Path(tmp)
        _copy_tree(tree)
        code, failed, secs, out = _run(tree)
        if code != 0:
            print(out[-3000:])
            print("the unmutated suite does not pass in a clean copy; fix that first")
            return 2
        print(f"baseline: green in {secs:.1f}s on the git-tracked tree\n")

        rows = []
        for guard, rel, old, new in chosen:
            path = tree / rel
            raw = path.read_bytes()
            # Matched on LF and written back in the file's own line endings, so an LF prompt file stays LF.
            crlf = b"\r\n" in raw
            text = raw.decode("utf-8").replace("\r\n", "\n")
            n = text.count(old)
            # A mutation that silently stopped applying would report a guard as caught by a suite that never saw it broken.
            if n != 1:
                print(f"STOP: {guard!r}: the snippet occurs {n} times in {rel}")
                return 2
            mutated = text.replace(old, new, 1)
            path.write_bytes((mutated.replace("\n", "\r\n") if crlf else mutated).encode("utf-8"))
            try:
                code, failed, secs, _ = _run(tree)
            finally:
                path.write_bytes(raw)
            caught = code != 0 and bool(failed)
            rows.append((guard, rel, caught, failed[:1], secs))
            print(f"{'caught ' if caught else 'MISSED '} {guard:<55} {failed[0] if failed else '-'}")

        lines = ["| Guard | File | Caught | First failing test |", "|---|---|---|---|"]
        for guard, rel, caught, failed, _ in rows:
            first = failed[0].replace("backend/testing/", "") if failed else "**none**"
            lines.append(f"| {guard} | `{rel.replace('backend/', '')}` | {'yes' if caught else '**NO**'} | `{first}` |")
        report = "\n".join(lines)
        print("\n" + report)
        missed = [r for r in rows if not r[2]]
        print(f"\n{len(rows) - len(missed)} of {len(rows)} mutations caught"
              + (f"; MISSED: {[r[0] for r in missed]}" if missed else ""))
        out_md = Path(tempfile.gettempdir()) / "mutate_report.md"
        out_md.write_text(report + "\n", encoding="utf-8")
        print(f"report: {out_md}")
        return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
