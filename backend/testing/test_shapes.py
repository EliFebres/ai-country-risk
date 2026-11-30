"""The shared shapes (`util/shapes.py`) hold for the dicts the code really builds.

Each is checked against real objects: live (builders and writes in the wiring run) and stored (payloads, calls, merges).
"""

from __future__ import annotations

import collections
import datetime as dt
import typing
from pathlib import Path
from typing import Any

import pytest

import support

from backend.util import shapes

FROZEN = sorted((support.BENCHMARK_FIXTURES / "step5e").glob("payload_*.json")) + \
    sorted((support.FIXTURES / "freeze" / "step6" / "digest_none").glob("payload_*.json"))


# =============================================================================
# The checker
# =============================================================================

def _hints(td: Any) -> dict[str, Any]:
    """Return a TypedDict's resolved hints, `NotRequired` kept."""
    return typing.get_type_hints(td, include_extras=True)


def _keys(td: Any) -> tuple[set[str], set[str]]:
    """(required, optional) keys, read from the hints: under `from __future__
    import annotations` the runtime's own `__required_keys__` cannot see a
    `NotRequired` written in a string."""
    required, optional = set(), set()
    for key, hint in _hints(td).items():
        origin = typing.get_origin(hint)
        if origin is typing.NotRequired:
            optional.add(key)
        elif origin is typing.Required or td.__total__:
            required.add(key)
        else:
            optional.add(key)
    return required, optional


def problems(value: Any, hint: Any, path: str = "$") -> list[str]:
    """Return every way `value` does not fit `hint`; empty when it fits.

    Structural and loose on values: required keys present, no undeclared key, each value of the declared
    kind (an int is a float, a list is a tuple, None only where allowed, `Any` anything).
    """
    origin, args = typing.get_origin(hint), typing.get_args(hint)
    if hint is Any:
        return []
    if origin in (typing.NotRequired, typing.Required):
        return problems(value, args[0], path)
    if origin in (typing.Union, getattr(__import__("types"), "UnionType")):
        found = [problems(value, a, path) for a in args]
        return [] if any(not f for f in found) else [f"{path}: {type(value).__name__} fits none of {hint}"]
    if hint is type(None) or hint is None:
        return [] if value is None else [f"{path}: {type(value).__name__}, expected None"]
    if typing.is_typeddict(hint):
        if not isinstance(value, dict):
            return [f"{path}: {type(value).__name__}, expected {hint.__name__}"]
        required, optional = _keys(hint)
        out = [f"{path}: missing {k!r} ({hint.__name__})" for k in sorted(required - set(value))]
        out += [f"{path}: undeclared {k!r} ({hint.__name__})" for k in sorted(set(value) - required - optional)]
        hints = _hints(hint)
        for k, v in value.items():
            if k in hints:
                out += problems(v, hints[k], f"{path}.{k}")
        return out
    if origin in (dict, collections.abc.Mapping) or hint is dict:
        if not isinstance(value, dict):
            return [f"{path}: {type(value).__name__}, expected dict"]
        return [p for k, v in value.items() for p in (problems(v, args[1], f"{path}[{k!r}]") if args else [])]
    if origin in (list, collections.abc.Sequence) or hint is list:
        if not isinstance(value, (list, tuple)):
            return [f"{path}: {type(value).__name__}, expected list"]
        return [p for i, v in enumerate(value) for p in (problems(v, args[0], f"{path}[{i}]") if args else [])]
    if origin is tuple:
        if not isinstance(value, (list, tuple)) or len(value) != len(args):
            return [f"{path}: {value!r:.60}, expected a {len(args)}-tuple"]
        return [p for i, (v, a) in enumerate(zip(value, args)) for p in problems(v, a, f"{path}[{i}]")]
    if hint is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif hint is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif hint is dt.date:
        ok = isinstance(value, dt.date)
    elif isinstance(hint, type):
        ok = isinstance(value, hint)
    else:
        raise TypeError(f"the checker does not know {hint!r} (at {path})")
    return [] if ok else [f"{path}: {type(value).__name__} {value!r:.60}, expected {getattr(hint, '__name__', hint)}"]


def assert_fits(value: Any, shape: Any, where: str) -> None:
    """Assert `value` fits `shape`, naming `where` and the first twenty problems."""
    found = problems(value, shape)
    assert not found, f"{where} does not fit {getattr(shape, '__name__', shape)}:\n  " + "\n  ".join(found[:20])


def test_the_checker_refuses_what_does_not_fit() -> None:
    """The net has holes if the checker passes anything."""
    good = {"field": "q1.level", "problem": "out of range", "raw": 9}
    assert problems(good, shapes.Violation) == []
    assert problems({**good, "extra": 1}, shapes.Violation)
    assert problems({"field": "x", "raw": 1}, shapes.Violation)
    q = {"level": None, "evidence": ["a1"], "quote": "", "note": ""}
    assert problems(q, shapes.QuestionAnswer) == []
    assert problems({**q, "level": "2"}, shapes.QuestionAnswer)
    assert problems({**q, "evidence": "a1"}, shapes.QuestionAnswer)
    assert problems({**q, "level": True}, shapes.QuestionAnswer)
    assert problems({"same_story_as": {}, "method": "llm", "problem": None}, shapes.StoryCheck) == []
    assert problems({"url": "u", "same_story_as": "v", "pass": "post_selection"}, shapes.SameStory) == []


def test_every_shape_resolves_and_only_typeddicts_live_there() -> None:
    for name in shapes.__all__:
        shape = getattr(shapes, name)
        assert typing.is_typeddict(shape), name
        _hints(shape)


# =============================================================================
# Live: the wiring run, every builder's output captured
# =============================================================================

#: (module, function) whose return value is captured -> its shape.
BUILDERS = {
    ("backend.news_fetching.retrieval", "fetch_candidates"): shapes.CandidatePool,
    ("backend.news_fetching.gather", "gather_candidates"): shapes.Gathered,
    ("backend.llm.stories", "dedupe_stories"): shapes.StoryCheck,
    ("backend.llm.stories", "dedupe_selected"): shapes.StoryCheck,
    ("backend.llm.selection", "select"): shapes.GateResult,
    ("backend.llm.settle", "settle_selection"): shapes.Settled,
    ("backend.data_fetching.fmp_calendar_fetch", "fetch_economic_calendar"): list[shapes.CalendarEvent],
    ("backend.data_fetching.panels", "series_rows"): list[shapes.IndicatorSeriesRow],
    ("backend.data_fetching.panels", "imf_series_rows"): list[shapes.IndicatorSeriesRow],
    ("backend.llm.scorer_payload", "build_economics_block"): shapes.Economics,
    ("backend.llm.census", "build_census"): shapes.Census,
    ("backend.llm.scorer_payload", "build_scoring_payload"): shapes.ScorerPayload,
    ("backend.llm.assemble", "assemble_country"): shapes.AssembledCountry,
    ("backend.llm.scorer", "score_country"): shapes.ScorerCall,
    ("backend.llm.combine", "run_scoring"): None,          # its answer is checked below
    ("backend.llm.combine", "combine"): shapes.ScoringResult,
    ("backend.llm.watch", "_row"): shapes.WatchItem,
}

#: store writer -> the shape of its one dict argument (or of each in a list).
WRITES = {
    "store.upsert_snapshot": shapes.SnapshotRow,
    "store.write_outlook": shapes.OutlookRow,
    "store.upsert_watch_items": shapes.WatchItem,
    "store.upsert_indicator_series": shapes.IndicatorSeriesRow,
    "feeds.upsert_economic_events": shapes.CalendarEvent,
}


@pytest.fixture(scope="module")
def live() -> dict[str, list[Any]]:
    """The wiring run with every builder's return value and every store write captured, by name."""
    import importlib

    import test_run_wiring as wiring

    got: dict[str, list[Any]] = collections.defaultdict(list)
    real_recording = wiring._recording

    def stashing(rec: Any, label: str, fn: Any) -> Any:
        inner = real_recording(rec, label, fn)

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            got[label].append(args[0] if args else kwargs)
            return inner(*args, **kwargs)
        wrapper.__wrapped__ = fn
        return wrapper

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(wiring, "_recording", stashing)
        for (module, name) in BUILDERS:
            mod = importlib.import_module(module)
            real = getattr(mod, name)

            def capturing(*a: Any, _real: Any = real, _key: str = f"{module}.{name}", **k: Any) -> Any:
                out = _real(*a, **k)
                got[_key].append(out)
                return out
            # Every module-level binding, as the wiring fakes do, so a caller
            # that imported the name directly is captured too.
            wiring._patch_everywhere(mp, real, capturing)
        wiring.run_all()
    return got


@pytest.mark.parametrize("module, name", [k for k, v in BUILDERS.items() if v is not None],
                         ids=lambda x: x if "." not in x else x.rsplit(".", 1)[-1])
def test_each_builder_returns_its_shape(live: dict[str, list[Any]], module: str, name: str) -> None:
    shape = BUILDERS[(module, name)]
    outs = [o for o in live[f"{module}.{name}"] if o is not None]
    assert outs, f"{module}.{name} never ran in the wiring scenarios"
    for i, out in enumerate(outs):
        assert_fits(out, shape, f"{name} #{i}")


def test_the_vote_returns_model_answers_with_their_merge(live: dict[str, list[Any]]) -> None:
    outs = live["backend.llm.combine.run_scoring"]
    assert outs
    for out in outs:
        assert_fits(out["answer"], shapes.ModelAnswer, "run_scoring answer")
        assert "merge" in out["answer"]
        for call in out["calls"]:
            assert_fits(call, shapes.ScorerCall, "run_scoring call")


@pytest.mark.parametrize("writer", sorted(WRITES))
def test_each_row_written_has_its_shape(live: dict[str, list[Any]], writer: str) -> None:
    rows = live[writer]
    assert rows, f"{writer} was never called in the wiring scenarios"
    for i, row in enumerate(rows):
        for j, one in enumerate(row if isinstance(row, list) else [row]):
            assert_fits(one, WRITES[writer], f"{writer} #{i}.{j}")


def test_the_snapshot_manifest_holds_the_census_and_the_scoring_as_built(live: dict[str, list[Any]]) -> None:
    for row in live["store.upsert_snapshot"]:
        assert_fits(row["manifest"], shapes.Manifest, "manifest")
        assert row["manifest"]["census"]["versions"]["scorer_input_sha256"]   # the pipeline's addition


def test_the_article_shape_covers_every_key_an_article_gets(live: dict[str, list[Any]]) -> None:
    """Every article object the run produced, at every stage that returns them."""
    seen = 0
    for built in live["backend.llm.assemble.assemble_country"]:
        for group in ("items", "candidates"):
            for a in built[group]:
                assert_fits(a, shapes.Article, f"assembled {group}")
                seen += 1
        for group in ("selected", "ranked", "eligible"):
            for a in built["gate"][group]:
                assert_fits(a, shapes.Article, f"gate {group}")
    assert seen > 50


# =============================================================================
# Stored: the frozen payloads, calls and merges
# =============================================================================

@pytest.mark.parametrize("path", FROZEN, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_a_stored_scorer_payload_has_the_payload_shape(path: Path) -> None:
    frozen = support.load_json(path)
    assert_fits(frozen["payload"], shapes.ScorerPayload, path.name)
    assert_fits(frozen["economics_resolution"], shapes.Resolution, path.name)


def _calls() -> list[Path]:
    """Return every stored scorer-call file under the freeze fixtures."""
    root =support.FIXTURES / "freeze"
    return sorted(root.glob("*/calls/*.jsonl")) + sorted(root.glob("*/*/calls/*.jsonl"))


@pytest.mark.parametrize("path", _calls(), ids=lambda p: p.stem)
def test_a_stored_call_validates_to_a_model_answer(path: Path) -> None:
    """Each stored raw answer through today's validator, with no article texts."""
    from backend.llm import validate

    rows = support.load_jsonl(path)
    assert rows
    for i, row in enumerate(rows):
        if row.get("raw") is None:
            continue
        ids = sorted({e for q in (row.get("answer") or {}).get("questions", {}).values()
                      for e in q.get("evidence") or []}) or [f"a{n}" for n in range(1, 21)]
        checked = validate.validate(row["raw"], article_ids=ids,
                                    run_date=dt.date.fromisoformat(str(row.get("at") or "2026-11-20")[:10]))
        assert_fits(checked["answer"], shapes.ModelAnswer, f"{path.name} #{i}")
        for v in checked["violations"]:
            assert_fits(v, shapes.Violation, f"{path.name} #{i} violation")
        if row.get("answer") and "step5d" not in path.parts:
            # Step 5d's answers predate the quote rule (step 5e): no `quote`.
            stored = {k: v for k, v in row["answer"].items() if k != "merge"}
            assert_fits(stored, shapes.ModelAnswer, f"{path.name} #{i} stored answer")


def _merges() -> list[Path]:
    """Return every stored merge file (step 5e and step 6)."""
    root =support.BENCHMARK_FIXTURES
    return sorted((root / "step5e" / "merges").glob("*.jsonl")) + \
        sorted((root / "step6" / "scorer_low" / "merges").glob("*.jsonl"))


@pytest.mark.parametrize("path", _merges(), ids=lambda p: f"{p.parent.parent.name}/{p.stem}")
def test_a_stored_merge_and_its_combine_have_their_shapes(path: Path) -> None:
    """The stored merged answers, and `combine` run on them with the frozen
    payload's data, as the freeze does."""
    from backend.llm import combine

    iso2 = path.stem.rsplit("_", 1)[-1]
    frozen = support.load_json(support.BENCHMARK_FIXTURES / "step5e" / f"payload_{iso2}.json")
    ids = [a["id"] for a in frozen["payload"]["articles"]]
    as_of = dt.date.fromisoformat(frozen["run_date"])
    rows = support.load_jsonl(path)
    assert rows
    for i, row in enumerate(rows):
        assert_fits(row["answer"], shapes.ModelAnswer, f"{path.name} #{i}")
        scoring = combine.combine(answer=row["answer"], data=frozen["data"], article_ids=ids,
                                  run_date=as_of, history=None)
        assert_fits(scoring, shapes.ScoringResult, f"{path.name} #{i} combine")
