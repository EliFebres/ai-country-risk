"""Which model does which job, and with which request parameters."""
from typing import Any, Dict, Tuple

#: OpenAI's reasoning effort levels. `None` means the parameter is not sent,
#: which is what a non-reasoning model such as gpt-4o needs.
REASONING_EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")


# ---------------------------------------------------------------------------
# Every production model call, in one place
# ---------------------------------------------------------------------------
# One entry per call site. `client.spec_for(role)` builds the ModelSpec
# every caller uses, so the request, the stamp and the cache version all come
# from the same place. Measurement modules (gate_bakeoff, blind_sample, step5e's
# historical arms) name the models of the runs they describe and are not read
# by production.
#
# Switched from gpt-4o-2024-08-06 / gpt-4o-mini-2024-07-18 (retired 2027-01-14)
# on 2026-11-28 (docs/model-switch-luna.md). gpt-6-luna has no dated snapshot,
# so the id can change under the same name: the API's reported `model` is
# stamped per call and the quality report flags a change between weeks.
#
# `max_tokens` is the visible-output ceiling (None: no ceiling); when a role
# reasons, `reasoning_budget` is added on top, because reasoning tokens count
# against `max_completion_tokens`. The caps come from the step 6 smoke calls
# (backend/measurements/step6/smoke.json), with headroom: scorer 925-1483
# output tokens of which 0-541 reasoning, outlook ~1500 (158-258 reasoning),
# gate ~110, story ~30, digest ~180, rewrite ~840, rankers ~40 per item. The
# rankers' caps are runaway guards sized for a 48-country pool.
LUNA = "gpt-6-luna"
MODELS: Dict[str, Dict[str, Any]] = {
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
ROLES: Tuple[str, ...] = tuple(MODELS)

#: Request parameters the API refuses, by model and reasoning effort, found by
#: calling it (step 6 smoke calls, and A1 of 2026-11-09). A parameter listed
#: here is dropped for that model and effort only; everything else is sent.
#: `*` is any effort. gpt-6-luna takes `temperature` only at effort none
#: (HTTP 400 "only the default (1) value is supported" above it) and `seed`
#: at every effort.
UNSUPPORTED_PARAMS: Dict[str, Dict[str, Tuple[str, ...]]] = {
    LUNA: {"low": ("temperature",), "medium": ("temperature",), "high": ("temperature",),
           "xhigh": ("temperature",), "max": ("temperature",)},
}

PROBE_MODEL = "gpt-6-luna"   # read MODELS["probe"]; kept as a name for old imports
