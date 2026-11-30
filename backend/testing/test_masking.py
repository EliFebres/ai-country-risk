"""Masking, from the side of the scorer and the outlook, which must not learn the country.

Every naming term is found, a surviving one raises before sending, a leaking digest is regenerated then redacted.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pytest

import support
from backend.llm import digest, scorer, masking
from backend.llm.outlook import assemble as outlook_assemble
from backend.llm import scorer_payload as payload_builder
from backend.util import roster, gazetteer

ROSTER = [c["iso2"] for c in roster.COUNTRY_ROSTER]
RUN = dt.date(2026, 11, 29)

KINDS = ("names", "aliases", "codes", "demonyms", "cities", "currency", "symbols", "extra", "rival")


def test_every_roster_country_has_a_gazetteer_entry() -> None:
    assert set(ROSTER) <= set(gazetteer.GAZETTEER)


def _sentence(term: str, kind: str) -> str:
    """Return a sentence that uses `term` as a term of its kind would appear."""
    if kind == "symbols":
        return f"The levy is {term}5 million this year."      # flush against the digit
    return f"Reports from {term}, officials said."


@pytest.mark.parametrize("iso2", ROSTER)
def test_the_gazetteer_finds_every_term_that_names_the_country(iso2: str) -> None:
    g = gazetteer.GAZETTEER[iso2]
    terms = [(t, k) for k in KINDS for t in g.get(k, [])]
    if g.get("capital"):
        terms.append((g["capital"], "capital"))
    missed = [t for t, k in terms if not gazetteer.scan(iso2, _sentence(t, k))]
    assert not missed, missed
    # Every other roster country's name is a leak too: "its neighbour Spain".
    others = [n for o in ROSTER if o != iso2 for n in gazetteer.GAZETTEER[o]["names"][:1]]
    assert all(gazetteer.scan(iso2, f"Talks with {n} stalled.") for n in others)


@pytest.mark.parametrize("iso2, text", [
    ("PT", "a fine of €5bn"),
    ("PT", "€5"),
    ("BR", "a deal worth R$10 billion"),
    ("BR", "R$ 10"),
    ("KW", "a contract of KD3m"),
    ("KW", "KD 3m"),
    ("ZA", "R5 billion"),
])
def test_a_currency_symbol_flush_against_digits_is_found(iso2: str, text: str) -> None:
    assert gazetteer.scan(iso2, text)


@pytest.mark.parametrize("iso2, text", [
    ("KW", "KD the committee said"),      # letters that only mean money before a number
    ("ZA", "R and D spending"),
])
def test_a_money_abbreviation_without_a_number_is_not_a_leak(iso2: str, text: str) -> None:
    assert not [h for h in gazetteer.scan(iso2, text) if h[1] == "symbol"]


@pytest.mark.parametrize("phrase", gazetteer.EXEMPT_PHRASES)
def test_the_dollar_phrases_the_masked_text_is_told_to_write_are_exempt(phrase: str) -> None:
    text = f"Exports rose to 5 billion {phrase} last year." if phrase not in ("US$",) else "Exports rose to US$5bn."
    assert gazetteer.scan("PT", text) == []
    assert gazetteer.redact("PT", text)[0] == text
    # ...except when the subject is the United States.
    assert gazetteer.scan("US", text)


def test_a_payload_about_to_be_sent_with_a_surviving_term_raises() -> None:
    clean = {"articles": [{"title": "[The country] raises rates", "digest": {"what_happened": "Rates rose."}}]}
    gazetteer.assert_clean("PT", clean)
    leaking = {"articles": [{"title": "Rates rise in Lisbon", "digest": {"what_happened": "Rates rose."}}]}
    with pytest.raises(gazetteer.MaskLeak):
        gazetteer.assert_clean("PT", leaking)
    with pytest.raises(gazetteer.MaskLeak):
        gazetteer.assert_clean("PT", {"deep": [{"nested": ["the Portuguese government"]}]})


def test_the_scorer_refuses_to_send_a_masked_payload_that_leaks() -> None:
    client = support.FakeStructured([support.raw_answer(RUN)])
    payload = {"as_of": RUN.isoformat(), "articles": [{"id": "a1", "title": "Lisbon protests"}]}
    with pytest.raises(gazetteer.MaskLeak):
        scorer.score_country(iso2="PT", payload=payload, article_ids=["a1"], run_date=RUN,
                                    structured=client, masked=True)
    assert client.prompts == []          # nothing was sent


# --- Regenerate, then replace ------------------------------------------------

ARTICLE = [{"publisher_link": "https://x.example/1", "title": "Lisbon protests grow",
            "text": "Thousands marched in Lisbon against the Portuguese budget. " * 10}]


def _digest(what: str) -> dict[str, Any]:
    """Return a masked digest saying `what`."""
    return {"what_happened": what, "institutions": [], "direction": "up", "numbers": [],
            "masked_title": "Protests grow", "body_quality": "full"}


@pytest.mark.parametrize("second, regenerated_clean", [
    (_digest("Thousands marched against the budget."), True),
    (_digest("Thousands marched in Lisbon again."), False),
])
def test_a_leaking_digest_is_regenerated_once_then_redacted_by_code(second: dict[str, Any], regenerated_clean: bool) -> None:
    first = _digest("Thousands marched in Lisbon against the Portuguese budget.")
    client = support.FakeStructured([first, second])
    got = masking.masked_digest_articles(ARTICLE, iso2="PT", country_name="Portugal",
                                             structured=client, use_cache=False)
    d = got["digests"]["https://x.example/1"]
    assert len(client.prompts) == 2
    assert "Lisbon" in client.prompts[1][0].content.split("Your previous answer named these terms")[1]
    assert got["mask"]["regenerated"] == 1
    assert gazetteer.payload_leaks("PT", {k: v for k, v in d.items() if k != "mask_redacted"}) == []
    assert (got["mask"]["replaced_by_code"] == 0) is regenerated_clean


# --- What the masked payloads carry ------------------------------------------

def _gate() -> dict[str, Any]:
    """Return a gate result selecting one Portuguese article, its digests leaking and masked."""
    items =[{"publisher_link": "https://pub.example/1", "title": "Lisbon budget vote",
              "source": "Portugal News", "published": "2026-11-20", "themes": ["friction"],
              "relevance": {"ledgers": ["friction"]}, "body_status": "full", "body_quality": "full",
              "text": "Full body. " * 60, "digest": _digest("Budget vote in Lisbon."),
              "masked_digest": _digest("Budget vote in [the capital]."), "masked_title": "Budget vote",
              "masked_text": "The [the country] parliament voted."}]
    return {"selected": items, "per_theme": {"friction": 1}, "per_ledger": {"friction": 1},
            "counts": {"eligible": 1, "selected": 1, "budget": 20}}


def _keys(value: Any, out: set[str] | None = None) -> set[str]:
    """Return every dict key anywhere in `value`."""
    out =set() if out is None else out
    if isinstance(value, dict):
        for k, v in value.items():
            out.add(k)
            _keys(v, out)
    elif isinstance(value, list):
        for v in value:
            _keys(v, out)
    return out


def _strings(value: Any) -> Iterator[str]:
    """Yield every string value anywhere in `value`."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def test_the_masked_scorer_payload_has_no_publisher_and_no_country_field() -> None:
    facts = {"name": "Portugal", "income_group": "High income", "regime": "euro area"}
    kw = dict(structural=facts, economics={}, pool_report={"per_theme": {"friction": 1}, "fetched": 1},
              coverage={"components": {}}, full_text_k=3, body_cap_chars=digest.BODY_CAP_CHARS,
              as_of=RUN)
    masked = payload_builder.build_scoring_payload("PT", "Portugal", mode="masked", gate=_gate(), **kw)
    keys = _keys(masked)
    assert "publisher" not in keys and "country" not in keys and "name" not in keys
    assert not any(s in ("PT", "Portugal") for s in _strings(masked))
    assert gazetteer.payload_leaks("PT", masked) == []
    named = payload_builder.build_scoring_payload("PT", "Portugal", mode="named", gate=_gate(), **kw)
    assert named["country"] == {"iso2": "PT", "name": "Portugal"}   # the twin is named, and is never sent


def test_the_outlook_payload_has_no_publisher_and_no_country_term(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.data_upsert import store
    from backend.llm.forecast import noise as forecast_noise

    snapshot = {"run_date": RUN, "score_12m": 40, "score_3m": 41, "manifest": {
        "selected": [{"id": "a1", "url": "https://pub.example/1", "themes": ["friction"], "body_status": "full"}],
        "scoring": {"questions": {"F1": {"level": 2, "evidence": ["a1"], "quote": "in Lisbon, ministers said",
                                         "note": "Portuguese budget"}}}}}
    monkeypatch.setattr(store, "read_snapshot", lambda iso2, d: snapshot)
    monkeypatch.setattr(store, "read_recent_snapshots", lambda *a, **kw: [])
    monkeypatch.setattr(store, "read_snapshot_series", lambda *a, **kw: [])
    monkeypatch.setattr(store, "read_articles", lambda urls: {"https://pub.example/1": {
        "title": "Lisbon budget vote", "publisher": "Portugal News", "published_at": "2026-11-20"}})
    monkeypatch.setattr(store, "read_watch_items", lambda *a, **kw: [])
    monkeypatch.setattr(store, "read_latest_artifact", lambda **kw: None)
    monkeypatch.setattr(outlook_assemble, "_calendar_rows", lambda iso2, d: ([], "none"))
    monkeypatch.setattr(outlook_assemble, "_block_memory", lambda iso2, d: ({"note": "Last week in Porto."}, None))
    monkeypatch.setattr(outlook_assemble, "_block_trend", lambda *a: {"note": "Escudo memories"})
    monkeypatch.setattr(outlook_assemble, "_block_data", lambda *a: {"indicators": []})
    monkeypatch.setattr(outlook_assemble, "_block_dated", lambda *a: {"scheduled_events_this_week": [],
                                                             "open_calendar_items": []})
    monkeypatch.setattr(outlook_assemble, "_block_base_rates", lambda *a: {"snapshots_on_record": 0})
    monkeypatch.setattr(forecast_noise, "noise_floor", lambda *a, **kw: {"floor_in_use": 1})

    got = outlook_assemble.assemble_outlook_payload("PT", RUN)
    payload = got["payload"]
    assert got["manifest"]["redactions"]          # the terms were there, and were replaced
    assert "publisher" not in _keys(payload) and "country" not in _keys(payload)
    assert gazetteer.payload_leaks("PT", payload) == []
    assert not any(s in ("PT", "Portugal") for s in _strings(payload))


SPILLOVER_LINE = ('If the article is mainly about a country other than the one it was retrieved for, say so in the '
                  'first words of what_happened, by its relation ("In a major trading partner, ...", '
                  '"In a neighbouring country, ...").')


def test_a_masked_digest_of_another_countrys_article_is_told_to_open_with_the_relation() -> None:
    prompt = masking.MASKED_DIGEST_PROMPT
    assert masking.MASK_BLOCK + " " + SPILLOVER_LINE + "\n\n" in prompt
    assert SPILLOVER_LINE not in masking.REWRITE_PROMPT
