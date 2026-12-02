"""The validator, from the side of `combine`: what may reach the arithmetic.

A level let through is 25 × level of a ledger's news half, an event three points of `score_3m`: each rule moves a score.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Any

import pytest

import support
from backend.llm import instrument
from backend.llm.outlook import validate as outlook_validate
from backend.llm import validate as v

RUN = dt.date(2026, 11, 29)
ARTICLE = ("Ministers said on Tuesday the central bank will raise its policy rate "
           "after the “extraordinary” budget vote on 15 December; the opposition — "
           "which lost the vote — called it reckless.")


def _check(answer: Any, *, texts: dict[str, str] | None = None, title_only: Iterable[str] = (),
           ids: Iterable[str] = ("a1", "a2")) -> v.ValidationResult:
    """Return the validator's verdict on `answer`, with articles `ids` sent on `RUN`."""
    return v.validate(answer, article_ids=list(ids), run_date=RUN, texts=texts, title_only=list(title_only))


def _one(level: int | None = 2, evidence: Iterable[str] = ("a1",), quote: str = "") -> dict[str, Any]:
    """Return a raw answer with only F1 levelled."""
    return support.raw_answer(RUN, F1={"level": level, "evidence": list(evidence), "quote": quote, "note": ""})


# --- Evidence ----------------------------------------------------------------

@pytest.mark.parametrize("evidence, kept, level", [
    (["a1"], ["a1"], 2),
    (["a1", "a9"], ["a1"], 2),          # an id never sent is dropped, the rest stands
    (["a9"], [], None),                 # nothing sent is cited: the level goes
    (["a1", "a1"], ["a1"], 2),          # duplicates count once
    (["FP.CPI.TOTL.ZG"], [], None),     # an indicator is not an article
    ([], [], None),                     # no evidence at all
])
def test_evidence_must_be_article_ids_that_were_sent(evidence: list[str], kept: Any, level: int | None) -> None:
    got = _check(_one(evidence=evidence))["answer"]["questions"]["F1"]
    assert (got["evidence"], got["level"]) == (kept, level)


@pytest.mark.parametrize("level", [0, 1, 4])
def test_a_level_with_no_evidence_is_null_whatever_the_level(level: int | None) -> None:
    """Not only 0: any level with nothing behind it is the model's reputation
    of the country, which the prompt forbids."""
    got = _check(_one(level=level, evidence=[]))
    assert got["answer"]["questions"]["F1"]["level"] is None
    assert got.counts["levels_nulled_no_evidence"] == 1


# --- The quote check ---------------------------------------------------------

@pytest.mark.parametrize("quote, found", [
    ("will raise its policy rate", True),                          # exact substring
    ("WILL RAISE ITS POLICY RATE", True),                          # case
    ('the "extraordinary" budget vote on 15 December', True),     # curly quotes straightened
    ("the opposition - which lost the vote - called", True),      # dashes straightened
    ("  will   raise\nits policy rate.  ", True),                  # whitespace and edge punctuation
    ("raise its rate", False),                                     # three words, and not in the article
    ("raise its policy", False),                                   # three words copied exactly: still below the floor
    ("will raise its policy", True),                               # four
    ("will cut its policy rate", False),                           # not in the article
    ("policy rate after the budget", False),                       # words present, not contiguous
    ("", False),
])
def test_a_quote_must_be_four_words_copied_from_a_cited_article(quote: str, found: bool) -> None:
    assert v.QUOTE_MIN_WORDS == 4 and v.QUOTE_MATCH == "exact"
    got = _check(_one(quote=quote), texts={"a1": ARTICLE, "a2": "Unrelated text about weather."})
    assert (got["answer"]["questions"]["F1"]["level"] is not None) is found
    assert got.counts["levels_nulled_quote_not_found"] == (0 if found else 1)


def test_a_quote_from_an_article_the_level_does_not_cite_does_not_count() -> None:
    got = _check(_one(evidence=["a2"], quote="will raise its policy rate"),
                 texts={"a1": ARTICLE, "a2": "Unrelated text about the weather this week."})
    assert got["answer"]["questions"]["F1"]["level"] is None


def test_the_quote_check_runs_in_production_scoring() -> None:
    """`score_country` passes the payload's texts, so the check is live."""
    from backend.llm import scorer

    payload = {"as_of": RUN.isoformat(), "articles": [
        {"id": "a1", "title": "Rates", "body_status": "full", "digest": {"what_happened": ARTICLE}}]}
    raw = _one(quote="the central bank will cut rates sharply")
    client = support.FakeStructured([raw])
    got = scorer.score_country(iso2="PT", payload=payload, article_ids=["a1"],
                                      run_date=RUN, structured=client)
    assert got["answer"]["questions"]["F1"]["level"] is None
    assert got["counts"]["levels_nulled_quote_not_found"] == 1


# --- Headline-only evidence --------------------------------------------------

@pytest.mark.parametrize("evidence, title_only, level", [
    (["a1"], ["a1"], None),             # only a headline behind it: null
    (["a1", "a2"], ["a1"], 2),          # one full article is enough
    (["a1", "a2"], ["a1", "a2"], None),
])
def test_a_level_resting_only_on_headlines_is_null(evidence: list[str], title_only: list[str], level: int | None) -> None:
    got = _check(_one(evidence=evidence), title_only=title_only)
    assert got["answer"]["questions"]["F1"]["level"] == level
    assert got.counts["levels_nulled_title_only"] == (1 if level is None else 0)


def test_title_only_ids_are_the_articles_sent_without_a_body() -> None:
    payload = {"articles": [{"id": "a1", "body_status": "title-only"}, {"id": "a2", "body_status": "full"},
                            {"id": "a3"}]}
    assert v.title_only_ids(payload) == ["a1", "a3"]


# --- Scheduled events --------------------------------------------------------

def _event(date: str, *, event: str = "budget vote", aid: str = "a1") -> dict[str, Any]:
    """Return a scheduled event dated `date`, citing `aid`."""
    return {"article_id": aid, "date": date, "event": event, "question": "O2", "direction": "up"}


@pytest.mark.parametrize("date, kept, problem", [
    ("2026-12-15", True, None),
    ("2026-11-29", False, "past"),                     # the run date itself is not ahead
    ("2026-11-01", False, "past"),
    ("2027-02-27", True, None),                        # run date + 90
    ("2027-02-28", False, "beyond horizon"),           # run date + 91
    ("15 December 2026", False, "unparseable date"),   # ISO only
    ("2026-12-5", False, "unparseable date"),
    ("2026-13-01", False, "unparseable date"),
    ("2026-12-15T00:00", False, "unparseable date"),
    ("20261215", False, "unparseable date"),           # ISO basic format: not the schema's pattern
    ("2026-W51-2", False, "unparseable date"),         # an ISO week date, ten characters long
])
def test_an_event_date_is_strict_iso_and_inside_90_days(date: str, kept: Any, problem: str | None) -> None:
    assert instrument.SCORING["event_horizon_days"] == 90
    answer = support.raw_answer(RUN, scheduled_events=[_event(date)])
    got = _check(answer)
    assert bool(got["answer"]["scheduled_events"]) is kept
    if problem:
        assert [x["problem"] for x in got.violations if x["field"].startswith("scheduled")] == [problem]


def test_the_schema_pattern_for_event_dates_is_iso() -> None:
    import re
    pattern = instrument.EVENT_DATE_CONSTRAINT["pattern"]
    assert re.fullmatch(pattern, "2026-12-15")
    assert not re.fullmatch(pattern, "15 December 2026")


@pytest.mark.parametrize("text, kept", [
    ("The vote is on 15 December.", True),
    ("The vote is on December 15th.", True),
    ("Scheduled for Dec. 15, 2026.", True),
    ("Due in December 2026.", True),                  # month-year is enough
    ("Set for 2026-12-15.", True),
    ("Set for 15/12/2026.", True),
    ("The vote is in December.", False),               # a month alone is not a date
    ("The vote is on 16 December.", False),
    ("Expected in 2026.", False),
])
def test_an_event_date_must_be_written_in_its_article(text: str, kept: Any) -> None:
    answer = support.raw_answer(RUN, scheduled_events=[_event("2026-12-15")])
    got = _check(answer, texts={"a1": text})
    assert bool(got["answer"]["scheduled_events"]) is kept


@pytest.mark.parametrize("pattern", v.ROUTINE_DEADLINE_PATTERNS)
def test_a_routine_deadline_is_not_a_scheduled_event(pattern: str) -> None:
    sample = {"release of .* data": "release of trade data"}.get(pattern, pattern)
    answer = support.raw_answer(RUN, scheduled_events=[_event("2026-12-15", event=f"The {sample} for banks")])
    got = _check(answer)
    assert got["answer"]["scheduled_events"] == []
    assert got.counts["events_dropped_routine_deadline"] == 1


@pytest.mark.parametrize("event", ["presidential election", "central bank rate decision",
                                   "constitutional court ruling", "general strike", "sanctions vote"])
def test_a_consequential_dated_event_is_not_routine(event: str) -> None:
    answer = support.raw_answer(RUN, scheduled_events=[_event("2026-12-15", event=event)])
    assert _check(answer)["answer"]["scheduled_events"]


# --- The outlook's own contract ---------------------------------------------

def _outlook(**over: Any) -> dict[str, Any]:
    """Return a minimal valid outlook answer, `over` applied."""
    h ={"direction": "flat", "score_low": 40, "score_high": 50,
         "p_band": {"low": 0.1, "elevated": 0.8, "high": 0.1}}
    base = {"horizon_4w": dict(h), "horizon_12w": dict(h),
            "ledger_direction": {k: "flat" for k in instrument.LEDGER_FIELDS},
            "drivers": [], "key_uncertainties": [], "confidence": 0.6,
            "base_case": "", "upside_risk": "", "downside_risk": "", "changes_since_last": "",
            "headed_text": "Flat, 40-50.", "watch_resolutions": [], "new_watch": []}
    base.update(over)
    return base


@pytest.mark.parametrize("due, kept", [
    ("2026-12-15", True),
    ("2027-02-27", True),          # run date + 90
    ("2027-02-28", False),         # run date + 91
    ("2026-11-29", False),         # not after the run date
    ("15 Dec 2026", False),        # not ISO
    (None, True),                  # undated: a development
])
def test_an_outlook_watch_item_has_an_iso_due_date_inside_90_days_or_none(due: str | None, kept: Any) -> None:
    w = {"kind": "deadline" if due else "development", "title": "Budget vote", "due_date": due,
         "question": "O2", "direction": "up", "evidence": ["a1"]}
    got = outlook_validate.validate_outlook(_outlook(new_watch=[w]), run_date=RUN, article_ids=["a1"])
    assert bool(got["answer"]["new_watch"]) is kept


def test_an_outlook_cites_only_articles_it_was_sent_and_resolves_only_open_items() -> None:
    driver = {"question": "F1", "ledger": "order", "direction": "up", "why": "x", "evidence": ["a1", "a9"]}
    res = [{"item_id": "w1", "outcome": "happened", "evidence": ["a9"]},
           {"item_id": "w-unknown", "outcome": "happened", "evidence": []}]
    got = outlook_validate.validate_outlook(
        _outlook(drivers=[driver], watch_resolutions=res), run_date=RUN,
        article_ids=["a1"], open_item_ids=["w1", "w2"])
    ans = got["answer"]
    assert ans["drivers"][0]["evidence"] == ["a1"]
    assert ans["drivers"][0]["ledger"] == "friction"          # F1's ledger, corrected
    assert {r["item_id"]: r["outcome"] for r in ans["watch_resolutions"]} == {"w1": "happened", "w2": "still_open"}
    assert ans["watch_resolutions"][0]["evidence"] == []
    assert got["counts"]["watch_resolution_unknown_item"] == 1
