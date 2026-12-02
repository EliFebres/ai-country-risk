"""The relevance gate: does an article bear on this country's risk at all?

Every candidate is classified once per country, before selection: the model
names an exclusion and a test, and `label_of` computes the label from them.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from langchain_core.messages import SystemMessage

from backend.data_upsert import store
from backend.llm import client, prompt_files
from backend.util import usage
from backend.util.hashing import content_hash
from backend.util.shapes import Article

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

# Read from the model table, and its tag is in the cache version: a gate that
# silently changed model would silently change the evidence behind every score.
DEFAULT_SPEC = client.spec_for("gate")
DEFAULT_MODEL = DEFAULT_SPEC.model

ARTICLE_BUDGET = 20
FULL_TEXT_K = 3

# A few times the schema's real size: the model's default ceiling lets a
# degenerate input burn thousands of tokens producing nothing usable.
MAX_OUTPUT_TOKENS = client.max_tokens_for("gate")

# What each country is exposed to, for the spillover test (T5). Built by
# `data_fetching.exposure_cards_build` from the CIA World Factbook.
EXPOSURE_CARDS_PATH = Path(__file__).with_name("exposure_cards.json")
EXPOSURE_CARDS: dict[str, dict[str, Any]] = json.loads(EXPOSURE_CARDS_PATH.read_text(encoding="utf-8"))
EXPOSURE_CARDS_VERSION = content_hash(EXPOSURE_CARDS_PATH.read_text(encoding="utf-8"))


# The actor test: the question is who acted and on whom, not what the article
# is about. Its fourteen worked examples come in pairs that share a topic and
# differ in label.
RELEVANCE_PROMPT = prompt_files.load("gate")

# The fourteen worked examples in the prompt. None of them may report the gate's accuracy.
EXAMPLE_IDS = ("b21", "h12", "h21", "h10", "b02", "h01", "b29", "h11",
               "b01", "b18", "b15", "b03", "h30", "h24")


RELEVANCE_SCHEMA: dict[str, Any] = {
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


# The prompt's own hash, so the cache cannot serve answers to a prompt that was edited.
RELEVANCE_PROMPT_VERSION = content_hash(RELEVANCE_PROMPT)


def label_of(verdict: dict[str, Any]) -> str:
    """Return the label the rule gives a verdict.

    Args:
        verdict: The model's answer, with at least `exclusion` and `test`.

    Returns:
        "relevant" when nothing excludes and a test passes, else "irrelevant".
    """
    if verdict.get("exclusion") == "none" and verdict.get("test") not in (None, "none"):
        return "relevant"
    return "irrelevant"


def cache_version(model: str, input_mode: str) -> str:
    """Return the cache's version: the prompt, the exposure cards, the model and the input mode.

    The run date is in the prompt but not the version, so a verdict is served on
    later days; only E8 (anniversaries) leans on the date, judged against the week read.

    Args:
        model: The model's tag (`ModelSpec.tag()`), so a reasoning effort gets its own cache.
        input_mode: "snippet" or "body".

    Returns:
        The content hash that versions every gate verdict.
    """
    return content_hash(
        f"{RELEVANCE_PROMPT_VERSION}\n{EXPOSURE_CARDS_VERSION}\n{model}\n{input_mode}"
    )


def effective_input_mode(article: Article, input_mode: str = DEFAULT_INPUT_MODE) -> str:
    """Return the mode an article is actually read in.

    `body` falls back to `snippet` when there is no body, or when the digest has
    said the body is not the article (a wall, a cookie page, site promotion).

    Args:
        article: The candidate.
        input_mode: The mode asked for, "snippet" or "body".

    Returns:
        "snippet" or "body".

    Raises:
        ValueError: If `input_mode` is not one of `INPUT_MODES`.
    """
    if input_mode not in INPUT_MODES:
        raise ValueError(f"unknown gate input mode {input_mode!r}")
    if input_mode == "body":
        if article.get("body_quality") == "not_article":
            return "snippet"
        if not (article.get("text") or "").strip():
            return "snippet"
    return input_mode


def article_input_text(article: Article, input_mode: str = DEFAULT_INPUT_MODE) -> str:
    """Return the text the gate reads for one article: title, outlet, then snippet or body.

    The outlet is included on purpose: "Reuters" and "SAPO Desporto" are evidence
    about what kind of piece this is.

    Args:
        article: The candidate.
        input_mode: "snippet" or "body"; see `effective_input_mode`.

    Returns:
        The non-empty parts joined by blank lines.

    Raises:
        ValueError: If `input_mode` is not one of `INPUT_MODES`.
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


def relevance_key(article: Article, iso2: str, input_mode: str = DEFAULT_INPUT_MODE) -> str:
    """Return the cache key for this article, for this country, as read.

    The country is in the key because the same text has a different answer for a
    different country: a German election story is not relevant for Portugal.

    Args:
        article: The candidate.
        iso2: The country it is judged for.
        input_mode: "snippet" or "body"; see `effective_input_mode`.

    Returns:
        The content hash of the country and the text the gate reads.

    Raises:
        ValueError: If `input_mode` is not one of `INPUT_MODES`.
    """
    return content_hash(f"{iso2}\n\n{article_input_text(article, input_mode)}")


def _listed(values: Sequence[str]) -> str:
    """Join a card's list for the prompt, or "none" when it is empty."""
    return ", ".join(values) if values else "none"


def gate_prompt(
    country_name: str,
    iso2: str,
    article: Article,
    input_mode: str = DEFAULT_INPUT_MODE,
    run_date: dt.date | None = None,
) -> str:
    """Return the whole message the gate sends for one article.

    Args:
        country_name: The display name put to the model.
        iso2: The country whose exposure card fills the prompt.
        article: The candidate.
        input_mode: "snippet" or "body"; see `effective_input_mode`.
        run_date: "Today" in the prompt; defaults to the current date.

    Returns:
        The prompt with its placeholders filled, then the article.

    Raises:
        ValueError: If `input_mode` is not one of `INPUT_MODES`.
    """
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
    articles: Sequence[Article],
    country_name: str,
    iso2: str,
    *,
    model: str | None = None,
    input_mode: str = DEFAULT_INPUT_MODE,
    run_date: dt.date | None = None,
    api_key: str | None = None,
    seed: int = 42,
    spec: client.ModelSpec | None = None,
    meter: usage.Meter | None = None,
    use_cache: bool = True,
    mode: str = "named",
) -> dict[str, dict[str, Any]]:
    """Classify every candidate, one call per uncached (article, country).

    Verdicts are stored, rejections included, so the gate can be judged later and
    selection re-run under another rule on the same week.

    Args:
        articles: The candidate pool from `news_fetching.retrieval.fetch_candidates`.
        country_name: Display name, put to the model.
        iso2: Roster code, part of the cache key, and whose exposure card is sent.
        model: Dated model id, used when `spec` is not given.
        input_mode: "snippet" or "body". Part of the cache version.
        run_date: "Today" in the prompt; defaults to the current date.
        api_key: The OpenAI key; defaults to `OPENAI_API_KEY`.
        seed: The seed for a spec built from `model`.
        spec: The model and its request parameters; its tag is in the cache version.
        meter: Records real token usage if supplied.
        use_cache: False re-asks the model for everything, for measurement.
        mode: "named" or "masked"; part of the cache lookup.

    Returns:
        `{relevance_key: {what_happened, exclusion, test, high_impact_event,
        ledger, reason, label, ledgers, input_mode, cached}}`. `label` is from
        `label_of`; `input_mode` is the mode actually read. An article the model
        failed on is absent, and is treated downstream as ineligible.

    Raises:
        ValueError: If `input_mode` is not one of `INPUT_MODES`.
    """
    if not articles:
        return {}

    spec = spec or (client.ModelSpec(model, seed=seed) if model else DEFAULT_SPEC)
    keys = {id(a): relevance_key(a, iso2, input_mode) for a in articles}
    version = cache_version(spec.tag(), input_mode)

    cached: dict[str, Any] = {}
    if use_cache:
        cached = _read_cache(list(keys.values()), version, mode, iso2)

    out: dict[str, dict[str, Any]] = {}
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

    fresh: list[Any] = []
    for article in todo:
        key = keys[id(article)]
        parsed = _ask(structured, article, country_name, iso2, input_mode, run_date, spec, meter)
        if parsed is None:
            continue
        out[key] = {**parsed, "cached": False}
        fresh.append((key, parsed))

    if fresh and use_cache:
        _write_cache(fresh, version, spec, mode, iso2)

    return out


def _read_cache(keys: list[str], version: str, mode: str, iso2: str) -> dict[str, Any]:
    """Return the stored verdicts for these keys, or nothing if the cache is down."""
    try:
        return store.read_artifacts(
            keys,
            kind="relevance",
            version=version,
            mode=mode,
            country_iso2=iso2,
        )
    except Exception as e:  # a cache that is down must not stop the run
        logger.warning("relevance cache unavailable, classifying all: %s", e)
        return {}


def _ask(
    structured: Any,
    article: Article,
    country_name: str,
    iso2: str,
    input_mode: str,
    run_date: dt.date | None,
    spec: client.ModelSpec,
    meter: usage.Meter | None,
) -> dict[str, Any] | None:
    """Return one article's verdict with the derived fields, or None if the call failed."""
    try:
        response = structured.invoke([SystemMessage(
            content=gate_prompt(country_name, iso2, article, input_mode, run_date)
        )])
    except Exception as e:
        logger.warning("relevance call failed for %s: %s", article.get("title"), e)
        return None

    if meter is not None:
        meter.add_response(spec.model, response)

    parsed = response.get("parsed") if isinstance(response, dict) else response
    if not isinstance(parsed, dict) or parsed.get("exclusion") not in EXCLUSIONS \
            or parsed.get("test") not in TESTS:
        logger.warning("relevance returned an unusable answer for %s", article.get("title"))
        return None

    parsed["label"] = label_of(parsed)
    # An irrelevant article bears on no ledger, whatever area it named.
    area = parsed.get("ledger")
    parsed["ledgers"] = (
        [LEDGER_OF_AREA[area]] if parsed["label"] == "relevant" and area in LEDGER_OF_AREA else []
    )
    parsed["input_mode"] = effective_input_mode(article, input_mode)
    return parsed


def _write_cache(fresh: list[Any], version: str, spec: client.ModelSpec, mode: str, iso2: str) -> None:
    """Store the fresh verdicts; a failure is logged, never raised."""
    try:
        store.write_artifacts(
            fresh,
            kind="relevance",
            version=version,
            model=spec.model,
            mode=mode,
            # Already inside the hash; as a column it makes "every verdict for PT" a query.
            country_iso2=iso2,
        )
    except Exception as e:
        logger.warning("could not cache relevance labels: %s", e)
