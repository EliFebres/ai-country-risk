"""The outlook payload: the seven blocks in reading order, redacted by code,
checked by the gazetteer tripwire, serialized and fingerprinted. Called by
`outlook/run.py` for each country after the scorer has written its week."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from backend.data_upsert import store
from backend.llm.forecast import noise as forecast_noise
from backend.llm.outlook.blocks import (
    S, _articles, _block_base_rates, _block_data, _block_dated, _block_memory, _block_reading, _block_trend,
    _calendar_rows, _iso, combine_scorer_tag,
)
from backend.util import gazetteer
from backend.util.hashing import content_hash

__all__ = [
    "assemble_outlook_payload", "dated_inputs",
]


def _redact_payload(iso2: str, value: Any, path: str = "",
                    log: list[dict[str, Any]] | None = None) -> tuple[Any, list[dict[str, Any]]]:
    """Replace every gazetteer term in every string, recording where."""
    if log is None:
        log = []
    if isinstance(value, str):
        hits = gazetteer.scan(iso2, value)
        if hits:
            cleaned, _ = gazetteer.redact(iso2, value)
            log.append({"path": path, "terms": sorted({t for t, _ in hits})})
            return cleaned, log
        return value, log
    if isinstance(value, dict):
        return {k: _redact_payload(iso2, v, f"{path}.{k}" if path else str(k), log)[0]
                for k, v in value.items()}, log
    if isinstance(value, (list, tuple)):
        return [_redact_payload(iso2, v, f"{path}[{i}]", log)[0] for i, v in enumerate(value)], log
    return value, log


def _serialize(payload: Any) -> str:
    """The payload as the model reads it and as it is fingerprinted."""
    return json.dumps(payload, ensure_ascii=False, default=str)


def _inputs_fingerprint(snapshot: dict[str, Any], series: list[dict[str, Any]], history: list[dict[str, Any]],
                        open_items: list[dict[str, Any]], calendar_rows: list[dict[str, Any]],
                        prev_run_date: dt.date | None, lessons_version: str | None) -> str:
    """The hash of which rows the payload was built from, so a re-run on the same inputs is recognisable."""
    return content_hash(json.dumps({
        "snapshot_fingerprint": snapshot.get("payload_fingerprint"),
        "series": [_iso(p["run_date"]) for p in series],
        "scorers": sorted({str(combine_scorer_tag(h)) for h in history}),
        "open_items": sorted((i["item_id"], _iso(i["last_seen_run_date"])) for i in open_items),
        "calendar": sorted(c["event_id"] for c in calendar_rows),
        "previous_outlook": _iso(prev_run_date),
        "lessons_version": lessons_version,
    }, sort_keys=True, default=str))


# --- assembly ---------------------------------------------------------------


def dated_inputs(iso2: str, run_date: dt.date) -> dict[str, Any]:
    """Return this week's scheduled events and calendar rows, without assembling.

    For the watch list when the outlook row already existed.

    Args:
        iso2: The country.
        run_date: The week's run date.

    Returns:
        ``{"scheduled_events", "calendar_rows", "calendar_status"}``.
    """
    snapshot = store.read_snapshot(iso2, run_date) or {}
    scoring = (snapshot.get("manifest") or {}).get("scoring") or {}
    rows, status = _calendar_rows(iso2, run_date)
    return {"scheduled_events": (scoring.get("events") or {}).get("valid") or [],
            "calendar_rows": rows, "calendar_status": status}


def assemble_outlook_payload(iso2: str, run_date: dt.date) -> dict[str, Any]:
    """Return everything the outlook model reads for one country on one date.

    Every block reads only rows dated on or before `run_date`, so a past week
    is assembled from what the database knew that week.

    Args:
        iso2: The country.
        run_date: The week's run date; its snapshot must already be stored.

    Returns:
        The payload, its serialized text, token count and fingerprints, the ids
        the validator checks against, the dated inputs for the watch list, the
        noise floor, the lessons version and the manifest of where each block came from.

    Raises:
        LookupError: When the country has no snapshot on `run_date`.
        gazetteer.MaskLeak: When a country term survives redaction.
    """
    snapshot = store.read_snapshot(iso2, run_date)
    if not snapshot:
        raise LookupError(f"{iso2} has no snapshot on {run_date}; the outlook reads the week's score")
    manifest = snapshot.get("manifest") or {}
    scoring = manifest.get("scoring") or {}

    weeks = S["trend_weeks"]
    history = store.read_recent_snapshots(iso2, before=run_date + dt.timedelta(days=1), limit=weeks)
    prev_manifest = next((h["manifest"] for h in history if h["run_date"] < run_date), None)
    series = store.read_snapshot_series(iso2, since=run_date - dt.timedelta(days=7 * weeks), until=run_date)
    articles = _articles(iso2, manifest)
    open_items = store.read_watch_items(iso2, status="open", first_seen_until=run_date)
    calendar_rows, calendar_status = _calendar_rows(iso2, run_date)
    memory, prev_run_date = _block_memory(iso2, run_date)
    noise = forecast_noise.noise_floor()
    memo = store.read_latest_artifact(kind="lessons", created_before=run_date)
    lessons_version = memo["content_sha256"] if memo else None

    payload = {
        "reading": _block_reading(snapshot, scoring, articles),
        "trend": _block_trend(series, history, run_date, iso2),
        "data": _block_data(manifest, scoring, prev_manifest),
        "dated_items": _block_dated(scoring, open_items, calendar_rows, calendar_status, run_date),
        "memory": memory,
        "base_rates": _block_base_rates(run_date, noise),
        "calibration_memo": ({"text": (memo["payload"] or {}).get("text"), "version": lessons_version}
                             if memo else {"text": "no evaluated history yet", "version": None}),
    }
    payload, redactions = _redact_payload(iso2, payload)
    gazetteer.assert_clean(iso2, payload)

    from backend.llm.scorer_payload import count_tokens
    serialized = _serialize(payload)
    inputs_fingerprint = _inputs_fingerprint(snapshot, series, history, open_items, calendar_rows,
                                             prev_run_date, lessons_version)

    return {
        "payload": payload,
        "serialized": serialized,
        "payload_tokens": int(count_tokens(serialized)["tokens"]),
        "payload_fingerprint": content_hash(serialized),
        "inputs_fingerprint": inputs_fingerprint,
        "open_item_ids": [i["item_id"] for i in open_items if i["kind"] != "calendar"],
        "article_ids": [a["id"] for a in articles if a.get("id")],
        "scheduled_events": payload["dated_items"]["scheduled_events_this_week"],
        "calendar_rows": calendar_rows,
        "noise": noise,
        "lessons_version": lessons_version,
        "manifest": {
            "blocks": {
                "reading": {"snapshot_run_date": _iso(run_date), "articles": len(articles),
                            "snapshot_fingerprint": snapshot.get("payload_fingerprint")},
                "trend": {"snapshots": len(series), "manifests_read": len(history)},
                "data": {"indicators": len(payload["data"]["indicators"]),
                         "previous_manifest": bool(prev_manifest)},
                "dated_items": {"scheduled_events": len(payload["dated_items"]["scheduled_events_this_week"]),
                                "open_watch_items": len(open_items),
                                "open_calendar_items": len(payload["dated_items"]["open_calendar_items"]),
                                "calendar_rows": len(calendar_rows)},
                "memory": {"previous_outlook_run_date": _iso(prev_run_date),
                           "evaluations": len(memory.get("evaluations") or [])},
                "base_rates": {"snapshots_on_record": payload["base_rates"]["snapshots_on_record"],
                               "noise_source": noise.get("source")},
                "calibration_memo": {"lessons_version": lessons_version},
            },
            "calendar": calendar_status,
            "redactions": redactions,
            "noise_floor": noise,
            "as_of": _iso(run_date),
        },
    }
