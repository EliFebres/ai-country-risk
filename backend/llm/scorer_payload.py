"""The scorer's user turn (`build_scoring_payload`) and the by-ledger economics block
behind the data half (`build_economics_block`), with each value's trajectory and the
day it became knowable. Built per country by `assemble` during the weekly run.

An indicator with no observation is omitted and named in the census, never a zero
(which reads as reassurance) or a padded null (which reads as a measurement).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Any

from backend.util import indicators, vintage
from backend.util.shapes import (
    Economics, EconomicsIndicator, GateResult, PayloadArticle, PayloadFullText, PoolReport, ScorerPayload,
)

__all__ = [
    "build_economics_block",
    "seen_key",
    "build_scoring_payload",
    "count_tokens",
    "LEDGER_QUESTIONS",
]


# What each ledger is asking: the indicators only mean something against the
# question they answer.
LEDGER_QUESTIONS: dict[str, str] = {
    "friction": "What is taken, and how well does it convert?",
    "order": "How much doubt is there about the load-bearing rules?",
    "information": "Can the country's own instruments be trusted?",
    "edge": "Is the system learning?",
}


# --- Trajectory ------------------------------------------------------------
# A level alone cannot tell 7.2% inflation falling from 20% from 7.2% rising from 2%,
# so each value carries its last five years and its direction in words, computed
# here because a model's trend-reading is not reproducible. Nothing is interpolated
# (a gap reads "unknown"), and fewer than three observations give no direction.


# A move smaller than a tenth of the series' own level over the window is "flat",
# on a percentage series and an index alike.
FLAT_BAND = 0.10

# The window the payload carries.
YEARS = 5

# Below this many observations there is no trend to state.
MIN_POINTS = 3


def direction_of(values: Sequence[float | None]) -> str:
    """Return `rising`, `falling`, `flat`, or `unknown` for a series.

    Args:
        values: Observations oldest-first; None for a year with no value.

    Returns:
        `unknown` below `MIN_POINTS` observations, `flat` within `FLAT_BAND`, else the direction.
    """
    seen = [v for v in values if v is not None]
    if len(seen) < MIN_POINTS:
        return "unknown"

    first, last = seen[0], seen[-1]
    move = last - first
    scale = max(abs(first), abs(last), 1e-9)
    if abs(move) / scale < FLAT_BAND:
        return "flat"
    return "rising" if move > 0 else "falling"


def _accelerating(values: Sequence[float | None]) -> bool | None:
    """Return whether the later half's movement outpaced the earlier half's; None below four points."""
    seen = [v for v in values if v is not None]
    if len(seen) < 4:
        return None
    mid = len(seen) // 2
    early = seen[mid] - seen[0]
    late = seen[-1] - seen[mid]
    if early == 0:
        return abs(late) > 0
    # Same direction, and faster.
    if (early > 0) != (late > 0):
        return False
    return abs(late) > abs(early)


def annual_history(
    series: dict[Any, float | None],
    *,
    years: int = YEARS,
    latest_year: int | None = None,
) -> list[tuple[int, float | None]]:
    """Return the last `years` calendar years as ``(year, value_or_None)``.

    Years the series does not cover are present with None: a window with holes is a
    different statement about the evidence than a shorter window.

    Args:
        series: Year (anything `int()` reads) to value; unreadable years are skipped.
        years: How many years the window holds.
        latest_year: The window's last year; defaults to the series' latest.

    Returns:
        The pairs oldest first, or an empty list when there is no year at all.
    """
    numeric = {}
    for k, v in (series or {}).items():
        try:
            numeric[int(k)] = None if v is None else float(v)
        except (TypeError, ValueError):
            continue

    if latest_year is None:
        latest_year = max(numeric) if numeric else None
    if latest_year is None:
        return []

    return [(y, numeric.get(y)) for y in range(latest_year - years + 1, latest_year + 1)]


def describe(
    series: dict[Any, float | None],
    *,
    years: int = YEARS,
    latest_year: int | None = None,
) -> dict[str, Any]:
    """Return the trajectory block for one indicator.

    Args:
        series: Year to value.
        years: How many years the window holds.
        latest_year: The window's last year; defaults to the series' latest.

    Returns:
        ``{"history": [{"year", "value"}...], "direction", "accelerating",
        "observed", "missing"}``. `value` is the string ``"unknown"`` where a
        year has no observation, so the model reads the gap in the same words it
        reads everything else.
    """
    pairs = annual_history(series, years=years, latest_year=latest_year)
    values = [v for _, v in pairs]
    observed = sum(1 for v in values if v is not None)

    return {
        "history": [
            {"year": y, "value": ("unknown" if v is None else v)} for y, v in pairs
        ],
        "direction": direction_of(values),
        "accelerating": _accelerating(values),
        "observed": observed,
        "missing": len(pairs) - observed,
    }


def seen_key(code: str, period: Any, value: Any) -> tuple:
    """Return the key a value's first-seen date is looked up by.

    The value is in it: a revision is a different number, first seen on the day it arrived.

    Args:
        code: The registry code.
        period: The value's period, as an int where it reads as one.
        value: The value, as a float where it reads as one.

    Returns:
        ``(code, period, value)``.
    """
    try:
        period = int(period)
    except (TypeError, ValueError):
        pass
    try:
        value = float(value)
    except (TypeError, ValueError):
        pass
    return (code, period, value)


def _resolve_one(
    code: str,
    spec: dict[str, Any],
    panel: dict[str, dict[str, Any]],
    curated: dict[str, dict[str, Any]],
    today: dt.date,
    first_seen: dict[tuple, dt.date] | None = None,
    panel_fetched: dt.date | None = None,
) -> tuple[EconomicsIndicator | None, str | None]:
    """Resolve one registry code to ``(entry, None)``, or ``(None, drop_reason)``."""
    panel_col = spec.get("panel_col")

    if panel_col:
        got = panel.get(panel_col)
        if not got:
            return None, "unmapped" if panel_col not in panel else "no row"
        series = got.get("series") or {}
        latest_year = got.get("latest_year")
        value = got.get("latest")
        published = None
        fetched = panel_fetched.isoformat() if panel_fetched else None
    else:
        got = curated.get(code)
        if not got:
            return None, "no row"
        series = got.get("series") or {}
        latest_year = got.get("period")
        value = got.get("value")
        published = got.get("as_of")
        fetched = got.get("retrieved_at") or None

    if value is None:
        return None, "no row"

    # A series may say how old its latest period can be before it no longer describes the country.
    max_age = spec.get("max_age_years")
    if max_age and isinstance(latest_year, int) and today.year - latest_year > max_age:
        return None, f"stale (latest period {latest_year}, older than {max_age} years)"

    try:
        # A value we already hold keeps the day we first saw it; one we have
        # never seen is being seen today.
        seen = (first_seen or {}).get(seen_key(code, latest_year, value), today)
        as_of, scheme = vintage.as_of_for(
            spec["source"], latest_year, freq=spec.get("freq", "A"),
            published=published, seen=seen,
        )
    except (KeyError, ValueError) as e:
        return None, f"undatable ({e.__class__.__name__})"

    # A value its source dates after the run was not knowable then (first-seen never caps a source date).
    if as_of > today:
        return None, f"not yet published (as_of {as_of.isoformat()} is after {today.isoformat()})"

    cadence = vintage.CADENCE_DAYS.get(spec.get("freq", "A"), 365)
    stale = vintage.staleness_days(as_of, today)

    entry: EconomicsIndicator = {
        "code": code,
        "label": spec["label"],
        "unit": spec["unit"],
        "source": spec["source"],
        "value": value,
        "period": latest_year,
        "as_of": as_of.isoformat(),
        "as_of_scheme": scheme,
        "staleness_days": stale,
        # Stated, not left to be worked out: the freshness instruction needs "older than its own rhythm".
        "stale_for_its_cadence": stale > cadence,
        "fetched": fetched,
        **describe(series, latest_year=latest_year if isinstance(latest_year, int) else None),
    }
    return entry, None


def _monthly_inflation(
    annual: EconomicsIndicator | None,
    recent: Sequence[dict[str, Any]],
    today: dt.date,
    first_seen: dict[tuple, dt.date] | None,
) -> EconomicsIndicator | None:
    """Return inflation from the freshest IMF monthly row when its month ends after the annual value's year.

    Args:
        annual: The World Bank annual entry, or None when it did not resolve.
        recent: The country's stored `indicator_series` rows for the inflation code.
        today: The run date.
        first_seen: As `build_economics_block`'s.

    Returns:
        The entry built from the IMF row (the annual trajectory kept), or None when the annual value stands.
    """
    rule = indicators.INFLATION_SOURCE_RULE
    code, spec = rule["code"], indicators.INDICATOR_REGISTRY[rule["code"]]
    monthly = [r for r in recent if r.get("source") == rule["lag_source"] and r.get("freq") == "M"
               and r.get("value") is not None and r.get("as_of") is not None]
    if not monthly:
        return None
    row = max(monthly, key=lambda r: vintage.period_end(r["as_of"], "M"))
    month_end = vintage.period_end(row["as_of"], "M")
    # A month not over on the run date cannot have been measured; first-seen would otherwise date it today.
    if month_end > today:
        return None
    if annual is not None and not month_end > vintage.period_end(annual["period"], "A"):
        return None
    value = float(row["value"])
    seen = (first_seen or {}).get(seen_key(code, month_end.year, value), today)
    as_of, scheme = vintage.as_of_for(rule["lag_source"], month_end, freq="M", seen=seen)
    if as_of > today:
        return None
    stale = vintage.staleness_days(as_of, today)
    created = row.get("created_at")
    base: dict[str, Any] = dict(annual) if annual is not None else {
        "code": code, "label": spec["label"], "unit": spec["unit"], **describe({})}
    base.update({
        "source": rule["lag_source"],
        "value": value,
        "period": month_end.strftime("%Y-%m"),
        "as_of": as_of.isoformat(),
        "as_of_scheme": scheme,
        "staleness_days": stale,
        "stale_for_its_cadence": stale > vintage.CADENCE_DAYS["M"],
        "fetched": created.date().isoformat() if isinstance(created, dt.datetime) else None,
        "freq": "M",
    })
    if annual is not None:
        base["annual"] = {k: annual[k] for k in ("value", "period", "as_of", "as_of_scheme", "source")}
    return base  # type: ignore[return-value]


def build_economics_block(
    panel: dict[str, dict[str, Any]],
    curated: dict[str, dict[str, Any]] | None = None,
    *,
    today: dt.date | None = None,
    first_seen: dict[tuple, dt.date] | None = None,
    panel_fetched: dt.date | None = None,
    recent: Sequence[dict[str, Any]] | None = None,
) -> Economics:
    """Assemble the by-ledger economics block, and say what did not resolve.

    By ledger, because the score is four ledger judgements and a registry-order list
    would leave the sorting to the model.

    Args:
        panel: ``{panel_col: {"latest", "latest_year", "series"}}`` from the
            World Bank parquet panel.
        curated: ``{registry_code: {"value", "period", "as_of", "series"}}``
            from `backend/data/curated.csv`.
        today: For staleness, and the day a never-seen value is first seen;
            defaults to today, local time. The run passes its own date.
        first_seen: ``{seen_key(code, period, value): date}`` for values
            already in `indicator_series`, so a value keeps the day it was
            first held rather than being re-seen every week.
        panel_fetched: The day the World Bank panel was fetched, from its
            `fetched.json`; None when not recorded.
        recent: The country's stored `indicator_series` rows for inflation; the
            IMF monthly value replaces the annual one when its month is later
            (`indicators.INFLATION_SOURCE_RULE`).

    Returns:
        ``{"ledgers": {...}, "resolution": {...}}``. `resolution` is what the
        census reads: expected against resolved, per ledger and per source, with
        every dropped code named and the reason given.
    """
    curated = curated or {}
    today = today or dt.date.today()

    ledgers: dict[str, dict[str, Any]] = {
        name: {"question": LEDGER_QUESTIONS[name], "indicators": []}
        for name in indicators.LEDGERS
    }
    dropped: list[dict[str, str]] = []
    behind: list[dict[str, Any]] = []
    by_source: dict[str, dict[str, int]] = {}
    schemes: dict[str, int] = {}

    for code, spec in indicators.INDICATOR_REGISTRY.items():
        ledger = spec["ledger"]
        source = spec["source"]
        slot = by_source.setdefault(source, {"expected": 0, "resolved": 0})
        slot["expected"] += 1

        entry, reason = _resolve_one(code, spec, panel, curated, today, first_seen, panel_fetched)
        if code == indicators.INFLATION_SOURCE_RULE["code"] and recent:
            monthly = _monthly_inflation(entry, recent, today, first_seen)
            if monthly is not None:
                entry, reason = monthly, None
        if entry is None:
            dropped.append({
                "code": code, "ledger": ledger, "source": source,
                "label": spec["label"], "reason": reason,
            })
            continue

        ledgers[ledger]["indicators"].append(entry)
        slot["resolved"] += 1
        edition = indicators.CURATED_EDITIONS.get(code)
        if edition and isinstance(entry["period"], int) \
                and entry["period"] + edition["period_offset"] < edition["expected"]:
            behind.append({"code": code, "edition": entry["period"] + edition["period_offset"],
                           "expected": edition["expected"]})
        schemes[entry["as_of_scheme"]] = schemes.get(entry["as_of_scheme"], 0) + 1

    expected_by_ledger = {name: 0 for name in indicators.LEDGERS}
    for spec in indicators.INDICATOR_REGISTRY.values():
        expected_by_ledger[spec["ledger"]] += 1

    resolved_by_ledger = {
        name: len(block["indicators"]) for name, block in ledgers.items()
    }

    # The model is told the evidence is absent rather than left to infer it from an empty list.
    for name, block in ledgers.items():
        if not block["indicators"]:
            block["note"] = (
                "No indicator resolved for this ledger. Nothing is known about it "
                "from the numbers this run; judge it from the articles alone, and "
                "do not read the absence as a good result."
            )

    return {
        "ledgers": ledgers,
        "resolution": {
            "expected_by_ledger": expected_by_ledger,
            "resolved_by_ledger": resolved_by_ledger,
            "empty_ledgers": [n for n, c in resolved_by_ledger.items() if c == 0],
            "by_source": by_source,
            "dropped": dropped,
            "as_of_schemes": schemes,
            "series": [{"code": e["code"], "period": e["period"], "fetched": e["fetched"]}
                       for block in ledgers.values() for e in block["indicators"]],
            "editions_behind": behind,
        },
    }


# --- What the scorer actually receives --------------------------------------


def build_scoring_payload(
    iso2: str,
    country_name: str,
    *,
    structural: dict[str, Any] | None,
    economics: Economics | dict[str, Any],
    pool_report: PoolReport | dict[str, Any],
    gate: GateResult | dict[str, Any],
    coverage: dict[str, Any],
    full_text_k: int,
    body_cap_chars: int,
    as_of: Any = None,
    mode: str = "named",
    window_days: int = 30,
    masked_publishers: bool = False,
) -> ScorerPayload:
    """Assemble the scorer's user turn, in the order the model reads it.

    Structural facts first (everything after is read against them), then the article
    counts, the digests, the top-k full texts and the coverage components.

    Args:
        iso2: The country's ISO2 code.
        country_name: Its name, written only into a named payload.
        structural: The structural facts, or None (a note then says none are on file).
        economics: Not sent (the data half is scored in code, and the model cited it
            twice when it could see it); taken so the call site stays stable.
        pool_report: The pool report (`per_theme`, `fetched` are read).
        gate: The selection: `selected` (each article is given its id `a1`, `a2`, ...
            in place), `per_theme`, `per_ledger` and `counts`.
        coverage: The coverage components, sent key-sorted.
        full_text_k: How many bodies are sent in full.
        body_cap_chars: How much of each body is read.
        as_of: The run date, written at the top so the model knows what "today" is.
        mode: ``"named"`` or ``"masked"``. Masked (production) has no country block,
            no structural `name`, masked titles, digests and texts, and no publisher.
        window_days: How far back retrieval reached, written at the top.
        masked_publishers: Put the publisher back into a masked payload, for rebuilding
            weeks sent with it.

    Returns:
        The payload; its key order reaches the bytes sent and their stored hash.

    Raises:
        ValueError: If `mode` is unknown, or a masked payload lacks a masked title,
            digest or full text for an article.
    """
    if mode not in ("named", "masked"):
        raise ValueError(f"payload mode must be 'named' or 'masked', not {mode!r}")
    masked = mode == "masked"
    selected = gate["selected"]

    articles = _payload_articles(iso2, selected, masked, masked_publishers)
    title_by_id = {e["id"]: e["title"] for e in articles}

    full_texts = _payload_full_texts(iso2, selected, masked, masked_publishers,
                                     full_text_k, body_cap_chars, title_by_id)

    theme_counts = {
        theme: gate["per_theme"].get(theme, 0)
        for theme in pool_report.get("per_theme", {})
    }

    facts: Any = structural or {
        "note": "No structural facts are on file for this country. Do not "
                "assume a default monetary regime or income level."
    }
    if masked and isinstance(facts, dict):
        facts = {k: v for k, v in facts.items() if k != "name"}

    as_of_text = as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of or "")
    head: dict[str, Any] = {}
    if not masked:
        head["country"] = {"iso2": iso2, "name": country_name}
    head["as_of"] = as_of_text
    head["window"] = f"articles published in the {window_days} days before as_of"

    return {
        **head,
        "structural_facts": facts,
        "article_coverage": {
            "note": "Counts are of articles that passed the relevance gate. A "
                    "zero means no relevant coverage was found for that theme "
                    "this week — it does not mean nothing happened, and it is "
                    "not a good sign.",
            "selected_per_theme": _key_sorted(theme_counts),
            "selected_per_ledger": _key_sorted(gate["per_ledger"]),
            "candidates_fetched": pool_report.get("fetched", 0),
            "passed_the_gate": gate["counts"]["eligible"],
            "selected": gate["counts"]["selected"],
            "budget": gate["counts"]["budget"],
        },
        "articles": articles,
        "full_texts": full_texts,
        "evidence_coverage_components": {
            "note": "Computed from what you were sent. Do not return a coverage "
                    "figure of your own.",
            **_key_sorted(coverage),
        },
    }


def _payload_articles(iso2: str, selected: list[dict[str, Any]], masked: bool,
                      masked_publishers: bool) -> list[PayloadArticle]:
    """Give each selected article its id and return its payload entry, masked or named."""
    articles = []
    for i, a in enumerate(selected, start=1):
        a["id"] = f"a{i}"
        if masked:
            digest = a.get("masked_digest")
            title = (digest or {}).get("masked_title") or a.get("masked_title")
            if a.get("digest") and not digest:
                raise ValueError(f"{iso2} {a['id']}: no masked digest for a masked payload")
            if title is None:
                title = a.get("title") if not a.get("text", "").strip() else None
            if title is None:
                raise ValueError(f"{iso2} {a['id']}: no masked title for a masked payload")
        else:
            digest = a.get("digest")
            title = a.get("title")
        entry = {
            "id": a["id"],
            **({} if masked and not masked_publishers else {"publisher": a.get("source")}),
            "published": (a.get("page_published_at") or a.get("published") or "")[:10],
            "title": title,
            "themes": a.get("themes", []),
            "ledgers": (a.get("relevance") or {}).get("ledgers", []),
            "body_status": a.get("body_status", "title-only"),
        }
        if digest and a.get("digest"):
            entry["digest"] = {
                "what_happened": digest.get("what_happened"),
                "institutions": digest.get("institutions", []),
                "direction": digest.get("direction"),
                "numbers": digest.get("numbers", []),
            }
        articles.append(entry)
    return articles


def _payload_full_texts(iso2: str, selected: list[dict[str, Any]], masked: bool, masked_publishers: bool,
                        full_text_k: int, body_cap_chars: int,
                        title_by_id: dict[str, str]) -> list[PayloadFullText]:
    """Return the first `full_text_k` bodies marked full or clipped, cut to `body_cap_chars`."""
    # Marked, not first k by rank: a body the digest called partial or not_article gives way to the next.
    full_texts = []
    for a in [a for a in selected if a.get("body_status") in ("full", "clipped")][:full_text_k]:
        body = (a.get("text") or "")[:body_cap_chars]
        if not body.strip():
            continue
        if masked:
            text = a.get("masked_text")
            if not text:
                raise ValueError(f"{iso2} {a['id']}: no masked full text for a masked payload")
        else:
            text = body
        full_texts.append({
            "id": a["id"],
            "title": title_by_id[a["id"]],
            **({} if masked and not masked_publishers else {"publisher": a.get("source")}),
            "body_status": a.get("body_status"),
            "chars_read": len(body),
            "chars_original": a.get("body_chars_original"),
            "text": text,
        })
    return full_texts


def _key_sorted(value: Any) -> Any:
    """Return `value` with every dict's keys in sorted order, all the way down.

    These blocks come back from the manifest through Postgres `jsonb`, which keeps
    its own key order; in a fixed order a payload rebuilt from the record is byte-identical.
    """
    if isinstance(value, dict):
        return {k: _key_sorted(value[k]) for k in sorted(value)}
    return value


# --- How big the thing is ---------------------------------------------------

def count_tokens(text: str, model: str = "gpt-4o-2024-08-06") -> dict[str, Any]:
    """Return a token count and how it was arrived at.

    Falls back to a characters-over-four estimate without `tiktoken`, and says so:
    an estimate must never be read as a measurement.

    Args:
        text: The text to count.
        model: The model whose tokenizer is used; unknown ones fall back to `o200k_base`.

    Returns:
        `{"tokens", "method"}`.
    """
    try:
        import tiktoken

        try:
            enc = tiktoken.encoding_for_model(model)
        except KeyError:
            enc = tiktoken.get_encoding("o200k_base")
        return {"tokens": len(enc.encode(text)), "method": f"tiktoken/{enc.name}"}
    except Exception:
        return {"tokens": round(len(text) / 4), "method": "estimate (chars/4)"}
