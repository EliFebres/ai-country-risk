"""The model benchmark, driven end to end with the model faked at the client.

The fake replays stored answers: each country's first step 6 merge
(gpt-6-luna@low, the calls behind its reference) for the scorer, and the
step 6 gate run's verdicts for Eli's 60 articles. Replaying the production
instrument's own answers must read as the production instrument: every
question agrees with the reference, the gate scores 51/60 and 38/46. What the
benchmark promises beyond the numbers is tested too: it refuses an
over-the-cap projection before any call, it opens no database connection, and
`--project-only` calls nothing.
"""

import copy
import datetime as dt
import json

import pytest

import support
from backend.benchmark import gate_bench, scorer_bench
from backend.benchmark import run as benchmark
from backend.llm import constants as ai_constants
from backend.llm import langchain_llm, relevance
from backend.util import db, gazetteer, usage

REPLAY = support.load_json(support.FIXTURES / "benchmark_replay.json")["countries"]
GATE = support.load_json(support.FIXTURES / "step6" / "gate.json")["cells"]["gpt-6-luna@none:body"]["verdicts"]
TODAY = dt.date(2026, 11, 29)
SCHEMA_FIELDS = tuple(relevance.RELEVANCE_SCHEMA["schema"]["properties"])


class FakeModel:
    """Stands in for `langchain_llm.make_client`. The scorer's country is read
    from the bytes it is sent, the gate's article from the text it reads."""

    def __init__(self, scorer=None, on_gate=None):
        self.scorer = scorer or REPLAY
        self.on_gate = on_gate
        self.calls = []
        self.served = {iso2: 0 for iso2 in self.scorer}
        self.by_sent = {langchain_llm.sent_bytes(scorer_bench.load_payload(c)["payload"]): c
                        for c in scorer_bench.COUNTRIES}
        self.by_text = {relevance.article_input_text(r["item"]): r["id"] for r in gate_bench.load_rows()}

    def make_client(self, spec, *, api_key=None, max_tokens=None):
        fake = self

        class Structured:
            def __init__(self, schema):
                self.gate = schema is relevance.RELEVANCE_SCHEMA

            def invoke(self, messages):
                return fake._gate(messages) if self.gate else fake._score(messages)

        class Client:
            def with_structured_output(self, schema=None, **kw):
                return Structured(schema)

        self.calls.append(spec.tag())
        return Client()

    def _score(self, messages):
        iso2 = self.by_sent[messages[1].content]
        script = self.scorer[iso2]
        row = script[self.served[iso2] % len(script)]       # every merge replays the first
        self.served[iso2] += 1
        raw = support.Raw("stop", row["input_tokens"], row["output_tokens"], row["reasoning_tokens"],
                          row["cached_input_tokens"])
        return {"parsed": copy.deepcopy(row["raw"]), "raw": raw, "parsing_error": None}

    def _gate(self, messages):
        content = messages[0].content
        rid = next(i for text, i in self.by_text.items() if content.endswith("Article:\n" + text))
        if self.on_gate:
            self.on_gate(rid)
        parsed = {k: GATE[rid][k] for k in SCHEMA_FIELDS}
        return {"parsed": parsed, "raw": support.Raw("stop", 3775, 97), "parsing_error": None}


@pytest.fixture
def fake(monkeypatch, tmp_path):
    """The fake model, a fake key, reports in a temporary folder, and the
    gazetteer check run once per payload (it is the slow part)."""
    model = FakeModel()
    monkeypatch.setattr(langchain_llm, "make_client", model.make_client)
    monkeypatch.setenv("OPENAI_API_KEY", "benchmark-fake-key")
    monkeypatch.setattr(benchmark, "REPORTS", tmp_path)
    real, seen = gazetteer.assert_clean, set()

    def assert_clean(iso2, payload):
        key = (iso2, langchain_llm.sent_bytes(payload))
        if key not in seen:
            real(iso2, payload)
            seen.add(key)
    monkeypatch.setattr(gazetteer, "assert_clean", assert_clean)
    return model


def _run(**kw):
    path = benchmark.run_benchmark("gpt-6-luna", effort="low", gate_effort="none", today=TODAY, **kw)
    return path, json.loads(path.read_text(encoding="utf-8"))


def test_the_production_instrument_s_own_answers_read_as_the_production_instrument(fake):
    path, report = _run()
    s, g = report["scorer"], report["gate"]
    assert path.name == "gpt-6-luna_low_gate-none_2026-11-29.json" and path.with_suffix(".md").exists()

    for iso2 in scorer_bench.COUNTRIES:
        ref = scorer_bench.load_reference(iso2)
        v = s["per_country"][iso2]
        assert v["merges"] == 5 and v["failed_calls"] == 0 and v["calls"] == 5 * len(REPLAY[iso2])
        assert v["score_12m"] == [ref["scoring"]["score_12m"]] * 5          # no difference from the reference
        assert v["delta_12m"] == ref["scoring"]["score_12m"] - v["reference_median_12m"]
        assert v["questions_agreeing"] == len(ai_constants.QUESTION_IDS) and v["questions_differing"] == []
        assert v["sd_12m"] == 0.0 and v["k"] == [ref["k"]] * 5
        assert v["reference"]["answer"] == ref["answer"]                  # a re-freezable canary reference
    assert s["worst_sd"] == 0.0 and s["worst_sd_pass"]
    assert [c for c, _ in s["face_validity"]["order"]][0] == "RU" and s["face_validity"]["pass"]
    assert s["quote_rule"]["nonnull_raw_levels"] > 0 and s["quote_rule"]["pass"]
    assert s["failed_calls"] == 0 and s["pass"]

    assert (g["all"]["n"], g["all"]["agree"]) == (60, 51)
    assert (g["not_examples"]["n"], g["not_examples"]["agree"]) == (46, 38)
    assert (g["not_examples"]["tp"], g["not_examples"]["fn"]) == (31, 3)
    assert g["no_worse_than_baseline"] and g["all"]["failed_calls"] == 0

    calls = sum(v["calls"] for v in s["per_country"].values()) + 60
    assert report["cost"]["calls"] == calls and report["cost"]["actual_usd"] > 0
    assert report["cost"]["actual_usd"] == pytest.approx(s["cost_usd"] + g["cost_usd"], abs=1e-3)
    assert report["pass"] and report["scorer_spec"]["reasoning_effort"] == "low"
    assert report["gate_spec"]["reasoning_effort"] == "none"


def test_a_changed_answer_shows_up_as_a_disagreement(fake, monkeypatch):
    ref = scorer_bench.load_reference("KW")
    qid = next(q for q in ai_constants.QUESTION_IDS if ref["answer"]["questions"][q]["level"] is not None)
    level = ref["answer"]["questions"][qid]["level"]
    changed = copy.deepcopy(REPLAY)
    for row in changed["KW"]:
        if (row["raw"].get(qid) or {}).get("level") is not None:
            row["raw"][qid]["level"] = level - 1 if level > 0 else level + 1
    fake.scorer = changed
    _, report = _run()
    kw = report["scorer"]["per_country"]["KW"]
    assert kw["questions_differing"] == [qid]
    assert kw["questions"][qid]["reference"] == level and kw["questions"][qid]["merges_agreeing"] == 0
    others = [c for c in scorer_bench.COUNTRIES if c != "KW"]
    assert all(report["scorer"]["per_country"][c]["questions_differing"] == [] for c in others)


def test_a_projection_over_the_cap_is_refused_before_any_call(fake):
    with pytest.raises(usage.BudgetExhausted, match="over the"):
        benchmark.run_benchmark("gpt-6-luna", effort="low", cap_usd=0.01, today=TODAY)
    assert fake.calls == []


def test_project_only_prints_the_projection_and_calls_nothing(fake, capsys, tmp_path):
    assert benchmark.run_benchmark("gpt-6-luna", effort="low", project_only=True, today=TODAY) is None
    out = capsys.readouterr().out
    assert "[cost] benchmark scorer: 150 calls on gpt-6-luna" in out and "[cost] benchmark gate: 60 calls" in out
    assert fake.calls == [] and list(tmp_path.iterdir()) == []


def test_an_unpriced_model_fails_before_anything_else(fake):
    with pytest.raises(KeyError):
        benchmark.run_benchmark("no-such-model", today=TODAY)
    assert fake.calls == []


def test_the_benchmark_refuses_to_report_when_something_tried_the_database(fake, monkeypatch, tmp_path):
    """A gate call that reaches for the database fails inside `classify`, which
    logs and skips it; the attempt is still counted and the run refuses."""
    from backend.data_upsert import store

    opened = []
    monkeypatch.setattr(db, "connect", lambda *a, **kw: opened.append(1))
    fake.on_gate = lambda rid: store.read_articles(["https://x.example/" + rid])
    with pytest.raises(benchmark.DatabaseForbidden, match="60 time"):
        _run()
    assert opened == [] and list(tmp_path.iterdir()) == []


def test_the_gate_is_asked_fresh_and_never_touches_its_cache(fake, monkeypatch):
    from backend.data_upsert import store

    touched = []
    monkeypatch.setattr(store, "read_artifacts", lambda *a, **kw: touched.append("read") or {})
    monkeypatch.setattr(store, "write_artifacts", lambda *a, **kw: touched.append("write"))
    rows = gate_bench.load_rows()[:3]
    meter = usage.Meter()
    got = gate_bench.classify_all(rows, langchain_llm.spec_for("gate"), meter, 1.0, TODAY)
    assert touched == [] and len(got) == 3 and meter.calls == 3


# --- The files product code reads from backend/benchmark/fixtures/ ------------


def test_every_canary_reference_loads_and_its_payload_is_the_frozen_one():
    """The weekly canary reads its payload and reference from the benchmark's
    fixtures; a missing file would only warn, so it is checked here."""
    from backend.llm import canary

    assert set(canary.REFERENCES) == {"gpt-4o-2024-08-06", "gpt-6-luna@none", "gpt-6-luna@low"}
    production = langchain_llm.spec_for("scorer").tag()
    assert production in canary.REFERENCES
    for tag, entry in canary.REFERENCES.items():
        assert support.BENCHMARK_FIXTURES in entry["payload"].parents, tag
        frozen, ref = support.load_json(entry["payload"]), support.load_json(entry["reference"])
        assert langchain_llm.sent_sha256(langchain_llm.sent_bytes(frozen["payload"])) == frozen["payload_sha256"]
        assert ref["payload_sha256"] == frozen["payload_sha256"] and len(ref["all_merges_score_12m"]) == 5
    assert support.load_json(canary.REFERENCES[production]["reference"])["prompt_version"] == ai_constants.PROMPT_VERSION


def test_the_noise_floor_loader_reads_the_stored_merges(monkeypatch):
    """`outlook.backfill` loads the step 5e repeat rows; the gpt-6-luna merges
    load the same way. Six rows each, dated from the frozen payloads."""
    from backend.data_upsert import store
    from backend.llm import forecast_eval

    support.duck_db(monkeypatch, "snapshot_diagnostic")
    assert forecast_eval.load_step5e_repeats() == 6
    assert forecast_eval.load_step5e_repeats(
        forecast_eval.LUNA_MERGES_DIR, model=forecast_eval.LUNA_REPEAT_MODEL, variant="step6-new_masked",
        payloads_dir=forecast_eval.MERGES_DIR.parent) == 12
    rows = store.read_diagnostics(kind=forecast_eval.REPEAT_KIND)
    assert {r["model"] for r in rows} == {forecast_eval.REPEAT_SOURCE_MODEL, forecast_eval.LUNA_REPEAT_MODEL}
    assert all(r["payload"]["n"] == 5 and r["payload"]["source"].startswith("backend/benchmark/fixtures/")
               for r in rows)
    assert {str(r["run_date"])[:10] for r in rows} == {"2026-11-08", "2026-11-09"}
    luna = {r["country_iso2"]: r["payload"]["score_12m"] for r in rows if r["model"] == forecast_eval.LUNA_REPEAT_MODEL}
    assert luna == {c: scorer_bench.load_reference(c)["all_merges_score_12m"] for c in scorer_bench.COUNTRIES}


def test_the_exported_articles_are_the_ones_eli_labelled():
    rows = gate_bench.load_rows()
    assert len(rows) == 60
    assert sorted(r["id"] for r in rows) == [f"b{i:02d}" for i in range(1, 31)] + [f"h{i:02d}" for i in range(1, 31)]
    assert len([r for r in rows if r["id"] not in relevance.EXAMPLE_IDS]) == 46
    # Each text ends on a visible character, so the gate's strip()[:1500] reads
    # what it read from the full body.
    assert all(r["item"]["text"] and not r["item"]["text"][-1].isspace() for r in rows)
