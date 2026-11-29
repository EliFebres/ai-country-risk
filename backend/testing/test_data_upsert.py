"""
Tests for backend/data_upsert.

Consumer-side tests: each one asserts that what was written is read back and
acted on. None of them assert that a write happened — a write nobody reads is
the failure these tests exist to catch.

The suite touches no database. `data_push`'s module-level functions are replaced
at the attribute boundary, which is where the rest of this suite draws the line.
"""

import pytest

from backend.data_upsert import data_push
from backend.util import constants, pipeline


class TestSeedRoster:
    """`country` is the parent every foreign key points at, so the run proves it arrived."""

    def test_every_roster_country_is_read_back(self, monkeypatch):
        """The happy path: what the roster promised is what the database returns."""
        seen = {}

        def fake_upsert(roster=None):
            rows = roster if roster is not None else constants.COUNTRY_ROSTER
            seen.update({c["iso2"]: c for c in rows})
            return len(rows)

        monkeypatch.setattr(data_push, "upsert_countries", fake_upsert)
        monkeypatch.setattr(data_push, "read_countries", lambda: dict(seen))

        assert pipeline.seed_roster() == len(constants.COUNTRY_ROSTER)

    def test_a_country_that_did_not_arrive_stops_the_run(self, monkeypatch):
        """A silent partial write is the bug; it has to be loud at the seed, not
        a hundred lines later as a foreign-key error on one country."""
        monkeypatch.setattr(data_push, "upsert_countries", lambda roster=None: 48)
        monkeypatch.setattr(
            data_push,
            "read_countries",
            lambda: {
                c["iso2"]: {"name": c["name"]}
                for c in constants.COUNTRY_ROSTER
                if c["iso2"] != "TW"
            },
        )

        with pytest.raises(RuntimeError, match="TW"):
            pipeline.seed_roster()

    def test_a_write_that_did_nothing_at_all_stops_the_run(self, monkeypatch):
        """`upsert_countries` returning cleanly is not evidence of anything."""
        monkeypatch.setattr(data_push, "upsert_countries", lambda roster=None: 0)
        monkeypatch.setattr(data_push, "read_countries", dict)

        with pytest.raises(RuntimeError, match="country seed did not reach"):
            pipeline.seed_roster()


class TestRoster:
    """The roster is the single source of truth, so its shape is pinned here."""

    def test_is_the_msci_universe_plus_russia(self):
        tiers = {}
        for c in constants.COUNTRY_ROSTER:
            tiers[c["tier"]] = tiers.get(c["tier"], 0) + 1
        assert tiers == {"DM": 23, "EM": 24, "Special": 1}
        assert len(constants.COUNTRY_ROSTER) == 48

    def test_codes_are_unique_and_well_formed(self):
        iso2 = [c["iso2"] for c in constants.COUNTRY_ROSTER]
        iso3 = [c["iso3"] for c in constants.COUNTRY_ROSTER]
        assert len(set(iso2)) == len(iso2)
        assert len(set(iso3)) == len(iso3)
        assert all(len(c) == 2 and c.isupper() for c in iso2)
        assert all(len(c) == 3 and c.isupper() for c in iso3)

    def test_every_entry_carries_a_map_position(self):
        """The front-end reads positions from `country`, seeded from here, so a
        missing coordinate is a country that renders nowhere."""
        for c in constants.COUNTRY_ROSTER:
            assert -90 <= c["lat"] <= 90, c["name"]
            assert -180 <= c["lng"] <= 180, c["name"]

    def test_derived_lookups_cover_the_whole_roster(self):
        for m in (constants.ISO3_BY_ISO2, constants.COUNTRY_NAME_BY_ISO2, constants.TIER_BY_ISO2):
            assert len(m) == len(constants.COUNTRY_ROSTER)


# ---------------------------------------------------------------------------
# The evidence store: `article` bodies and the `llm_artifact` cache.
# ---------------------------------------------------------------------------


class _FakeCursor:
    """Records what was executed, and answers `verify`'s existence probe."""

    def __init__(self, present=True):
        self.executed = []
        self._present = present

    def execute(self, sql, params=None):
        self.executed.append((" ".join(sql.split()), params))

    def fetchone(self):
        return ("public.article",) if self._present else (None,)

    def fetchall(self):
        # The drift probe asks information_schema for each table's columns. An
        # empty answer means "this table does not exist yet", which is not
        # drift — it is about to be created. The key probe (step 7a) is
        # answered with the declared key of a table that is present.
        sql, params = self.executed[-1] if self.executed else ("", None)
        if "pg_index" in sql and self._present:
            from backend.data_upsert import schema
            table = params[0].split(".", 1)[1]
            return [(c,) for c in schema.expected_primary_key(schema.TABLES[table])]
        return []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeConn:
    def __init__(self, cur):
        self._cur = cur
        self.committed = False
        self.rolled_back = False
        self.autocommit = True

    def cursor(self):
        return self._cur

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


class TestSchemaProvisioning:
    def test_create_all_provisions_every_table(self):
        from backend.data_upsert import schema

        cur = _FakeCursor()
        created = schema.create_all(cur)
        sql = " ".join(s for s, _ in cur.executed)
        for table in created:
            assert f"CREATE TABLE IF NOT EXISTS {table}" in sql
        # Twelve. Not thirteen, not eleven.
        assert len(created) == 12, created

    def test_every_statement_is_safe_to_run_again(self):
        """`create_all` runs on every startup, so a second run must be a no-op."""
        from backend.data_upsert import schema

        cur = _FakeCursor()
        schema.create_all(cur)
        for sql, _ in cur.executed:
            assert "IF NOT EXISTS" in sql, sql

    def test_the_artifact_key_carries_version_and_mode(self):
        """Two answers to the same text under different prompts are different rows."""
        from backend.data_upsert import schema

        assert (
            "PRIMARY KEY (content_sha256, kind, version, mode, country_iso2)"
            in " ".join(schema.LLM_ARTIFACT.split())
        )

    def test_provisioning_that_created_nothing_is_an_error(self, monkeypatch):
        """A CREATE TABLE IF NOT EXISTS that returns without raising is not
        evidence that the table is there. This is the consumer-side check."""
        from backend.data_upsert import store

        cur = _FakeCursor(present=False)
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))

        with pytest.raises(RuntimeError, match="did not create"):
            store.ensure_schema()

    def test_provisioning_that_worked_reports_every_table(self, monkeypatch):
        from backend.data_upsert import schema, store

        cur = _FakeCursor(present=True)
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))

        got = store.ensure_schema()
        assert set(got) == set(schema.table_names())
        assert all(got.values())
        assert len(got) == 12


class TestArtifactCache:
    def test_a_lookup_is_keyed_on_kind_version_and_mode(self, monkeypatch):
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

    def test_a_miss_is_an_absent_key_not_a_null(self, monkeypatch):
        """"We have no answer" and "the model answered null" are different facts."""
        from backend.data_upsert import store

        cur = _FakeCursor()
        cur.fetchall = lambda: [("h1", {"label": "structural"})]
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))

        got = store.read_artifacts(["h1", "h2"], kind="relevance", version="v1")
        assert got == {"h1": {"label": "structural"}}
        assert "h2" not in got

    def test_nothing_to_look_up_asks_the_database_nothing(self, monkeypatch):
        from backend.data_upsert import store

        def boom():
            raise AssertionError("opened a connection for an empty lookup")

        monkeypatch.setattr(store.db, "connect", boom)
        assert store.read_artifacts([], kind="digest", version="v1") == {}

    def test_a_written_row_carries_the_version_that_produced_it(self, monkeypatch):
        from backend.data_upsert import store

        cur = _FakeCursor()
        captured = {}
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))
        monkeypatch.setattr(
            store.extras,
            "execute_values",
            lambda c, sql, rows: captured.update(sql=" ".join(sql.split()), rows=rows),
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
    def test_a_row_without_a_url_is_not_stored(self, monkeypatch):
        """The URL is half the key. The country is not stored at all: it is a
        fact about the run, and lives in the manifest."""
        from backend.data_upsert import store

        def boom():
            raise AssertionError("opened a connection for nothing to write")

        monkeypatch.setattr(store.db, "connect", boom)
        assert store.upsert_articles([{"title": "x", "body": "text"}]) == 0

    def test_a_changed_body_is_a_new_row_and_never_an_overwrite(self, monkeypatch):
        """Last week's manifest points at last week's text by its hash."""
        from backend.data_upsert import store

        cur = _FakeCursor()
        captured = {}
        monkeypatch.setattr(store.db, "connect", lambda: _FakeConn(cur))
        monkeypatch.setattr(
            store.extras,
            "execute_values",
            lambda c, sql, rows: captured.update(sql=" ".join(sql.split())),
        )

        store.upsert_articles([{"url": "http://x", "content_sha256": "abc", "body": "t"}])
        assert "ON CONFLICT (url, content_sha256)" in captured["sql"]
        update = captured["sql"].split("DO UPDATE SET", 1)[1]
        assert "body" not in update.replace("body_", "")
        assert "country_iso2" not in captured["sql"]
        assert "body_status" not in captured["sql"]
