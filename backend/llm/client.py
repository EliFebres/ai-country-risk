"""The model client: one role's model and parameters, the client built from
them, and one strict structured-output call."""
import os
import logging
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib import metadata
from typing import Any, Dict, Optional, Tuple

from backend.util import env
env.load()

from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage

from backend.llm import models
from backend.util import usage

logger = logging.getLogger(__name__)

# -------------------------
# One model, its request parameters, and the client built from them
# -------------------------

@lru_cache(maxsize=1)
def library_versions() -> Dict[str, str]:
    """The installed client libraries, stamped beside every answer."""
    return {name: metadata.version(name) for name in ("langchain-openai", "openai")}


@dataclass(frozen=True)
class ModelSpec:
    """One role's model and every request parameter that can change its answer.

    A role (scorer, gate, digest, ...) names one of these instead of a bare model
    id, so the parameters travel with the model and are stamped with the result.
    The client's shape follows the fields, never the model's name: a spec with a
    reasoning effort above `none` drops `temperature`, because the API rejects
    it there, and adds `reasoning_budget` to any output ceiling so the reasoning
    tokens (billed as output) cannot eat the answer.

    Args:
        model: The model id. Dated where OpenAI publishes one.
        temperature: Sent only when the model is not reasoning.
        seed: Sent when set. Best effort on the provider's side.
        reasoning_effort: One of `REASONING_EFFORTS`, or None to not send it.
        reasoning_budget: Output tokens added to a role's ceiling for reasoning.
        endpoint: `chat` (Chat Completions). The only endpoint the code uses.
    """

    model: str
    temperature: Optional[float] = 0.0
    seed: Optional[int] = 42
    reasoning_effort: Optional[str] = None
    reasoning_budget: int = 0
    endpoint: str = "chat"

    def __post_init__(self) -> None:
        assert self.model, "a spec needs a model id"
        assert self.endpoint == "chat", f"unsupported endpoint {self.endpoint!r}"
        assert self.reasoning_effort in (None, *models.REASONING_EFFORTS), self.reasoning_effort
        assert self.reasoning_budget >= 0

    @property
    def reasons(self) -> bool:
        """Whether reasoning tokens are produced, so the output ceiling needs headroom."""
        return self.reasoning_effort not in (None, "none")

    def dropped(self) -> Tuple[str, ...]:
        """The request parameters the API refuses for this model at this effort.

        Read from `models.UNSUPPORTED_PARAMS`, which was filled by calling the
        API, never inferred from the model's name: a parameter is dropped only
        for the model and effort it was refused for.
        """
        table = models.UNSUPPORTED_PARAMS.get(self.model) or {}
        return tuple(table.get(self.reasoning_effort or "", ()) or table.get("*", ()))

    def sent(self) -> Dict[str, Any]:
        """The sampling and reasoning parameters that actually go on the wire."""
        drop = self.dropped()
        out: Dict[str, Any] = {}
        if self.temperature is not None and "temperature" not in drop:
            out["temperature"] = self.temperature
        if self.seed is not None and "seed" not in drop:
            out["seed"] = self.seed
        if self.reasoning_effort is not None and "reasoning_effort" not in drop:
            out["reasoning_effort"] = self.reasoning_effort
        return out

    def tag(self) -> str:
        """`model@effort`, or the bare model id when no effort is sent.

        The bare id keeps every existing cache version string unchanged.
        """
        return self.model if self.reasoning_effort is None else f"{self.model}@{self.reasoning_effort}"

    def params(self) -> Dict[str, Any]:
        """What was asked for, as stamped into a census or a diagnostic row."""
        sent = self.sent()
        return {
            "model": self.model,
            "temperature": sent.get("temperature"),
            "seed": sent.get("seed"),
            "reasoning_effort": sent.get("reasoning_effort"),
            "dropped": list(self.dropped()),
            "reasoning_budget": self.reasoning_budget,
            "endpoint": self.endpoint,
            "libraries": library_versions(),
        }

    def stamp(self) -> str:
        """The parameters as one immutable line for `risk_snapshot.scoring_params`.

        Library versions are left out on purpose: they belong beside the row
        (census.versions.libraries), not in the key two weeks are compared on.
        """
        sent = self.sent()
        return (f"{self.tag()};temperature={sent.get('temperature')};seed={sent.get('seed')};"
                f"budget={self.reasoning_budget};endpoint={self.endpoint}")

    def with_effort(self, effort: Optional[str], *, budget: Optional[int] = None) -> "ModelSpec":
        """The same role under another reasoning effort."""
        return replace(self, reasoning_effort=effort,
                       reasoning_budget=self.reasoning_budget if budget is None else budget)

    def client_kwargs(self, api_key: Optional[str], max_tokens: Optional[int] = None) -> Dict[str, Any]:
        """The `ChatOpenAI` constructor arguments this spec resolves to."""
        kw: Dict[str, Any] = {"model": self.model, "max_retries": 0, "api_key": api_key,
                              "use_responses_api": False, **self.sent()}
        if max_tokens:
            kw["max_tokens"] = max_tokens + (self.reasoning_budget if self.reasons else 0)
        return kw


def make_client(spec: ModelSpec, *, api_key: Optional[str], max_tokens: Optional[int] = None) -> Any:
    """The chat client for `spec`, with an optional output ceiling."""
    return ChatOpenAI(**spec.client_kwargs(api_key, max_tokens))


def spec_for(role: str) -> ModelSpec:
    """The production spec of one call site, from `models.MODELS`."""
    entry = models.MODELS[role]
    return ModelSpec(entry["model"], reasoning_effort=entry.get("reasoning_effort"),
                     reasoning_budget=int(entry.get("reasoning_budget") or 0))


def max_tokens_for(role: str) -> Optional[int]:
    """The role's visible-output ceiling; `client_kwargs` adds the reasoning budget."""
    return models.MODELS[role].get("max_tokens")


_ANNOUNCED = False


def announce_params() -> Dict[str, Dict[str, Any]]:
    """Log, once per process, each role's model, effort and dropped parameters."""
    global _ANNOUNCED
    table = {role: {"tag": spec_for(role).tag(), "sent": spec_for(role).sent(),
                    "dropped": list(spec_for(role).dropped()), "max_tokens": max_tokens_for(role)}
             for role in models.ROLES}
    if not _ANNOUNCED:
        _ANNOUNCED = True
        for role, row in table.items():
            if row["dropped"]:
                logger.info("model %s for %s: not sending %s (refused by the API at this effort)",
                            row["tag"], role, ", ".join(row["dropped"]))
        print("  models: " + "; ".join(
            f"{role}={row['tag']}" + (f" (drops {','.join(row['dropped'])})" if row["dropped"] else "")
            for role, row in table.items()))
    return table


def response_record(response: Any) -> Dict[str, Any]:
    """What the provider reported back for one call: tokens, model, fingerprint.

    Read from the raw message a structured call returns with `include_raw=True`.
    Every field is optional, so a fake in a test and a call that failed both
    yield an empty record rather than an error.
    """
    raw = response.get("raw") if isinstance(response, dict) else response
    use = getattr(raw, "usage_metadata", None) or {}
    meta = getattr(raw, "response_metadata", None) or {}
    details = use.get("output_token_details") or {}
    in_details = use.get("input_token_details") or {}
    return {
        "input_tokens": use.get("input_tokens"),
        "cached_input_tokens": in_details.get("cache_read"),
        "output_tokens": use.get("output_tokens"),
        "reasoning_tokens": details.get("reasoning"),
        "response_model": meta.get("model_name"),
        "system_fingerprint": meta.get("system_fingerprint"),
        "finish_reason": meta.get("finish_reason"),
    }


def structured_call(
    *,
    system: str,
    user: str,
    schema: Dict,
    model: Optional[str] = None,
    spec: Optional[ModelSpec] = None,
    meter: Optional["usage.Meter"] = None,
    seed: int = 42,
    temperature: float = 0.0,
    api_key: Optional[str] = None,
    structured: Any = None,
    max_tokens: Optional[int] = None,
) -> Dict[str, Any]:
    """One strict structured-output call, metered. The outlook's model call.

    The same client shape as `score_country` (system prompt, one user turn of
    JSON, `strict=True`, `include_raw=True` so the meter can see usage) without
    the scorer's validation, which belongs to the caller. `score_country` is
    left as it is: the scorer is a frozen instrument.

    The model comes as a `spec`, or as the older `model`/`seed`/`temperature`
    trio, which is read as a spec with no reasoning effort.

    Returns:
        ``{"parsed", "raw", "failed", "meta"}``. On a failed call or an
        undecodable answer `parsed` is None and `failed` says why. `meta` is
        `response_record` plus the request parameters.
    """
    spec = spec or ModelSpec(model, temperature=temperature, seed=seed)
    if structured is None:
        api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not api_key:
            return {"parsed": None, "raw": None, "failed": "OPENAI_API_KEY not set", "meta": {}}
        structured = make_client(spec, api_key=api_key, max_tokens=max_tokens).with_structured_output(
            schema=schema, strict=True, include_raw=True)

    try:
        response = structured.invoke([SystemMessage(content=system), HumanMessage(content=user)])
    except Exception as exc:
        logger.error("structured call failed: %s", exc)
        return {"parsed": None, "raw": None, "failed": str(exc), "meta": {"request": spec.params()}}

    if meter is not None:
        meter.add_response(spec.model, response)

    parsed = response.get("parsed") if isinstance(response, dict) else response
    failed = None
    if parsed is None:
        err = response.get("parsing_error") if isinstance(response, dict) else None
        failed = f"answer did not decode: {err}" if err else "answer did not decode"
    return {"parsed": parsed, "raw": response, "failed": failed,
            "meta": {**response_record(response), "request": spec.params()}}
