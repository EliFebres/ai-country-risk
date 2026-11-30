"""Masking: the scorer's input made anonymous, so it never knows which country it reads about.

The masked digest and the masked full text are rewritten by a model, checked against the
gazetteer, regenerated (digests) and then redacted by code; only clean text is cached.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import SystemMessage

from backend.data_upsert import store
from backend.llm import client, digest as digest_mod, prompt_files
from backend.util import gazetteer, usage
from backend.util.hashing import content_hash
from backend.util.shapes import Article

logger = logging.getLogger(__name__)

__all__ = [
    "MASK_BLOCK", "MASKED_DIGEST_PROMPT", "MASKED_DIGEST_SCHEMA", "MASKED_DIGEST_PROMPT_VERSION",
    "REWRITE_PROMPT", "REWRITE_PROMPT_VERSION", "REWRITE_MAX_OUTPUT_TOKENS",
    "masked_digest_articles", "rewrite_full_texts", "MaskCounts",
]

#: The masked digest's and the rewrite's specs (`models.MODELS`).
MASKED_SPEC = client.spec_for("masked_digest")
REWRITE_SPEC = client.spec_for("rewrite")
DEFAULT_SPEC = MASKED_SPEC
DEFAULT_MODEL = MASKED_SPEC.model

#: The masking instruction, verbatim.
MASK_BLOCK = prompt_files.load("mask_block")

#: One line before the block, so "the country the article is about" is the
#: subject of the run and not whichever country the article leads with. Only
#: the masking models read it; the scorer never sees this prompt.
_SUBJECT_LINE = prompt_files.load("mask_subject")

MASKED_DIGEST_PROMPT = (
    digest_mod.DIGEST_PROMPT
    + "\n\nMASKING\n"
    + _SUBJECT_LINE + "\n"
    + MASK_BLOCK
    + prompt_files.load("masked_digest")
)

MASKED_DIGEST_SCHEMA: dict[str, Any] = {
    "name": "article_digest_masked",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            **digest_mod.DIGEST_SCHEMA["schema"]["properties"],
            "masked_title": {"type": "string"},
        },
        "required": [*digest_mod.DIGEST_SCHEMA["schema"]["required"], "masked_title"],
    },
    "strict": True,
}

MASKED_DIGEST_PROMPT_VERSION = content_hash(
    MASKED_DIGEST_PROMPT + "\n" + gazetteer.GAZETTEER_VERSION
)

REWRITE_PROMPT = (
    prompt_files.load("rewrite")
    + _SUBJECT_LINE + "\n" + MASK_BLOCK
    + prompt_files.load("rewrite_return")
)
REWRITE_PROMPT_VERSION = content_hash(REWRITE_PROMPT + "\n" + gazetteer.GAZETTEER_VERSION)


def masked_cache_version(spec: client.ModelSpec = DEFAULT_SPEC) -> str:
    """Return the masked digest cache's version: its prompt, the gazetteer, the model.

    Args:
        spec: The model and its request parameters.

    Returns:
        The content hash that versions every cached masked digest.
    """
    return content_hash(f"{MASKED_DIGEST_PROMPT_VERSION}\n{spec.tag()}")


def rewrite_cache_version(spec: client.ModelSpec = REWRITE_SPEC) -> str:
    """Return the rewrite cache's version: its prompt, the gazetteer, the model.

    Args:
        spec: The model and its request parameters.

    Returns:
        The content hash that versions every cached rewrite.
    """
    return content_hash(f"{REWRITE_PROMPT_VERSION}\n{spec.tag()}")


REWRITE_SCHEMA: dict[str, Any] = {
    "name": "article_rewrite_masked",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    },
    "strict": True,
}
#: A 12,000-character body is about 3,000 tokens; the rewrite is the same length.
REWRITE_MAX_OUTPUT_TOKENS = client.max_tokens_for("rewrite")
MASKED_MAX_OUTPUT_TOKENS = client.max_tokens_for("masked_digest")

_DIGEST_FIELDS = ("what_happened", "institutions", "numbers", "masked_title")


class MaskCounts(dict):
    """`hits`, `regenerated`, `replaced_by_code` and the `terms` seen."""

    def __init__(self) -> None:
        """Start every count at zero, with no terms."""
        super().__init__(hits=0, regenerated=0, replaced_by_code=0, terms=[])

    def hit(self, where: str, hits: Sequence[tuple[str, str]]) -> None:
        """Count gazetteer hits and record each term with where it was found.

        Args:
            where: What was scanned, as "digest:<url>" or "rewrite:<url>".
            hits: The `(term, kind)` pairs the gazetteer found.
        """
        self["hits"] += len(hits)
        for term, kind in hits:
            self["terms"].append({"where": where, "term": term, "kind": kind})


def _digest_strings(digest: dict[str, Any]) -> list[tuple[str, str]]:
    """Every string a masked digest carries, with its field path."""
    out: list[tuple[str, str]] = []
    for field in _DIGEST_FIELDS:
        v = digest.get(field)
        if isinstance(v, str):
            out.append((field, v))
        elif isinstance(v, list):
            out.extend((f"{field}[{i}]", s) for i, s in enumerate(v) if isinstance(s, str))
    return out


def _digest_hits(iso2: str, digest: dict[str, Any]) -> list[tuple[str, str]]:
    """The distinct gazetteer hits across a masked digest's strings, in order found."""
    hits: list[tuple[str, str]] = []
    for _field, s in _digest_strings(digest):
        for h in gazetteer.scan(iso2, s):
            if h not in hits:
                hits.append(h)
    return hits


def _redact_digest(iso2: str, digest: dict[str, Any]) -> dict[str, Any]:
    """A copy of the digest with every gazetteer term in its fields redacted by code."""
    out = dict(digest)
    for field in _DIGEST_FIELDS:
        v = out.get(field)
        if isinstance(v, str):
            out[field] = gazetteer.redact(iso2, v)[0]
        elif isinstance(v, list):
            out[field] = [gazetteer.redact(iso2, s)[0] if isinstance(s, str) else s for s in v]
    return out


def _masked_key(title: str, body: str) -> str:
    """The masked digest's cache key: the title is an input here, so it is hashed with the body."""
    return content_hash(f"{title}\n\n{body}")


def _digest_once(structured: Any, model: str, prompt: str, title: str, body: str,
                 meter: usage.Meter | None) -> dict[str, Any] | None:
    """One masked digest, retried once on a shorter slice; None if both attempts fail."""
    for attempt, slice_chars in enumerate((digest_mod.BODY_CAP_CHARS, digest_mod.RETRY_CHARS)):
        text = f"{prompt}\n\nHEADLINE:\n{title}\n\nARTICLE:\n{body[:slice_chars]}"
        try:
            response = structured.invoke([SystemMessage(content=text)])
        except Exception as e:
            logger.warning("masked digest call failed (attempt %d): %s", attempt + 1, e)
            if attempt == 1:
                return None
            continue
        if meter is not None:
            meter.add_response(model, response)
        parsed = response.get("parsed") if isinstance(response, dict) else response
        if isinstance(parsed, dict) and parsed.get("what_happened") and not digest_mod._finished_on_length(response):
            if attempt == 1:
                parsed["truncated_retry"] = True
            return parsed
    return None


def _read_cache(hashes: list[str], *, kind: str, version: str, iso2: str, label: str) -> dict[str, Any]:
    """Return the masked rows cached for these hashes, or nothing if the cache is down."""
    try:
        return store.read_artifacts(
            hashes, kind=kind,
            version=version, mode="masked", country_iso2=iso2,
        )
    except Exception as e:
        logger.warning("%s cache unavailable: %s", label, e)
        return {}


def _write_cache(fresh: list[tuple[str, Any]], *, kind: str, version: str, model: str, iso2: str,
                 label: str) -> None:
    """Store the fresh masked rows; a failure is logged, never raised."""
    try:
        store.write_artifacts(fresh, kind=kind, version=version,
                              model=model, mode="masked", country_iso2=iso2)
    except Exception as e:
        logger.warning("could not cache %s: %s", label, e)


def masked_digest_articles(
    articles: Sequence[Article],
    *,
    iso2: str,
    country_name: str,
    model: str | None = None,
    api_key: str | None = None,
    seed: int = 42,
    spec: client.ModelSpec | None = None,
    meter: usage.Meter | None = None,
    use_cache: bool = True,
    structured: Any = None,
) -> dict[str, Any]:
    """Return the masked digest, with `masked_title`, for every article with a body.

    A digest that leaks is regenerated once naming the leaked terms, then redacted
    by code; cached as `kind='digest', mode='masked'` on the title and body together.

    Args:
        articles: The selected articles, each carrying `title` and `text`.
        iso2: The country whose gazetteer the digests are checked against.
        country_name: The country put to the model as the article's subject.
        model: Dated model id, used when `spec` is not given.
        api_key: The OpenAI key; defaults to `OPENAI_API_KEY`.
        seed: The seed for a spec built from `model`.
        spec: The model and its parameters; defaults to the `masked_digest` role.
        meter: Records real token usage if supplied.
        use_cache: False re-asks the model for everything, for measurement.
        structured: A ready structured-output client, to reuse.

    Returns:
        `{"digests": {url: digest}, "counts": {generated, cached, failed,
        no_body, truncated_retry}, "mask": MaskCounts}`.
    """
    spec = spec or (client.ModelSpec(model, seed=seed) if model else MASKED_SPEC)
    version = masked_cache_version(spec)
    counts = {"generated": 0, "cached": 0, "failed": 0, "truncated_retry": 0, "no_body": 0}
    mask = MaskCounts()
    digests: dict[str, Any] = {}
    keyed: dict[str, tuple[str, str, str]] = {}
    for a in articles:
        url = a.get("publisher_link") or a.get("link")
        body = (a.get("text") or "")[:digest_mod.BODY_CAP_CHARS]
        if not body.strip():
            counts["no_body"] += 1
            continue
        title = (a.get("title") or "").strip()
        keyed[url] = (_masked_key(title, body), title, body)

    cached: dict[str, Any] = {}
    if use_cache and keyed:
        cached = _read_cache([h for h, _, _ in keyed.values()], kind="digest", version=version, iso2=iso2,
                             label="masked digest")

    prompt = MASKED_DIGEST_PROMPT.replace("{country}", country_name)
    fresh: list[tuple[str, Any]] = []
    for url, (h, title, body) in keyed.items():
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
                spec, api_key=api_key, max_tokens=MASKED_MAX_OUTPUT_TOKENS
            ).with_structured_output(schema=MASKED_DIGEST_SCHEMA, strict=True, include_raw=True)

        got = _digest_once(structured, spec.model, prompt, title, body, meter)
        if got is None:
            counts["failed"] += 1
            continue
        if got.get("truncated_retry"):
            counts["truncated_retry"] += 1
        # Regenerate first, so the model can rewrite around a name; redact what still leaks.
        hits = _digest_hits(iso2, got)
        if hits:
            mask.hit(f"digest:{url}", hits)
            named = ", ".join(sorted({t for t, _ in hits}))
            again = _digest_once(
                structured, spec.model,
                prompt + f"\n\nYour previous answer named these terms, which identify the country: {named}. "
                         f"Do not write them or any form of them.",
                title, body, meter,
            )
            mask["regenerated"] += 1
            if again is not None:
                got = again
                hits = _digest_hits(iso2, got)
            if hits:
                mask["replaced_by_code"] += len(hits)
                got = _redact_digest(iso2, got)
                got["mask_redacted"] = [t for t, _ in hits]
        digests[url] = {**got, "cached": False}
        fresh.append((h, got))
        counts["generated"] += 1

    if fresh and use_cache:
        _write_cache(fresh, kind="digest", version=version, model=spec.model, iso2=iso2,
                     label="masked digests")

    return {"digests": digests, "counts": counts, "mask": mask}


_ECHO = re.compile(r"\A\s*HEADLINE:\s*.*?\n\s*\n\s*ARTICLE:\s*\n?", re.DOTALL)


def _strip_echo(text: str) -> str:
    """The rewrite is asked for the body alone; a model that echoes the
    HEADLINE/ARTICLE framing it was given loses it here."""
    out = _ECHO.sub("", text, count=1)
    out = re.sub(r"\A\s*ARTICLE:\s*\n?", "", out, count=1)
    return out.strip()


def _rewrite_once(structured: Any, spec: client.ModelSpec, prompt: str, url: str, title: str, body: str,
                  meter: usage.Meter | None) -> str | None:
    """One rewrite of a body, its echoed framing stripped; None if the call failed or was cut off."""
    try:
        response = structured.invoke([SystemMessage(content=f"{prompt}\n\nHEADLINE:\n{title}\n\nARTICLE:\n{body}")])
    except Exception as e:
        logger.warning("rewrite call failed for %s: %s", url, e)
        return None
    if meter is not None:
        meter.add_response(spec.model, response)
    parsed = response.get("parsed") if isinstance(response, dict) else response
    text = (parsed or {}).get("text") if isinstance(parsed, dict) else None
    if not text or digest_mod._finished_on_length(response):
        return None
    return _strip_echo(text)


def rewrite_full_texts(
    articles: Sequence[Article],
    *,
    iso2: str,
    country_name: str,
    body_cap_chars: int = digest_mod.BODY_CAP_CHARS,
    model: str | None = None,
    api_key: str | None = None,
    seed: int = 42,
    spec: client.ModelSpec | None = None,
    meter: usage.Meter | None = None,
    use_cache: bool = True,
    structured: Any = None,
) -> dict[str, Any]:
    """Rewrite each article's body (the slice the scorer would read) with only the names changed.

    A term that survives the rewrite is replaced by code, with no regeneration;
    cached as `kind='rewrite', mode='masked'` on the body's hash.

    Args:
        articles: The articles read in full, each carrying `title` and `text`.
        iso2: The country whose gazetteer the rewrites are checked against.
        country_name: The country put to the model as the article's subject.
        body_cap_chars: How much of each body is rewritten.
        model: Dated model id, used when `spec` is not given.
        api_key: The OpenAI key; defaults to `OPENAI_API_KEY`.
        seed: The seed for a spec built from `model`.
        spec: The model and its parameters; defaults to the `rewrite` role.
        meter: Records real token usage if supplied.
        use_cache: False re-asks the model for everything, for measurement.
        structured: A ready structured-output client, to reuse.

    Returns:
        `{"texts": {url: text}, "counts": {generated, cached, failed},
        "mask": MaskCounts}`.
    """
    counts = {"generated": 0, "cached": 0, "failed": 0}
    mask = MaskCounts()
    texts: dict[str, str] = {}
    keyed: dict[str, tuple[str, str, str]] = {}
    for a in articles:
        url = a.get("publisher_link") or a.get("link")
        body = (a.get("text") or "")[:body_cap_chars]
        if body.strip():
            keyed[url] = (content_hash(body), (a.get("title") or "").strip(), body)

    spec = spec or (client.ModelSpec(model, seed=seed) if model else REWRITE_SPEC)
    version = rewrite_cache_version(spec)
    cached: dict[str, Any] = {}
    if use_cache and keyed:
        cached = _read_cache([h for h, _, _ in keyed.values()], kind="rewrite", version=version, iso2=iso2,
                             label="rewrite")

    prompt = REWRITE_PROMPT.replace("{country}", country_name)
    fresh: list[tuple[str, Any]] = []
    for url, (h, title, body) in keyed.items():
        if h in cached and isinstance(cached[h], dict) and cached[h].get("text"):
            texts[url] = cached[h]["text"]
            counts["cached"] += 1
            continue
        if structured is None:
            api_key = api_key or os.getenv("OPENAI_API_KEY")
            if not api_key:
                logger.error("OPENAI_API_KEY not set; cannot rewrite.")
                break
            structured = client.make_client(
                spec, api_key=api_key, max_tokens=REWRITE_MAX_OUTPUT_TOKENS
            ).with_structured_output(schema=REWRITE_SCHEMA, strict=True, include_raw=True)
        text = _rewrite_once(structured, spec, prompt, url, title, body, meter)
        if text is None:
            counts["failed"] += 1
            continue
        hits = gazetteer.scan(iso2, text)
        redacted: list[str] = []
        if hits:
            mask.hit(f"rewrite:{url}", hits)
            mask["replaced_by_code"] += len(hits)
            text, _ = gazetteer.redact(iso2, text)
            redacted = [t for t, _ in hits]
        texts[url] = text
        fresh.append((h, {"text": text, "mask_redacted": redacted}))
        counts["generated"] += 1

    if fresh and use_cache:
        _write_cache(fresh, kind="rewrite", version=version, model=spec.model, iso2=iso2,
                     label="rewrites")

    return {"texts": texts, "counts": counts, "mask": mask}
