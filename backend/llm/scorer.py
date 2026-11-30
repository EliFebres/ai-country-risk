"""The scorer call: the checklist asked about one country, its answer validated,
and the exact bytes it was sent. Called by the vote (`combine.run_scoring`).
"""

from __future__ import annotations

import hashlib
import os
import json
import logging
from collections.abc import Sequence
from datetime import date
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from backend.llm import client, legal, validate
from backend.llm.instrument import MASKED_COUNTRY_LABEL, PRODUCTION, Instrument
from backend.util import usage
from backend.util.shapes import ScorerCall, ScorerPayload

logger = logging.getLogger(__name__)


def sent_bytes(payload: ScorerPayload | dict[str, Any]) -> str:
    """Return the exact serialisation of a payload as it goes into the user turn.

    Keys are not sorted: the bytes follow the builder's key order, and their sha256 is stored.

    Args:
        payload: The scorer payload (or any JSON-able dict).

    Returns:
        The JSON text.
    """
    return json.dumps(payload, ensure_ascii=False, default=str)


def sent_sha256(text: str) -> str:
    """Return the content address of a serialised payload: a plain sha256 of its UTF-8.

    Args:
        text: The serialised payload.

    Returns:
        The hex digest.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- The scorer ---


def score_country(
    *,
    iso2: str,
    payload: ScorerPayload,
    article_ids: Sequence[str] = (),
    model: str | None = None,
    temperature: float = 0.0,
    seed: int = 42,
    spec: client.ModelSpec | None = None,
    api_key: str | None = None,
    meter: usage.Meter | None = None,
    structured: Any = None,
    run_date: date | None = None,
    country_label: str | None = None,
    masked: bool = False,
    instrument: Instrument | None = None,
    max_tokens: int | None = None,
) -> ScorerCall:
    """Ask the checklist about one country from its assembled payload, and validate the answer.

    The prompt goes in the system role and the payload in the user turn; the model
    answers sixteen levels with evidence and is never asked for a score.

    Args:
        iso2: The country's ISO2 code.
        payload: The assembled scorer payload, sent as `sent_bytes(payload)`.
        article_ids: The article ids sent, against which evidence is checked.
        model: A model id, read with `temperature` and `seed` as a spec with no
            reasoning effort when `spec` is not given; neither means the scorer role's spec.
        temperature: The temperature for a spec built from `model`.
        seed: The seed for a spec built from `model`.
        spec: The model and its parameters.
        api_key: The OpenAI key; defaults to `OPENAI_API_KEY`.
        meter: Where the call's usage is added, if given.
        structured: A ready structured client (tests pass a fake); built from the spec if None.
        run_date: The run date; falls back to `payload["as_of"]`.
        country_label: What the prompt calls the country; defaults to the payload's
            country name, else `MASKED_COUNTRY_LABEL`.
        masked: Check the payload against the gazetteer immediately before it is sent.
        instrument: The prompt and event schema to answer under; production's by default.
        max_tokens: The visible-output ceiling; defaults to the scorer role's.

    Returns:
        ``{"answer", "violations", "counts", "badge", "raw", "failed", "meta",
        "sent_sha256", "prompt_version", "instrument"}``. On a failed call `answer`
        is None and `failed` carries the reason: a country with no score is better
        than one with a fabricated score.

    Raises:
        ValueError: If neither `run_date` nor `payload["as_of"]` is set.
        gazetteer.MaskLeak: If `masked` and a country term survives in the payload.
    """
    spec = spec or (client.ModelSpec(model, temperature=temperature, seed=seed) if model else client.spec_for("scorer"))
    instrument = instrument or PRODUCTION
    if country_label is None:
        country_label = ((payload.get("country") or {}).get("name")
                         or MASKED_COUNTRY_LABEL)
    as_of = run_date or payload.get("as_of")
    if not as_of:
        raise ValueError("score_country needs run_date or payload[\"as_of\"]: the prompt tells the model what today is")
    if masked:
        from backend.util import gazetteer
        gazetteer.assert_clean(iso2, payload)
    sent = sent_bytes(payload)
    empty = {"answer": None, "violations": [], "counts": {}, "badge": None, "raw": None,
             "meta": {"request": spec.params()}, "sent_sha256": sent_sha256(sent),
             "prompt_version": instrument.prompt_version, "instrument": instrument.name}
    if structured is None:
        api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not api_key:
            return {**empty, "failed": "OPENAI_API_KEY not set"}
        structured = client.make_client(spec, api_key=api_key,
                                 max_tokens=max_tokens or client.max_tokens_for("scorer")).with_structured_output(
            # Every question is a required key, so an answer that skips one cannot be decoded.
            schema=instrument.schema(article_ids), strict=True, include_raw=True
        )

    try:
        response = structured.invoke([
            SystemMessage(content=instrument.prompt_for(country_label, as_of)),
            HumanMessage(content=sent),
        ])
    except Exception as exc:
        logger.error("scoring call failed for %s: %s", iso2, exc)
        return {**empty, "failed": str(exc)}

    if meter is not None:
        meter.add_response(spec.model, response)

    parsed = response.get("parsed") if isinstance(response, dict) else response
    checked = validate.validate(parsed, article_ids=article_ids, run_date=run_date,
                                texts=validate.article_texts(payload),
                                title_only=validate.title_only_ids(payload))

    return {
        **empty,
        "answer": checked["answer"],
        "violations": checked["violations"],
        "counts": checked["counts"],
        # The badge is read as of the week scored, not the day the code runs.
        "badge": legal.legal_badge(iso2, as_of=run_date or date.fromisoformat(str(as_of)[:10])),
        "raw": parsed,
        "failed": None,
        "meta": {**client.response_record(response), "request": spec.params()},
    }
