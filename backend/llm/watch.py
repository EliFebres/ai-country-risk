"""The watch list, run after each country's outlook: items from the scorer's events,
the outlook's proposals and the calendar, each with a stable id; code applies the
clock and importance, the model only says what it saw happen (citing an article).

    new id --ingest--> open <--re-seen (seen_count+1, last_seen, importance)
                        |
       model happened --+--> happened       (evidence: note + article ids)
       model did_not ---+--> did_not_happen
       same title+question, later date ingested --> superseded (superseded_by)
       window_end passed, no verdict ---------------> expired
       calendar: actual seen before the prune ------> happened; else expired
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from collections.abc import Iterable, Sequence
from typing import Any

from backend.llm import instrument
from backend.llm.outlook import instrument as outlook_instrument
from backend.data_upsert import store
from backend.util import roster
from backend.util.dates import to_date
from backend.data_fetching import market_config
from backend.util.hashing import content_hash
from backend.util.shapes import WatchItem

__all__ = [
    "normalize_title", "anchor_week", "item_id", "window_end", "importance",
    "ingest", "resolve", "confirm_calendar", "score_and_rank", "run", "top_items",
]

logger = logging.getLogger(__name__)

S = outlook_instrument.OUTLOOK_SCORING
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACE = re.compile(r"\s+")


# --- identity ---------------------------------------------------------------


def normalize_title(title: str) -> str:
    """Return the title as the id hashes it: lowercase, no punctuation, one space.

    Args:
        title: Any title; None is read as empty.

    Returns:
        The normalized title.
    """
    return _SPACE.sub(" ", _PUNCT.sub(" ", (title or "").lower())).strip()


def anchor_week(d: dt.date) -> dt.date:
    """Return the Monday of `d`'s week.

    So a vote reported as the 12th by one article and the 13th by another is one item.

    Args:
        d: A date.

    Returns:
        The Monday on or before `d`.
    """
    return d - dt.timedelta(days=d.weekday())


def item_id(iso2: str, kind: str, title: str, anchor: dt.date) -> str:
    """Return the stable id of (country, kind, normalized title, anchor week).

    Args:
        iso2: The country.
        kind: One of `WATCH_KINDS`.
        title: The title as written (the masked text); it is normalized here.
        anchor: The anchor week (`anchor_week`).

    Returns:
        The content hash; the frontend reads it as `watch_item.item_id`.
    """
    return content_hash(f"{iso2}|{kind}|{normalize_title(title)}|{anchor.isoformat()}")


def window_end(kind: str, due_date: dt.date | None, first_seen: dt.date) -> dt.date:
    """Return when an open item expires.

    Args:
        kind: The item's kind; a development has no due date that counts.
        due_date: The item's date, or None.
        first_seen: The run date the item was first ingested.

    Returns:
        The due date plus the grace days, or first seen plus the development
        expiry when it is a development or has no date.
    """
    if kind == "development" or due_date is None:
        return first_seen + dt.timedelta(days=S["development_expiry_days"])
    return due_date + dt.timedelta(days=S["grace_days"])


# --- importance -------------------------------------------------------------


def _question_weight(question: str | None) -> float:
    """The ledger's composite weight, scaled so the heaviest ledger is 1.

    Edge is shown but ranks last; an item with no question sits in the middle.
    """
    if not question:
        return 0.5
    ledger = instrument.LEDGER_OF_QUESTION.get(question)
    weight = instrument.SCORING["composite_weights"].get(ledger, 0.0)
    if weight <= 0:
        return S["edge_question_weight"]
    return weight / max(instrument.SCORING["composite_weights"].values())


def _nearness(kind: str, due_date: dt.date | None, run_date: dt.date) -> float:
    """1 within the near days, 0 beyond the far days, linear between; a fixed value without a date."""
    if kind == "development" or due_date is None:
        return S["development_nearness"]
    days = (due_date - run_date).days
    near, far = S["nearness_near_days"], S["nearness_far_days"]
    if days <= near:
        return 1.0
    if days >= far:
        return 0.0
    return 1.0 - (days - near) / (far - near)


def _calendar_impact(item: dict[str, Any]) -> float:
    """The feed's impact as a factor: High 1.0, Medium 0.6, anything else 0.3."""
    code = str(((item.get("source") or {}).get("importance")) or "").strip().lower()[:1]
    factors = S["calendar_impact_factor"]
    return factors.get(code, factors["other"])


def importance(item: dict[str, Any], run_date: dt.date) -> float:
    """Return 0.4 nearness + 0.3 question weight + 0.2 persistence + 0.1 direction clarity.

    A calendar item is multiplied by the feed's impact and, with no question code, capped at
    `calendar_no_question_cap` unless its impact is High and its due date has not passed.

    Args:
        item: A watch item, ingested or stored; its `due_date` may be an ISO string.
        run_date: The date nearness is measured from.

    Returns:
        The importance, 0 to 1, to four decimals.
    """
    w = S["importance_weights"]
    due = item.get("due_date")
    if isinstance(due, str):
        due = dt.date.fromisoformat(due)
    persistence = min(int(item.get("seen_count") or 1), S["persistence_cap"]) / S["persistence_cap"]
    clarity = 1.0 if item.get("expected_direction") in ("up", "down") else 0.0
    score = (w["nearness"] * _nearness(item.get("kind"), due, run_date)
             + w["question"] * _question_weight(item.get("question"))
             + w["persistence"] * persistence
             + w["clarity"] * clarity)
    if item.get("kind") == "calendar":
        score *= _calendar_impact(item)
        impact = str(((item.get("source") or {}).get("importance")) or "").strip().lower()[:1]
        past_due = due is not None and due < run_date and S["calendar_cap_exempt_until_due"]
        if not item.get("question") and (impact not in S["calendar_cap_exempt_impacts"] or past_due):
            score = min(score, S["calendar_no_question_cap"])
    return round(score, 4)


# --- ingest -----------------------------------------------------------------


def _row(iso2: str, run_date: dt.date, *, kind: str, title: str, due_date: dt.date | None,
         question: str | None, direction: str | None, source: dict[str, Any]) -> WatchItem | None:
    """One candidate as a `watch_item` row, or None without a title.

    `title_masked` is the text as written, which the id hashes and the outlook
    reads back; `title` is the published text, which `ingest` sets afterwards.
    """
    title = (title or "").strip()
    if not title:
        return None
    anchor = anchor_week(due_date) if due_date else anchor_week(run_date)
    row = {
        "country_iso2": iso2,
        "item_id": item_id(iso2, kind, title, anchor),
        "kind": kind,
        "title": title[:300],
        "title_masked": title[:300],
        "due_date": due_date,
        "window_end": window_end(kind, due_date, run_date),
        "question": question,
        "expected_direction": direction if direction in outlook_instrument.WATCH_DIRECTIONS else "unclear",
        "source": source,
        "first_seen_run_date": run_date,
        "last_seen_run_date": run_date,
        "seen_count": 1,
    }
    row["importance"] = importance(row, run_date)
    return row


_BRACKET = re.compile(r"\[[^\]]*\]")
_THE_COUNTRY = re.compile(r"\[the country\]", re.IGNORECASE)


def fill_placeholders(text: str, iso2: str) -> str:
    """Return masked text made publishable.

    Args:
        text: Masked text; None is read as empty.
        iso2: The country `[the country]` stands for.

    Returns:
        The text with `[the country]` named, every other bracket placeholder
        dropped, spacing tidied and the first letter capitalised.
    """
    name = roster.COUNTRY_NAME_BY_ISO2.get(iso2, iso2)
    out = _BRACKET.sub("", _THE_COUNTRY.sub(name, text or ""))
    out = re.sub(r"\s+([,.;:)])", r"\1", _SPACE.sub(" ", out)).strip(" ,;:-")
    return out[:1].upper() + out[1:] if out else out


def published_title(row: dict[str, Any], iso2: str, article_titles: dict[str, str]) -> str:
    """Return the title `/api/outlook` shows for an item.

    The event text, not the cited article's headline (a headline is not always
    the event); a scheduled event's headline goes into `source.article_title`.

    Args:
        row: The ingested item; a scheduled event's `source` gains `article_title` in place.
        iso2: The country `[the country]` stands for.
        article_titles: Article id -> the real title as read, for the scheduled event's source.

    Returns:
        The masked text with `[the country]` named and every other placeholder
        dropped, a scheduled event's date appended; a calendar row's own name as is.
    """
    masked = row.get("title_masked") or row.get("title") or ""
    if row.get("kind") == "calendar":
        return masked
    # A title of nothing but placeholders publishes their words; no bracket reaches /api/outlook.
    filled = fill_placeholders(masked, iso2) or fill_placeholders(
        _THE_COUNTRY.sub(roster.COUNTRY_NAME_BY_ISO2.get(iso2, iso2), masked).replace("[", "").replace("]", ""),
        iso2)
    filled = _SPACE.sub(" ", filled.replace("[", "").replace("]", "")).strip()
    if row.get("kind") == "scheduled_event":
        ids = (row.get("source") or {}).get("article_ids") or []
        real = next((article_titles[i] for i in ids if article_titles.get(i)), None)
        if real:
            row["source"] = {**(row.get("source") or {}), "article_title": real}
        due = row.get("due_date")
        if due:
            filled = f"{filled} ({_iso_date(due)})"
    return filled[:300]


def _iso_date(d: Any) -> str:
    """A date, or the first ten characters of a string, as `YYYY-MM-DD`."""
    return d.isoformat() if hasattr(d, "isoformat") else str(d)[:10]


def article_titles_for(iso2: str, run_date: dt.date) -> dict[str, str]:
    """Return article id -> real title as read, from that week's snapshot manifest.

    Args:
        iso2: The country.
        run_date: The week.

    Returns:
        The selected articles' titles by id; empty when there is no snapshot.
    """
    snap = store.read_snapshot(iso2, run_date) or {}
    return {s["id"]: s["title"] for s in ((snap.get("manifest") or {}).get("selected") or [])
            if s.get("id") and s.get("title")}


def ingest(
    iso2: str, run_date: dt.date, *,
    scheduled_events: Sequence[dict[str, Any]] = (),
    new_watch: Sequence[dict[str, Any]] = (),
    calendar_rows: Sequence[dict[str, Any]] = (),
    article_titles: dict[str, str] | None = None,
) -> list[WatchItem]:
    """Return this week's candidates as `watch_item` rows, deduplicated by id.

    Calendar rows are High and Medium only: Low rows can reach the outlook's
    calendar block but never the watch list.

    Args:
        iso2: The country.
        run_date: The week; it anchors undated items and is their first and last seen.
        scheduled_events: The scorer's validated scheduled events.
        new_watch: The outlook's validated proposals.
        calendar_rows: The week's calendar rows.
        article_titles: Article id -> real title, for scheduled events' sources.

    Returns:
        The rows, the first of each id kept, with their published titles set.
    """
    rows: dict[str, WatchItem] = {}

    def add(row: WatchItem | None) -> None:
        """Keep a row unless its id is already in."""
        if row and row["item_id"] not in rows:
            rows[row["item_id"]] = row

    for ev in scheduled_events:
        add(_row(iso2, run_date, kind="scheduled_event", title=ev.get("event") or "",
                 due_date=to_date(ev.get("date")), question=ev.get("question"),
                 direction=ev.get("direction"),
                 source={"article_ids": [ev.get("article_id")] if ev.get("article_id") else [],
                         "from": "scorer"}))
    for w in new_watch:
        add(_row(iso2, run_date, kind=w.get("kind") or "development", title=w.get("title") or "",
                 due_date=to_date(w.get("due_date")), question=w.get("question"),
                 direction=w.get("direction"),
                 source={"article_ids": list(w.get("evidence") or []), "from": "outlook"}))
    for c in calendar_rows:
        if str(c.get("importance") or "").lower()[:1] not in ("h", "m"):
            continue
        when = to_date(c.get("event_time"))
        add(_row(iso2, run_date, kind="calendar", title=c.get("event") or "", due_date=when,
                 question=market_config.calendar_question(c.get("event") or ""), direction="unclear",
                 source={"event_id": c.get("event_id"), "event_time": str(c.get("event_time")),
                         "importance": c.get("importance"), "from": "calendar"}))
    titles = article_titles or {}
    for row in rows.values():
        row["title"] = published_title(row, iso2, titles)
    return list(rows.values())


# --- resolve ----------------------------------------------------------------


def _supersessions(open_items: Sequence[dict[str, Any]], ingested: Sequence[WatchItem]) -> dict[str, str]:
    """old item_id -> new item_id where a new item is the same title and question with a later date."""
    out: dict[str, str] = {}
    for old in open_items:
        if not old.get("due_date"):
            continue
        key = (normalize_title(old.get("title_masked") or old["title"]), old.get("question"))
        for new in ingested:
            if new["item_id"] == old["item_id"] or not new.get("due_date"):
                continue
            if (normalize_title(new.get("title_masked") or new["title"]), new.get("question")) == key and new["due_date"] > old["due_date"]:
                out[old["item_id"]] = new["item_id"]
                break
    return out


def resolve(
    iso2: str, run_date: dt.date, *,
    model_resolutions: Sequence[dict[str, Any]] = (),
    supersessions: dict[str, str] | None = None,
) -> dict[str, int]:
    """Close what can be closed: the model's verdicts, then supersession, then the clock.

    Args:
        iso2: The country.
        run_date: The week; items first seen after it are not touched.
        model_resolutions: The outlook's validated verdicts; only happened and
            did_not_happen close an item, and never a calendar item.
        supersessions: Old item_id -> the later-dated item that replaces it.

    Returns:
        Counts by outcome, plus `still_open` and `calendar_verdicts_ignored`.
    """
    counts = {"happened": 0, "did_not_happen": 0, "superseded": 0, "expired": 0,
              "still_open": 0, "calendar_verdicts_ignored": 0}
    open_items = {i["item_id"]: i for i in store.read_watch_items(iso2, status="open", first_seen_until=run_date)}

    for res in model_resolutions:
        item = open_items.get(res.get("item_id"))
        if not item:
            continue
        outcome = res.get("outcome")
        if outcome not in ("happened", "did_not_happen"):
            continue
        if item["kind"] == "calendar":
            # Only the feed's actual confirms a release, not the model's reading of an article.
            counts["calendar_verdicts_ignored"] += 1
            continue
        if store.resolve_watch_item(
            iso2, item["item_id"], status=outcome, resolved_run_date=run_date,
            note=res.get("note"), evidence={"article_ids": res.get("evidence") or [], "by": "outlook"},
        ):
            counts[outcome] += 1
            open_items.pop(item["item_id"])

    for old_id, new_id in (supersessions or {}).items():
        if old_id in open_items and store.resolve_watch_item(
            iso2, old_id, status="superseded", resolved_run_date=run_date,
            note="a later-dated item with the same title and question arrived",
            evidence=None, superseded_by=new_id,
        ):
            counts["superseded"] += 1
            open_items.pop(old_id)

    for item in list(open_items.values()):
        if item["window_end"] < run_date:
            note = ("calendar row pruned before confirmation" if item["kind"] == "calendar"
                    else "window passed without resolution")
            if store.resolve_watch_item(iso2, item["item_id"], status="expired",
                                        resolved_run_date=run_date, note=note, evidence=None):
                counts["expired"] += 1
                open_items.pop(item["item_id"])

    counts["still_open"] = len(open_items)
    return counts


def confirm_calendar(run_date: dt.date, countries: Iterable[str] | None = None) -> int:
    """Mark open calendar items `happened` when the feed shows an actual.

    Must run before the calendar upsert prunes past rows: that is the one
    moment a release's actual is visible.

    Args:
        run_date: The date written as the items' resolution date.
        countries: The iso2 codes to check; the whole roster when None.

    Returns:
        How many items were confirmed.
    """
    confirmed = 0
    now = dt.datetime.now(dt.timezone.utc)
    for iso2 in countries or [c["iso2"] for c in roster.COUNTRY_ROSTER]:
        items = [i for i in store.read_watch_items(iso2, status="open") if i["kind"] == "calendar"]
        if not items:
            continue
        rows = store.read_calendar_rows_by_id([(i.get("source") or {}).get("event_id") for i in items])
        for item in items:
            row = rows.get((item.get("source") or {}).get("event_id"))
            if not row or row.get("actual") in (None, "") or row["event_time"] > now:
                continue
            if store.resolve_watch_item(
                iso2, item["item_id"], status="happened", resolved_run_date=run_date,
                note="release confirmed by the calendar feed",
                evidence={"actual": row.get("actual"), "estimate": row.get("estimate"),
                          "previous": row.get("previous"), "by": "calendar"},
            ):
                confirmed += 1
    return confirmed


# --- rank -------------------------------------------------------------------


def _release(item: dict[str, Any]) -> tuple[str, Any] | None:
    """The calendar release an item belongs to, its question code and due date, or None."""
    if item.get("kind") != "calendar" or not item.get("question") or item.get("due_date") is None:
        return None
    return item["question"], item["due_date"]


def _release_order(item: dict[str, Any]) -> tuple[float, int, str]:
    """Which item of one release is displayed: the most important, then High over Medium, then event name."""
    impact = str(((item.get("source") or {}).get("importance")) or "").strip().lower()[:1]
    return (-(item.get("importance") or 0.0), 0 if impact == "h" else 1 if impact == "m" else 2,
            item.get("title_masked") or item.get("title") or "")


def top_items(open_items: Sequence[dict[str, Any]], n: int | None = None) -> list[dict[str, Any]]:
    """Return the displayed items: most important first, dated before undated on ties.

    One calendar release (a question code and a due date) takes at most `calendar_slots_per_release`
    slots; the other items of it are left for the rows below.

    Args:
        open_items: The open items, each with its importance.
        n: How many; `display_count` when None or 0.

    Returns:
        The first `n` items in that order, ties then by due date and title.
    """
    n = n or S["display_count"]
    by_release: dict[tuple[str, Any], list[dict[str, Any]]] = {}
    for item in open_items:
        key = _release(item)
        if key is not None:
            by_release.setdefault(key, []).append(item)
    kept = {id(i) for items in by_release.values()
            for i in sorted(items, key=_release_order)[:S["calendar_slots_per_release"]]}
    eligible = [i for i in open_items if _release(i) is None or id(i) in kept]
    return sorted(
        eligible,
        key=lambda i: (-(i.get("importance") or 0.0), i.get("due_date") is None,
                       i.get("due_date") or dt.date.max, i.get("title") or ""),
    )[:n]


def score_and_rank(iso2: str, run_date: dt.date) -> list[dict[str, Any]]:
    """Recompute importance for every open item, store it, and store the displayed items' ranks.

    The rank (`watch_item.shown_rank`, 1 to `display_count`) is what a reader displays, so the
    top-five rule lives here and nowhere else; every other item of the country has none.

    Args:
        iso2: The country.
        run_date: The date importance is measured from.

    Returns:
        The shown items (`top_items`).
    """
    open_items = store.read_watch_items(iso2, status="open", first_seen_until=run_date)
    scores: dict[str, float] = {}
    for item in open_items:
        item["importance"] = importance(item, run_date)
        scores[item["item_id"]] = item["importance"]
    store.update_watch_importance(iso2, scores)
    top = top_items(open_items)
    store.mark_watch_shown(iso2, [i["item_id"] for i in top])
    return top


# --- the week ---------------------------------------------------------------


def run(
    iso2: str, run_date: dt.date, *,
    scheduled_events: Sequence[dict[str, Any]] = (),
    new_watch: Sequence[dict[str, Any]] = (),
    watch_resolutions: Sequence[dict[str, Any]] = (),
    calendar_rows: Sequence[dict[str, Any]] = (),
    record: bool = True,
) -> dict[str, Any]:
    """Run one country's watch-list week: ingest, resolve, score, record.

    Args:
        iso2: The country.
        run_date: The week.
        scheduled_events: The scorer's validated scheduled events.
        new_watch: The outlook's validated proposals.
        watch_resolutions: The outlook's validated verdicts on open items.
        calendar_rows: The week's calendar rows.
        record: Write the counts to `run_ledger` as `job_type='watch'`; a failed write is logged, not raised.

    Returns:
        ``{"counts": {...}, "top": the shown items}``.
    """
    open_before = store.read_watch_items(iso2, status="open", first_seen_until=run_date)
    rows = ingest(iso2, run_date, scheduled_events=scheduled_events,
                  new_watch=new_watch, calendar_rows=calendar_rows,
                  article_titles=article_titles_for(iso2, run_date))
    supersessions = _supersessions(open_before, rows)
    carried_from = {new: old for old, new in supersessions.items()}
    for row in rows:
        if row["item_id"] in carried_from:
            row["source"] = {**(row["source"] or {}), "carried_from": carried_from[row["item_id"]]}
    upserted = store.upsert_watch_items(rows) if rows else {"inserted": 0, "reseen": 0}
    resolved = resolve(iso2, run_date, model_resolutions=watch_resolutions, supersessions=supersessions)
    top = score_and_rank(iso2, run_date)

    counts = {
        "ingested": len(rows),
        "inserted": upserted["inserted"],
        "reseen": upserted["reseen"],
        **resolved,
        "open_total": resolved["still_open"],
        "shown": [i["item_id"] for i in top],
    }
    if record:
        try:
            store.write_ledger(job_type="watch", country_iso2=iso2, run_date=run_date,
                               status="ok", detail=counts)
        except Exception as exc:  # the ledger line is a record, not the work
            logger.warning(f"[watch] {iso2} ledger not recorded: {exc}")
    logger.info(f"[watch] {iso2} {run_date}: ingested {counts['ingested']} "
                f"(new {counts['inserted']}, re-seen {counts['reseen']}), happened {counts['happened']}, "
                f"did not {counts['did_not_happen']}, expired {counts['expired']}, "
                f"superseded {counts['superseded']}, open {counts['open_total']}")
    return {"counts": counts, "top": top}
