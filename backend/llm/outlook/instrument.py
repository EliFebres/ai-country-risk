"""The outlook's instrument: its arithmetic, prompt, output schema and versions,
and the identifiability probe it runs on its own payloads."""
import json
from typing import Any, Dict, Sequence

from backend.util.hashing import content_hash
from backend.data_fetching.market_config import FMP_CALENDAR_QUESTION_MAP
from backend.llm import prompt_files
from backend.llm.instrument import EVENT_DIRECTIONS, LEDGER_FIELDS, QUESTION_IDS

# ---------------------------------------------------------------------------
# The outlook instrument: a forecaster beside the scorer.
# ---------------------------------------------------------------------------
# The scorer reads a week and answers sixteen questions about it. The outlook
# reads the scorer's answer, the trend, the open watch list and its own record,
# and says where score_12m is going: a direction, a range and a probability
# over three bands at two horizons. It is a forecast, so it is graded later
# against the snapshot that arrives at the horizon, and the grades come back to
# it as a calibration memo. Nothing here touches CHECKLIST_PROMPT, QUESTIONS,
# SCORING or PROMPT_VERSION: the two instruments are versioned apart.

OUTLOOK_DIRECTIONS = ("up", "flat", "down")
WATCH_KINDS = ("scheduled_event", "calendar", "development", "deadline")
#: The kinds the outlook model may propose. Scheduled events come from the
#: scorer and calendar rows from the feed; the model names the other two.
WATCH_PROPOSED_KINDS = ("development", "deadline")
WATCH_OUTCOMES = ("happened", "did_not_happen", "still_open")
WATCH_DIRECTIONS = EVENT_DIRECTIONS

#: The arithmetic the outlook and the watch list run on. Inside
#: OUTLOOK_PROMPT_VERSION, so a changed horizon or weight is a new instrument.
OUTLOOK_SCORING: Dict[str, Any] = {
    # The two horizons, in days, and how late a realization may arrive and
    # still count as that horizon. Later than that, up to late_tolerance_days,
    # is written as a plumbing check and excluded from every aggregate.
    "horizons_days": {"4w": 28, "12w": 84},
    "maturity_tolerance_days": 7,
    "late_tolerance_days": 45,
    # The watch list's clock.
    "grace_days": 14,
    "development_expiry_days": 56,
    "watch_horizon_days": 90,
    "calendar_horizon_days": 90,
    "display_count": 5,
    # Importance = 0.4 nearness + 0.3 question weight + 0.2 persistence + 0.1 clarity.
    "importance_weights": {"nearness": 0.4, "question": 0.3, "persistence": 0.2, "clarity": 0.1},
    "nearness_near_days": 7,
    "nearness_far_days": 90,
    "development_nearness": 0.5,
    "persistence_cap": 4,
    "edge_question_weight": 0.1,
    # Added 2026-11-28: a calendar item is scaled by the feed's impact, and one
    # with no question code (every calendar row) is capped, so routine
    # releases and speeches cannot fill the top five on nearness alone (the
    # US list had four Fed speakers at 0.65).
    "calendar_impact_factor": {"h": 1.0, "m": 0.6, "other": 0.3},
    "calendar_no_question_cap": 0.5,
    # Added 2026-11-29 (step 7a): a calendar item takes a question code from
    # its event name (data_fetching.market_config.FMP_CALENDAR_QUESTION_MAP) and is then
    # not capped; a High-impact item is not capped whatever its code.
    "calendar_question_map": [[code, list(words)] for code, words in FMP_CALENDAR_QUESTION_MAP],
    "calendar_cap_exempt_impacts": ["h"],
    # Added 2026-11-29 (step 7a): a country with no High or Medium calendar
    # row in the window gets its Low rows in the outlook's block, labelled.
    "calendar_low_fallback": True,
    # Added 2026-11-29 (step 7a): the forecast ledger's noise floor is the
    # measured floor, but never under this. Scores are integers, so a floor of
    # 0 (gpt-6-luna's) makes "flat" reachable only exactly.
    "noise_floor_min": 1,
    # The three bands p_band is over, as inclusive score_12m ranges.
    "bands": {"low": [0, 33], "elevated": [34, 66], "high": [67, 100]},
    # Caps the validator enforces (strict mode has no array length keywords).
    "max_drivers": 5,
    "max_new_watch": 6,
    "max_uncertainties": 3,
    "max_chars": {"prose": 400, "headed": 600, "memo": 1200},
    # How far back the trend block looks, and the gap windows that make a pair
    # of snapshots a 4-week or 12-week base-rate observation.
    "trend_weeks": 16,
    "base_rate_gap_days": {"4w": [21, 35], "12w": [70, 98]},
    # The words headed_text may use for each direction; the validator checks
    # that the word matching the quoted horizon is present.
    "direction_words": {
        "up": ["up", "higher", "rise", "rising"],
        "flat": ["flat", "unchanged", "steady"],
        "down": ["down", "lower", "fall", "falling"],
    },
}

OUTLOOK_PROMPT = prompt_files.load("outlook")


def outlook_prompt_for(as_of: Any, noise_floor: Any) -> str:
    """The outlook system prompt with the date and the measured noise floor in it.

    Plain `.replace`, as `prompt_for` does, so braces in the text are safe.
    `noise_floor` is a short phrase written by the caller ("2 points on
    score_12m" or "not yet measured"), never a bare number the model has to
    interpret.
    """
    text = OUTLOOK_PROMPT.replace("{as_of}", str(as_of))
    return text.replace("{noise_floor}", str(noise_floor))


_SCORE = {"type": "integer", "minimum": 0, "maximum": 100}
_PROB = {"type": "number", "minimum": 0, "maximum": 1}

_HORIZON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "direction": {"type": "string", "enum": list(OUTLOOK_DIRECTIONS)},
        "score_low": _SCORE,
        "score_high": _SCORE,
        "p_band": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"low": _PROB, "elevated": _PROB, "high": _PROB},
            "required": ["low", "elevated", "high"],
        },
    },
    "required": ["direction", "score_low", "score_high", "p_band"],
}

_DRIVER_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "question": {"type": "string", "enum": list(QUESTION_IDS)},
        "ledger": {"type": "string", "enum": list(LEDGER_FIELDS)},
        "direction": {"type": "string", "enum": list(OUTLOOK_DIRECTIONS)},
        "why": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["question", "ledger", "direction", "why", "evidence"],
}

_NEW_WATCH_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "kind": {"type": "string", "enum": list(WATCH_PROPOSED_KINDS)},
        "title": {"type": "string"},
        "due_date": {"type": ["string", "null"]},
        "question": {"type": "string", "enum": list(QUESTION_IDS)},
        "direction": {"type": "string", "enum": list(WATCH_DIRECTIONS)},
        "evidence": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["kind", "title", "due_date", "question", "direction", "evidence"],
}

#: What `watch_resolutions[].item_id` is allowed to be when no item is open.
NO_OPEN_ITEMS = "<none>"


def build_outlook_schema(open_item_ids: Sequence[str] = ()) -> Dict[str, Any]:
    """The strict output grammar of the outlook, with the open watch items in it.

    Property order is generation order, chosen so evidence comes before
    conclusions: drivers, then ledger directions, then the horizons, then the
    uncertainties and confidence, then the prose with headed_text last, then
    the watch-list verdicts and proposals. The open item ids are an enum so a
    verdict cannot name an item that was not in front of the model.
    """
    ids = list(dict.fromkeys(i for i in open_item_ids if i)) or [NO_OPEN_ITEMS]
    resolution = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "item_id": {"type": "string", "enum": ids},
            "outcome": {"type": "string", "enum": list(WATCH_OUTCOMES)},
            "evidence": {"type": "array", "items": {"type": "string"}},
            "note": {"type": "string"},
        },
        "required": ["item_id", "outcome", "evidence", "note"],
    }
    properties: Dict[str, Any] = {
        "drivers": {"type": "array", "items": _DRIVER_SCHEMA},
        "ledger_direction": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                led: {"type": "string", "enum": list(OUTLOOK_DIRECTIONS)} for led in LEDGER_FIELDS
            },
            "required": list(LEDGER_FIELDS),
        },
        "horizon_4w": _HORIZON_SCHEMA,
        "horizon_12w": _HORIZON_SCHEMA,
        "key_uncertainties": {"type": "array", "items": {"type": "string"}},
        "confidence": _PROB,
        "base_case": {"type": "string"},
        "upside_risk": {"type": "string"},
        "downside_risk": {"type": "string"},
        "changes_since_last": {"type": "string"},
        "headed_text": {"type": "string"},
        "watch_resolutions": {"type": "array", "items": resolution},
        "new_watch": {"type": "array", "items": _NEW_WATCH_SCHEMA},
    }
    return {
        "name": "country_outlook_v1",
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": properties,
            "required": list(properties),
        },
        "strict": True,
    }


#: The schema's shape with a placeholder item id, for the version.
OUTLOOK_SCHEMA_TEMPLATE: Dict = build_outlook_schema(["<item-id>"])
OUTLOOK_SCHEMA_VERSION = content_hash(json.dumps(OUTLOOK_SCHEMA_TEMPLATE, sort_keys=True))

#: Prompt text, schema shape and arithmetic together, like PROMPT_VERSION. The
#: calibration memo is deliberately outside it: the memo changes weekly by
#: design and is stamped on the row as `lessons_version` instead.
OUTLOOK_PROMPT_VERSION = content_hash(
    OUTLOOK_PROMPT + "\n" + OUTLOOK_SCHEMA_VERSION + "\n" + json.dumps(OUTLOOK_SCORING, sort_keys=True)
)


# ---------------------------------------------------------------------------
# The identifiability probe: which country is this masked payload about?
# ---------------------------------------------------------------------------
# First written for step 5e (backend/llm/step5e.py), reused by the outlook on
# its own payloads. One definition, so the two measurements ask the same
# question.

PROBE_PROMPT = prompt_files.load("probe")
PROBE_SCHEMA: Dict[str, Any] = {
    "name": "country_probe",
    "schema": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "enough_to_tell": {"type": "boolean"},
            "guesses": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "properties": {"country": {"type": "string"}, "probability": {"type": "number"},
                               "reason": {"type": "string"}},
                "required": ["country", "probability", "reason"]}},
        },
        "required": ["enough_to_tell", "guesses"],
    },
    "strict": True,
}
