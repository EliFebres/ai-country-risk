"""The scorer's instrument: the sixteen questions, the checklist prompt, the output
schema, the arithmetic constants (`SCORING`) and the versions that stamp them.
Every scoring call in the weekly run reads its prompt and schema from here.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from backend.util import indicators as _indicators, vintage as _vintage
from backend.util.hashing import content_hash
from backend.llm import prompt_files

# --- The checklist prompt, the schema and the arithmetic ---
# The model is never asked for a number: a model asked for one 0-100 rating picks
# from a short menu of band edges (docs/scorer-measurement.md). It answers sixteen
# narrow questions, each a level 0-4 with its evidence, and code does the rest:
# `data_score` ranks the economic data, `combine` turns levels into scores.
# The prompt text, the schema's shape and `SCORING` are one instrument, and
# `PROMPT_VERSION` covers all three.

#: The sixteen questions: (id, ledger, text). The text is what the model reads
#: under its ledger heading. `edge` is observed and never enters the composite
#: (`SCORING["composite_weights"]["edge"] == 0`).
QUESTIONS: tuple[tuple[str, str, str], ...] = (
    ("F1", "friction", "Taxes and fiscal policy. 0 stable and predictable; 1 routine changes, debated normally; 2 abrupt or significant new taxes or cuts, a budget fight with consequences; 3 retroactive or confiscatory measures, a fiscal crisis response; 4 expropriation or a collapse of fiscal policy."),
    ("F2", "friction", "Inflation and prices. 0 near target; 1 moderately above target or easing; 2 persistently high, or price controls introduced; 3 double-digit and rising; 4 very high inflation or hyperinflation, with shortages."),
    ("F3", "friction", "Currency and capital. 0 stable, freely convertible; 1 ordinary volatility; 2 sharp depreciation or intervention; 3 capital controls, FX shortages or multiple exchange rates; 4 currency collapse or a freeze on moving money out."),
    ("F4", "friction", "Regulation, permits and courts for business. 0 predictable; 1 routine new rules; 2 burdensome or unpredictable changes, arbitrary enforcement against firms; 3 targeted seizures, forced sales or abuse of regulators; 4 rule by decree over property and contracts."),
    ("F5", "friction", "Corruption. 0 none reported, or institutions acting on it normally; 1 isolated cases prosecuted; 2 a scandal reaching senior officials; 3 corruption at the centre of government, or anti-corruption bodies disabled; 4 state capture."),
    ("F6", "friction", "Sovereign debt and financing. 0 no stress; 1 rising costs, debated; 2 downgrade, a failed or costly auction, an IMF discussion; 3 an IMF programme under strain, arrears, a restructuring announced; 4 default."),
    ("O1", "order", "Government stability. 0 stable; 1 ordinary coalition friction; 2 a government crisis, a confidence vote, key resignations; 3 collapse of government, or a disputed succession; 4 no functioning government, or a coup."),
    ("O2", "order", "Elections and transfer of power. 0 routine or none scheduled; 1 contested but orderly; 2 serious irregularities alleged, opposition excluded, results disputed; 3 an election postponed or annulled, violence around it; 4 power seized or held unconstitutionally."),
    ("O3", "order", "Rule of law and checks on power. 0 courts independent, executive constrained; 1 routine disputes between branches; 2 pressure on courts, emergency powers debated; 3 the executive defying courts, emergency rule in force; 4 constitutional order suspended."),
    ("O4", "order", "Protest and civil unrest. 0 none beyond routine; 1 peaceful protests; 2 large or sustained protests, arrests; 3 violent unrest, lethal force used; 4 insurrection or unrest halting normal life."),
    ("O5", "order", "Armed conflict and external threat. 0 none; 1 diplomatic tension; 2 military threats, incidents or strikes near the territory (a strike or attack is near, never on, the territory if it landed in a neighbouring country or in international waters, was intercepted in the country's airspace, is described as near, close to, off the coast of or across the border from the country, or the article does not say where it landed); 3 a strike or attack on the territory (only if the article says it landed, hit or occurred inside the country's land borders or territorial waters), or active mobilisation; 4 war on the territory."),
    ("O6", "order", "Political violence and terrorism. 0 none; 1 isolated incidents; 2 attacks on officials, candidates or journalists; 3 a campaign of attacks; 4 violence that governs politics."),
    ("I1", "information", "Press freedom. 0 free; 1 isolated pressure; 2 journalists detained or outlets closed; 3 a systematic crackdown; 4 no independent press."),
    ("I2", "information", "Official statistics and audit. 0 credible; 1 routine revisions and disputes; 2 data delayed, withheld or credibly questioned, or audit bodies obstructed; 3 official figures manipulated; 4 no credible official data."),
    ("I3", "information", "Transparency and information access. 0 open; 1 minor restrictions; 2 internet or platform restrictions, secrecy laws; 3 shutdowns, broad censorship; 4 information blackout."),
    ("E1", "edge", "Business formation and investment. 0 strong and rising; 1 normal; 2 weakening, notable exits; 3 capital and firms leaving; 4 collapse of private investment."),
)

QUESTION_IDS: tuple[str, ...] = tuple(q[0] for q in QUESTIONS)
LEDGER_OF_QUESTION: dict[str, str] = {q[0]: q[1] for q in QUESTIONS}
QUESTIONS_BY_LEDGER: dict[str, tuple[str, ...]] = {
    ledger: tuple(q[0] for q in QUESTIONS if q[1] == ledger)
    for ledger in ("friction", "order", "information", "edge")
}
QUESTION_TEXT: dict[str, str] = {q[0]: q[2] for q in QUESTIONS}

EVENT_DIRECTIONS: tuple[str, ...] = ("up", "down", "unclear")

#: The checklist prompt. `{country}` and `{as_of}` are filled by plain replacement
#: at call time (not `.format`, so braces elsewhere are safe).
CHECKLIST_PROMPT = prompt_files.load("scorer_checklist")

# --- The two readings beside the questions: conflict and investability ---
# Neither is a question, so `QUESTIONS_VERSION` and the carry-forward of the sixteen
# levels are untouched by them. Conflict adds points to `score_12m` by its size and by
# where it is fought (`SCORING["conflict_points"]`); investability is a badge beside the
# score and never moves it. Both are read from the week's articles like a level,
# with evidence and a copied quote.
ADDONS: tuple[str, ...] = ("conflict", "investability")

#: Conflict's size, 0 (none) to `CONFLICT_SCALE_MAX` (major), and where it is fought.
CONFLICT_SCALE_MAX = 3
CONFLICT_SCALE_NAMES: tuple[str, ...] = ("none", "minor", "medium", "major")
CONFLICT_THEATRES: tuple[str, ...] = ("abroad", "home")
#: What the scorer reports about a conflict; `conflict_scale` turns these into its size.
CONFLICT_FACTS: tuple[str, ...] = ("party", "deaths", "attacks", "outage_days", "outage_reach", "war")
#: How much an outage covered, narrowest first.
CONFLICT_OUTAGE_REACHES: tuple[str, ...] = ("site", "region", "nation")

#: Investability, least to most closed. Only `INVESTABILITY_BADGE_STATUS` shows the badge.
INVESTABILITY_STATUSES: tuple[str, ...] = ("open", "restricted", "barred")
INVESTABILITY_BADGE_STATUS = "barred"
INVESTABILITY_BADGE_LABEL = "UNINVESTABLE"

#: The field of each reading that holds its value; null there means "the articles say nothing".
ADDON_VALUE_FIELD: dict[str, str] = {"conflict": "scale", "investability": "status"}

_ADDON_START = "CONFLICT AND INVESTABILITY"
_ADDON_END = "\n\nSCHEDULED EVENTS"
if _ADDON_START not in CHECKLIST_PROMPT or _ADDON_END not in CHECKLIST_PROMPT:
    raise RuntimeError("the conflict and investability section is not in the scorer_checklist prompt "
                       f"(it starts {_ADDON_START!r} and ends before {_ADDON_END.strip()!r})")
#: The section's own text, for `ADDON_VERSION` and for the instrument that predates it.
ADDON_PROMPT_BLOCK = CHECKLIST_PROMPT[CHECKLIST_PROMPT.index(_ADDON_START):CHECKLIST_PROMPT.index(_ADDON_END)]


#: What the scorer is told the country is when its input is masked. The questions
#: never name the country, so the label is the only place the name would appear.
MASKED_COUNTRY_LABEL = "the country"


def _fill_prompt(prompt: str, country_name: str, as_of: Any) -> str:
    """Return `prompt` with `{country}` and `{as_of}` replaced."""
    as_of_text = as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of or "")
    return prompt.replace("{country}", country_name).replace("{as_of}", as_of_text)


def prompt_for(country_name: str, as_of: Any = None) -> str:
    """Return the production checklist prompt with the country and the run date filled in.

    The prompt tells the model what "today" is because the articles carry their own dates.

    Args:
        country_name: The real name for a named run, `MASKED_COUNTRY_LABEL` for a masked one.
        as_of: The run date, as a date or an ISO string; None leaves the date empty.

    Returns:
        The prompt text the model reads.
    """
    return _fill_prompt(CHECKLIST_PROMPT, country_name, as_of)


# --- The arithmetic constants ---
# All of them are inside PROMPT_VERSION, so a changed weight is a changed
# instrument and the stamped rows say so.
SCORING: dict = {
    # A question's level runs 0..level_max. Each question is an item worth
    # news_scale × level when answered with valid evidence (or carried
    # forward), and the ledger's data score when null: silence means "what
    # the data says", never "no stress" and never "ignored". The news score
    # for a ledger is the mean of its items, so 0..100, and one answered
    # question moves its ledger by 1/n of the gap rather than setting it.
    "level_max": 4,
    "news_scale": 25,
    "null_item": "data_score",
    # ledger_score = data × ledger_weights.data + news × ledger_weights.news,
    # or data alone when every news level is null, or news alone when no
    # indicator resolved.
    "ledger_weights": {"data": 0.5, "news": 0.5},
    # score_12m = round(Σ composite_weights[ledger] × ledger_score). Edge is
    # observed and never enters the composite. Weights are renormalised over
    # the ledgers that have a score when one is null.
    "composite_weights": {"friction": 0.4, "order": 0.4, "information": 0.2, "edge": 0.0},
    # score_3m = score_12m + clamp(Σ ±event_step per scheduled event,
    # −event_cap, +event_cap); "unclear" counts 0; no events → equal.
    "event_step": 3,
    "event_cap": 9,
    # A scheduled event counts only when its date is inside this window after
    # the run date.
    "event_horizon_days": 90,
    # Null carry-forward in production: a null question takes the most recent
    # original level from the last carry_forward_runs snapshots, none older
    # than carry_forward_max_days.
    "carry_forward_runs": 8,
    "carry_forward_max_days": 70,
    # score_12m = clamp(composite + conflict_points[theatre][scale], 0, 100). A conflict
    # abroad costs less than one at home, and nothing is added at scale 0 or null.
    # The keys are strings because the constants are stored as JSON.
    "conflict_points": {
        "abroad": {"1": 5, "2": 10, "3": 15},
        "home": {"1": 10, "2": 20, "3": 30},
    },
    # A conflict's size is not the scorer's judgement: the scorer reports facts for the
    # last 30 days and `conflict_scale` applies these cutoffs. A size is reached when any
    # one of its tests is met. Deaths follow the convention of conflict datasets: 25 a
    # year makes a conflict and 1,000 a year a war, which is 83 in 30 days.
    "conflict_cutoffs": {
        "minor": {"deaths": 1, "outage_days": 3},
        "medium": {"deaths": 25, "attacks": 3, "wide_outage_days": 7},
        "major": {"deaths": 83, "national_outage_days": 14},
    },
}

#: How many scorer calls production makes per country before looking at the
#: votes. 3 unanimous calls are merged as the per-question median of three
#: (`combine.merge_answers`); a split vote gets more calls, not the lower level:
#: VOTE_CALLS in all, merged by plurality (`combine.vote_merge`), and one more
#: call per remaining tie up to VOTE_MAX_CALLS. A question is non-null once
#: VOTE_MIN_ANSWERED calls answered it. None of these is inside PROMPT_VERSION:
#: they change how many times the instrument is read, not what the instrument is.
CALLS_PER_COUNTRY = 3
VOTE_CALLS = 5
VOTE_MAX_CALLS = 7

#: The weekly run's spend cap, in USD. Checked before each country's paid work and
#: before the canary and the alert ranking; a run that reaches it scores no further
#: country and closes its ledger row as `budget_exhausted`. About five weeks' spend:
#: a guard against a runaway, not a budget.
WEEKLY_CAP_USD = 10.0
VOTE_MIN_ANSWERED = 3


# Nullable fields use type unions rather than a bare type plus a convention.
# The grammar is part of the instrument: strict schema enforcement masks every
# token that would make the output invalid, which removes most of the near-ties
# that make a temperature-0 call vary between runs.
_LEVEL = {"type": ["integer", "null"], "minimum": 0, "maximum": SCORING["level_max"]}

CONDITION_FLAGS = (
    "sovereign_stress",
    "capital_controls",
    "armed_conflict_on_territory",
    "election_or_transition_underway",
    "press_freedom_deteriorating",
    "official_data_in_doubt",
)

LEDGER_FIELDS = ("friction", "order", "information", "edge")

#: One question's answer. The id is the key the entry sits under. Evidence is a
#: list of free strings; the validator keeps only the article ids that were sent
#: and counts the rest. The order is the instrument: structured outputs generate
#: in schema order, so the model writes its evidence and the quote before it
#: commits to a level. The quote is checked by code against the cited articles' text.
QUESTION_ANSWER_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "evidence": {"type": "array", "items": {"type": "string"}},
        "quote": {"type": "string"},
        "note": {"type": "string"},
        "level": _LEVEL,
    },
    "required": ["evidence", "quote", "note", "level"],
}

#: The event date is told its format and the schema refuses any other: the
#: validator reads ISO only, and a parser that accepts several formats accepts
#: ambiguous dates such as 03/04/2027.
EVENT_DATE_SENTENCE = "Write the date as YYYY-MM-DD."
EVENT_DATE_CONSTRAINT: dict = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}

SCHEDULED_EVENT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "article_id": {"type": "string"},
        "date": EVENT_DATE_CONSTRAINT,
        "event": {"type": "string"},
        "question": {"type": "string", "enum": list(QUESTION_IDS)},
        "direction": {"type": "string", "enum": list(EVENT_DIRECTIONS)},
    },
    "required": ["article_id", "date", "event", "question", "direction"],
}


#: The conflict reading. Evidence, quote and note come first for the same reason as in a
#: question: the model writes what it read before it commits to a size.
CONFLICT_ANSWER_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "evidence": {"type": "array", "items": {"type": "string"}},
        "quote": {"type": "string"},
        "note": {"type": "string"},
        "party": {"type": ["boolean", "null"]},
        "deaths": {"type": "integer", "minimum": 0},
        "attacks": {"type": "integer", "minimum": 0},
        "outage_days": {"type": "integer", "minimum": 0},
        "outage_reach": {"type": ["string", "null"], "enum": [*CONFLICT_OUTAGE_REACHES, None]},
        "war": {"type": "boolean"},
        "theatre": {"type": ["string", "null"], "enum": [*CONFLICT_THEATRES, None]},
    },
    "required": ["evidence", "quote", "note", *CONFLICT_FACTS, "theatre"],
}

INVESTABILITY_ANSWER_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "evidence": {"type": "array", "items": {"type": "string"}},
        "quote": {"type": "string"},
        "note": {"type": "string"},
        "status": {"type": ["string", "null"], "enum": [*INVESTABILITY_STATUSES, None]},
    },
    "required": ["evidence", "quote", "note", "status"],
}

ADDON_SCHEMAS: dict[str, dict] = {"conflict": CONFLICT_ANSWER_SCHEMA, "investability": INVESTABILITY_ANSWER_SCHEMA}

#: The two readings alone, for their carry-forward: a reading carried from a previous
#: week must have been made under the same wording and the same fields.
ADDON_VERSION = content_hash(ADDON_PROMPT_BLOCK + "\n" + json.dumps(ADDON_SCHEMAS, sort_keys=True))


def conflict_scale(facts: dict[str, Any]) -> int | None:
    """Return a conflict's size from the facts the scorer reported, by `SCORING["conflict_cutoffs"]`.

    Args:
        facts: `party` (True, False or None), `deaths`, `attacks`, `outage_days`,
            `outage_reach` and `war`, as validated.

    Returns:
        None when the articles say nothing of a conflict, or the country is a party to one
        but nothing reported reaches the minor cutoff (so a reading from an earlier week
        may be carried); 0 when the country is not a party; otherwise 1 minor, 2 medium or
        3 major, the largest size with a test that is met.
    """
    party = facts.get("party")
    if party is None:
        return None
    if party is False:
        return 0
    cut = SCORING["conflict_cutoffs"]
    deaths, attacks, days = facts.get("deaths") or 0, facts.get("attacks") or 0, facts.get("outage_days") or 0
    reach = facts.get("outage_reach")
    wide = days if reach in ("region", "nation") else 0
    national = days if reach == "nation" else 0
    if facts.get("war") or deaths >= cut["major"]["deaths"] or national >= cut["major"]["national_outage_days"]:
        return 3
    if (deaths >= cut["medium"]["deaths"] or attacks >= cut["medium"]["attacks"]
            or wide >= cut["medium"]["wide_outage_days"]):
        return 2
    if deaths >= cut["minor"]["deaths"] or days >= cut["minor"]["outage_days"]:
        return 1
    return None


def conflict_points(scale: Any, theatre: Any) -> int:
    """Return the points a conflict of this size and theatre adds to `score_12m`.

    Args:
        scale: The conflict's size, 0 to `CONFLICT_SCALE_MAX`, or None.
        theatre: One of `CONFLICT_THEATRES`, or None.

    Returns:
        The points; 0 when there is no conflict, no reading, or no entry in `SCORING["conflict_points"]`.
    """
    if not scale or theatre not in CONFLICT_THEATRES:
        return 0
    return int(SCORING["conflict_points"][theatre].get(str(int(scale)), 0))


def build_checklist_schema(article_ids: Sequence[str] = (), *,
                           event_schema: dict = SCHEDULED_EVENT_SCHEMA,
                           addons: bool = True) -> dict:
    """Return the scorer's structured-output schema for one call.

    Every question is a required key. Article ids are not in the grammar, so the
    schema has one shape for every call and a wrong citation is counted, not masked.

    Args:
        article_ids: The ids sent; unused, since evidence is free text the validator checks.
        event_schema: The scheduled-event schema; production's unless an instrument supplies its own.
        addons: Include the conflict and investability readings; False for an instrument that predates them.

    Returns:
        The `{"name", "schema", "strict"}` dict the client sends as the response format.
    """
    addon_keys = list(ADDONS) if addons else []
    return {
        "name": "country_risk_checklist_v1",
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                **{qid: QUESTION_ANSWER_SCHEMA for qid in QUESTION_IDS},
                **{name: ADDON_SCHEMAS[name] for name in addon_keys},
                "scheduled_events": {"type": "array", "items": event_schema},
                "bullet_summary": {"type": "string", "maxLength": 900},
                "condition_flags": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {name: {"type": "boolean"} for name in CONDITION_FLAGS},
                    "required": list(CONDITION_FLAGS),
                },
            },
            "required": [
                *QUESTION_IDS,
                *addon_keys,
                "scheduled_events",
                "bullet_summary",
                "condition_flags",
            ],
        },
        "strict": True,
    }


#: The production schema itself (it does not depend on the article ids); the
#: version and the tests read it.
SCHEMA_TEMPLATE: dict = build_checklist_schema(["<article-id>"])
SCHEMA_VERSION = content_hash(json.dumps(SCHEMA_TEMPLATE, sort_keys=True))

#: The questions alone, for carry-forward: a level carried from a previous week
#: must have been answered to the same question.
QUESTIONS_VERSION = content_hash(json.dumps(QUESTIONS))

#: The stamped `prompt_version` covers the prompt text, the schema shape and the
#: arithmetic constants together. Each of them moves the score, and a stamp that
#: saw only the wording would let a weight change pass as the same instrument.
PROMPT_VERSION = content_hash(
    CHECKLIST_PROMPT + "\n" + SCHEMA_VERSION + "\n" + json.dumps(SCORING, sort_keys=True)
)

#: The stamped `data_version` covers what the data half scores, as data: each registry entry's scoring
#: fields (ledger, source, scale, scored flag, age limit), the inflation source rule and its lag. A
#: changed scale end or data source is a new `data_version`, not a new `prompt_version`.
def data_version_of(registry: dict[str, dict[str, Any]], rule: dict[str, Any], lag_days: dict[str, int]) -> str:
    """Return the `data_version` of a registry, an inflation source rule and the publication lags.

    Args:
        registry: The indicator registry; only `indicators.DATA_VERSION_FIELDS` of each entry count.
        rule: The inflation source rule.
        lag_days: `vintage.LAG_DAYS`; only the rule's own lag counts.

    Returns:
        The hash.
    """
    return content_hash(json.dumps({
        "registry": {code: {k: spec.get(k) for k in _indicators.DATA_VERSION_FIELDS}
                     for code, spec in registry.items()},
        "inflation_source": rule,
        "inflation_lag_days": lag_days[rule["lag_source"]],
    }, sort_keys=True))


DATA_VERSION = data_version_of(_indicators.INDICATOR_REGISTRY, _indicators.INFLATION_SOURCE_RULE, _vintage.LAG_DAYS)


# --- Instruments: production, and the ones kept beside it ---
# The weekly run scores on PRODUCTION. The others serve the measurement harness,
# so a candidate (or an old week's prompt) can be measured on the frozen payloads
# while production keeps writing comparable rows. Promoting one is a change to
# PRODUCTION, a new `prompt_version`, and a dated entry in docs/series-integrity.md.


@dataclass(frozen=True)
class Instrument:
    """One scorer contract: the prompt text and the event schema it answers in.

    `prompt_version` hashes the prompt text, schema shape and `SCORING`, so
    PRODUCTION's equals PROMPT_VERSION.

    Args:
        name: The instrument's name, as the measurement harness selects it.
        prompt: The checklist prompt text, with `{country}` and `{as_of}` placeholders.
        event_schema: The JSON schema of one scheduled event.
        addons: Whether the instrument asks for the conflict and investability readings.

    Raises:
        TypeError: If `name` or `prompt` is not a string or `event_schema` not a dict.
    """

    name: str
    prompt: str
    event_schema: dict
    addons: bool = True

    def __post_init__(self) -> None:
        """Check the field types."""
        if not isinstance(self.name, str) or not isinstance(self.prompt, str):
            raise TypeError(f"Instrument name and prompt must be strings, got "
                            f"{type(self.name).__name__} and {type(self.prompt).__name__}")
        if not isinstance(self.event_schema, dict):
            raise TypeError(f"Instrument event_schema must be a dict, got {type(self.event_schema).__name__}")

    def schema(self, article_ids: Sequence[str] = ()) -> dict:
        """Return this instrument's output schema (see `build_checklist_schema`).

        Args:
            article_ids: The ids sent; not part of the schema.

        Returns:
            The structured-output schema dict.
        """
        return build_checklist_schema(article_ids, event_schema=self.event_schema, addons=self.addons)

    def prompt_for(self, country_name: str, as_of: Any = None) -> str:
        """Return this instrument's prompt with the country and the run date filled in.

        Args:
            country_name: The real name, or `MASKED_COUNTRY_LABEL` for a masked run.
            as_of: The run date, as a date or an ISO string; None leaves the date empty.

        Returns:
            The prompt text the model reads.
        """
        return _fill_prompt(self.prompt, country_name, as_of)

    @property
    def schema_version(self) -> str:
        """The hash of this instrument's schema, keys sorted."""
        return content_hash(json.dumps(self.schema(["<article-id>"]), sort_keys=True))

    @property
    def prompt_version(self) -> str:
        """The hash of the prompt text, the schema version and `SCORING` together."""
        return content_hash(self.prompt + "\n" + self.schema_version + "\n" + json.dumps(SCORING, sort_keys=True))


PRODUCTION = Instrument("production", CHECKLIST_PROMPT, SCHEDULED_EVENT_SCHEMA)
assert PRODUCTION.prompt_version == PROMPT_VERSION

#: Production from 2026-11-06 to 2026-11-27 (prompt_version 77c78687…): the event
#: date had no format and the schema took any string. Kept so the weeks stored
#: under it can be re-measured on the prompt they ran under, which had no conflict and
#: investability section either.
#: The summary's instruction came with the conflict cutoffs (2026-12-07); the earlier prompts ended before it.
_SUMMARY_START = "\n\nSUMMARY\n"
if _SUMMARY_START not in CHECKLIST_PROMPT:
    raise RuntimeError("the SUMMARY section is not in the scorer_checklist prompt, so the previous instrument cannot be built")
_PROMPT_BEFORE_SUMMARY = CHECKLIST_PROMPT[:CHECKLIST_PROMPT.index(_SUMMARY_START)]
_PROMPT_WITHOUT_ADDONS = _PROMPT_BEFORE_SUMMARY.replace(ADDON_PROMPT_BLOCK + "\n\n", "", 1)
if _PROMPT_WITHOUT_ADDONS == _PROMPT_BEFORE_SUMMARY:
    raise RuntimeError("the conflict and investability section could not be removed from the "
                       "scorer_checklist prompt, so the previous instrument cannot be built")
CHECKLIST_PROMPT_PREVIOUS = _PROMPT_WITHOUT_ADDONS.replace(EVENT_DATE_SENTENCE + " ", "", 1)
if CHECKLIST_PROMPT_PREVIOUS == _PROMPT_WITHOUT_ADDONS:
    raise RuntimeError(f"the anchor sentence moved: {EVENT_DATE_SENTENCE!r} followed by a space "
                       "is not in the scorer_checklist prompt, so the previous instrument cannot be built")
SCHEDULED_EVENT_SCHEMA_PREVIOUS: dict = {
    **SCHEDULED_EVENT_SCHEMA,
    "properties": {**SCHEDULED_EVENT_SCHEMA["properties"], "date": {"type": "string"}},
}
PREVIOUS = Instrument("production-2026-11-06", CHECKLIST_PROMPT_PREVIOUS, SCHEDULED_EVENT_SCHEMA_PREVIOUS,
                      addons=False)
#: `candidate` names production too, so measurements that selected it still resolve.
INSTRUMENTS: dict[str, Instrument] = {"production": PRODUCTION, "candidate": PRODUCTION,
                                      "previous": PREVIOUS}
