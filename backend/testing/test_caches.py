"""The model-output cache, from the side of a run that reads it.

What a run needs: an artifact is served only to a run asking under the same
prompt, model, input mode, masking mode and country. The real `store`
functions run here against an in-memory `llm_artifact` whose primary key is
the schema's, so the SQL's parameters are what decides a hit.
"""

import pytest

import support
from backend.data_upsert import schema, store
from backend.llm import digest, client, masking
from backend.llm import gate as gate_mod

PK = ("content_sha256", "kind", "version", "mode", "country_iso2")


class ArtifactTable:
    """`llm_artifact`, in memory, read and written through the real store code."""

    def __init__(self, monkeypatch):
        self.rows = {}
        table = self

        class Cur(support.FakeCursor):
            def execute(self, sql, params=None):
                super().execute(sql, params)
                s = support.squash(sql)
                if s.startswith("SELECT content_sha256, payload FROM llm_artifact"):
                    assert "kind = %s AND version = %s AND mode = %s AND country_iso2 = %s" in s
                    kind, version, mode, iso2, wanted = params
                    self._rows = [(h, p) for (h, k, v, m, c), p in table.rows.items()
                                  if k == kind and v == version and m == mode and c == iso2 and h in wanted]
                else:
                    self._rows = []

            def fetchall(self):
                return list(self._rows)

        def execute_values(cur, sql, batch, *a, **kw):
            assert "ON CONFLICT (content_sha256, kind, version, mode, country_iso2) DO NOTHING" in support.squash(sql)
            for h, kind, version, mode, iso2, model, payload in batch:
                payload = getattr(payload, "adapted", payload)   # psycopg2's Json wrapper
                table.rows.setdefault((h, kind, version, mode, iso2), payload)

        monkeypatch.setattr(store.db, "connect", lambda *a, **kw: support.FakeConn(Cur()))
        monkeypatch.setattr(store.extras, "execute_values", execute_values)


def test_the_table_key_is_hash_kind_version_mode_country():
    assert schema.expected_primary_key(schema.LLM_ARTIFACT) == list(PK)


class FakeGate:
    """Stands in for `client.make_client`: counts the articles it is asked about."""

    def __init__(self):
        self.asked = 0

    def __call__(self, spec, *, api_key=None, max_tokens=None):
        gate = self

        class Structured:
            def invoke(self, messages):
                gate.asked += 1
                return {"parsed": {"what_happened": "x", "exclusion": "none", "test": "T1",
                                   "high_impact_event": False, "ledger": "friction", "reason": "r"},
                        "raw": support.Raw()}

        class Client:
            def with_structured_output(self, **kw):
                return Structured()

        return Client()


ARTICLES = [{"title": f"Story {i}", "source": "Outlet", "text": f"Body of story {i}. " * 20,
             "publisher_link": f"https://outlet.example/{i}"} for i in range(3)]

LUNA = client.ModelSpec("gpt-6-luna", reasoning_effort="none")
MINI = client.ModelSpec("gpt-4o-mini")


@pytest.fixture
def gate(monkeypatch):
    ArtifactTable(monkeypatch)
    fake = FakeGate()
    monkeypatch.setattr(client, "make_client", fake)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    return fake


def test_a_gate_verdict_is_served_to_the_same_model_and_never_to_another(gate):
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
def test_a_gate_verdict_is_not_served_across_mode_input_or_country(gate, change):
    gate_mod.classify(ARTICLES, "Portugal", "PT", spec=LUNA)
    assert gate.asked == 3
    iso2 = change.get("iso2", "PT")
    gate_mod.classify(ARTICLES, "Portugal", iso2, spec=LUNA, mode=change.get("mode", "named"),
                       input_mode=change.get("input_mode", "body"))
    assert gate.asked == 6


def test_a_digest_is_served_to_the_same_model_and_mode_only(monkeypatch):
    ArtifactTable(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    made = []

    def make(spec, *, api_key=None, max_tokens=None):
        class C:
            def with_structured_output(self, **kw):
                return support.FakeStructured([{"what_happened": "x", "body_quality": "article"}] * 10)
        made.append(spec.tag())
        return C()

    monkeypatch.setattr(client, "make_client", make)
    monkeypatch.setattr(digest, "digest_text",
                        lambda body, spec=None, meter=None, structured=None: {"what_happened": "x"})

    def generated(**kw):
        return digest.digest_articles(ARTICLES, **kw)["counts"]["generated"]

    assert generated(spec=LUNA) == 3
    assert generated(spec=LUNA) == 0
    assert generated(spec=MINI) == 3
    assert generated(spec=LUNA, mode="masked") == 3


def test_every_artifact_version_changes_with_the_model():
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
