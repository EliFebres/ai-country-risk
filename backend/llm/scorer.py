"""The scorer call: the checklist asked about one country, and the exact bytes
it was sent."""
import hashlib
import os
import json
import logging
from datetime import date
from typing import Any, Dict, Optional, Sequence

from langchain_core.messages import HumanMessage, SystemMessage

from backend.llm import client, legal, validate
from backend.llm.instrument import MASKED_COUNTRY_LABEL, PRODUCTION, Instrument
from backend.util import usage
from backend.util.shapes import ScorerCall

logger = logging.getLogger(__name__)


def sent_bytes(payload: Dict[str, Any]) -> str:
    """The exact serialisation of a payload as it goes into the user turn."""
    return json.dumps(payload, ensure_ascii=False, default=str)


def sent_sha256(text: str) -> str:
    """The content address of a serialised payload: a plain sha256 of its UTF-8."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# -------------------------
# The scorer
# -------------------------


def score_country(
    *,
    iso2: str,
    payload: Dict,
    article_ids: Sequence[str] = (),
    model: Optional[str] = None,
    temperature: float = 0.0,
    seed: int = 42,
    spec: Optional[client.ModelSpec] = None,
    api_key: Optional[str] = None,
    meter: Optional["usage.Meter"] = None,
    structured: Any = None,
    run_date: Optional[date] = None,
    country_label: Optional[str] = None,
    masked: bool = False,
    instrument: Optional[Instrument] = None,
    max_tokens: Optional[int] = None,
) -> ScorerCall:
    """Ask the checklist about one country from its assembled payload.

    `instrument` is the prompt and event schema to answer under; production's
    unless a measurement selects a candidate. Its `prompt_version` is returned.

    The prompt goes in the **system** role, with the country's label and the
    run date in it, and the evidence in the user turn. The model answers
    sixteen questions with a level and its evidence; it is never asked for a
    score. Both the prompt text and the schema's shape are part of the
    instrument: a strict grammar masks every token that would make the output
    invalid.

    `country_label` is what the prompt calls the country: its name for a named
    run, `MASKED_COUNTRY_LABEL` for a masked one (the default when the payload
    carries no `country` block). With `masked=True` the payload is checked
    against the gazetteer immediately before it is serialized and sent, and a
    surviving term raises `gazetteer.MaskLeak` rather than being sent.

    The decoded answer is validated against the full contract (evidence ids,
    quotes, event dates, headline-only evidence) before `combine` does the
    arithmetic, and the violations and counts are returned so the census can
    count them.

    The model comes as a `spec`, or as the older `model`/`temperature`/`seed`
    trio, which is read as a spec with no reasoning effort.

    Returns:
        ``{"answer", "violations", "counts", "badge", "raw", "failed", "meta",
        "sent_sha256"}``. On a failed call `answer` is None and `failed` carries
        the reason — a country with no score is better than a country with a
        fabricated one. `meta` is what the provider reported (tokens, model,
        fingerprint) plus the request parameters; `sent_sha256` addresses the
        exact user turn.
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
            # Every question is a required key, so an answer that skips one
            # cannot be decoded.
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
