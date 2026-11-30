"""The vote, from the side of `combine.combine`, which reads `run_scoring(...)["answer"]` as the country's answer.

How many calls are made and how their answers become one; the fake is answers served in order through `call_fn`.
"""

from __future__ import annotations

from typing import Any

import pytest

import support
from backend.llm import combine
from backend.llm import instrument


def _run(levels_per_call: list[int | None], **extra_per_call: list[Any]) -> tuple[dict[str, Any], list[int]]:
    """Run the vote over one F1 level (or None) per call, plus any per-call fields.

    Returns:
        The vote's result and the indexes of the calls it made.
    """
    answers = []
    for i, lv in enumerate(levels_per_call):
        a = support.blank_answer(**({"F1": (lv, [f"a{i}"])} if lv is not None else {}))
        for key, per_call in extra_per_call.items():
            a[key] = per_call[i]
        answers.append(a)
    call = support.calls_from(answers)
    out = combine.run_scoring(call)
    return out, call.asked


def test_the_constants_are_three_five_seven_and_three_answered() -> None:
    assert (instrument.CALLS_PER_COUNTRY, instrument.VOTE_CALLS, instrument.VOTE_MAX_CALLS) == (3, 5, 7)
    assert instrument.VOTE_MIN_ANSWERED == 3


@pytest.mark.parametrize("levels, calls, level", [
    # unanimous after three: the median of three, no extension
    ([2, 2, 2], 3, 2),
    ([None, None, None], 3, None),
    # split after three: two more calls, plurality of five
    ([1, 2, 2, 2, 3], 5, 2),
    # a tie at five: one more call at a time, recounted, up to seven
    ([1, 1, 2, 2, None, 2], 6, 2),
    ([1, 1, 2, 2, None, None, 1], 7, 1),
    # still tied at seven: the median of the answered levels, upper middle
    ([1, 1, 2, 2, None, None, None], 7, 2),
    ([0, 0, 3, 3, 1, 1, None], 7, 1),        # answered [0,0,1,1,3,3]: upper middle is index 3 -> 1
])
def test_a_split_vote_extends_to_five_then_seven_and_takes_the_plurality(levels: list[int | None], calls: int, level: int | None) -> None:
    out, asked = _run(levels)
    assert len(asked) == calls
    assert out["answer"]["questions"]["F1"]["level"] == level
    assert out["merge"]["k"] == calls
    assert out["merge"]["unanimous"] is (calls == 3)


def test_fewer_than_three_answers_is_a_null_whatever_the_majority() -> None:
    """Three of seven answered is enough; two of five is not."""
    out, _ = _run([2, 2, None, None, None])
    assert out["answer"]["questions"]["F1"]["level"] is None
    out, _ = _run([2, 2, None, None, None, 1, 1])  # five calls split, two answered: no tie to extend
    assert out["answer"]["questions"]["F1"]["level"] is None
    out, _ = _run([2, None, 2, None, 2])
    assert out["answer"]["questions"]["F1"]["level"] == 2


def test_the_five_call_plurality_with_three_answered_reads_the_most_common_level() -> None:
    out, asked = _run([0, 1, 1, None, None])
    assert len(asked) == 5
    assert out["answer"]["questions"]["F1"]["level"] == 1


def test_the_final_tie_is_the_upper_middle_and_is_recorded() -> None:
    out, asked = _run([1, 1, 2, 2, None, None, None])
    assert len(asked) == 7
    assert out["answer"]["questions"]["F1"]["level"] == 2
    assert out["merge"]["tied"] == ["F1"]
    # The winning level's evidence is the union of the calls that gave it.
    assert out["answer"]["questions"]["F1"]["evidence"] == ["a2", "a3"]


def test_a_failed_call_stops_the_country_rather_than_voting_on_fewer() -> None:
    def call(i: int) -> dict[str, Any]:
        return {"answer": None, "failed": "boom"} if i == 1 else {"answer": support.blank_answer(), "failed": None}
    with pytest.raises(RuntimeError):
        combine.run_scoring(call)


def _event(aid: str, date: str, direction: str = "up") -> dict[str, Any]:
    """Return a scheduled event citing `aid`."""
    return {"article_id": aid, "date": date, "event": "vote", "question": "O2", "direction": direction}


def test_an_event_is_kept_by_a_majority_of_distinct_calls_at_its_earliest_date() -> None:
    events = [
        [_event("a1", "2026-10-12"), _event("a1", "2026-10-11")],   # one call, two dates: one vote
        [_event("a1", "2026-10-10")],
        [_event("a1", "2026-10-14"), _event("a9", "2026-10-20")],
        [],
        [],
    ]
    out, asked = _run([1, 2, 3, 3, 3], scheduled_events=events)
    assert len(asked) == 5
    kept = out["answer"]["scheduled_events"]
    assert kept == [_event("a1", "2026-10-10")]   # 3 of 5 calls; a9 had 1 of 5


def test_an_event_listed_by_half_the_calls_is_dropped() -> None:
    events = [[_event("a1", "2026-10-10")], [_event("a1", "2026-10-10")], [_event("a1", "2026-10-11")], [], [], []]
    # six calls (a tie at five on F1 forces a sixth that breaks it); three of six is half, not a majority
    out, asked = _run([1, 1, 2, 2, None, 2], scheduled_events=events)
    assert len(asked) == 6
    assert out["answer"]["scheduled_events"] == []


@pytest.mark.parametrize("votes, expected", [
    ([True, True, False], True),
    ([True, False, False], False),
    ([True, True, False, False, None, None], False),
    ([True, True, True, False, False, False], False),  # a tie is not raised
    ([True, True, True, True, False, False, False], True),
])
def test_a_condition_flag_is_raised_only_by_a_majority(votes: list[bool | None], expected: bool) -> None:
    answers = []
    for v in votes:
        a = support.blank_answer()
        a["condition_flags"]["capital_controls"] = bool(v)
        answers.append(a)
    merged = (combine.merge_answers if len(answers) == 3 else combine.vote_merge)(answers)
    assert merged["condition_flags"]["capital_controls"] is expected
