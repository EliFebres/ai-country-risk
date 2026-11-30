"""The store from the reader's side: the roster seed, schema provisioning, the caches and the connection helpers.

Each test asserts that what was written is read back and acted on: a write nobody reads is the failure caught here.
"""

from __future__ import annotations

from typing import Any, NoReturn

import pytest

from backend.data_upsert import feeds
from backend.util import roster as roster_mod, pipeline


class TestSeedRoster:
    """`country` is the parent every foreign key points at, so the run proves it arrived."""

    def test_every_roster_country_is_read_back(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The happy path: what the roster promised is what the database returns."""
        seen = {}

        def fake_upsert(roster: list[dict[str, Any]] | None = None) -> int:
            rows = roster if roster is not None else roster_mod.COUNTRY_ROSTER
            seen.update({c["iso2"]: c for c in rows})
            return len(rows)

        monkeypatch.setattr(feeds, "upsert_countries", fake_upsert)
        monkeypatch.setattr(feeds, "read_countries", lambda: dict(seen))

        assert pipeline.seed_roster() == len(roster_mod.COUNTRY_ROSTER)

    def test_a_country_that_did_not_arrive_stops_the_run(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A silent partial write is the bug; it has to be loud at the seed, not
        a hundred lines later as a foreign-key error on one country."""
        monkeypatch.setattr(feeds, "upsert_countries", lambda roster=None: 48)
        monkeypatch.setattr(
            feeds,
            "read_countries",
            lambda: {
                c["iso2"]: {"name": c["name"]}
                for c in roster_mod.COUNTRY_ROSTER
                if c["iso2"] != "TW"
            },
        )

        with pytest.raises(RuntimeError, match="TW"):
            pipeline.seed_roster()

    def test_a_write_that_did_nothing_at_all_stops_the_run(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """`upsert_countries` returning cleanly is not evidence of anything."""
        monkeypatch.setattr(feeds, "upsert_countries", lambda roster=None: 0)
        monkeypatch.setattr(feeds, "read_countries", dict)

        with pytest.raises(RuntimeError, match="country seed did not reach"):
            pipeline.seed_roster()


class TestRoster:
    """The roster is the single source of truth, so its shape is pinned here."""

    def test_is_the_msci_universe_plus_russia(self) -> None:
        tiers = {}
        for c in roster_mod.COUNTRY_ROSTER:
            tiers[c["tier"]] = tiers.get(c["tier"], 0) + 1
        assert tiers == {"DM": 23, "EM": 24, "Special": 1}
        assert len(roster_mod.COUNTRY_ROSTER) == 48

    def test_codes_are_unique_and_well_formed(self) -> None:
        iso2 = [c["iso2"] for c in roster_mod.COUNTRY_ROSTER]
        iso3 = [c["iso3"] for c in roster_mod.COUNTRY_ROSTER]
        assert len(set(iso2)) == len(iso2)
        assert len(set(iso3)) == len(iso3)
        assert all(len(c) == 2 and c.isupper() for c in iso2)
        assert all(len(c) == 3 and c.isupper() for c in iso3)

    def test_every_entry_carries_a_map_position(self) -> None:
        """The front-end reads positions from `country`, seeded from here, so a
        missing coordinate is a country that renders nowhere."""
        for c in roster_mod.COUNTRY_ROSTER:
            assert -90 <= c["lat"] <= 90, c["name"]
            assert -180 <= c["lng"] <= 180, c["name"]

    def test_derived_lookups_cover_the_whole_roster(self) -> None:
        for m in (roster_mod.ISO3_BY_ISO2, roster_mod.COUNTRY_NAME_BY_ISO2, roster_mod.TIER_BY_ISO2):
            assert len(m) == len(roster_mod.COUNTRY_ROSTER)


# ---------------------------------------------------------------------------
# The evidence store: `article` bodies and the `llm_artifact` cache.
# ---------------------------------------------------------------------------


class _FakeCursor:
    """Records what was executed, and answers `verify`'s existence probe."""

    def __init__(self, present: bool = True) -> None:
        self.executed: list[tuple[str, Any]] = []
        self._present = present

    def execute(self, sql: str, params: Any = None) -> None:
        """Record the statement, whitespace squashed."""
        self.executed.append((" ".join(sql.split()), params))

    def fetchone(self) -> tuple:
        """Answer the existence probe: the table is there or it is not."""
        return ("public.article",) if self._present else (None,)

    def fetchall(self) -> list[tuple]:
        """Answer the drift probes: no columns (absent, about to be created), and a present table's key."""
        sql, params = self.executed[-1] if self.executed else ("", None)
        if "pg_index" in sql and self._present:
            from backend.data_upsert import schema
            table = params[0].split(".", 1)[1]
            return [(c,) for c in schema.expected_primary_key(schema.TABLES[table])]
        return []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class _FakeConn:
    """A connection over one `_FakeCursor` that records commit and rollback."""

    def __init__(self, cur: _FakeCursor) -> None:
        self._cur = cur
        self.committed = False
        self.rolled_back = False
        self.autocommit = True

    def cursor(self) -> _FakeCursor:
        """Return the one cursor."""
        return self._cur

    def commit(self) -> None:
        """Record a commit."""
        self.committed = True

    def rollback(self) -> None:
        """Record a rollback."""
        self.rolled_back = True

    def close(self) -> None:
        """Do nothing: there is nothing to close."""
        pass


class TestSchemaProvisioning:

    def test_every_statement_is_safe_to_run_again(self) -> None:
        """`create_all` runs on every startup, so a second run must be a no-op."""
        from backend.data_upsert import schema

        cur = _FakeCursor()
        schema.create_all(cur)
        for sql, _ in cur.executed:
            assert "IF NOT EXISTS" in sql, sql


    def test_provisioning_that_created_nothing_is_an_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A CREATE TABLE IF NOT EXISTS that returns without raising is not
        evidence that the table is there. This is the consumer-side check."""
        from backend.data_upsert import store

        cur = _FakeCursor(present=False)
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))

        with pytest.raises(RuntimeError, match="did not create"):
            store.ensure_schema()

    def test_provisioning_that_worked_reports_every_table(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from backend.data_upsert import schema, store

        cur = _FakeCursor(present=True)
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))

        got = store.ensure_schema()
        assert set(got) == set(schema.table_names())
        assert all(got.values())
        assert len(got) == 12


class TestArtifactCache:
    def test_a_lookup_is_keyed_on_kind_version_and_mode(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The whole point of deriving `version` from the prompt text is that an
        edited prompt stops matching. That only holds if the read asks for it."""
        from backend.data_upsert import store

        cur = _FakeCursor()
        cur.fetchall = lambda: []
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))

        store.read_artifacts(["h1", "h2"], kind="digest", version="v-abc", mode="named")

        sql, params = cur.executed[-1]
        assert "FROM llm_artifact" in sql
        assert params == ("digest", "v-abc", "named", "", ["h1", "h2"])

    def test_a_miss_is_an_absent_key_not_a_null(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """"We have no answer" and "the model answered null" are different facts."""
        from backend.data_upsert import store

        cur = _FakeCursor()
        cur.fetchall = lambda: [("h1", {"label": "structural"})]
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))

        got = store.read_artifacts(["h1", "h2"], kind="relevance", version="v1")
        assert got == {"h1": {"label": "structural"}}
        assert "h2" not in got

    def test_nothing_to_look_up_asks_the_database_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from backend.data_upsert import store

        def boom() -> NoReturn:
            raise AssertionError("opened a connection for an empty lookup")

        monkeypatch.setattr(store.db, "connect", boom)
        assert store.read_artifacts([], kind="digest", version="v1") == {}

    def test_a_written_row_carries_the_version_that_produced_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from backend.data_upsert import store

        cur = _FakeCursor()
        captured = {}
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))
        monkeypatch.setattr(
            store.db,
            "execute_values",
            lambda c, sql, rows, **kw: captured.update(sql=" ".join(sql.split()), rows=rows),
        )

        store.write_artifacts(
            [("h1", {"label": "incident"})],
            kind="relevance",
            version="v-abc",
            model="gpt-4o-mini-2024-07-18",
        )

        h, kind, version, mode, country, model, _payload = captured["rows"][0]
        assert (h, kind, version, mode, country) == ("h1", "relevance", "v-abc", "named", "")
        assert model == "gpt-4o-mini-2024-07-18"
        assert ("ON CONFLICT (content_sha256, kind, version, mode, country_iso2) "
                "DO NOTHING") in captured["sql"]


class TestArticleStore:
    def test_a_row_without_a_url_is_not_stored(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The URL is half the key. The country is not stored at all: it is a
        fact about the run, and lives in the manifest."""
        from backend.data_upsert import store

        def boom() -> NoReturn:
            raise AssertionError("opened a connection for nothing to write")

        monkeypatch.setattr(store.db, "connect", boom)
        assert store.upsert_articles([{"title": "x", "body": "text"}]) == 0

    def test_a_changed_body_is_a_new_row_and_never_an_overwrite(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Last week's manifest points at last week's text by its hash."""
        from backend.data_upsert import store

        cur = _FakeCursor()
        captured = {}
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))
        monkeypatch.setattr(
            store.db,
            "execute_values",
            lambda c, sql, rows, **kw: captured.update(sql=" ".join(sql.split())),
        )

        store.upsert_articles([{"url": "http://x", "content_sha256": "abc", "body": "t"}])
        assert "ON CONFLICT (url, content_sha256)" in captured["sql"]
        update = captured["sql"].split("DO UPDATE SET", 1)[1]
        assert "body" not in update.replace("body_", "")
        assert "country_iso2" not in captured["sql"]
        assert "body_status" not in captured["sql"]


class TestConnectionHelpers:
    """`db.transaction()` and `db.connection()`, the scaffolding every store and
    feeds function opens its connection through, against a recording connection."""

    class _Conn:
        """A connection that appends autocommit changes, commit, rollback and close to `calls`."""

        def __init__(self, calls: list[Any]) -> None:
            self.calls = calls

        def __setattr__(self, name: str, value: Any) -> None:
            if name == "autocommit":
                self.calls.append(("autocommit", value))
            object.__setattr__(self, name, value)

        def commit(self) -> None:
            """Record a commit."""
            self.calls.append("commit")

        def rollback(self) -> None:
            """Record a rollback."""
            self.calls.append("rollback")

        def close(self) -> None:
            """Record a close."""
            self.calls.append("close")

    def _connect(self, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
        """Route `db.connect` to a recording connection; return the list it records into."""
        from backend.util import db

        calls = []

        def connect() -> TestConnectionHelpers._Conn:
            calls.append("connect")
            return self._Conn(calls)

        monkeypatch.setattr(db, "connect", connect)
        return calls

    def test_a_transaction_commits_once_on_success_and_closes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from backend.util import db

        calls = self._connect(monkeypatch)
        with db.transaction() as conn:
            calls.append("work")
        assert isinstance(conn, self._Conn)
        assert calls == ["connect", ("autocommit", False), "work", "commit", "close"]

    def test_a_return_inside_a_transaction_commits_before_closing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from backend.util import db

        calls = self._connect(monkeypatch)

        def write() -> int:
            with db.transaction():
                calls.append("work")
                return 7

        assert write() == 7
        assert calls == ["connect", ("autocommit", False), "work", "commit", "close"]

    def test_a_failed_transaction_rolls_back_re_raises_and_never_commits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from backend.util import db

        calls = self._connect(monkeypatch)
        with pytest.raises(KeyError, match="boom"):
            with db.transaction():
                calls.append("work")
                raise KeyError("boom")
        assert calls == ["connect", ("autocommit", False), "work", "rollback", "close"]

    def test_a_failed_commit_rolls_back_and_closes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from backend.util import db

        calls = self._connect(monkeypatch)

        def refuse() -> NoReturn:
            calls.append("commit")
            raise RuntimeError("commit failed")

        with pytest.raises(RuntimeError, match="commit failed"):
            with db.transaction() as conn:
                object.__setattr__(conn, "commit", refuse)
        assert calls == ["connect", ("autocommit", False), "commit", "rollback", "close"]

    def test_the_read_form_never_commits_or_rolls_back_and_always_closes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from backend.util import db

        calls = self._connect(monkeypatch)
        with db.connection():
            calls.append("read")
        with pytest.raises(ValueError):
            with db.connection():
                calls.append("read")
                raise ValueError
        assert calls == ["connect", "read", "close", "connect", "read", "close"]

    def test_a_refused_writer_raises_before_any_connection_is_opened(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from backend.data_upsert import store
        from backend.util import db

        calls = self._connect(monkeypatch)
        with db.restricted("a tool"):
            with pytest.raises(db.WriteRefused):
                store.mark_watch_shown("PT", ["x"])
            with pytest.raises(db.WriteRefused):
                feeds.upsert_market_prices([{"symbol": "SP500"}])
            with pytest.raises(db.WriteRefused):
                store.write_diagnostic(country_iso2="PT", run_date="2026-11-29", kind="canary", model="m", payload={})
        assert calls == []
