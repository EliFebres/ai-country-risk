"""The digest: a model says what each selected article holds, from its text alone.

An extraction engine, not an analyst: it never sees the macro data, the other
articles or the rubric, and what it invents would reach the scorer as reporting.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import SystemMessage

from backend.data_upsert import store
from backend.llm import client, prompt_files
from backend.util import usage
from backend.util.hashing import content_hash
from backend.util.shapes import Article

logger = logging.getLogger(__name__)

__all__ = [
    "DIGEST_PROMPT",
    "DIGEST_SCHEMA",
    "DIGEST_PROMPT_VERSION",
    "DEFAULT_MODEL",
    "MAX_OUTPUT_TOKENS",
    "BODY_CAP_CHARS",
    "RETRY_CHARS",
    "digest_text",
    "digest_articles",
    "cached_body_quality",
    "body_status_for",
    "BODY_QUALITIES",
]


# Every call that is not given a spec uses this one, so the request, the census
# stamp and the cache version agree.
DEFAULT_SPEC = client.spec_for("digest")
DEFAULT_MODEL = DEFAULT_SPEC.model

# A few times the schema's real output (a couple of hundred tokens): the model's
# default ceiling is no bound at all. A cap on visible output: a reasoning role adds its budget.
MAX_OUTPUT_TOKENS = client.max_tokens_for("digest")

# How much of a body is digested. The hash covers what was actually read, so
# this number is part of the cache key's meaning.
BODY_CAP_CHARS = 12_000

# The second attempt after a length failure.
RETRY_CHARS = 6_000


#: What the digest says a stored body is. A general check for walls, done by
#: the call that already reads every admitted body, so it catches any language
#: and wording where a phrase list is English-only and a floor.
BODY_QUALITIES = ("full", "partial", "not_article")


DIGEST_PROMPT = prompt_files.load("digest")


DIGEST_SCHEMA: dict[str, Any] = {
    "name": "article_digest",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "what_happened": {"type": "string"},
            "institutions": {"type": "array", "items": {"type": "string"}},
            "direction": {
                "type": "string",
                "enum": ["improving", "deteriorating", "mixed", "unclear"],
            },
            "numbers": {"type": "array", "items": {"type": "string"}},
            "body_quality": {
                "type": "string",
                "enum": ["full", "partial", "not_article"],
            },
        },
        "required": ["what_happened", "institutions", "direction", "numbers",
                     "body_quality"],
    },
    "strict": True,
}


# The prompt's own hash, so a prompt edit invalidates every cached digest it touches.
DIGEST_PROMPT_VERSION = content_hash(DIGEST_PROMPT)


def cache_version(spec: client.ModelSpec = DEFAULT_SPEC) -> str:
    """Return the cache's version: the prompt and the model with its parameters.

    The model is in it so a digest another model wrote is never served as this
    one's, and a replay through another model never overwrites production's.

    Args:
        spec: The model and its request parameters.

    Returns:
        The content hash that versions every cached digest.
    """
    return content_hash(f"{DIGEST_PROMPT_VERSION}\n{spec.tag()}")


def body_status_for(
    article: Article, *, full_text: bool, quality: str | None = None,
) -> tuple[str, bool, int]:
    """Return how much of the article the scorer reads, which the scorer is told.

    A `not_article` body reads as `title-only`; a `partial` one (a wall after a
    paragraph) is never read in full, whatever its rank.

    Args:
        article: The article, with its `text`.
        full_text: Whether it was given a full-text slot.
        quality: The digest's `body_quality`, if known.

    Returns:
        `(body_status, clipped, original_chars)`: status one of "title-only",
        "full", "clipped" or "digest-only".
    """
    body = article.get("text") or ""
    original = len(body)
    if not body.strip() or quality == "not_article" or is_wall(body):
        return "title-only", False, original
    clipped = original > BODY_CAP_CHARS
    if full_text and quality != "partial":
        return ("clipped" if clipped else "full"), clipped, original
    return "digest-only", clipped, original


#: A cleaned body shorter than this is a wall whatever the digest says (a
#: headline, a standfirst and "Previous Article Next Article" was once called
#: `full`). Read as `title-only`, so selection drops and refills it.
WALL_MIN_CHARS = 500


def is_wall(text: str | None) -> bool:
    """Return whether a body has text, but too little of it to be the article.

    Args:
        text: The cleaned body, or None.

    Returns:
        True for a non-empty body under `WALL_MIN_CHARS` characters.
    """
    body = (text or "").strip()
    return bool(body) and len(body) < WALL_MIN_CHARS


def _finished_on_length(response: Any) -> bool:
    """Whether the call stopped because it hit the output ceiling."""
    raw = response.get("raw") if isinstance(response, dict) else response
    meta = getattr(raw, "response_metadata", None) or {}
    if meta.get("finish_reason") == "length":
        return True
    # Some wrappers surface it on the generation info instead.
    return bool(getattr(raw, "finish_reason", None) == "length")


def digest_text(
    text: str,
    *,
    model: str | None = None,
    api_key: str | None = None,
    seed: int = 42,
    spec: client.ModelSpec | None = None,
    meter: usage.Meter | None = None,
    structured: Any = None,
) -> dict[str, Any] | None:
    """Digest one piece of text, retrying once on a shorter slice after a length failure.

    Args:
        text: The body to digest; the first `BODY_CAP_CHARS` are read.
        model: Dated model id, used when `spec` is not given.
        api_key: The OpenAI key; defaults to `OPENAI_API_KEY`.
        seed: The seed for a spec built from `model`.
        spec: The model and its request parameters; defaults to the `digest` role.
        meter: Records real token usage if supplied.
        structured: A ready structured-output client, to reuse across articles.

    Returns:
        The digest, carrying `truncated_retry` when the second attempt was
        needed, or None if both attempts failed.
    """
    spec = spec or (client.ModelSpec(model, seed=seed) if model else DEFAULT_SPEC)
    if structured is None:
        api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not api_key:
            logger.error("OPENAI_API_KEY not set; cannot digest.")
            return None
        structured = client.make_client(spec, api_key=api_key, max_tokens=MAX_OUTPUT_TOKENS).with_structured_output(
            schema=DIGEST_SCHEMA, strict=True, include_raw=True
        )

    for attempt, slice_chars in enumerate((BODY_CAP_CHARS, RETRY_CHARS)):
        body = text[:slice_chars]
        prompt = f"{DIGEST_PROMPT}\n\nARTICLE:\n{body}"
        try:
            response = structured.invoke([SystemMessage(content=prompt)])
        except Exception as e:
            logger.warning("digest call failed (attempt %d): %s", attempt + 1, e)
            if attempt == 1:
                return None
            continue

        if meter is not None:
            meter.add_response(spec.model, response)

        parsed = response.get("parsed") if isinstance(response, dict) else response
        hit_ceiling = _finished_on_length(response)

        if isinstance(parsed, dict) and parsed.get("what_happened") and not hit_ceiling:
            if attempt == 1:
                parsed["truncated_retry"] = True
            return parsed

        if attempt == 0:
            logger.info(
                "digest hit the output ceiling or returned nothing usable; "
                "retrying on the first %d characters",
                RETRY_CHARS,
            )

    return None


def cached_body_quality(
    articles: Sequence[Article],
    *,
    mode: str = "named",
    spec: client.ModelSpec = DEFAULT_SPEC,
) -> dict[str, str]:
    """Return `body_quality` for the articles already digested, from the cache alone.

    The gate in `body` mode runs before the digest, so the only verdict it can use
    is one a previous run paid for. No model is called.

    Args:
        articles: The candidates, with their `text`.
        mode: "named" or "masked"; part of the cache lookup.
        spec: The digest model whose cache is read.

    Returns:
        `{url: body_quality}`; an article with no cached digest is absent.
    """
    keyed = {}
    for a in articles:
        body = (a.get("text") or "")[:BODY_CAP_CHARS]
        if body.strip():
            keyed[a.get("publisher_link") or a.get("link")] = content_hash(body)
    if not keyed:
        return {}
    try:
        cached = store.read_artifacts(
            list(keyed.values()), kind="digest", version=cache_version(spec), mode=mode,
        )
    except Exception as e:
        logger.warning("digest cache unavailable: %s", e)
        return {}
    return {
        url: cached[h]["body_quality"]
        for url, h in keyed.items()
        if h in cached and (cached[h] or {}).get("body_quality")
    }


def digest_articles(
    articles: Sequence[Article],
    *,
    model: str | None = None,
    api_key: str | None = None,
    seed: int = 42,
    spec: client.ModelSpec | None = None,
    meter: usage.Meter | None = None,
    use_cache: bool = True,
    mode: str = "named",
) -> dict[str, Any]:
    """Digest every admitted article, serving cached digests where they exist.

    Args:
        articles: The selected articles, each carrying `text`.
        model: Dated model id, used when `spec` is not given.
        api_key: The OpenAI key; defaults to `OPENAI_API_KEY`.
        seed: The seed for a spec built from `model`.
        spec: The model and its parameters; overrides `model`/`seed`.
        meter: Records real token usage if supplied.
        use_cache: False re-asks the model for everything, for measurement.
        mode: "named" or "masked"; part of the cache lookup.

    Returns:
        `{"digests": {url: digest}, "counts": {...}}`. The counts separate
        generated from cached and record the truncated retries, because "the
        cache is working" and "nothing was cached" look identical from outside.
    """
    spec = spec or (client.ModelSpec(model, seed=seed) if model else DEFAULT_SPEC)
    version = cache_version(spec)
    with_body = [a for a in articles if (a.get("text") or "").strip()]
    if not with_body:
        return {"digests": {}, "counts": {"generated": 0, "cached": 0,
                                          "truncated_retry": 0, "failed": 0,
                                          "no_body": len(articles)}}

    keyed = {}
    for a in with_body:
        url = a.get("publisher_link") or a.get("link")
        body = (a.get("text") or "")[:BODY_CAP_CHARS]
        keyed[url] = (content_hash(body), body)

    cached: dict[str, Any] = {}
    if use_cache:
        cached = _read_cache([h for h, _ in keyed.values()], version, mode)

    digests: dict[str, Any] = {}
    fresh: list[tuple[str, Any]] = []
    counts = {"generated": 0, "cached": 0, "truncated_retry": 0, "failed": 0,
              "no_body": len(articles) - len(with_body)}

    structured = None
    for url, (h, body) in keyed.items():
        if h in cached:
            digests[url] = {**cached[h], "cached": True}
            counts["cached"] += 1
            continue

        if structured is None:
            api_key = api_key or os.getenv("OPENAI_API_KEY")
            if not api_key:
                logger.error("OPENAI_API_KEY not set; cannot digest.")
                break
            structured = client.make_client(
                spec, api_key=api_key, max_tokens=MAX_OUTPUT_TOKENS
            ).with_structured_output(schema=DIGEST_SCHEMA, strict=True, include_raw=True)

        got = digest_text(body, spec=spec, meter=meter, structured=structured)
        if got is None:
            counts["failed"] += 1
            continue
        if got.get("truncated_retry"):
            counts["truncated_retry"] += 1
        digests[url] = {**got, "cached": False}
        fresh.append((h, got))
        counts["generated"] += 1

    if fresh and use_cache:
        _write_cache(fresh, version, spec, mode)

    return {"digests": digests, "counts": counts}


def _read_cache(hashes: list[str], version: str, mode: str) -> dict[str, Any]:
    """Return the cached digests for these body hashes, or nothing if the cache is down."""
    try:
        return store.read_artifacts(
            hashes,
            kind="digest",
            version=version,
            mode=mode,
        )
    except Exception as e:
        logger.warning("digest cache unavailable: %s", e)
        return {}


def _write_cache(fresh: list[tuple[str, Any]], version: str, spec: client.ModelSpec, mode: str) -> None:
    """Store the fresh digests; a failure is logged, never raised."""
    try:
        store.write_artifacts(
            fresh, kind="digest", version=version,
            model=spec.model, mode=mode,
        )
    except Exception as e:
        logger.warning("could not cache digests: %s", e)
