"""The model client: one role's model and parameters (`ModelSpec`), the client built
from them, and one strict structured-output call. Every model call in the weekly run
goes through here; tests fake the models by patching `make_client`.
"""

from __future__ import annotations

import os
import logging
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib import metadata
from typing import Any

from backend.util import env
env.load()

from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage

from backend.llm import models
from backend.util import usage

logger = logging.getLogger(__name__)

# --- One model, its request parameters, and the client built from them ---

@lru_cache(maxsize=1)
def library_versions() -> dict[str, str]:
    """Return the installed client libraries' versions, stamped beside every answer.

    Returns:
        `{"langchain-openai": version, "openai": version}`.
    """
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

    Raises:
        ValueError: If the model id is empty, the endpoint is not `chat`, the effort
            is not one of `REASONING_EFFORTS` or None, or the budget is negative.
    """

    model: str
    temperature: float | None = 0.0
    seed: int | None = 42
    reasoning_effort: str | None = None
    reasoning_budget: int = 0
    endpoint: str = "chat"

    def __post_init__(self) -> None:
        """Check the fields."""
        if not self.model:
            raise ValueError(f"a spec needs a model id, got {self.model!r}")
        if self.endpoint != "chat":
            raise ValueError(f"unsupported endpoint {self.endpoint!r}; only 'chat' is used")
        if self.reasoning_effort not in (None, *models.REASONING_EFFORTS):
            raise ValueError(f"reasoning_effort must be None or one of {models.REASONING_EFFORTS}, "
                             f"got {self.reasoning_effort!r}")
        if not self.reasoning_budget >= 0:
            raise ValueError(f"reasoning_budget must be 0 or more, got {self.reasoning_budget!r}")

    @property
    def reasons(self) -> bool:
        """Whether reasoning tokens are produced, so the output ceiling needs headroom."""
        return self.reasoning_effort not in (None, "none")

    def dropped(self) -> tuple[str, ...]:
        """Return the request parameters the API refuses for this model at this effort.

        Read from `models.UNSUPPORTED_PARAMS`, filled by calling the API, never
        inferred from the model's name.

        Returns:
            The parameter names to leave out of the request.
        """
        table = models.UNSUPPORTED_PARAMS.get(self.model) or {}
        return tuple(table.get(self.reasoning_effort or "", ()) or table.get("*", ()))

    def sent(self) -> dict[str, Any]:
        """Return the sampling and reasoning parameters that actually go on the wire.

        Returns:
            Some of `temperature`, `seed` and `reasoning_effort`, in that order.
        """
        drop = self.dropped()
        out: dict[str, Any] = {}
        if self.temperature is not None and "temperature" not in drop:
            out["temperature"] = self.temperature
        if self.seed is not None and "seed" not in drop:
            out["seed"] = self.seed
        if self.reasoning_effort is not None and "reasoning_effort" not in drop:
            out["reasoning_effort"] = self.reasoning_effort
        return out

    def tag(self) -> str:
        """Return `model@effort`, or the bare model id when no effort is set.

        The tag is part of cache version strings, so its form must not change.

        Returns:
            The tag string.
        """
        return self.model if self.reasoning_effort is None else f"{self.model}@{self.reasoning_effort}"

    def params(self) -> dict[str, Any]:
        """Return what was asked for, as stamped into a census or a diagnostic row.

        Returns:
            The model, the sent parameters, what was dropped, the budget, the endpoint
            and the library versions.
        """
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
        """Return the parameters as one immutable line for `risk_snapshot.scoring_params`.

        Library versions are left out on purpose: they belong beside the row
        (census.versions.libraries), not in the key two weeks are compared on.

        Returns:
            `tag;temperature=…;seed=…;budget=…;endpoint=…`.
        """
        sent = self.sent()
        return (f"{self.tag()};temperature={sent.get('temperature')};seed={sent.get('seed')};"
                f"budget={self.reasoning_budget};endpoint={self.endpoint}")

    def with_effort(self, effort: str | None, *, budget: int | None = None) -> ModelSpec:
        """Return the same role under another reasoning effort.

        Args:
            effort: The new reasoning effort, or None to send none.
            budget: The new reasoning budget; None keeps this spec's.

        Returns:
            A new spec.
        """
        return replace(self, reasoning_effort=effort,
                       reasoning_budget=self.reasoning_budget if budget is None else budget)

    def client_kwargs(self, api_key: str | None, max_tokens: int | None = None) -> dict[str, Any]:
        """Return the `ChatOpenAI` constructor arguments this spec resolves to.

        Args:
            api_key: The OpenAI key.
            max_tokens: The visible-output ceiling; the reasoning budget is added when the spec reasons.

        Returns:
            The keyword arguments.
        """
        kw: dict[str, Any] = {"model": self.model, "max_retries": 0, "api_key": api_key,
                              "use_responses_api": False, **self.sent()}
        if max_tokens:
            kw["max_tokens"] = max_tokens + (self.reasoning_budget if self.reasons else 0)
        return kw


def make_client(spec: ModelSpec, *, api_key: str | None, max_tokens: int | None = None) -> Any:
    """Return the chat client for `spec`.

    Args:
        spec: The model and its parameters.
        api_key: The OpenAI key.
        max_tokens: An optional visible-output ceiling.

    Returns:
        A `ChatOpenAI` client.
    """
    return ChatOpenAI(**spec.client_kwargs(api_key, max_tokens))


def spec_for(role: str) -> ModelSpec:
    """Return the production spec of one call site, from `models.MODELS`.

    Args:
        role: A key of `models.MODELS`.

    Returns:
        The role's spec.

    Raises:
        KeyError: If `role` is not in `models.MODELS`.
    """
    entry = models.MODELS[role]
    return ModelSpec(entry["model"], reasoning_effort=entry.get("reasoning_effort"),
                     reasoning_budget=int(entry.get("reasoning_budget") or 0))


def max_tokens_for(role: str) -> int | None:
    """Return the role's visible-output ceiling; `client_kwargs` adds the reasoning budget.

    Args:
        role: A key of `models.MODELS`.

    Returns:
        The ceiling, or None for none.

    Raises:
        KeyError: If `role` is not in `models.MODELS`.
    """
    return models.MODELS[role].get("max_tokens")


_ANNOUNCED = False


def announce_params() -> dict[str, dict[str, Any]]:
    """Log, once per process, each role's model, effort and dropped parameters.

    Returns:
        Per role: its tag, the parameters sent, those dropped and its output ceiling.
    """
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
        logger.info("  models: " + "; ".join(
            f"{role}={row['tag']}" + (f" (drops {','.join(row['dropped'])})" if row["dropped"] else "")
            for role, row in table.items()))
    return table


def response_record(response: Any) -> dict[str, Any]:
    """Return what the provider reported back for one call: tokens, model, fingerprint.

    Every field is optional, so a fake in a test and a failed call both yield an
    empty record rather than an error.

    Args:
        response: A structured call's `include_raw=True` result, or the raw message.

    Returns:
        Token counts, the reported model, the fingerprint and the finish reason (each may be None).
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
    schema: dict,
    model: str | None = None,
    spec: ModelSpec | None = None,
    meter: usage.Meter | None = None,
    seed: int = 42,
    temperature: float = 0.0,
    api_key: str | None = None,
    structured: Any = None,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Make one strict structured-output call, metered.

    The same client shape as `score_country` (system prompt, one user turn,
    `strict=True`, `include_raw=True` so the meter sees usage) without its validation.

    Args:
        system: The system prompt.
        user: The user turn.
        schema: The structured-output schema.
        model: The model id, read with `seed` and `temperature` as a spec with no
            reasoning effort when `spec` is not given.
        spec: The model and its parameters.
        meter: Where the call's usage is added, if given.
        seed: The seed for a spec built from `model`.
        temperature: The temperature for a spec built from `model`.
        api_key: The OpenAI key; defaults to `OPENAI_API_KEY`.
        structured: A ready structured client (tests pass a fake); built from the spec if None.
        max_tokens: The visible-output ceiling.

    Returns:
        ``{"parsed", "raw", "failed", "meta"}``. On a failed call or an
        undecodable answer `parsed` is None and `failed` says why. `meta` is
        `response_record` plus the request parameters.

    Raises:
        ValueError: If neither `spec` nor `model` is given.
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
