"""
The relevance gate: does this article bear on country risk at all?

Every candidate is classified once, per country, before anything expensive
touches it. A cheap model reads the article and answers one question, and only
articles that pass are eligible to be scored.

The question is not "what is this article about". It is:

    who acted, and on whom?

Asking about topic made the model match keywords: "press freedom" or "military"
next to the country's name read as relevant. Eli's sixty labels follow an actor
rule instead, and the prompt states it as exclusions and tests. The model names
the exclusion and the test, and the label is computed from them in code
(`label_of`), where the rule is exact. Two earlier prompts, a three-label bar and
a topic definition, agreed with him on 7 of 30 and 23 of 30 (deferred.md §4, §15).

Three properties this file is designed around:

**The country is in the cache key.** A German election story that mentions
Portugal once is relevant for Germany and irrelevant for Portugal. The same
text therefore has two answers, so the hash covers the text *and* the ISO-2.

**The version is the prompt's own hash.** Editing the prompt and forgetting to
bump a version number is how a cache serves answers to a question nobody is
asking any more. `RELEVANCE_PROMPT_VERSION` cannot drift from the prompt because
it is computed from it. The cache is keyed on that version, the model and the
input mode together, so none of the three can change without a miss.

**Rejections are stored.** Without the record, nobody can ask later whether the
gate judged well, or re-run selection under a different rule on the same week.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from langchain_core.messages import SystemMessage

from backend.data_upsert import store
from backend.llm import client, prompt_files
from backend.util import usage
from backend.util.hashing import content_hash

logger = logging.getLogger(__name__)

__all__ = [
    "RELEVANCE_PROMPT",
    "RELEVANCE_SCHEMA",
    "RELEVANCE_PROMPT_VERSION",
    "LEDGERS",
    "LABELS",
    "DEFAULT_MODEL",
    "ARTICLE_BUDGET",
    "FULL_TEXT_K",
    "article_input_text",
    "relevance_key",
    "classify",
]


# The four ledgers the score is built from. `security` is a retrieval theme, not
# a ledger: conflict reaches the score through `order`.
LEDGERS = ("friction", "order", "information", "edge")

LABELS = ("relevant", "irrelevant")

# What the model answers. The label is not among them: it is computed from the
# exclusion and the test by `label_of`, where the rule is exact.
EXCLUSIONS = ("E1", "E2", "E3", "E4", "E5", "E6", "E7", "E8", "none")
TESTS = ("T1", "T2", "T3", "T4", "T5", "none")

# The ledger an article bears on. `order_security` is the `order` ledger under
# the name the prompt uses. `edge` has no gate value: edge runs on data, not
# news (three-door-test.md).
RISK_AREAS = ("friction", "order_security", "information", "none")
LEDGER_OF_AREA = {"friction": "friction", "order_security": "order", "information": "information"}

# What the gate reads. `snippet` is the title, the outlet and the feed's
# description. On Google News the description is the outlet's name again, so
# `snippet` is in practice the headline. `body` is the title, the outlet and the
# opening of the extracted body.
INPUT_MODES = ("snippet", "body")
DEFAULT_INPUT_MODE = "body"
BODY_INPUT_CHARS = 1500

# Fixed on 2026-09-27: gpt-4o-mini in body mode. It is the cheapest cell of the
# v3 grid and cleared the recall bar there (20 of 22). From here only the prompt
# and the harness change (deferred.md §15).
#
# A gate that silently changes model silently changes the evidence behind every
# score, so the model is read from `models.MODELS["gate"]` and its tag is in
# the cache version. Switched to gpt-6-luna at effort none on 2026-11-28.
DEFAULT_SPEC = client.spec_for("gate")
DEFAULT_MODEL = DEFAULT_SPEC.model

ARTICLE_BUDGET = 20
FULL_TEXT_K = 3

# A few times the schema's real size: five short fields and two sentences.
# Leaving the ceiling at the model's default lets a degenerate input burn
# thousands of tokens producing nothing usable.
MAX_OUTPUT_TOKENS = client.max_tokens_for("gate")

# What each country is exposed to, for the spillover test (T5). Built by
# `data_fetching.exposure_cards_build` from the CIA World Factbook.
EXPOSURE_CARDS_PATH = Path(__file__).with_name("exposure_cards.json")
EXPOSURE_CARDS: Dict[str, Dict[str, Any]] = json.loads(EXPOSURE_CARDS_PATH.read_text(encoding="utf-8"))
EXPOSURE_CARDS_VERSION = content_hash(EXPOSURE_CARDS_PATH.read_text(encoding="utf-8"))


# The prompt is Eli's actor test, used verbatim from the 2026-09-27 brief. He
# derived it by reading all sixty of his labelled articles: the question is who
# acted and on whom, not what the article is about. The `ledger` line keeps the
# three areas the previous prompt defined, word for word. The fourteen worked
# examples are his articles, in pairs that share a topic and differ in label.
RELEVANCE_PROMPT = prompt_files.load("gate")

# The fourteen articles above. None of them may report the gate's accuracy.
EXAMPLE_IDS = ("b21", "h12", "h21", "h10", "b02", "h01", "b29", "h11",
               "b01", "b18", "b15", "b03", "h30", "h24")


RELEVANCE_SCHEMA: Dict[str, Any] = {
    "name": "article_relevance",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        # Order is the instrument: the model says what happened, then whether an
        # exclusion applies, before it is asked which test passes.
        "properties": {
            "what_happened": {"type": "string"},
            "exclusion": {"type": "string", "enum": list(EXCLUSIONS)},
            "test": {"type": "string", "enum": list(TESTS)},
            "high_impact_event": {"type": "boolean"},
            "ledger": {"type": "string", "enum": list(RISK_AREAS)},
            "reason": {"type": "string"},
        },
        "required": ["what_happened", "exclusion", "test", "high_impact_event",
                     "ledger", "reason"],
    },
    "strict": True,
}


# Derived, never written down. See the module docstring.
RELEVANCE_PROMPT_VERSION = content_hash(RELEVANCE_PROMPT)


def label_of(verdict: Dict[str, Any]) -> str:
    """The rule, in code: relevant only when nothing excludes and a test passes."""
    if verdict.get("exclusion") == "none" and verdict.get("test") not in (None, "none"):
        return "relevant"
    return "irrelevant"


def cache_version(model: str, input_mode: str) -> str:
    """The cache's version column: the prompt, the exposure cards, the model and
    the input mode.

    The run date is in the prompt but not in the version, so a verdict earned on
    one day is served on another. Only E8 ("anniversaries of old events") leans on
    the date, and a verdict a week old is judged against the week it was read.
    """
    return content_hash(
        f"{RELEVANCE_PROMPT_VERSION}\n{EXPOSURE_CARDS_VERSION}\n{model}\n{input_mode}"
    )


def effective_input_mode(article: Dict[str, Any], input_mode: str = DEFAULT_INPUT_MODE) -> str:
    """The mode an article is actually read in.

    `body` falls back to `snippet` when there is no body, or when the digest has
    said the body is not the article (a wall, a cookie page, site promotion).
    """
    if input_mode not in INPUT_MODES:
        raise ValueError(f"unknown gate input mode {input_mode!r}")
    if input_mode == "body":
        if article.get("body_quality") == "not_article":
            return "snippet"
        if not (article.get("text") or "").strip():
            return "snippet"
    return input_mode


def article_input_text(article: Dict[str, Any], input_mode: str = DEFAULT_INPUT_MODE) -> str:
    """Return the text the gate reads for one article.

    The publisher is included deliberately: "Reuters" and "SAPO Desporto" are
    evidence about what kind of piece this is, and the classifier is allowed to
    use it. Everything else is the article's own words.
    """
    if effective_input_mode(article, input_mode) == "body":
        rest = (article.get("text") or "").strip()[:BODY_INPUT_CHARS]
    else:
        rest = (article.get("snippet") or "").strip()
    parts = [
        (article.get("title") or "").strip(),
        (article.get("source") or "").strip(),
        rest,
    ]
    return "\n\n".join(p for p in parts if p)


def relevance_key(article: Dict[str, Any], iso2: str, input_mode: str = DEFAULT_INPUT_MODE) -> str:
    """Return the cache key for (this article, this country, as read).

    The country is part of the key because the same text has a different answer
    for a different country. Leaving it out would let a story that is relevant
    for Germany be served as relevant for Portugal.
    """
    return content_hash(f"{iso2}\n\n{article_input_text(article, input_mode)}")


def _listed(values: Sequence[str]) -> str:
    return ", ".join(values) if values else "none"


def gate_prompt(
    country_name: str,
    iso2: str,
    article: Dict[str, Any],
    input_mode: str = DEFAULT_INPUT_MODE,
    run_date: Optional[dt.date] = None,
) -> str:
    """The whole message the gate sends for one article."""
    card = EXPOSURE_CARDS.get(iso2) or {}
    published = str(article.get("page_published_at") or article.get("published") or "")[:10]
    fields = {
        "{country}": country_name,
        "{export_partners}": _listed(card.get("export_partners", [])),
        "{import_partners}": _listed(card.get("import_partners", [])),
        "{main_exports}": _listed(card.get("main_exports", [])),
        "{neighbours}": _listed(card.get("neighbours", [])),
        "{security_rivals}": _listed(card.get("security_rivals", [])),
        "{published_date}": published or "unknown",
        "{run_date}": (run_date or dt.date.today()).isoformat(),
    }
    text = RELEVANCE_PROMPT
    for placeholder, value in fields.items():
        text = text.replace(placeholder, value)
    return (
        f"{text}\n\n"
        f"NOW THE ARTICLE TO JUDGE\n\n"
        f"Country: {country_name}. Published: {published or 'unknown'}.\n"
        f"Article:\n{article_input_text(article, input_mode)}"
    )


def classify(
    articles: Sequence[Dict[str, Any]],
    country_name: str,
    iso2: str,
    *,
    model: Optional[str] = None,
    input_mode: str = DEFAULT_INPUT_MODE,
    run_date: Optional[dt.date] = None,
    api_key: Optional[str] = None,
    seed: int = 42,
    spec: Optional[client.ModelSpec] = None,
    meter: Optional[usage.Meter] = None,
    use_cache: bool = True,
    mode: str = "named",
) -> Dict[str, Dict[str, Any]]:
    """Classify every candidate, one call per uncached (article, country).

    Args:
        articles: The candidate pool from `news_fetching.retrieval.fetch_candidates`.
        country_name: Display name, put to the model.
        iso2: Roster code, part of the cache key, and whose exposure card is sent.
        model: Dated model id. Part of the cache version. `spec` overrides it
            and carries the request parameters; its tag is what the version
            hashes, so a reasoning effort gets its own cache.
        input_mode: 'snippet' or 'body'. Part of the cache version.
        run_date: "Today" in the prompt; defaults to the current date.
        meter: Records real token usage if supplied.
        use_cache: False re-asks the model for everything, for measurement.
        mode: 'named' or 'masked'; part of the cache key.

    Returns:
        ``{relevance_key: {what_happened, exclusion, test, high_impact_event,
        ledger, reason, label, ledgers, input_mode, cached}}``. `label` is
        computed by `label_of`, not answered by the model. `input_mode` is the
        mode the article was actually read in. An article the model failed on is
        absent, and is treated downstream as ineligible rather than as passing.
    """
    if not articles:
        return {}

    spec = spec or (client.ModelSpec(model, seed=seed) if model else DEFAULT_SPEC)
    keys = {id(a): relevance_key(a, iso2, input_mode) for a in articles}
    version = cache_version(spec.tag(), input_mode)

    cached: Dict[str, Any] = {}
    if use_cache:
        try:
            cached = store.read_artifacts(
                list(keys.values()),
                kind="relevance",
                version=version,
                mode=mode,
                country_iso2=iso2,
            )
        except Exception as e:  # a cache that is down must not stop the run
            logger.warning("relevance cache unavailable, classifying all: %s", e)
            cached = {}

    out: Dict[str, Dict[str, Any]] = {}
    for key, payload in cached.items():
        out[key] = {**payload, "cached": True}

    todo = [a for a in articles if keys[id(a)] not in out]
    if not todo:
        return out

    api_key = api_key or os.getenv("OPENAI_API_KEY")
    if not api_key:
        logger.error("OPENAI_API_KEY not set; the relevance gate cannot run.")
        return out

    llm = client.make_client(spec, api_key=api_key, max_tokens=MAX_OUTPUT_TOKENS)
    structured = llm.with_structured_output(
        schema=RELEVANCE_SCHEMA, strict=True, include_raw=True
    )

    fresh: List[Any] = []
    for article in todo:
        key = keys[id(article)]
        try:
            response = structured.invoke([SystemMessage(
                content=gate_prompt(country_name, iso2, article, input_mode, run_date)
            )])
        except Exception as e:
            logger.warning("relevance call failed for %s: %s", article.get("title"), e)
            continue

        if meter is not None:
            meter.add_response(spec.model, response)

        parsed = response.get("parsed") if isinstance(response, dict) else response
        if not isinstance(parsed, dict) or parsed.get("exclusion") not in EXCLUSIONS \
                or parsed.get("test") not in TESTS:
            logger.warning("relevance returned an unusable answer for %s", article.get("title"))
            continue

        parsed["label"] = label_of(parsed)
        # The ledger that selection spreads the budget over, derived from the
        # area. An irrelevant article bears on none, whatever area it named.
        area = parsed.get("ledger")
        parsed["ledgers"] = (
            [LEDGER_OF_AREA[area]] if parsed["label"] == "relevant" and area in LEDGER_OF_AREA else []
        )
        parsed["input_mode"] = effective_input_mode(article, input_mode)

        out[key] = {**parsed, "cached": False}
        fresh.append((key, parsed))

    if fresh and use_cache:
        try:
            store.write_artifacts(
                fresh,
                kind="relevance",
                version=version,
                model=spec.model,
                mode=mode,
                # The country is already inside the hash; as a column it makes
                # "every verdict for PT" a query rather than a recomputation.
                country_iso2=iso2,
            )
        except Exception as e:
            logger.warning("could not cache relevance labels: %s", e)

    return out
