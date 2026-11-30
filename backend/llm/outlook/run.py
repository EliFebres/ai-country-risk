"""The outlook call: one forecast per country per week, after the scorer has
written the snapshot, from the masked payload `outlook/assemble.py` builds;
then the watch list (`watch.run`) and the diagnostic prompt variants."""

from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any

from backend.data_upsert import store
from backend.llm import client, prompt_files, watch
from backend.llm.outlook import instrument as outlook_instrument, validate as outlook_validate
from backend.llm.outlook.assemble import _serialize, assemble_outlook_payload, dated_inputs
from backend.util.dates import to_date
from backend.util import provenance, usage
from backend.util.hashing import content_hash
from backend.util.shapes import OutlookRow, Violation

__all__ = [
    "OUTLOOK_MODEL", "PRODUCTION_VARIANT", "OUTLOOK_VARIANTS", "run",
]

logger = logging.getLogger(__name__)

#: The outlook's model, from `models.MODELS`; the price and behaviour of a call come with it.
OUTLOOK_SPEC = client.spec_for("outlook")
OUTLOOK_MODEL = OUTLOOK_SPEC.model
OUTPUT_TOKENS_PER_CALL = 1500

#: Named prompt variants. One is production; the others run on the test set
#: as diagnostics (`snapshot_diagnostic kind='outlook-arm'`) and are graded by
#: the same ledger. Promotion is a one-line change to PRODUCTION_VARIANT after
#: the numbers have been read; nothing promotes itself.
PRODUCTION_VARIANT = "memo"
OUTLOOK_VARIANTS: dict[str, dict[str, str]] = {
    "memo": {
        "suffix": "",
        "description": "the prompt as written, with the calibration memo in block 7",
    },
    "memo+anchors": {
        "suffix": prompt_files.load("outlook_anchors_suffix"),
        "description": "the production prompt plus the roster base rates as explicit anchors for the range",
    },
}
ARM_KIND = "outlook-arm"


# --- the call ---------------------------------------------------------------


def _system_prompt(run_date: dt.date, noise: dict[str, Any], variant: str) -> str:
    """The variant's system prompt, with the run date and the noise floor's phrase in it."""
    phrase = noise.get("phrase") or "not yet measured"
    return outlook_instrument.outlook_prompt_for(run_date, phrase) + OUTLOOK_VARIANTS[variant]["suffix"]


def _build_row(iso2: str, run_date: dt.date, answer: dict[str, Any], assembled: dict[str, Any], *,
               variant: str, violations: list[Violation], counts: dict[str, int],
               meta: dict[str, Any] | None = None) -> OutlookRow:
    """The `country_outlook` row: the validated answer, its stamps, and the call's record in the manifest."""
    suffix = OUTLOOK_VARIANTS[variant]["suffix"]
    return {
        "country_iso2": iso2,
        "run_date": run_date,
        "horizon_4w": answer["horizon_4w"],
        "horizon_12w": answer["horizon_12w"],
        "ledger_direction": answer["ledger_direction"],
        "drivers": answer["drivers"],
        "base_case": answer["base_case"],
        "upside_risk": answer["upside_risk"],
        "downside_risk": answer["downside_risk"],
        "headed_text": answer["headed_text"],
        "confidence": answer["confidence"],
        "key_uncertainties": answer["key_uncertainties"],
        "changes_since_last": answer["changes_since_last"],
        "outlook_prompt_version": outlook_instrument.OUTLOOK_PROMPT_VERSION,
        "outlook_model": OUTLOOK_MODEL,
        "git_sha": provenance.git_sha(),
        "payload_fingerprint": assembled["payload_fingerprint"],
        "lessons_version": assembled["lessons_version"],
        "inputs_fingerprint": assembled["inputs_fingerprint"],
        "payload_tokens": assembled["payload_tokens"],
        "manifest": {
            **assembled["manifest"],
            "variant": variant,
            "variant_suffix_hash": content_hash(suffix) if suffix else None,
            "schema_version": outlook_instrument.OUTLOOK_SCHEMA_VERSION,
            "model": OUTLOOK_MODEL,
            # The parameters as sent, and what the API said it answered as: the model has no dated snapshot.
            "params": OUTLOOK_SPEC.stamp(),
            "request": OUTLOOK_SPEC.params(),
            "response_model": (meta or {}).get("response_model"),
            "system_fingerprint": (meta or {}).get("system_fingerprint"),
            "reasoning_tokens": (meta or {}).get("reasoning_tokens"),
            "violations": violations,
            "counts": counts,
            "schema_violations": len(violations),
            "watch": {"resolutions": answer["watch_resolutions"], "new_watch": answer["new_watch"]},
            "payload": assembled["payload"],
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        },
    }


def _existing(iso2: str, run_date: dt.date, variant: str) -> dict[str, Any] | None:
    """The row already written for this week, if any.

    A production forecast is immutable, so one written by another model is
    still the week's row; an arm row measures one model and is not served to another.
    """
    if variant == PRODUCTION_VARIANT:
        row = store.read_outlook(iso2, run_date)
        if row and row.get("outlook_model") != OUTLOOK_MODEL:
            logger.info(f"[outlook] {iso2} {run_date}: the stored row was written by {row.get('outlook_model')}, "
                        f"not {OUTLOOK_MODEL}; kept, a forecast is immutable")
        return row
    rows = store.read_diagnostics(kind=ARM_KIND, variant=variant, country_iso2=iso2, run_date=run_date,
                                  model=OUTLOOK_MODEL)
    return rows[0]["payload"] if rows else None


def _print_row(iso2: str, run_date: dt.date, variant: str, row: dict[str, Any], tokens: int, cost: float,
               skipped: bool = False) -> None:
    """Log the one progress line of a country's outlook."""
    h4, h12 = row["horizon_4w"], row["horizon_12w"]
    tag = "already written" if skipped else f"{tokens} tok, ${cost:.4f}"
    logger.info(f"[outlook] {iso2} {run_date} {variant}: 4w {h4['direction']} {h4['score_low']}-{h4['score_high']} | "
                f"12w {h12['direction']} {h12['score_low']}-{h12['score_high']} | conf {row['confidence']} | "
                f"violations {(row.get('manifest') or {}).get('schema_violations', 0)} | {tag}")


def _kept(iso2: str, run_date: dt.date, variant: str, existing: dict[str, Any]) -> dict[str, Any]:
    """The result of `run` for a week whose row already exists: nothing is called or written."""
    if isinstance(existing.get("run_date"), str):
        existing["run_date"] = to_date(existing["run_date"])
    inputs = dated_inputs(iso2, run_date)
    w = (existing.get("manifest") or {}).get("watch") or {}
    _print_row(iso2, run_date, variant, existing, 0, 0.0, skipped=True)
    return {"row": existing, "answer": None, "watch_resolutions": w.get("resolutions") or [],
            "new_watch": w.get("new_watch") or [], "violations": (existing.get("manifest") or {}).get("violations") or [],
            "counts": (existing.get("manifest") or {}).get("counts") or {}, "failed": None, "skipped": True,
            "payload_tokens": existing.get("payload_tokens"), "cost_usd": 0.0, **inputs}


def run(
    iso2: str, run_date: dt.date, *,
    meter: usage.Meter | None = None,
    variant: str = PRODUCTION_VARIANT,
    force: bool = False,
    structured: Any = None,
) -> dict[str, Any]:
    """Assemble, call, validate and write one country's outlook for one date.

    The production variant writes `country_outlook`; any other variant writes
    a `snapshot_diagnostic` row of kind `outlook-arm`. An existing row is kept
    unless `force`: a forecast is immutable.

    Args:
        iso2: The country.
        run_date: The week's run date; its snapshot must already be stored.
        meter: The run's spend meter; a fresh one when None.
        variant: A key of `OUTLOOK_VARIANTS`.
        force: Call and write even when the week's row exists.
        structured: A ready structured client for `client.structured_call` (tests pass a fake).

    Returns:
        ``{"row", "answer", "watch_resolutions", "new_watch", "violations",
        "counts", "failed", "skipped", "scheduled_events", "calendar_rows",
        "payload_tokens", "cost_usd"}``; `row` is None when the call failed.

    Raises:
        ValueError: If `variant` is not a known variant.
        LookupError: If the country has no snapshot on `run_date`.
        gazetteer.MaskLeak: If a country term survives redaction.
    """
    if variant not in OUTLOOK_VARIANTS:
        raise ValueError(f"unknown outlook variant {variant!r}; known: {sorted(OUTLOOK_VARIANTS)}")
    meter = meter or usage.Meter()
    existing = None if force else _existing(iso2, run_date, variant)
    if existing:
        return _kept(iso2, run_date, variant, existing)

    assembled = assemble_outlook_payload(iso2, run_date)
    spend_before = meter.spend_usd
    result = client.structured_call(
        system=_system_prompt(run_date, assembled["noise"], variant),
        user=assembled["serialized"],
        schema=outlook_instrument.build_outlook_schema(assembled["open_item_ids"]),
        spec=OUTLOOK_SPEC, meter=meter, structured=structured,
        max_tokens=client.max_tokens_for("outlook"),
    )
    cost = meter.spend_usd - spend_before
    if result["failed"]:
        logger.warning(f"[outlook] {iso2} {run_date} {variant}: FAILED {result['failed']}")
        return {"row": None, "answer": None, "watch_resolutions": [], "new_watch": [], "violations": [],
                "counts": {}, "failed": result["failed"], "skipped": False,
                "scheduled_events": assembled["scheduled_events"], "calendar_rows": assembled["calendar_rows"],
                "payload_tokens": assembled["payload_tokens"], "cost_usd": cost}

    checked = outlook_validate.validate_outlook(
        result["parsed"], run_date=run_date, open_item_ids=assembled["open_item_ids"],
        article_ids=assembled["article_ids"], iso2=iso2,
    )
    if checked["answer"] is None:
        return {"row": None, "answer": None, "watch_resolutions": [], "new_watch": [],
                "violations": checked["violations"], "counts": checked["counts"],
                "failed": "answer was not an object", "skipped": False,
                "scheduled_events": assembled["scheduled_events"], "calendar_rows": assembled["calendar_rows"],
                "payload_tokens": assembled["payload_tokens"], "cost_usd": cost}

    row = _build_row(iso2, run_date, checked["answer"], assembled, variant=variant,
                     violations=checked["violations"], counts=checked["counts"], meta=result.get("meta"))
    if variant == PRODUCTION_VARIANT:
        store.write_outlook(row)
    else:
        store.write_diagnostic(country_iso2=iso2, run_date=run_date, kind=ARM_KIND, model=OUTLOOK_MODEL,
                               variant=variant, payload=json.loads(_serialize(row)))
    _print_row(iso2, run_date, variant, row, assembled["payload_tokens"], cost)
    return {"row": row, "answer": checked["answer"],
            "watch_resolutions": checked["answer"]["watch_resolutions"],
            "new_watch": checked["answer"]["new_watch"],
            "violations": checked["violations"], "counts": checked["counts"], "failed": None, "skipped": False,
            "scheduled_events": assembled["scheduled_events"], "calendar_rows": assembled["calendar_rows"],
            "payload_tokens": assembled["payload_tokens"], "cost_usd": cost}


def run_week(iso2: str, run_date: dt.date, *, meter: usage.Meter | None = None,
             arms: bool = True, force: bool = False) -> dict[str, Any]:
    """Run one country's outlook week: the outlook, the watch list, then the diagnostic arms.

    A failed outlook still runs the watch list on the scorer's events and the
    calendar, so the list keeps aging while the forecast is missing.

    Args:
        iso2: The country.
        run_date: The week's run date.
        meter: The run's spend meter; each call makes a fresh one when None.
        arms: Also run every non-production variant.
        force: Call and write even when a week's row exists.

    Returns:
        ``{"outlook": run's result, "watch": watch.run's result, "arms": {variant: run's result}}``.

    Raises:
        LookupError: If the country has no snapshot on `run_date`.
        gazetteer.MaskLeak: If a country term survives redaction.
    """
    result = run(iso2, run_date, meter=meter, force=force)
    watched = watch.run(
        iso2, run_date,
        scheduled_events=result.get("scheduled_events") or [],
        new_watch=result.get("new_watch") or [],
        watch_resolutions=result.get("watch_resolutions") or [],
        calendar_rows=result.get("calendar_rows") or [],
    )
    arm_results: dict[str, dict[str, Any]] = {}
    if arms:
        for name in OUTLOOK_VARIANTS:
            if name != PRODUCTION_VARIANT:
                arm_results[name] = run(iso2, run_date, meter=meter, variant=name, force=force)
    return {"outlook": result, "watch": watched, "arms": arm_results}
