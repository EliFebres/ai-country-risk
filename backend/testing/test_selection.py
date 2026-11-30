"""Selection and the story check, from the side of the scorer that reads the twenty articles.

High-impact first, ledgers spread, spillover last and capped, no headline-only body, one per story, a recorded shortfall.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import pytest

import support
from backend.llm import digest, client
from backend.llm import gate as gate_mod, selection as selection_mod, stories as stories_mod
from backend.llm import assemble, settle
from backend.news_fetching import gather

LONG = "A full article body about the country. " * 30   # well over the 500-character wall floor


def _art(i: int, *, ledger: str | None = "friction", test: str = "T1", date: str = "2026-11-20",
         pub: int | None = None, hie: bool = False, text: str = LONG, what: str | None = None,
         title: str | None = None) -> dict[str, Any]:
    """Return article `i` with its gate verdict under `_v` (outlet `pub`, high-impact if `hie`)."""
    return {
        "publisher_link": f"https://pub{i if pub is None else pub}.example/a{i:02d}",
        "link": f"https://pub{i if pub is None else pub}.example/a{i:02d}",
        "title": title or f"Story number {i}",
        "source": f"Outlet {i if pub is None else pub}",
        "published": f"{date}T00:00:00Z",
        "text": text,
        "themes": ["broad"],
        "_v": {"label": "relevant", "exclusion": "none", "test": test, "high_impact_event": hie,
               "ledgers": [ledger] if ledger else [], "ledger": ledger or "",
               "what_happened": what or f"Event {i} happened."},
    }


def _select(arts: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    """Return the selection for PT, each article labelled by its own `_v` verdict."""
    labels = {gate_mod.relevance_key(a, "PT"): a["_v"] for a in arts}
    return selection_mod.select(arts, labels, "PT", **kw)


def _urls(xs: Iterable[dict[str, Any]]) -> list[str]:
    """Return each article's short id (`a00`, `a01`, ...)."""
    return [a["publisher_link"].rsplit("/", 1)[1] for a in xs]


# --- Order and caps ----------------------------------------------------------

def test_a_spillover_article_comes_after_every_other_in_its_ledger_and_at_most_two_are_selected() -> None:
    assert selection_mod.T5_MAX_SELECTED == 2
    arts = ([_art(i, test="T5", date="2026-11-28") for i in range(5)]     # newest, but spillover
            + [_art(10 + i, test="T1", date="2026-11-01") for i in range(3)])
    got = _select(arts)
    tests = [a["relevance"]["test"] for a in got["selected"]]
    assert tests == ["T1", "T1", "T1", "T5", "T5"]
    assert got["counts"]["t5_selected"] == 2


def test_a_high_impact_spillover_event_keeps_its_place_and_counts_toward_the_cap() -> None:
    arts = ([_art(0, test="T5", hie=True, date="2026-11-01")]
            + [_art(i, test="T5", date="2026-11-28") for i in range(1, 4)]
            + [_art(10, test="T1")])
    got = _select(arts)
    assert _urls(got["selected"])[0] == "a00"
    assert [a["relevance"]["test"] for a in got["selected"]].count("T5") == 2


def test_within_a_ledger_the_newest_comes_first_and_an_unused_outlet_wins_a_tie() -> None:
    arts = [_art(1, date="2026-11-10"), _art(2, date="2026-11-25"), _art(3, date="2026-11-18")]
    assert _urls(_select(arts)["selected"]) == ["a02", "a03", "a01"]
    # Two from one outlet, one from another: the second slot goes to the other outlet.
    arts = [_art(1, pub=9, date="2026-11-25"), _art(2, pub=9, date="2026-11-24"), _art(3, pub=8, date="2026-11-01")]
    assert _urls(_select(arts, budget=2)["selected"]) == ["a01", "a03"]


# --- After selection: headline-only bodies and refill ------------------------

@pytest.mark.parametrize("text, title_only", [
    ("", True),
    ("x" * 499, True),          # under the wall floor: a paywall or a cookie page
    ("x" * 500, False),
    (LONG, False),
])
def test_a_body_under_500_characters_is_read_as_a_headline(text: str, title_only: bool) -> None:
    assert digest.WALL_MIN_CHARS == 500
    assert settle._is_title_only({"text": text}) is title_only


def test_a_slot_freed_after_selection_goes_to_the_next_eligible_article_under_the_same_caps() -> None:
    arts = [_art(i, date=f"2026-11-{20 - i:02d}") for i in range(6)] + [_art(9, test="T5")]
    gate = _select(arts, budget=4)
    held = gate["selected"]
    assert _urls(held) == ["a00", "a01", "a02", "a03"]
    selection_mod.refill(gate, exclude={arts[1]["publisher_link"]: "title-only"})
    assert _urls(held) == ["a00", "a02", "a03", "a04"]   # in place, ranking order kept
    assert gate["counts"]["selected"] == 4


def _settle(monkeypatch: pytest.MonkeyPatch, arts: list[dict[str, Any]], *, budget: int,
            story_rounds_dupes: Iterable[set[int]] = ()) -> tuple[dict[str, Any], list[list[str]]]:
    """Run `settle_selection` with every service faked.

    Args:
        monkeypatch: The test's monkeypatch.
        arts: The candidate articles.
        budget: The selection budget.
        story_rounds_dupes: Per story-check round, the article numbers it calls a second telling.

    Returns:
        The settled selection, and the ids each story check was shown.
    """
    gate = _select(arts, budget=budget)
    monkeypatch.setattr(digest, "digest_articles",
                        lambda todo, meter=None: {"digests": {a["publisher_link"]: {"body_quality": "full"}
                                                              for a in todo}, "counts": {"generated": len(todo)}})
    monkeypatch.setattr(settle, "get_article_assets", lambda *a, **kw: (None, None, None))
    rounds = list(story_rounds_dupes)
    checks = []

    def dedupe_selected(items: list[dict[str, Any]], country: str, meter: Any = None) -> dict[str, Any]:
        checks.append(_urls(items))
        dupes = rounds.pop(0) if rounds else set()
        hit = {a["publisher_link"]: "kept" for a in items if int(_urls([a])[0][1:]) in dupes}
        return {"same_story_as": hit, "method": "llm", "problem": None}

    monkeypatch.setattr(stories_mod, "dedupe_selected", dedupe_selected)
    out = settle.settle_selection(gate, country_name="Portugal", iso2="PT",
                                  run_meter=__import__("backend.util.usage", fromlist=["Meter"]).Meter(),
                                  digest_mode="named")
    return out, checks


def test_the_settled_selection_holds_no_headline_and_records_the_shortfall(monkeypatch: pytest.MonkeyPatch) -> None:
    arts = [_art(i, date=f"2026-11-{25 - i:02d}", text=("" if i in (1, 4) else "x" * 100 if i == 2 else LONG))
            for i in range(6)]
    out, _ = _settle(monkeypatch, arts, budget=5)
    assert _urls(out["items"]) == ["a00", "a03", "a05"]
    assert out["selection"]["title_only_dropped"] == 3
    assert out["selection"]["shortfall"] == 2       # five wanted, three exist
    assert out["selection"]["selected"] == 3


def test_the_story_check_runs_at_most_three_times_after_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    assert settle.STORY_CHECK_ROUNDS == 3
    arts = [_art(i, date=f"2026-11-{28 - i:02d}") for i in range(10)]
    out, checks = _settle(monkeypatch, arts, budget=4, story_rounds_dupes=[{1}, {2}, {3}, {4}])
    assert len(checks) == 3
    assert out["selection"]["story_checks"] == 3
    assert out["selection"]["final_story_check_clean"] is False
    assert out["selection"]["post_selection_same_story"] == 3
    assert not {"a01", "a02", "a03"} & set(_urls(out["items"]))


def test_a_clean_story_check_ends_the_rounds(monkeypatch: pytest.MonkeyPatch) -> None:
    arts = [_art(i, date=f"2026-11-{28 - i:02d}") for i in range(6)]
    out, checks = _settle(monkeypatch, arts, budget=4, story_rounds_dupes=[{1}])
    assert len(checks) == 2 and out["selection"]["final_story_check_clean"] is True


# --- The thin pool -----------------------------------------------------------

@pytest.mark.parametrize("settled, triggered", [(14, True), (15, False), (20, False)])
def test_a_country_with_fewer_than_15_selected_fetches_results_11_to_20(monkeypatch: pytest.MonkeyPatch, settled: int, triggered: bool) -> None:
    assert assemble.THIN_POOL_MIN == 15
    fired = []

    class Stop(Exception):
        pass

    def settle_(gate: dict[str, Any], **kw: Any) -> dict[str, Any]:
        return {"items": [], "digests": {}, "selection": {"selected": settled, "passes": 1}, "mask": {},
                "post_selection_same_story": []}

    monkeypatch.setattr(settle, "settle_selection", settle_)
    monkeypatch.setattr(gather, "thin_pool_extra",
                        lambda *a, **kw: fired.append(1) or {"candidates": [], "labels": {}, "report": {
                            "extra_new": 0, "extra_relevant": 0}})
    monkeypatch.setattr(stories_mod, "dedupe_stories", lambda *a, **kw: {
        "same_story_as": {}, "method": "llm", "problem": None, "counts": {"stories": 0}})
    monkeypatch.setattr(stories_mod, "duplicate_story_report", lambda items: (_ for _ in ()).throw(Stop()))
    gathered = {"econ": {}, "candidates": [], "pool_report": {}, "labels": {},
                "stories": {"same_story_as": {}, "method": "llm", "problem": None, "counts": {"stories": 0}}}
    with pytest.raises(Stop):
        assemble.assemble_country("Portugal", "PT", None, None, gathered=gathered)
    assert bool(fired) is triggered


def test_the_second_page_skips_the_first_ten_and_gates_only_what_is_new(monkeypatch: pytest.MonkeyPatch) -> None:
    page1 = [_art(i) for i in range(3)]
    page2 = [_art(i) for i in (2, 3, 4)]          # one overlaps page one
    seen = {}
    monkeypatch.setattr(gather, "fetch_candidate_pool",
                        lambda name, iso2, skip=0: seen.setdefault("skip", skip) and (page2, {"per_theme": {}, "fetched": 3}))
    monkeypatch.setattr(digest, "cached_body_quality", lambda new: {})
    gated = []
    monkeypatch.setattr(gate_mod, "classify",
                        lambda new, name, iso2, meter=None: gated.extend(_urls(new)) or {})
    from backend.util import usage
    got = gather.thin_pool_extra("Portugal", "PT", page1, {}, usage.Meter())
    assert seen["skip"] == 10
    assert sorted(gated) == ["a03", "a04"]
    assert got["report"]["extra_new"] == 2
    assert len(got["candidates"]) == 5


def test_google_news_paging_passes_over_the_first_page(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.news_fetching import retrieval, fetch_links
    asked = []
    monkeypatch.setattr(fetch_links, "gnews_rss", lambda q, **kw: asked.append(kw.get("skip")) or [])
    retrieval.fetch_candidates("Portugal", "PT", skip=retrieval.DEPTH)
    assert asked and set(asked) == {10}


# --- The story check ---------------------------------------------------------

class _StoryClient:
    """A model client whose story check answers `links`, or raises it if it is an exception."""

    def __init__(self, links: dict[str, str] | BaseException) -> None:
        self.links = links

    def with_structured_output(self, **kw: Any) -> Any:
        """Return the structured client."""
        links = self.links

        class S:
            def invoke(self, messages: list[Any]) -> dict[str, Any]:
                if isinstance(links, BaseException):
                    raise links
                return {"parsed": {"same_story_as": links}, "raw": support.Raw()}
        return S()


ITEMS = [{"title": "Parliament passes the budget after a long night", "what_happened": "Budget passed."},
         {"title": "Parliament passes the budget after a long night vote", "what_happened": "Budget vote."},
         {"title": "Wildfire spreads in the north", "what_happened": "A fire."}]


@pytest.mark.parametrize("links, method, clusters", [
    ({"s1": "s1", "s2": "s1", "s3": "s3"}, "llm", [[0, 1], [2]]),
    ({"s1": "s1", "s2": "s2", "s3": "s3"}, "llm", [[0], [1], [2]]),
    # an id missing, or one invented: the answer is not used, titles decide, and it says so
    ({"s1": "s1", "s2": "s1"}, "title_jaccard", [[0, 1], [2]]),
    ({"s1": "s1", "s2": "s9", "s3": "s3"}, "title_jaccard", [[0, 1], [2]]),
    (RuntimeError("timeout"), "title_jaccard", [[0, 1], [2]]),
])
def test_every_id_must_be_answered_exactly_once_or_titles_decide_and_say_so(monkeypatch: pytest.MonkeyPatch, links: dict[str, str] | BaseException, method: str, clusters: list[list[int]]) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(client, "make_client", lambda spec, **kw: _StoryClient(links))
    got = stories_mod.story_clusters(ITEMS, "Portugal")
    assert got["method"] == method
    assert got["clusters"] == clusters
    assert (got["problem"] is None) is (method == "llm")


def test_the_story_kept_is_the_full_body_then_the_newest_then_a_new_outlet() -> None:
    a = {"publisher_link": "u/a", "source": "A", "published": "2026-11-28", "body_quality": "partial"}
    b = {"publisher_link": "u/b", "source": "B", "published": "2026-11-20", "body_quality": "full"}
    c = {"publisher_link": "u/c", "source": "C", "published": "2026-11-25", "body_quality": "full"}
    d = {"publisher_link": "u/d", "source": "D", "published": "2026-11-25", "body_quality": "full"}
    same, _ = stories_mod._same_story_from_groups([[a, b, c]])
    assert same == {"u/a": "u/c", "u/b": "u/c"}           # full beats partial; then newest
    # c's outlet is already used by a single-article story: d is kept instead.
    used = {"publisher_link": "u/x", "source": "C", "published": "2026-11-01"}
    same, _ = stories_mod._same_story_from_groups([[used], [c, d]])
    assert same == {"u/c": "u/d"}
