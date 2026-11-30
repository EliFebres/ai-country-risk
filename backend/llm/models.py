"""Which model does which job (`MODELS`), with which request parameters.

Imports nothing from `backend.llm`, so every module there can import it without a cycle.
"""

from __future__ import annotations

from typing import Any

#: OpenAI's reasoning effort levels. `None` means the parameter is not sent,
#: which is what a non-reasoning model needs.
REASONING_EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")


# --- Every production model call, in one place ---
# One entry per call site: `client.spec_for(role)` builds the ModelSpec every
# caller uses, so the request, the stamp and the cache version share one source.
# Measurement modules name the models of the runs they describe and are not read
# by production.
# gpt-6-luna has no dated snapshot, so the API's reported `model` is stamped per
# call and the quality report flags a change between weeks.
# `max_tokens` is the visible-output ceiling (None: no ceiling); `reasoning_budget`
# is added on top because reasoning tokens count against `max_completion_tokens`.
# The caps are measured output sizes with headroom (backend/measurements/step6/smoke.json);
# the rankers' caps are runaway guards sized for a 48-country pool.
LUNA = "gpt-6-luna"
MODELS: dict[str, dict[str, Any]] = {
    # judgements: a little reasoning
    "scorer":          {"model": LUNA, "reasoning_effort": "low",  "max_tokens": 6000, "reasoning_budget": 4000},
    "outlook":         {"model": LUNA, "reasoning_effort": "low",  "max_tokens": 6000, "reasoning_budget": 4000},
    # extraction and classification: none
    "gate":            {"model": LUNA, "reasoning_effort": "none", "max_tokens": 400,  "reasoning_budget": 0},
    "story":           {"model": LUNA, "reasoning_effort": "none", "max_tokens": 2000, "reasoning_budget": 0},
    "digest":          {"model": LUNA, "reasoning_effort": "none", "max_tokens": 800,  "reasoning_budget": 0},
    "masked_digest":   {"model": LUNA, "reasoning_effort": "none", "max_tokens": 800,  "reasoning_budget": 0},
    "rewrite":         {"model": LUNA, "reasoning_effort": "none", "max_tokens": 6000, "reasoning_budget": 0},
    "calendar_ranker": {"model": LUNA, "reasoning_effort": "none", "max_tokens": 32000, "reasoning_budget": 0},
    "alert_ranker":    {"model": LUNA, "reasoning_effort": "none", "max_tokens": 16000, "reasoning_budget": 0},
    "probe":           {"model": LUNA, "reasoning_effort": "none", "max_tokens": 1000, "reasoning_budget": 0},
}
ROLES: tuple[str, ...] = tuple(MODELS)

#: Request parameters the API refuses, by model and reasoning effort, found by
#: calling it. A parameter listed here is dropped for that model and effort only;
#: everything else is sent. `*` is any effort. gpt-6-luna takes `temperature`
#: only at effort none (HTTP 400 "only the default (1) value is supported" above
#: it) and `seed` at every effort.
UNSUPPORTED_PARAMS: dict[str, dict[str, tuple[str, ...]]] = {
    LUNA: {"low": ("temperature",), "medium": ("temperature",), "high": ("temperature",),
           "xhigh": ("temperature",), "max": ("temperature",)},
}

PROBE_MODEL = "gpt-6-luna"   # the probe's model id as a constant; callers read MODELS["probe"]
