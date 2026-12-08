"""What the scorer reads, from the consumer's side: gate, selection, digests, economics, census, validator, prompts.

A gate label is asserted to *exclude* an article from the scorer's input, not merely to have been produced.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any, NoReturn

import pytest

from backend.llm import gate as gate_mod, selection as selection_mod, stories as stories_mod
from backend.util import usage


def _article(url: str, title: str, *, publisher: str = "Reuters", published: str = "2026-09-20T00:00:00Z",
             themes: Iterable[str] = ("broad",)) -> dict[str, Any]:
    """Return a fetched article as the gate and selection see it."""
    return {
        "publisher_link": url,
        "link": url,
        "title": title,
        "source": publisher,
        "published": published,
        "summary": title,
        "themes": list(themes),
    }


def _labels(pairs: Iterable[tuple[dict[str, Any], str, Iterable[str]]], iso2: str = "PT") -> dict[str, dict[str, Any]]:
    """Return a gate labels map from ``[(article, label, ledgers), ...]``."""
    out = {}
    for article, label, ledgers in pairs:
        out[gate_mod.relevance_key(article, iso2)] = {
            "label": label,
            "reason": "because",
            "ledgers": list(ledgers),
        }
    return out


class TestPromptVersion:
    def test_the_version_is_the_prompt_s_own_hash(self) -> None:
        """Editing the prompt and forgetting to bump a version number is how a
        cache serves answers to a question nobody is asking any more."""
        from backend.util.hashing import content_hash

        assert gate_mod.RELEVANCE_PROMPT_VERSION == content_hash(gate_mod.RELEVANCE_PROMPT)


class TestRelevanceKey:
    def test_the_same_article_has_a_different_key_per_country(self) -> None:
        """A German election story that mentions Portugal once is relevant for
        Germany and irrelevant for Portugal, so one row per text would be wrong."""
        a = _article("http://x/1", "German coalition collapses")
        assert gate_mod.relevance_key(a, "DE") != gate_mod.relevance_key(a, "PT")

    def test_the_same_article_and_country_is_stable(self) -> None:
        a = _article("http://x/1", "Rates rise")
        assert gate_mod.relevance_key(a, "PT") == gate_mod.relevance_key(dict(a), "PT")


class TestSelectionEligibility:
    def test_an_irrelevant_article_never_reaches_the_scorer(self) -> None:
        """The consumer-side assertion: the label is acted on."""
        good = _article("http://x/1", "Prosecutions collapsing")
        bad = _article("http://x/2", "School shooting in Porto")
        labels = _labels([
            (good, "relevant", ["order"]),
            (bad, "irrelevant", []),
        ])
        out = selection_mod.select([good, bad], labels, "PT")
        assert [a["title"] for a in out["selected"]] == ["Prosecutions collapsing"]

    def test_nothing_tops_up_from_ineligible_articles(self) -> None:
        """If six qualify, six are scored: the budget is never padded from rejects."""
        good = [_article(f"http://g/{i}", f"Structural {i}") for i in range(6)]
        bad = [_article(f"http://b/{i}", f"Match report {i}") for i in range(40)]
        labels = _labels(
            [(a, "relevant", ["friction"]) for a in good]
            + [(a, "irrelevant", []) for a in bad]
        )
        out = selection_mod.select(good + bad, labels, "PT")
        assert out["counts"]["selected"] == 6
        assert out["counts"]["budget"] == 20

    def test_an_article_the_gate_never_answered_on_is_not_admitted(self) -> None:
        """A failed call must not read as a pass."""
        a = _article("http://x/1", "Unclassified")
        out = selection_mod.select([a], {}, "PT")
        assert out["selected"] == []
        assert out["rejected"][0]["label"] == "unclassified"

    def test_rejections_are_recorded_with_their_reason(self) -> None:
        """Without the record nobody can ask later whether the gate judged well."""
        bad = _article("http://x/2", "Benfica win 3-1")
        labels = _labels([(bad, "irrelevant", [])])
        out = selection_mod.select([bad], labels, "PT")
        r = out["rejected"][0]
        assert r["title"] == "Benfica win 3-1"
        assert r["label"] == "irrelevant"
        assert r["reason"] == "because"
        assert r["url"] == "http://x/2"


class TestSelectionOrder:
    def test_a_high_impact_event_is_read_first(self) -> None:
        """A coup or a default takes the full-text slots before anything else."""
        trend = _article("http://x/1", "Inflation easing over four quarters",
                         published="2026-09-21T00:00:00Z")
        coup = _article("http://x/2", "Government falls",
                        published="2026-09-01T00:00:00Z")
        labels = _labels([(trend, "relevant", ["friction"]), (coup, "relevant", ["order"])])
        labels[gate_mod.relevance_key(coup, "PT")]["high_impact_event"] = True
        out = selection_mod.select([trend, coup], labels, "PT")
        assert out["selected"][0]["title"] == "Government falls"

    def test_the_budget_spreads_across_ledgers_rather_than_one_story(self) -> None:
        """Twenty newest on a busy country can be eight versions of one event."""
        friction = [
            _article(f"http://f/{i}", f"Tax story {i}", published=f"2026-09-{20-i:02d}T00:00:00Z")
            for i in range(10)
        ]
        edge = [
            _article(f"http://e/{i}", f"Education story {i}", published="2026-08-01T00:00:00Z")
            for i in range(3)
        ]
        labels = _labels(
            [(a, "relevant", ["friction"]) for a in friction]
            + [(a, "relevant", ["edge"]) for a in edge]
        )
        out = selection_mod.select(friction + edge, labels, "PT", budget=6)
        assert out["per_ledger"]["edge"] == 3, out["per_ledger"]
        assert out["per_ledger"]["friction"] == 3

    def test_an_empty_ledger_is_skipped_and_counted_as_zero(self) -> None:
        """Round-robin is not a floor: it never admits anything ineligible."""
        a = _article("http://x/1", "Only friction here")
        labels = _labels([(a, "relevant", ["friction"])])
        out = selection_mod.select([a], labels, "PT")
        assert out["per_ledger"] == {"friction": 1, "order": 0, "information": 0, "edge": 0}

    def test_a_relevant_article_with_no_ledger_is_still_selectable(self) -> None:
        """Eligible is eligible; it follows the ledgered ones rather than vanishing."""
        a = _article("http://x/1", "Structural but unledgered")
        labels = _labels([(a, "relevant", [])])
        out = selection_mod.select([a], labels, "PT")
        assert len(out["selected"]) == 1

    def test_one_outlet_cannot_take_the_whole_budget(self) -> None:
        many = [_article(f"http://r/{i}", f"Reuters piece {i}", publisher="Reuters")
                for i in range(5)]
        one = [_article("http://b/1", "Bloomberg piece", publisher="Bloomberg")]
        labels = _labels([(a, "relevant", ["order"]) for a in many + one])
        out = selection_mod.select(many + one, labels, "PT", budget=2)
        pubs = {a["source"] for a in out["selected"]}
        assert pubs == {"Reuters", "Bloomberg"}

    def test_the_order_is_deterministic_for_a_given_eligible_set(self) -> None:
        arts = [_article(f"http://x/{i}", f"Story {i}", published="2026-09-20T00:00:00Z")
                for i in range(8)]
        labels = _labels([(a, "relevant", ["order"]) for a in arts])
        first = [a["title"] for a in selection_mod.select(arts, labels, "PT", budget=4)["selected"]]
        again = [a["title"] for a in selection_mod.select(arts, labels, "PT", budget=4)["selected"]]
        assert first == again

    def test_more_eligible_articles_never_produce_fewer_selected(self) -> None:
        pool = []
        labels = {}
        previous = 0
        for i in range(25):
            a = _article(f"http://x/{i}", f"Story {i}",
                         published=f"2026-09-{(i % 28) + 1:02d}T00:00:00Z")
            pool.append(a)
            labels.update(_labels([(a, "relevant", [gate_mod.LEDGERS[i % 4]])]))
            n = selection_mod.select(pool, labels, "PT")["counts"]["selected"]
            assert n >= previous, f"adding article {i} reduced selection {previous} -> {n}"
            previous = n
        assert previous == 20


class TestClassifyCaching:
    def test_a_fully_cached_country_makes_no_model_call(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A same-day re-run should cost almost nothing. If it still calls, the
        cache is decoration."""
        arts = [_article(f"http://x/{i}", f"Story {i}") for i in range(3)]
        keys = [gate_mod.relevance_key(a, "PT") for a in arts]

        monkeypatch.setattr(
            gate_mod.store,
            "read_artifacts",
            lambda hashes, **kw: {
                k: {"label": "relevant", "reason": "r", "ledgers": ["order"]}
                for k in keys
            },
        )

        def boom(*a: Any, **kw: Any) -> NoReturn:
            raise AssertionError("constructed a model client for a fully cached country")

        monkeypatch.setattr(gate_mod.client, "ChatOpenAI", boom)

        out = gate_mod.classify(arts, "Portugal", "PT")
        assert len(out) == 3
        assert all(v["cached"] for v in out.values())

    def test_a_cache_outage_does_not_stop_the_run(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def down(*a: Any, **kw: Any) -> NoReturn:
            raise RuntimeError("cache unavailable")

        monkeypatch.setattr(gate_mod.store, "read_artifacts", down)
        monkeypatch.setattr(gate_mod.os, "getenv", lambda *a: None)  # no key -> no calls
        out = gate_mod.classify([_article("http://x/1", "T")], "Portugal", "PT")
        assert out == {}


class TestUsageMeter:
    def test_an_unknown_model_is_not_free(self) -> None:
        """"The run was free" is the one wrong answer a cost meter must never give."""
        with pytest.raises(KeyError, match="no price"):
            usage.cost_usd("some-model-nobody-priced", 1000, 1000)

    def test_a_projection_over_the_cap_raises_rather_than_warns(self) -> None:
        with pytest.raises(usage.BudgetExhausted):
            usage.project("big step", model="gpt-4o-2024-08-06", calls=1_000_000,
                          input_tokens_per_call=1000, output_tokens_per_call=1000,
                          cap_usd=20.0)

    def test_a_response_with_no_usage_is_counted_as_unmetered_not_as_free(self) -> None:
        m = usage.Meter()
        assert m.add_response("gpt-4o-mini-2024-07-18", {"parsed": {}}) is False
        assert m.unmetered_calls == 1
        assert m.spend_usd == 0.0

    def test_usage_is_read_from_the_raw_message(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class Raw:
            usage_metadata = {"input_tokens": 1000, "output_tokens": 100}

        m = usage.Meter()
        assert m.add_response("gpt-4o-mini-2024-07-18", {"raw": Raw(), "parsed": {}}) is True
        assert m.input_tokens == 1000 and m.output_tokens == 100
        assert m.spend_usd == pytest.approx(0.00021)

    def test_the_cap_is_actually_checkable(self) -> None:
        m = usage.Meter()
        m.add("gpt-4o-2024-08-06", 10_000_000, 0)
        with pytest.raises(usage.BudgetExhausted):
            m.check(20.0)


class TestDuplicateStoryReport:
    def test_the_same_story_from_two_outlets_is_reported(self) -> None:
        sel = [
            _article("http://a/1", "Central bank raises rates sharply", publisher="Reuters"),
            _article("http://b/1", "Central bank raises rates sharply", publisher="AP"),
            _article("http://c/1", "Education spending falls again", publisher="FT"),
        ]
        rep = stories_mod.duplicate_story_report(sel)
        assert rep["duplicated_slots"] == 1
        assert len(rep["clusters"]) == 1

    def test_distinct_stories_are_not_clustered(self) -> None:
        sel = [
            _article("http://a/1", "Central bank raises rates"),
            _article("http://b/1", "Education spending falls"),
        ]
        assert stories_mod.duplicate_story_report(sel)["duplicated_slots"] == 0

# ---------------------------------------------------------------------------
# Stage one: the digest engine.
# ---------------------------------------------------------------------------

from backend.llm import digest  # noqa: E402


class _Raw:
    """The raw message a structured call returns beside the parsed answer."""

    def __init__(self, finish_reason: str = "stop", usage: dict[str, int] | None = None) -> None:
        self.response_metadata = {"finish_reason": finish_reason}
        self.usage_metadata = usage or {"input_tokens": 100, "output_tokens": 20}


class _FakeStructured:
    """Replays a scripted list of (finish_reason, parsed) responses."""

    def __init__(self, script: Iterable[tuple[str, Any]]) -> None:
        self.script = list(script)
        self.prompts: list[str] = []

    def invoke(self, messages: list[Any]) -> dict[str, Any]:
        """Record the prompt text and return (or raise) the next scripted response."""
        self.prompts.append(messages[0].content)
        finish, parsed = self.script.pop(0)
        if isinstance(parsed, Exception):
            raise parsed
        return {"raw": _Raw(finish), "parsed": parsed}


def _digest(what: str = "Rates rose.") -> dict[str, Any]:
    """Return a parsed digest."""
    return {"what_happened": what, "institutions": ["Banco de Portugal"],
            "direction": "deteriorating", "numbers": ["inflation 4.2%"]}


class TestDigestPrompt:
    def test_the_version_is_the_prompt_s_own_hash(self) -> None:
        from backend.util.hashing import content_hash

        assert digest.DIGEST_PROMPT_VERSION == content_hash(digest.DIGEST_PROMPT)


class TestBodyStatus:
    def test_an_article_with_no_body_is_title_only(self) -> None:
        assert digest.body_status_for({"text": ""}, full_text=False)[0] == "title-only"

    def test_an_article_that_was_only_digested_says_so(self) -> None:
        body = "b" * digest.WALL_MIN_CHARS
        got = digest.body_status_for({"text": body}, full_text=False)
        assert got[0] == "digest-only"

    def test_a_short_body_read_in_full_is_full(self) -> None:
        """Short, but over the wall floor: under it the body
        reads as title-only whatever the digest said."""
        body = "s" * digest.WALL_MIN_CHARS
        status, clipped, original = digest.body_status_for(
            {"text": body}, full_text=True
        )
        assert (status, clipped) == ("full", False)
        assert original == len(body)
        assert digest.body_status_for({"text": "short body"}, full_text=True)[0] == "title-only"

    def test_a_long_body_read_in_full_is_clipped_and_says_how_long_it_was(self) -> None:
        body = "x" * (digest.BODY_CAP_CHARS + 500)
        status, clipped, original = digest.body_status_for(
            {"text": body}, full_text=True
        )
        assert (status, clipped) == ("clipped", True)
        assert original == digest.BODY_CAP_CHARS + 500


class TestDigestRetry:
    def test_a_clean_digest_takes_one_call(self) -> None:
        fake = _FakeStructured([("stop", _digest())])
        got = digest.digest_text("body", structured=fake)
        assert got["what_happened"] == "Rates rose."
        assert "truncated_retry" not in got
        assert len(fake.prompts) == 1

    def test_hitting_the_ceiling_retries_once_on_a_shorter_slice(self) -> None:
        """The failure this bounds: an ordinary input running to the output
        ceiling and producing nothing."""
        fake = _FakeStructured([("length", None), ("stop", _digest())])
        body = "y" * 20_000
        got = digest.digest_text(body, structured=fake)
        assert got["truncated_retry"] is True
        assert len(fake.prompts) == 2
        assert len(fake.prompts[1]) < len(fake.prompts[0])


    def test_two_failures_give_up_rather_than_inventing_a_digest(self) -> None:
        fake = _FakeStructured([("length", None), ("length", None)])
        assert digest.digest_text("body", structured=fake) is None

    def test_a_raising_call_is_retried_then_given_up_on(self) -> None:
        fake = _FakeStructured([("stop", RuntimeError("boom")), ("stop", _digest())])
        assert digest.digest_text("body", structured=fake)["what_happened"]

    def test_usage_is_metered_on_every_attempt(self) -> None:
        m = usage.Meter()
        fake = _FakeStructured([("length", None), ("stop", _digest())])
        digest.digest_text("body", structured=fake, meter=m)
        assert m.calls == 2


class TestDigestArticles:
    def test_a_cached_digest_is_served_without_a_call(self, monkeypatch: pytest.MonkeyPatch) -> None:
        art = _article("http://x/1", "T")
        art["text"] = "the body"
        from backend.util.hashing import content_hash

        monkeypatch.setattr(
            digest.store,
            "read_artifacts",
            lambda hashes, **kw: {content_hash("the body"): _digest()},
        )

        def boom(*a: Any, **kw: Any) -> NoReturn:
            raise AssertionError("constructed a client for a cached digest")

        monkeypatch.setattr(digest.client, "ChatOpenAI", boom)

        out = digest.digest_articles([art])
        assert out["counts"]["cached"] == 1
        assert out["counts"]["generated"] == 0
        assert out["digests"]["http://x/1"]["cached"] is True

    def test_an_article_with_no_body_is_counted_not_digested(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def boom(*a: Any, **kw: Any) -> NoReturn:
            raise AssertionError("looked up a digest for an article with no body")

        monkeypatch.setattr(digest.store, "read_artifacts", boom)
        out = digest.digest_articles([_article("http://x/1", "T")])
        assert out["counts"]["no_body"] == 1
        assert out["digests"] == {}


# ---------------------------------------------------------------------------
# The economics block — indicators by ledger, with trajectory and vintage.
# ---------------------------------------------------------------------------

from backend.llm import scorer_payload as payload_mod  # noqa: E402
from backend.util import indicators  # noqa: E402


def _panel(**cols: dict[int, float]) -> dict[str, dict[str, Any]]:
    """Return a data panel from ``COLUMN={year: value}`` series."""
    out = {}
    for col, series in cols.items():
        latest_year = max(series)
        out[col] = {
            "latest": series[latest_year],
            "latest_year": latest_year,
            "series": series,
        }
    return out


class TestEconomicsBlock:
    def test_indicators_arrive_grouped_by_ledger(self) -> None:
        """The score is four ledger judgements; a registry-ordered list asks the
        model to do the sorting itself on every call."""
        block = payload_mod.build_economics_block(
            _panel(INFLATION={2023: 4.0, 2024: 7.2})
        )
        assert set(block["ledgers"]) == set(indicators.LEDGERS)
        friction = block["ledgers"]["friction"]["indicators"]
        assert [i["code"] for i in friction] == ["FP.CPI.TOTL.ZG"]


    def test_the_direction_reaches_the_payload_in_words(self) -> None:
        block = payload_mod.build_economics_block(
            _panel(INFLATION={2020: 2.0, 2021: 3.0, 2022: 5.0, 2023: 7.0, 2024: 9.0})
        )
        entry = block["ledgers"]["friction"]["indicators"][0]
        assert entry["direction"] == "rising"
        assert entry["history"][0]["year"] == 2020

    def test_a_value_carries_when_it_became_knowable_not_when_we_fetched_it(self) -> None:
        block = payload_mod.build_economics_block(_panel(INFLATION={2024: 7.2}))
        entry = block["ledgers"]["friction"]["indicators"][0]
        assert entry["as_of"] > "2024-12-31"
        assert entry["as_of_scheme"] == "publication-lag-estimate"

    def test_staleness_is_measured_against_the_series_own_cadence(self) -> None:
        import datetime as d

        block = payload_mod.build_economics_block(
            _panel(INFLATION={2019: 1.0}), today=d.date(2026, 9, 22)
        )
        entry = block["ledgers"]["friction"]["indicators"][0]
        assert entry["stale_for_its_cadence"] is True

    def test_an_indicator_with_no_observation_is_omitted_and_named(self) -> None:
        """Never a zero and never a padded null — a zero reads as reassurance."""
        block = payload_mod.build_economics_block(_panel(INFLATION={2024: 7.2}))
        dropped = {d["code"] for d in block["resolution"]["dropped"]}
        assert "SL.UEM.TOTL.ZS" in dropped
        codes_in_payload = {
            i["code"]
            for led in block["ledgers"].values()
            for i in led["indicators"]
        }
        assert "SL.UEM.TOTL.ZS" not in codes_in_payload

    def test_every_dropped_indicator_carries_a_reason(self) -> None:
        block = payload_mod.build_economics_block({})
        assert block["resolution"]["dropped"]
        for d in block["resolution"]["dropped"]:
            assert d["reason"]
            assert d["ledger"] in indicators.LEDGERS
            assert d["source"]

    def test_an_empty_ledger_is_impossible_to_miss(self) -> None:
        """Stated in the payload as well as in the census: the model is told the
        evidence is absent rather than inferring it from an empty list."""
        block = payload_mod.build_economics_block(_panel(INFLATION={2024: 7.2}))
        order = block["ledgers"]["order"]
        assert order["indicators"] == []
        assert "do not read the absence as a good result" in order["note"]
        assert "order" in block["resolution"]["empty_ledgers"]

    def test_the_resolution_report_counts_expected_against_resolved(self) -> None:
        block = payload_mod.build_economics_block(_panel(INFLATION={2024: 7.2}))
        res = block["resolution"]
        # Friction's count includes the two WGI series (regulatory quality, control of corruption).
        from backend.util import indicators
        assert res["expected_by_ledger"]["friction"] == sum(
            1 for spec in indicators.INDICATOR_REGISTRY.values() if spec["ledger"] == "friction")
        assert res["expected_by_ledger"]["friction"] == 6
        assert res["resolved_by_ledger"]["friction"] == 1
        assert res["by_source"]["World Bank WDI"]["expected"] >= 1

    def test_curated_values_reach_the_payload(self) -> None:
        """RSF and PISA are the reason information and edge are not one-indicator
        ledgers; verified by consumption, not by row count."""
        block = payload_mod.build_economics_block(
            _panel(STAT_PERFORMANCE={2023: 80.0}),
            curated={
                "RSF.PRESS.SCORE": {"value": 76.0, "period": 2026,
                                    "as_of": "2026-05-03", "series": {2026: 76.0}},
                "OECD.PISA.MEAN": {"value": 492.0, "period": 2022,
                                   "as_of": "2023-12-05", "series": {2022: 492.0}},
            },
        )
        info = {i["code"] for i in block["ledgers"]["information"]["indicators"]}
        edge = {i["code"] for i in block["ledgers"]["edge"]["indicators"]}
        assert info == {"IQ.SPI.OVRL", "RSF.PRESS.SCORE"}
        assert "OECD.PISA.MEAN" in edge
        assert block["resolution"]["as_of_schemes"]["source-published"] == 2


# ---------------------------------------------------------------------------
# The census: state, the alarm, and a coverage number nobody authors.
# ---------------------------------------------------------------------------

import datetime as _date  # noqa: E402

from backend.llm import census  # noqa: E402


def _econ(resolved_per_ledger: tuple[int, ...] = (4, 4, 2, 3), stale: int = 0) -> dict[str, Any]:
    """Return an economics block resolving the given count per ledger, the first `stale` stale."""
    ledgers, dropped = {}, []
    expected = {"friction": 4, "order": 4, "information": 2, "edge": 3}
    by_source = {"World Bank WDI": {"expected": 13, "resolved": 0}}
    n = 0
    for ledger, want in zip(indicators.LEDGERS, resolved_per_ledger):
        inds = []
        for i in range(want):
            n += 1
            inds.append({
                "code": f"C{n}", "period": 2024, "as_of": "2026-07-02",
                "stale_for_its_cadence": n <= stale,
            })
        ledgers[ledger] = {"question": "?", "indicators": inds}
        for i in range(expected[ledger] - want):
            dropped.append({"code": f"D{ledger}{i}", "ledger": ledger,
                            "source": "World Bank WDI", "label": "x", "reason": "no row"})
    by_source["World Bank WDI"]["resolved"] = n
    return {
        "ledgers": ledgers,
        "resolution": {
            "expected_by_ledger": expected,
            "resolved_by_ledger": dict(zip(indicators.LEDGERS, resolved_per_ledger)),
            "empty_ledgers": [l for l, c in zip(indicators.LEDGERS, resolved_per_ledger) if c == 0],
            "by_source": by_source,
            "dropped": dropped,
            "as_of_schemes": {"publication-lag-estimate": n},
        },
    }


def _selected(n: int, status: str = "full") -> list[dict[str, Any]]:
    """Return `n` selected articles, each with body status `status`."""
    out = []
    for i in range(n):
        a = _article(f"http://x/{i}", f"Story {i}")
        a["body_status"] = status
        out.append(a)
    return out


class TestEvidenceCoverage:
    """Coverage is computed, not self-reported: a model reported 80 with twenty articles and with six."""

    def test_more_articles_read_in_full_scores_higher_than_fewer(self) -> None:
        rich = census.evidence_coverage(_econ(), _selected(20), budget=20)
        thin = census.evidence_coverage(_econ(), _selected(6), budget=20)
        assert rich["evidence_coverage"] > thin["evidence_coverage"]

    def test_reading_headlines_scores_lower_than_reading_articles(self) -> None:
        full = census.evidence_coverage(_econ(), _selected(20, "full"), budget=20)
        thin = census.evidence_coverage(
            _econ(), _selected(20, "title-only"), budget=20
        )
        assert full["evidence_coverage"] > thin["evidence_coverage"]

    def test_one_empty_ledger_costs_a_quarter_of_the_indicator_component(self) -> None:
        """A payload can be rich overall and blind in one quarter of the
        framework; averaging over all indicators would hide that."""
        whole = census.evidence_coverage(_econ((4, 4, 2, 3)), _selected(20), budget=20)
        blind = census.evidence_coverage(_econ((4, 4, 2, 0)), _selected(20), budget=20)
        assert whole["evidence_coverage"] > blind["evidence_coverage"]
        assert blind["components"]["indicator_resolution"] == pytest.approx(0.75)

    def test_the_components_are_stored_beside_the_value(self) -> None:
        """So the number can be argued with rather than just believed."""
        got = census.evidence_coverage(_econ(), _selected(10), budget=20)
        assert set(got["components"]) == set(census.COVERAGE_WEIGHTS)
        assert got["weights"] == census.COVERAGE_WEIGHTS

    def test_nothing_at_all_is_zero_not_a_default(self) -> None:
        got = census.evidence_coverage(_econ((0, 0, 0, 0)), [], budget=20)
        assert got["evidence_coverage"] == 0


class TestPayloadFingerprint:
    def test_the_same_evidence_fingerprints_the_same(self) -> None:
        e, s = _econ(), _selected(5)
        assert census.payload_fingerprint(e, s) == \
            census.payload_fingerprint(e, s)

    def test_a_different_article_set_is_a_different_fingerprint(self) -> None:
        e = _econ()
        assert census.payload_fingerprint(e, _selected(5)) != \
            census.payload_fingerprint(e, _selected(6))

    def test_a_changed_indicator_vintage_is_a_different_fingerprint(self) -> None:
        """A score that moved because the data was revised is not a score that
        moved because the country did."""
        a, b = _econ(), _econ()
        b["ledgers"]["friction"]["indicators"][0]["as_of"] = "2026-08-01"
        s = _selected(3)
        assert census.payload_fingerprint(a, s) != \
            census.payload_fingerprint(b, s)


def _census(iso2: str = "PT", resolved: tuple[int, ...] = (4, 4, 2, 3),
            selected: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Return a census built from fixed pool, gate and digest counts."""
    return census.build_census(
        iso2,
        _date.date(2026, 9, 22),
        economics=_econ(resolved),
        pool_report={"fetched": 52, "after_dedupe": 45, "stale_republications": 2,
                     "per_theme": {"broad": 10}, "duplicate_slots": 1,
                     "query_name": "Portugal"},
        gate={"selected": selected if selected is not None else _selected(12),
              "counts": {"eligible": 14, "selected": 12, "budget": 20,
                         "rejected_by_label": {"irrelevant": 20, "incident": 11}},
              "per_theme": {"broad": 6}, "per_ledger": {"friction": 5}},
        digests={"generated": 9, "cached": 3, "truncated_retry": 1, "failed": 0},
        versions={"git_sha": "abc", "seed": 42},
        budget=20,
    )


class TestCensus:
    def test_it_records_expected_against_resolved_and_names_the_dropped(self) -> None:
        c = _census()
        assert c["indicators"]["expected_by_ledger"]["friction"] == 4
        assert c["indicators"]["dropped"] == []
        thin = _census(resolved=(1, 4, 2, 3))
        assert [d["reason"] for d in thin["indicators"]["dropped"]] == ["no row"] * 3

    def test_the_rejections_themselves_are_kept_not_just_their_counts(self) -> None:
        """"Was the gate right?" must be answerable a week later: the list is stored
        once, as the manifest's `rejected`; the census keeps the counts."""
        from backend.util import paths
        src = (paths.BACKEND_DIR / "util" / "pipeline.py").read_text(encoding="utf-8")
        assert '"rejected": gate["rejected"],' in src, "the manifest no longer keeps the rejections"
        c = census.build_census(
            "PT", _date.date(2026, 9, 22),
            economics=_econ(),
            pool_report={"fetched": 3, "after_dedupe": 3, "per_theme": {}},
            gate={"selected": [], "counts": {"eligible": 0, "selected": 0, "budget": 20,
                                             "rejected_by_label": {"irrelevant": 1}},
                  "per_theme": {}, "per_ledger": {},
                  "rejected": [{"url": "http://x/1", "title": "Benfica win 3-1",
                                "publisher": "A Bola", "label": "irrelevant",
                                "reason": "a match report"}]},
            digests={}, versions={}, budget=20,
        )
        assert c["articles"]["rejected_by_label"] == {"irrelevant": 1}
        assert "rejected" not in c["articles"]     # stored once, in the manifest

    def test_it_records_the_whole_article_funnel(self) -> None:
        art = _census()["articles"]
        assert art["fetched"] == 52
        assert art["after_dedupe"] == 45
        assert art["passed_gate"] == 14
        assert art["selected"] == 12
        assert art["rejected_by_label"] == {"irrelevant": 20, "incident": 11}

    def test_it_separates_digests_generated_from_digests_cached(self) -> None:
        """A working cache and an empty one look identical from the outside
        unless both are counted."""
        art = _census()["articles"]
        assert art["digests_generated"] == 9
        assert art["digests_cached"] == 3
        assert art["digests_truncated_retry"] == 1

    def test_it_carries_the_versions_of_everything_that_could_move_a_score(self) -> None:
        assert _census()["versions"]["git_sha"] == "abc"
        assert _census()["versions"]["schema_violations"] == 0

    def test_an_empty_ledger_is_named_in_the_census(self) -> None:
        c = _census(resolved=(4, 4, 0, 3))
        assert c["indicators"]["empty_ledgers"] == ["information"]
        assert "LEDGER WITH NO INDICATORS" in census.format_census(c)


class TestQualityReportFlags:
    """State is what is; the flags are what changed, raised once at the end of a run by `quality_report`."""

    @staticmethod
    def _row(iso2: str, resolved: tuple[int, ...], history_resolved: list[tuple[int, ...]],
             pool: int = 45, pass_rate: float = 0.35) -> dict[str, Any]:
        """Return a quality-report row: this run's state and one past state per history entry."""
        def state(res: tuple[int, ...]) -> dict[str, Any]:
            return {
                "fetched": 52, "after_dedupe": pool, "passed_gate": int(pool * pass_rate),
                "pass_rate": pass_rate, "selected": 16, "budget": 20,
                "per_ledger_selected": {}, "body_status": {},
                "digests_failed": 0, "digests_truncated_retry": 0,
                "resolved_by_ledger": dict(zip(indicators.LEDGERS, res)),
                "expected_by_ledger": {"friction": 4, "order": 4,
                                       "information": 2, "edge": 3},
                "empty_ledgers": [], "schema_violations": 0,
            }
        return {
            "iso2": iso2, "name": iso2, "scored": True,
            "state": state(resolved), "coverage": 80,
            "history": [state(h) for h in history_resolved],
        }

    def test_the_first_run_raises_no_flag(self) -> None:
        from backend.llm import quality_report

        row = self._row("PT", (4, 4, 2, 3), [])
        assert quality_report.flags_for(row) == []

    def test_a_country_that_always_resolved_zero_does_not_shout(self) -> None:
        """Taiwan resolving zero is expected. An alarm that fires every week
        stops being read."""
        from backend.llm import quality_report

        row = self._row("TW", (0, 0, 2, 3), [(0, 0, 2, 3)] * 4)
        assert quality_report.flags_for(row) == []

    def test_a_country_that_dropped_from_its_own_baseline_shouts(self) -> None:
        from backend.llm import quality_report

        row = self._row("PT", (1, 4, 2, 3), [(4, 4, 2, 3)] * 4)
        flags = quality_report.flags_for(row)
        assert len(flags) == 1 and "friction" in flags[0]

    def test_a_small_wobble_is_not_a_flag(self) -> None:
        from backend.llm import quality_report

        row = self._row("PT", (3, 4, 2, 3), [(4, 4, 2, 3)] * 4)
        assert quality_report.flags_for(row) == []

    def test_a_ledger_falling_to_zero_is_named_as_such(self) -> None:
        from backend.llm import quality_report

        row = self._row("PT", (0, 4, 2, 3), [(4, 4, 2, 3)] * 4)
        assert "resolved nothing" in quality_report.flags_for(row)[0]

    def test_a_halved_pool_is_a_flag(self) -> None:
        from backend.llm import quality_report

        row = self._row("PT", (4, 4, 2, 3), [(4, 4, 2, 3)] * 4, pool=10)
        row["history"] = [dict(h, after_dedupe=50) for h in row["history"]]
        assert any("pool fell" in f for f in quality_report.flags_for(row))

    def test_two_consecutive_failures_are_a_flag(self) -> None:
        from backend.llm import quality_report

        row = self._row("PT", (4, 4, 2, 3), [(4, 4, 2, 3)] * 4)
        assert any("failed 2 runs" in f
                   for f in quality_report.flags_for(row, consecutive_failures=2))


# ---------------------------------------------------------------------------
# The validator: grammars enforce structure, not bounds.
# ---------------------------------------------------------------------------

from backend.llm import validate as validator  # noqa: E402
from backend.llm import instrument  # noqa: E402


def _answer(**over: Any) -> dict[str, Any]:
    """Return a raw model answer with two levelled questions and one event, `over` applied."""
    import datetime as dt
    base = {
        **{qid: {"evidence": [], "quote": "", "note": "", "level": None} for qid in instrument.QUESTION_IDS},
        "F6": {"evidence": ["a1"], "quote": "the agency cut the sovereign rating", "note": "downgrade", "level": 2},
        "O3": {"evidence": ["a1"], "quote": "the court's ruling was contested by ministers", "note": "courts contested", "level": 1},
        "conflict": {"evidence": [], "quote": "", "note": "", "party": None, "deaths": 0, "attacks": 0,
                     "outage_days": 0, "outage_reach": None, "war": False, "theatre": None},
        "investability": {"evidence": [], "quote": "", "note": "", "status": None},
        "scheduled_events": [{
            "article_id": "a1", "date": (dt.date(2026, 9, 27) + dt.timedelta(days=30)).isoformat(),
            "event": "budget vote", "question": "F1", "direction": "up",
        }],
        "condition_flags": {f: False for f in instrument.CONDITION_FLAGS},
        "bullet_summary": "Fiscal position deteriorating; courts contested.",
    }
    base.update(over)
    return base


_RUN = __import__("datetime").date(2026, 9, 27)


class TestValidator:
    def test_a_good_answer_passes_clean(self) -> None:
        got = validator.validate(_answer(), article_ids=["a1"], run_date=_RUN)
        assert got.ok
        assert got["answer"]["questions"]["F6"]["level"] == 2
        assert len(got["answer"]["scheduled_events"]) == 1

    def test_a_level_outside_its_range_becomes_null_and_the_raw_value_kept(self) -> None:
        """A number that was silently corrected is a number nobody can audit."""
        got = validator.validate(
            _answer(F6={"level": 7, "evidence": ["a1"], "note": ""}),
            article_ids=["a1"], run_date=_RUN,
        )
        assert got["answer"]["questions"]["F6"]["level"] is None
        v = [x for x in got.violations if x["field"] == "F6.level"][0]
        assert v["raw"] == 7
        assert got.counts["levels_out_of_range"] == 1

    def test_a_null_level_survives_rather_than_becoming_a_number(self) -> None:
        """Null is correct and expected: a question nobody wrote about."""
        got = validator.validate(_answer(), article_ids=["a1"], run_date=_RUN)
        assert got["answer"]["questions"]["I2"]["level"] is None
        assert got.ok

    def test_a_level_with_no_evidence_becomes_null_and_is_counted(self) -> None:
        got = validator.validate(
            _answer(F6={"level": 2, "evidence": [], "note": "downgrade"}),
            article_ids=["a1"], run_date=_RUN,
        )
        assert got["answer"]["questions"]["F6"]["level"] is None
        assert got.counts["levels_nulled_no_evidence"] == 1
        assert any(v["problem"] == "no evidence" for v in got.violations)

    def test_evidence_about_an_article_that_was_never_sent_is_dropped(self) -> None:
        got = validator.validate(
            _answer(F6={"level": 2, "evidence": ["a99", "a1"], "note": ""}),
            article_ids=["a1"], run_date=_RUN,
        )
        assert got["answer"]["questions"]["F6"]["evidence"] == ["a1"]
        assert any(v["problem"] == "unknown article" for v in got.violations)

    def test_an_indicator_cited_as_evidence_is_dropped_and_counted_apart(self) -> None:
        """The prompt allows indicator names; the code does not, because the
        numbers are scored in code and would be counted twice."""
        got = validator.validate(
            _answer(F2={"level": 3, "evidence": ["Inflation (% y/y)"], "note": ""}),
            article_ids=["a1"], run_date=_RUN,
        )
        assert got["answer"]["questions"]["F2"]["level"] is None
        assert got.counts["evidence_dropped_non_article"] == 1
        assert got.counts["evidence_dropped"] == 0

    def test_an_unknown_condition_flag_is_reported(self) -> None:
        flags = {f: False for f in instrument.CONDITION_FLAGS}
        flags["invented_flag"] = True
        got = validator.validate(_answer(condition_flags=flags), article_ids=["a1"], run_date=_RUN)
        assert any(v["problem"] == "unknown flag" for v in got.violations)

    def test_a_missing_flag_is_reported_and_defaulted_visibly(self) -> None:
        flags = {f: False for f in instrument.CONDITION_FLAGS}
        flags.pop("capital_controls")
        got = validator.validate(_answer(condition_flags=flags), article_ids=["a1"], run_date=_RUN)
        assert any(v["field"] == "condition_flags.capital_controls" for v in got.violations)
        assert got["answer"]["condition_flags"]["capital_controls"] is False

    def test_an_event_outside_the_horizon_or_about_an_unsent_article_is_dropped(self) -> None:
        import datetime as dt
        events = [
            {"article_id": "a1", "date": "2026-09-01", "event": "past", "question": "O2", "direction": "up"},
            {"article_id": "a1", "date": (_RUN + dt.timedelta(days=120)).isoformat(),
             "event": "far", "question": "O2", "direction": "up"},
            {"article_id": "a9", "date": (_RUN + dt.timedelta(days=10)).isoformat(),
             "event": "unsent", "question": "O2", "direction": "up"},
            {"article_id": "a1", "date": "soon", "event": "undated", "question": "O2", "direction": "up"},
            {"article_id": "a1", "date": (_RUN + dt.timedelta(days=20)).isoformat(),
             "event": "invented", "question": "O2", "direction": "up"},
            {"article_id": "a1", "date": (_RUN + dt.timedelta(days=10)).isoformat(),
             "event": "kept", "question": "O2", "direction": "down"},
        ]
        when = _RUN + dt.timedelta(days=10)
        texts = {"a1": f"The vote is on {when.day} {when.strftime('%B')}."}
        got = validator.validate(_answer(scheduled_events=events), article_ids=["a1"], run_date=_RUN, texts=texts)
        assert [e["event"] for e in got["answer"]["scheduled_events"]] == ["kept"]
        assert got.counts["events_dropped"] == 5
        assert got.counts["events_dropped_date_not_in_article"] == 1
        assert {v["problem"] for v in got.violations} >= {"past", "beyond horizon", "unknown article",
                                                          "unparseable date", "date not in article"}

    def test_a_non_object_answer_does_not_raise(self) -> None:
        got = validator.validate("nope")
        assert got["answer"] is None
        assert got.violations


class TestScoringContract:
    def test_the_schema_uses_type_unions_for_nullable_levels(self) -> None:
        """The grammar is part of the instrument, not packaging around it."""
        props = instrument.SCHEMA_TEMPLATE["schema"]["properties"]
        for qid in instrument.QUESTION_IDS:
            assert props[qid]["properties"]["level"]["type"] == ["integer", "null"], qid
            assert props[qid]["properties"]["level"]["maximum"] == instrument.SCORING["level_max"]

    def test_the_model_is_never_asked_for_a_score(self) -> None:
        """Asked for a 0-100 number, the model picks from a menu."""
        props = instrument.SCHEMA_TEMPLATE["schema"]["properties"]
        for field in ("score_12m", "score_3m", *instrument.LEDGER_FIELDS, "bearing"):
            assert field not in props, field

    def test_evidence_coverage_is_not_something_the_model_returns(self) -> None:
        """A model reported 80 with twenty articles and 80 with six."""
        assert "evidence_coverage" not in instrument.SCHEMA_TEMPLATE["schema"]["properties"]

    def test_the_prompt_carries_every_question(self) -> None:
        p = instrument.CHECKLIST_PROMPT
        for qid, _ledger, text in instrument.QUESTIONS:
            assert f"{qid} {text}" in p, qid
        for phrase in ("Null is correct and expected", "SCHEDULED EVENTS", "Never invent a date"):
            assert phrase in p, phrase

    def test_the_arithmetic_is_in_the_version_and_the_composite_ignores_edge(self) -> None:
        from backend.llm import combine
        assert instrument.SCORING["composite_weights"]["edge"] == 0
        scoring = combine.combine(
            answer=validator.validate(_answer(), article_ids=["a1"], run_date=_RUN)["answer"],
            data={"data_scores": {"friction": 50.0, "order": 10.0, "information": None, "edge": 90.0},
                  "indicators": {}, "n_by_ledger": {}},
            article_ids=["a1"], run_date=_RUN,
        )
        # A null question is an item at the ledger's data level. friction: F6=2
        # → 50, five nulls at 50 → news 50 → ledger 50. order: O3=1 → 25, five
        # nulls at 10 → news 12.5 → ledger .5×10 + .5×12.5 = 11.25. information:
        # no data, all null → null, so the weights renormalise to .5/.5.
        assert scoring["ledgers"]["friction"]["score"] == 50.0
        assert scoring["ledgers"]["order"]["score"] == 11.25
        assert scoring["news_scores"]["order"]["n_from_data"] == 5
        assert scoring["ledgers"]["information"]["score"] is None
        assert scoring["ledgers"]["edge"]["score"] == 90.0
        assert scoring["composite"]["renormalised"] is True
        assert scoring["score_12m"] == 31
        assert scoring["score_3m"] == 34  # one "up" event inside the horizon
        assert scoring["article_weights"] == [{"id": "a1", "weight": 3, "questions": ["F6", "O3"]}]
        # The stamp covers the prompt, the schema and these constants: change any one and it moves.
        import json
        from backend.util.hashing import content_hash
        assert instrument.PROMPT_VERSION == content_hash(
            "\n".join([instrument.CHECKLIST_PROMPT, instrument.SCHEMA_VERSION,
                       json.dumps(instrument.SCORING, sort_keys=True)]))

    def test_the_investability_badge_is_a_badge_and_not_an_override(self) -> None:
        """An override makes a rating a constant, the same whether the week held
        a mobilisation or nothing at all: a barred country keeps the score its
        questions, its data and its conflict earned."""
        from backend.llm import combine, scorer

        assert not hasattr(scorer, "_legal_gate_decision")
        data = {"data_scores": {"friction": 40.0, "order": 40.0, "information": 40.0, "edge": 40.0}}
        scores = {}
        for status in (None, "open", "restricted", "barred"):
            answer = {"questions": {}, "scheduled_events": [], "condition_flags": {}, "bullet_summary": "",
                      "investability": {"status": status, "evidence": ["a1"], "quote": "q", "note": "n"}}
            scoring = combine.combine(answer=answer, data=data, article_ids=["a1"], run_date=_RUN, history=None)
            scores[status] = (scoring["score_12m"], scoring["score_3m"], scoring["ledger_ints"])
            badge = combine.investability_badge(scoring["investability"])
            assert (badge is not None) == (status == "barred")
        assert len(set(map(str, scores.values()))) == 1
        assert combine.investability_badge(scoring["investability"])["label"] == "UNINVESTABLE"

    def test_no_hand_maintained_sanctions_file_is_read(self) -> None:
        """Investability is read from the week's news; a rules file beside the code
        would be a second source nobody updates."""
        import pathlib
        from backend.llm import scorer

        folder = pathlib.Path(scorer.__file__).parent
        assert not (folder / "legal.py").exists() and not (folder / "legal_restrictions.yaml").exists()


# --- Prompt files -----------------------------------------------------------------
# Every prompt's text is a file under backend/llm/prompts/, hashed into the
# versions rows are stamped with. The freeze test pins the bytes; these pin the
# loader and the folder.

def _loaded_prompt_names() -> dict[str, list[str]]:
    """Return every name passed to `prompt_files.load("...")` in backend/, with the files that pass it."""
    import ast

    backend = Path(__file__).resolve().parents[1]
    names = {}
    for path in backend.rglob("*.py"):
        if "testing" in path.relative_to(backend).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "load"
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "prompt_files"):
                assert len(node.args) == 1 and isinstance(node.args[0], ast.Constant), (
                    f"{path}: prompt_files.load takes one literal name, so this test can see it")
                names.setdefault(node.args[0].value, []).append(path.name)
    return names


def test_every_prompt_file_is_loaded_and_every_loaded_name_has_a_file() -> None:
    from backend.llm import prompt_files

    loaded = _loaded_prompt_names()
    on_disk = {p.stem for p in prompt_files.PROMPTS_DIR.glob("*")}
    assert all(p.suffix == ".txt" for p in prompt_files.PROMPTS_DIR.glob("*")), "only .txt files belong in prompts/"
    assert sorted(set(loaded) - on_disk) == [], "loaded but missing"
    assert sorted(on_disk - set(loaded)) == [], "a prompt file nothing loads"
    assert all(len(where) == 1 for where in loaded.values()), {n: w for n, w in loaded.items() if len(w) > 1}


def test_every_prompt_file_is_lf_utf8_and_loads_unchanged() -> None:
    from backend.llm import prompt_files

    for path in prompt_files.PROMPTS_DIR.glob("*.txt"):
        raw = path.read_bytes()
        assert b"\r" not in raw, f"{path.name} has a carriage return"
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{path.name} has a byte-order mark"
        assert prompt_files.load(path.stem) == raw.decode("utf-8")


def test_the_prompt_loader_refuses_a_missing_an_empty_and_a_crlf_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.llm import prompt_files

    monkeypatch.setattr(prompt_files, "PROMPTS_DIR", tmp_path)
    with pytest.raises(FileNotFoundError):
        prompt_files.load("nothing")
    (tmp_path / "empty.txt").write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        prompt_files.load("empty")
    (tmp_path / "crlf.txt").write_bytes(b"line one\r\nline two\n")
    with pytest.raises(ValueError, match="carriage return"):
        prompt_files.load("crlf")
    (tmp_path / "kept.txt").write_bytes(b"\n  {country} {{x}}\n\n")
    assert prompt_files.load("kept") == "\n  {country} {{x}}\n\n"


def test_gitattributes_pins_the_prompt_files_to_lf() -> None:
    attributes = (Path(__file__).resolve().parents[2] / ".gitattributes").read_text(encoding="utf-8")
    assert "backend/llm/prompts/*.txt text eol=lf" in attributes.splitlines()
