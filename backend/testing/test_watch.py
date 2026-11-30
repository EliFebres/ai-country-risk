"""The watch list, from the side of the outlook and `/api/outlook`, which read it.

Stable ids, the open/resolve/supersede/expire rules, closed stays closed, and the importance ranking.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

import support
from backend.data_upsert import store
from backend.llm import watch
from backend.data_fetching import market_config

RUN = dt.date(2026, 11, 29)          # a Sunday
NEXT = RUN + dt.timedelta(days=7)


def _event(title: str = "Budget vote in [the capital]", date: str = "2026-12-15", q: str = "F6") -> dict[str, Any]:
    """Return a scheduled event from the scorer's answer."""
    return {"article_id": "a1", "date": date, "event": title, "question": q, "direction": "up"}


def test_an_item_keeps_its_id_across_weeks_and_tellings() -> None:
    a = watch.ingest("PT", RUN, scheduled_events=[_event()])[0]
    b = watch.ingest("PT", NEXT, scheduled_events=[_event("budget vote in [the capital].", "2026-12-16")])[0]
    assert a["item_id"] == b["item_id"]           # same week anchor, same normalised title
    c = watch.ingest("PT", RUN, scheduled_events=[_event(date="2026-12-22")])[0]
    assert c["item_id"] != a["item_id"]           # a different week is a different item
    d = watch.ingest("ES", RUN, scheduled_events=[_event()])[0]
    assert d["item_id"] != a["item_id"]


def test_calendar_rows_reach_the_watch_list_only_when_high_or_medium() -> None:
    rows = [{"event": f"Release {i}", "event_time": "2026-12-10 13:30:00", "importance": imp, "event_id": i}
            for i, imp in enumerate(["h", "m", "l", None])]
    got = watch.ingest("US", RUN, calendar_rows=rows)
    assert sorted(r["source"]["importance"] for r in got) == ["h", "m"]


@pytest.mark.parametrize("event, code", [
    ("CPI YoY (Nov)", "F2"), ("Core PCE Price Index", "F2"),
    ("Interest Rate Decision", "F3"), ("Monetary Policy Statement", "F3"),
    ("Budget Balance", "F6"), ("10-Year Bond Auction", "F6"),
    ("Presidential Election", "O2"), ("Referendum on EU", "O2"),
    ("Retail Sales MoM", None), ("Fed Chair Speech", None),
])
def test_a_calendar_event_takes_its_question_code_from_its_name(event: str, code: str | None) -> None:
    assert market_config.calendar_question(event) == code


def _cal(importance: str, question: str | None, days: int) -> dict[str, Any]:
    """Return a calendar watch item due `days` after the run."""
    return {"kind": "calendar", "due_date": RUN + dt.timedelta(days=days), "question": question,
            "expected_direction": "unclear", "seen_count": 1, "source": {"importance": importance}}


@pytest.mark.parametrize("item, expected", [
    # 0.4 nearness + 0.3 question weight + 0.2 persistence + 0.1 clarity
    ({"kind": "scheduled_event", "due_date": RUN + dt.timedelta(days=5), "question": "F6",
      "expected_direction": "up", "seen_count": 4}, 1.0),
    ({"kind": "scheduled_event", "due_date": RUN + dt.timedelta(days=90), "question": "F6",
      "expected_direction": "unclear", "seen_count": 1}, round(0.3 + 0.2 * 0.25, 4)),
    # halfway between 7 and 90 days: nearness 0.5; information weighs 0.2/0.4 = 0.5
    ({"kind": "scheduled_event", "due_date": RUN + dt.timedelta(days=48), "question": "I1",
      "expected_direction": "down", "seen_count": 2}, round(0.4 * (1 - 41 / 83) + 0.3 * 0.5 + 0.2 * 0.5 + 0.1, 4)),
    # edge ranks last: its question weight is 0.1
    ({"kind": "development", "due_date": None, "question": "E1", "expected_direction": "unclear",
      "seen_count": 1}, round(0.4 * 0.5 + 0.3 * 0.1 + 0.2 * 0.25, 4)),
    # calendar: x1.0 High, x0.6 Medium, x0.3 other; no code caps at 0.5 unless High
    (_cal("h", None, 3), round(0.4 + 0.3 * 0.5 + 0.05, 4)),                  # High: not capped (0.6)
    (_cal("m", None, 3), round(min((0.4 + 0.15 + 0.05) * 0.6, 0.5), 4)),
    (_cal("m", "F2", 3), round((0.4 + 0.3 + 0.05) * 0.6, 4)),                # a code lifts the cap
    (_cal("l", "F2", 3), round((0.4 + 0.3 + 0.05) * 0.3, 4)),
])
def test_importance_is_nearness_question_persistence_and_clarity(item: dict[str, Any], expected: float) -> None:
    assert watch.importance(item, RUN) == expected


def test_an_uncapped_medium_calendar_row_with_no_code_would_exceed_the_cap() -> None:
    """The cap binds in practice: 0.6 × (0.4 + 0.15 + 0.05) is 0.36, so pin a
    case where it matters (a re-seen Medium row with a code-less name)."""
    row = {**_cal("m", None, 1), "seen_count": 4, "expected_direction": "up"}
    raw = (0.4 + 0.15 + 0.2 + 0.1) * 0.6
    assert raw > 0.5
    assert watch.importance(row, RUN) == 0.5
    assert watch.importance({**row, "source": {"importance": "h"}}, RUN) == round(raw / 0.6, 4)


class WatchTable:
    """`watch_item` in memory, behind the store's read and resolve functions."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, items: list[dict[str, Any]]) -> None:
        self.items = {i["item_id"]: dict(i, status="open") for i in items}
        monkeypatch.setattr(store, "read_watch_items",
                            lambda iso2, status=None, first_seen_until=None: [
                                dict(i) for i in self.items.values()
                                if (status is None or i["status"] == status)
                                and (first_seen_until is None or i["first_seen_run_date"] <= first_seen_until)])

        def resolve(iso2: str, item_id: str, *, status: str, resolved_run_date: dt.date, note: str | None = None,
                    evidence: Any = None, superseded_by: str | None = None) -> bool:
            i = self.items.get(item_id)
            if not i or i["status"] != "open":
                return False
            i.update(status=status, resolved_run_date=resolved_run_date, superseded_by=superseded_by)
            return True

        monkeypatch.setattr(store, "resolve_watch_item", resolve)


def test_an_item_is_resolved_then_superseded_then_expired_in_that_order(monkeypatch: pytest.MonkeyPatch) -> None:
    first = watch.ingest("PT", RUN - dt.timedelta(days=60), scheduled_events=[_event(date="2026-10-01")])[0]
    stale = watch.ingest("PT", RUN - dt.timedelta(days=70), new_watch=[{"kind": "development", "title": "Talks",
                                                                         "question": "O2", "evidence": ["a1"]}])[0]
    dated = watch.ingest("PT", RUN, scheduled_events=[_event("Strike", "2026-12-10", "O4")])[0]
    cal = watch.ingest("US", RUN, calendar_rows=[{"event": "CPI", "event_time": "2026-12-10 13:30:00",
                                                   "importance": "h", "event_id": 1}])[0]
    cal["country_iso2"] = "PT"
    later = watch.ingest("PT", RUN, scheduled_events=[_event(date="2027-01-20")])[0]
    table = WatchTable(monkeypatch, [first, stale, dated, cal])

    sup = watch._supersessions([first, stale, dated], [later])
    assert sup == {first["item_id"]: later["item_id"]}
    counts = watch.resolve("PT", RUN, supersessions=sup, model_resolutions=[
        {"item_id": dated["item_id"], "outcome": "happened"},
        {"item_id": cal["item_id"], "outcome": "happened"},           # a calendar row waits for the feed
        {"item_id": first["item_id"], "outcome": "did_not_happen"},  # the verdict comes before supersession
    ])
    status = {k: v["status"] for k, v in table.items.items()}
    assert status[dated["item_id"]] == "happened"
    assert status[first["item_id"]] == "did_not_happen"
    assert status[stale["item_id"]] == "expired"                     # 56 days without a resolution
    assert status[cal["item_id"]] == "open"
    assert counts["calendar_verdicts_ignored"] == 1


def test_a_window_is_due_plus_14_days_or_first_seen_plus_56() -> None:
    assert watch.window_end("scheduled_event", dt.date(2026, 12, 15), RUN) == dt.date(2026, 12, 29)
    assert watch.window_end("development", None, RUN) == RUN + dt.timedelta(days=56)


def test_a_closed_item_is_never_reopened_or_re_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = support.fake_db(monkeypatch)
    store.resolve_watch_item("PT", "x", status="happened", resolved_run_date=RUN)
    assert "WHERE country_iso2 = %s AND item_id = %s AND status = 'open'" in cur.sql("UPDATE watch_item")[0]
    with pytest.raises(ValueError):
        store.resolve_watch_item("PT", "x", status="open", resolved_run_date=RUN)
    executed = []
    monkeypatch.setattr(store.extras, "execute_values", lambda cur, sql, batch, **kw: executed.append(sql) or [])
    store.upsert_watch_items(watch.ingest("PT", RUN, scheduled_events=[_event()]))
    sql = support.squash(executed[0])
    for col in ("importance", "source", "title"):
        assert f"{col} = CASE WHEN watch_item.status = 'open' THEN EXCLUDED.{col} ELSE watch_item.{col} END" in sql
    assert "status" not in sql.split("DO UPDATE SET", 1)[1].split("RETURNING")[0].replace("watch_item.status", "")


@pytest.mark.parametrize("masked, published", [
    ("[The country]'s parliament votes on the budget", "Portugal's parliament votes on the budget"),
    ("Budget vote in [the capital]", "Budget vote in"),
    ("[a city] mayoral election", "Mayoral election"),
    ("[a city]", "A city"),                              # nothing left once placeholders go
    ("[a city] [another country]", "A city another country"),
    ("Talks with [another country", "Talks with another country"),   # an unclosed bracket
    ("Vote on [the country]] reform", "Vote on Portugal reform"),
])
def test_a_published_watch_title_carries_no_placeholder(masked: str, published: str) -> None:
    for kind in ("development", "scheduled_event", "deadline"):
        row = {"kind": kind, "title_masked": masked, "due_date": None, "source": {}}
        got = watch.published_title(row, "PT", {})
        assert "[" not in got and "]" not in got, (kind, got)
        assert got == published, (kind, got)


# --- one release, one slot; ranks stored ---------------------------------------

def _item(item_id: str, kind: str, importance: float, *, q: str | None = "F2", days: int | None = 3,
          impact: str = "h", title: str | None = None) -> dict[str, Any]:
    """Return an open item with its importance already computed."""
    return {"item_id": item_id, "kind": kind, "importance": importance, "question": q,
            "due_date": None if days is None else RUN + dt.timedelta(days=days),
            "title": title or item_id, "title_masked": title or item_id, "source": {"importance": impact}}


def test_one_calendar_release_takes_one_slot_and_developments_fill_the_rest() -> None:
    cpi = [_item(f"cpi{i}", "calendar", 0.73, title=t) for i, t in
           enumerate(["CPI YoY", "CPI s.a", "Core Inflation Rate MoM", "Inflation Rate MoM"])]
    devs = [_item(f"dev{i}", "development", 0.6 - i / 100, q="O1", days=None) for i in range(4)]
    fed = _item("fed", "calendar", 0.73, q="F3", title="Fed Interest Rate Decision")
    top = watch.top_items(cpi + devs + [fed])
    assert [i["item_id"] for i in top] == ["cpi0", "fed", "dev0", "dev1", "dev2"]


def test_within_one_release_the_most_important_then_high_then_event_name_is_shown() -> None:
    a = _item("a", "calendar", 0.5, impact="m", title="A release")
    b = _item("b", "calendar", 0.5, impact="h", title="Z release")
    c = _item("c", "calendar", 0.5, impact="h", title="B release")
    assert [i["item_id"] for i in watch.top_items([a, b, c])] == ["c"]
    assert [i["item_id"] for i in watch.top_items([a, b, {**c, "importance": 0.4}])] == ["b"]
    assert [i["item_id"] for i in watch.top_items([{**a, "importance": 0.6}, b, c])] == ["a"]


def test_releases_on_different_dates_or_questions_each_take_a_slot() -> None:
    items = [_item("cpi_nov", "calendar", 0.7, days=3), _item("cpi_dec", "calendar", 0.7, days=33),
             _item("pce_nov", "calendar", 0.7, q="F3", days=3), _item("nocode1", "calendar", 0.5, q=None),
             _item("nocode2", "calendar", 0.5, q=None)]
    assert len(watch.top_items(items)) == 5


def test_a_past_due_high_item_with_no_code_is_capped_like_any_other() -> None:
    row = {**_cal("h", None, -2), "seen_count": 3}
    assert watch.importance(row, RUN) == 0.5
    assert watch.importance({**row, "due_date": RUN + dt.timedelta(days=2)}, RUN) == round(0.4 + 0.15 + 0.15, 4)


def test_the_shown_rank_is_stored_in_order_and_cleared_the_next_week(monkeypatch: pytest.MonkeyPatch) -> None:
    con = support.duck_db(monkeypatch, "watch_item")
    for n, item_id in enumerate(["a", "b", "c"]):
        con.execute("INSERT INTO watch_item (country_iso2, item_id, kind, title, window_end, first_seen_run_date, "
                    "last_seen_run_date) VALUES ('US', ?, 'development', ?, ?, ?, ?)", [item_id, item_id, NEXT, RUN, RUN])
    store.mark_watch_shown("US", ["b", "a"])
    ranks = lambda: dict(con.execute("SELECT item_id, shown_rank FROM watch_item ORDER BY item_id").fetchall())  # noqa: E731
    assert ranks() == {"a": 2, "b": 1, "c": None}
    store.mark_watch_shown("US", ["c"])
    assert ranks() == {"a": None, "b": None, "c": 1}
    assert [r[0] for r in con.execute("SELECT item_id FROM watch_item WHERE ever_shown ORDER BY item_id").fetchall()] \
        == ["a", "b", "c"]
