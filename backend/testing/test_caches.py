"""The model-output cache, from the side of a run that reads it: served only under the same prompt, model, modes and country.

The real `store` functions run against an in-memory `llm_artifact` keyed as the schema is, so the SQL decides a hit.
"""

from __future__ import annotations

from typing import Any

import pytest

import support
from backend.data_upsert import schema, store
from backend.llm import digest, client, masking
from backend.llm import gate as gate_mod

PK = ("content_sha256", "kind", "version", "mode", "country_iso2")


class ArtifactTable:
    """`llm_artifact`, in memory, read and written through the real store code."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.rows: dict[tuple[str, str, str, str, str], Any] = {}
        table = self

        class Cur(support.FakeCursor):
            def execute(self, sql: str, params: Any = None) -> None:
                super().execute(sql, params)
                s = support.squash(sql)
                if s.startswith("SELECT content_sha256, payload FROM llm_artifact"):
                    assert "kind = %s AND version = %s AND mode = %s AND country_iso2 = %s" in s
                    kind, version, mode, iso2, wanted = params
                    self._rows = [(h, p) for (h, k, v, m, c), p in table.rows.items()
                                  if k == kind and v == version and m == mode and c == iso2 and h in wanted]
                else:
                    self._rows = []

            def fetchall(self) -> list[tuple]:
                return list(self._rows)

        def execute_values(cur: Any, sql: str, batch: Any, *a: Any, **kw: Any) -> None:
            assert "ON CONFLICT (content_sha256, kind, version, mode, country_iso2) DO NOTHING" in support.squash(sql)
            for h, kind, version, mode, iso2, model, payload in batch:
                payload = getattr(payload, "adapted", payload)   # psycopg2's Json wrapper
                table.rows.setdefault((h, kind, version, mode, iso2), payload)

        monkeypatch.setattr(store.db, "connect", lambda *a, **kw: support.FakeConn(Cur()))
        monkeypatch.setattr(store.extras, "execute_values", execute_values)


def test_the_table_key_is_hash_kind_version_mode_country() -> None:
    assert schema.expected_primary_key(schema.LLM_ARTIFACT) == list(PK)


class FakeGate:
    """Stands in for `client.make_client`: counts the articles it is asked about."""

    def __init__(self) -> None:
        self.asked = 0

    def __call__(self, spec: Any, *, api_key: str | None = None, max_tokens: int | None = None) -> Any:
        gate = self

        class Structured:
            def invoke(self, messages: list[Any]) -> dict[str, Any]:
                gate.asked += 1
                return {"parsed": {"what_happened": "x", "exclusion": "none", "test": "T1",
                                   "high_impact_event": False, "ledger": "friction", "reason": "r"},
                        "raw": support.Raw()}

        class Client:
            def with_structured_output(self, **kw: Any) -> Structured:
                return Structured()

        return Client()


ARTICLES = [{"title": f"Story {i}", "source": "Outlet", "text": f"Body of story {i}. " * 20,
             "publisher_link": f"https://outlet.example/{i}"} for i in range(3)]

LUNA = client.ModelSpec("gpt-6-luna", reasoning_effort="none")
MINI = client.ModelSpec("gpt-4o-mini")


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch) -> FakeGate:
    """The fake gate model behind an in-memory artifact table, with a fake key."""
    ArtifactTable(monkeypatch)
    fake = FakeGate()
    monkeypatch.setattr(client, "make_client", fake)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    return fake


def test_a_gate_verdict_is_served_to_the_same_model_and_never_to_another(gate: FakeGate) -> None:
    first = gate_mod.classify(ARTICLES, "Portugal", "PT", spec=LUNA)
    assert gate.asked == 3 and not any(v["cached"] for v in first.values())

    again = gate_mod.classify(ARTICLES, "Portugal", "PT", spec=LUNA)
    assert gate.asked == 3 and all(v["cached"] for v in again.values())

    gate_mod.classify(ARTICLES, "Portugal", "PT", spec=MINI)
    assert gate.asked == 6          # another model: every article asked again

    gate_mod.classify(ARTICLES, "Portugal", "PT", spec=client.ModelSpec("gpt-6-luna", reasoning_effort="low"))
    assert gate.asked == 9          # another effort is another instrument


@pytest.mark.parametrize("change", [
    {"mode": "masked"},             # masked and named never cross
    {"input_mode": "snippet"},
    {"iso2": "ES"},
])
def test_a_gate_verdict_is_not_served_across_mode_input_or_country(gate: FakeGate, change: dict[str, Any]) -> None:
    gate_mod.classify(ARTICLES, "Portugal", "PT", spec=LUNA)
    assert gate.asked == 3
    iso2 = change.get("iso2", "PT")
    gate_mod.classify(ARTICLES, "Portugal", iso2, spec=LUNA, mode=change.get("mode", "named"),
                       input_mode=change.get("input_mode", "body"))
    assert gate.asked == 6


def test_a_digest_is_served_to_the_same_model_and_mode_only(monkeypatch: pytest.MonkeyPatch) -> None:
    ArtifactTable(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    made = []

    def make(spec: Any, *, api_key: str | None = None, max_tokens: int | None = None) -> Any:
        class C:
            def with_structured_output(self, **kw: Any) -> support.FakeStructured:
                return support.FakeStructured([{"what_happened": "x", "body_quality": "article"}] * 10)
        made.append(spec.tag())
        return C()

    monkeypatch.setattr(client, "make_client", make)
    monkeypatch.setattr(digest, "digest_text",
                        lambda body, spec=None, meter=None, structured=None: {"what_happened": "x"})

    def generated(**kw: Any) -> int:
        return digest.digest_articles(ARTICLES, **kw)["counts"]["generated"]

    assert generated(spec=LUNA) == 3
    assert generated(spec=LUNA) == 0
    assert generated(spec=MINI) == 3
    assert generated(spec=LUNA, mode="masked") == 3


def test_every_artifact_version_changes_with_the_model() -> None:
    """The model reaches the key through the version column; a version that
    ignored it would serve one model's work to another."""
    a, b = LUNA, MINI
    assert gate_mod.cache_version(a.tag(), "body") != gate_mod.cache_version(b.tag(), "body")
    assert gate_mod.cache_version(a.tag(), "body") != gate_mod.cache_version(a.tag(), "snippet")
    assert digest.cache_version(a) != digest.cache_version(b)
    assert masking.masked_cache_version(a) != masking.masked_cache_version(b)
    assert masking.rewrite_cache_version(a) != masking.rewrite_cache_version(b)
    # The masked digest is a different prompt from the named one.
    assert masking.masked_cache_version(a) != digest.cache_version(a)
