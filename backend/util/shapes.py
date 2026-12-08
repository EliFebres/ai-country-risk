"""The dict shapes that cross folders, defined once as `TypedDict`s (plain dicts at runtime), keys in builder order.

`NotRequired` marks a key written on some paths only, `Any` a block that is open by design; `test_shapes.py` holds
each shape against the live wiring run and stored fixtures. Imports only `typing` and `datetime`. Builders:

    news_fetching/retrieval.fetch_candidates  -> CandidatePool (items: list[Article], report: PoolReport)
    news_fetching/gather.gather_candidates    -> Gathered  (econ, candidates, pool_report, labels, stories)
    llm/stories.dedupe_stories                -> StoryCheck
    llm/selection.select                      -> GateResult (selected/ranked/eligible: list[Article])
    llm/settle.settle_selection               -> Settled; assemble reads it
    llm/scorer_payload.build_economics_block  -> Economics
    data_fetching/panels.series_rows          -> list[IndicatorSeriesRow] (also imf_series_rows);
                                              store.upsert_indicator_series reads them
    data_fetching/fmp_calendar_fetch.fetch_economic_calendar -> list[CalendarEvent] (pipeline adds the
                                              ranker's keys); feeds.upsert_economic_events reads them
    llm/census.build_census                   -> Census  (pipeline adds keys to Census["versions"])
    llm/scorer_payload.build_scoring_payload  -> ScorerPayload
    llm/assemble.assemble_country             -> AssembledCountry
    llm/scorer.score_country                  -> ScorerCall  (its "answer" is a ModelAnswer)
    llm/combine.merge_answers / vote_merge    -> ModelAnswer (with "merge")
    llm/combine.combine                       -> ScoringResult
    util/pipeline._write_snapshot             builds SnapshotRow and its Manifest inline (a literal in the
                                              call); store.upsert_snapshot reads it
    llm/outlook/run._build_row                -> OutlookRow; store.write_outlook reads it
    llm/watch._row                            -> WatchItem | None; store.upsert_watch_items reads a list of them

Not typed, on purpose: `store.write_ledger` (keyword arguments only), the model's raw answer before
validation (`llm/instrument.py`'s schema is its contract), the gate's verdict per article, digests;
and dicts that stay in one folder or change keys by path (the outlook's validated answer, the noise
floor, `reconstruct.rebuild_payload`'s result).
"""

from __future__ import annotations

import datetime as dt
from typing import Any, NotRequired, TypedDict

__all__ = [
    "Article", "PoolReport", "CandidatePool", "StoryCheck", "Rejection", "SameStory", "GateLabel",
    "GateCounts", "GateResult", "Gathered", "Settled",
    "HistoryPoint", "EconomicsIndicator", "EconomicsLedger", "DroppedIndicator", "Resolution", "Economics",
    "IndicatorSeriesRow", "CalendarEvent",
    "CoverageComponents", "CensusArticles", "Census",
    "PayloadCountry", "ArticleCoverage", "PayloadDigest", "PayloadArticle", "PayloadFullText", "ScorerPayload",
    "AssembledCountry",
    "QuestionAnswer", "ScheduledEvent", "MergeRecord", "ModelAnswer", "Violation", "ScorerCall",
    "ScoredQuestion", "EventsBlock", "CarryRecord", "CarryLogEntry", "ArticleWeight", "ScoringResult",
    "TopArticle", "ManifestArticle", "ManifestSameStory", "ManifestIndicator", "Manifest", "SnapshotRow",
    "OutlookHorizon", "OutlookRow", "WatchItem",
]


# =============================================================================
# News: one candidate, from retrieval to the payload
# =============================================================================

class Article(TypedDict, total=False):
    """One candidate article. Built by `fetch_links.gnews_rss` (the first seven
    keys) and grown in place as it moves: retrieval adds `themes`, the gate
    `relevance`, settle the body, digest and masking fields, the payload `id`.
    Read by gather, gate, stories, selection, settle, assemble, census,
    scorer_payload and pipeline. Every key is optional because which ones
    exist depends on how far the article got."""
    title: str
    link: str
    publisher_link: str
    published: str | None               # ISO with Z, or None when the feed had no date
    source: str
    snippet: str
    snippet_html: str
    text: str
    word_count: int
    page_published_at: str | None
    summary: str
    summary_word_count: int
    stale_republication: bool
    themes: list[str]
    relevance: dict[str, Any]           # the gate's verdict: model fields plus label, ledgers, input_mode
    _resolved: bool
    wall_override: bool
    body_quality_digest: str
    body_quality: str
    digest: dict[str, Any] | None       # the digest model's answer, as decoded
    body_status: str
    body_clipped: bool
    body_chars_original: int
    masked_digest: dict[str, Any] | None
    masked_title: str
    masked_text: str
    content: str
    id: str
    image: str


class PoolReport(TypedDict):
    """The per-country pool report. Built by `retrieval.fetch_candidates`; the
    keys from `digests` on are added by `assemble._fill_pool_report` after
    selection. Read by `retrieval.format_pool_report`, census and the payload."""
    country_iso2: str
    query_name: str
    query_name_overridden: bool
    per_theme: dict[str, int]
    fetched: int
    stale_republications: int
    after_dedupe: int
    top_publishers: list[tuple[str, int]]
    errors: dict[str, str]
    digests: NotRequired[dict[str, int]]
    body_status: NotRequired[dict[str, int]]
    gate: NotRequired[GateCounts]
    per_ledger: NotRequired[dict[str, int]]
    rejected: NotRequired[list[Rejection]]
    duplicate_slots: NotRequired[int]
    same_story: NotRequired[dict[str, Any]]     # method, problem and the story counts spread in
    selection: NotRequired[dict[str, Any]]      # settle's own tallies, which grow with each selection fix
    mask: NotRequired[dict[str, Any]]           # the masking census, likewise


class CandidatePool(TypedDict):
    """What `retrieval.fetch_candidates` returns; `gather.fetch_candidate_pool` splits it."""
    items: list[Article]
    report: PoolReport


class StoryCheck(TypedDict):
    """One story, one article. Built by `stories.dedupe_stories` (and
    `dedupe_selected`); read by selection, settle, assemble and the manifest."""
    same_story_as: dict[str, str]       # url set aside -> url kept
    method: str
    problem: str | None
    counts: NotRequired[dict[str, int]]


class Rejection(TypedDict):
    """An article the gate turned away. Built in `selection.select`; stored in the manifest."""
    url: str | None                     # None when the article has neither a publisher link nor a feed link
    title: str | None
    publisher: str | None
    themes: list[str]
    label: str
    reason: str


#: An eligible article set aside as another outlet's telling. Built by
#: `selection.select`; the post-selection rounds in `settle` add `pass`,
#: `round` and `method`. Functional form: `pass` is a keyword.
SameStory = TypedDict("SameStory", {
    "url": str,
    "same_story_as": str,
    "pass": NotRequired[str],
    "round": NotRequired[int],
    "method": NotRequired[str],
})


class GateLabel(TypedDict):
    """What the gate said about one candidate. Built in `selection.select`; kept in the census."""
    url: str | None                     # None when the article has neither a publisher link nor a feed link
    content_sha256: str
    label: str
    reason: str
    ledgers: list[str]
    what_happened: str
    exclusion: str
    test: str
    high_impact_event: bool
    ledger: str
    input_mode: str
    themes: list[str]


class GateCounts(TypedDict):
    """The gate's tallies for one country. Built in `selection.select`; read by census and settle."""
    candidates: int
    classified: int
    eligible: int
    same_story: int
    selected: int
    budget: int
    t5_selected: int
    rejected_by_label: dict[str, int]


class GateResult(TypedDict):
    """The selection. Built by `selection.select`, refilled in place by
    `selection.refill`; read by settle, assemble, census, scorer_payload and pipeline."""
    selected: list[Article]
    ranked: list[Article]
    excluded: dict[str, str]            # url -> why it was excluded after the first cut
    t5_cap: int
    eligible: list[Article]
    rejected: list[Rejection]
    same_story: list[SameStory]
    gate_labels: list[GateLabel]
    per_theme: dict[str, int]
    per_ledger: dict[str, int]
    counts: GateCounts


class Gathered(TypedDict):
    """Everything before selection. Built by `gather.gather_candidates`; read by assemble."""
    econ: Economics
    candidates: list[Article]
    pool_report: PoolReport
    labels: dict[str, dict[str, Any]]   # relevance key -> the gate's verdict
    stories: StoryCheck


class Settled(TypedDict):
    """The final selection with its bodies, digests and masks. Built by `settle.settle_selection`; read by assemble."""
    items: list[Article]
    digests: dict[str, int]             # generated, cached, truncated_retry, failed, no_body
    selection: dict[str, Any]           # settle's tallies, as in PoolReport
    mask: dict[str, Any]                # the masking census
    post_selection_same_story: list[SameStory]


# =============================================================================
# The data half: the economics block
# =============================================================================

class HistoryPoint(TypedDict):
    """One year of an indicator's history, as the payload shows it."""
    year: int
    value: float | int | str            # "unknown" where the year has no observation


class EconomicsIndicator(TypedDict):
    """One resolved indicator. Built by `scorer_payload._resolve_one` (the last
    five keys by `describe`); read by census, data_score, panels and the manifest."""
    code: str
    label: str
    unit: str
    source: str
    value: float | int
    period: int | str | None
    as_of: str
    as_of_scheme: str
    staleness_days: int
    stale_for_its_cadence: bool
    fetched: NotRequired[str | None]    # the day the value was fetched (ISO); absent on older stored rows
    freq: NotRequired[str]              # "M" when scored on the IMF's monthly value; absent for the registry's
    annual: NotRequired[dict[str, Any]] # the annual value it replaced: value, period, as_of, as_of_scheme, source
    history: list[HistoryPoint]
    direction: str
    accelerating: bool | None
    observed: int
    missing: int


class EconomicsLedger(TypedDict):
    """One ledger's question and its resolved indicators."""
    question: str
    indicators: list[EconomicsIndicator]
    note: NotRequired[str]              # only on a ledger that resolved nothing


class DroppedIndicator(TypedDict):
    """A registry indicator that did not resolve, and why."""
    code: str
    ledger: str
    source: str
    label: str
    reason: str


class Resolution(TypedDict):
    """What resolved against what the registry promised. Built by
    `build_economics_block`; copied whole into `Census["indicators"]`."""
    expected_by_ledger: dict[str, int]
    resolved_by_ledger: dict[str, int]
    empty_ledgers: list[str]
    by_source: dict[str, dict[str, int]]
    dropped: list[DroppedIndicator]
    as_of_schemes: dict[str, int]
    series: NotRequired[list[SeriesVintage]]  # absent on older stored rows
    editions_behind: NotRequired[list[dict[str, Any]]]  # hand-built series behind the registry's edition


class SeriesVintage(TypedDict):
    """One resolved series' period and the day it was fetched, for the census."""
    code: str
    period: int | str | None
    fetched: str | None


class Economics(TypedDict):
    """Built by `scorer_payload.build_economics_block`; read by census,
    data_score, panels, assemble and pipeline (the manifest's indicator list)."""
    ledgers: dict[str, EconomicsLedger]
    resolution: Resolution


# =============================================================================
# Stored feeds: indicator observations and the economic calendar
# =============================================================================

class IndicatorSeriesRow(TypedDict):
    """One stored observation. Built by `panels.series_rows` and `panels.imf_series_rows`;
    written by `store.upsert_indicator_series`."""
    country_iso2: str
    indicator_code: str
    period: int
    as_of: str | dt.date                # the resolved vintage as text; the IMF's period as a date
    as_of_scheme: str
    value: float | int
    unit: str | None
    source: str
    ledger: str
    freq: str


class CalendarEvent(TypedDict):
    """One economic-calendar event. Built by `fmp_calendar_fetch._normalize_event` (the first nine
    keys); pipeline adds the ranker's; read by `calendar_ranker` and `feeds.upsert_economic_events`."""
    event_time: dt.datetime
    country_code: str
    country_name: str
    event: str
    importance: str                     # FMP's impact as h, m or l
    currency: str | None
    previous: float | None
    estimate: float | None
    actual: float | None
    _rank_id: NotRequired[str]          # on the events sent to the ranker
    ai_importance: NotRequired[float | None]
    ai_rationale: NotRequired[str | None]
    ai_scored_at: NotRequired[dt.datetime]


# =============================================================================
# The census
# =============================================================================

class CoverageComponents(TypedDict):
    """The evidence-coverage components and their weights."""
    components: dict[str, float]
    weights: dict[str, float]


class CensusArticles(TypedDict):
    """The census's article counts, from fetch to digest. Built by `census.build_census`."""
    fetched: int
    stale_republications: int
    after_dedupe: int
    per_theme_fetched: dict[str, int]
    passed_gate: int
    selected: int
    budget: int
    rejected_by_label: dict[str, int]
    gate_labels: list[GateLabel]
    per_theme_selected: dict[str, int]
    per_ledger_selected: dict[str, int]
    body_status: dict[str, int]
    body_quality: dict[str, int]
    digests_generated: int
    digests_cached: int
    digests_clipped: int
    digests_truncated_retry: int
    digests_failed: int
    duplicate_slots: int
    query_name: str | None
    selection: dict[str, Any]           # settle's tallies, as in PoolReport


class Census(TypedDict):
    """One country's census. Built by `census.build_census`; assemble adds to
    `mask`, pipeline to `versions` (the scorer input's hash, the calls, the
    validation). Stored as `Manifest["census"]`; read by the quality report,
    reconstruct, replay, audit and week-report."""
    country_iso2: str
    as_of: dt.date | str                # a date when built; a string once it has been through JSON
    payload_fingerprint: str
    evidence_coverage: int
    coverage_components: CoverageComponents
    indicators: Resolution
    articles: CensusArticles
    mask: dict[str, Any]                # masking tallies; grows with the masking rules
    versions: dict[str, Any]            # every version stamp, then the pipeline's additions: open by design


# =============================================================================
# The scorer's input
# =============================================================================

class PayloadCountry(TypedDict):
    """The country block of a named payload."""
    iso2: str
    name: str


class ArticleCoverage(TypedDict):
    """How much news the payload carries against its budget."""
    note: str
    selected_per_theme: dict[str, int]
    selected_per_ledger: dict[str, int]
    candidates_fetched: int
    passed_the_gate: int
    selected: int
    budget: int


class PayloadDigest(TypedDict):
    """An article's digest as the scorer reads it."""
    what_happened: str | None
    institutions: list[Any]             # as the digest model wrote them
    direction: str | None
    numbers: list[Any]


class PayloadArticle(TypedDict):
    id: str
    publisher: NotRequired[str | None]  # named payloads, and masked ones rebuilt from older stored weeks
    published: str
    title: str | None
    themes: list[str]
    ledgers: list[str]
    body_status: str
    digest: NotRequired[PayloadDigest]  # only where the article was digested


class PayloadFullText(TypedDict):
    """One article body the scorer reads in full."""
    id: str
    title: str | None
    publisher: NotRequired[str | None]
    body_status: str
    chars_read: int
    chars_original: int | None
    text: str


class ScorerPayload(TypedDict):
    """The scorer's user turn. Built by `scorer_payload.build_scoring_payload`;
    serialized by `scorer.sent_bytes` and read by `scorer.score_country`, the
    validator (`article_texts`, `title_only_ids`), the gazetteer check, replay,
    reconstruct and the benchmark. It has no economics block: the data half is
    scored in code (`Economics` is in the manifest)."""
    country: NotRequired[PayloadCountry]  # named payloads only
    as_of: str
    window: str
    structural_facts: dict[str, Any]    # the country's facts from structural_facts.py, or a note; open
    article_coverage: ArticleCoverage
    articles: list[PayloadArticle]
    full_texts: list[PayloadFullText]
    evidence_coverage_components: dict[str, Any]  # a note, then the coverage components key-sorted


class AssembledCountry(TypedDict):
    """One country ready to score. Built by `assemble.assemble_country`; read by pipeline."""
    items: list[Article]
    gate: GateResult
    stories: StoryCheck
    econ: Economics
    census: Census
    scoring_payload: ScorerPayload
    scoring_payload_named: ScorerPayload
    article_ids: list[str]
    payload_tokens: int
    candidates: list[Article]
    labels: dict[str, dict[str, Any]]
    mask: dict[str, Any]
    selection: dict[str, Any]
    post_selection_same_story: list[SameStory]


# =============================================================================
# The scorer's answer, validated, and the vote
# =============================================================================

class QuestionAnswer(TypedDict):
    """One question's validated answer. Built by `validate.validate` and the merges."""
    level: int | None
    evidence: list[str]
    quote: str
    note: str


class ConflictReading(TypedDict):
    """The conflict reading: its size, where it is fought, and the evidence. Built by
    `validate.validate` and the merges; `combine.combine` adds the carry fields and the points."""
    scale: int | None                   # 0 none .. 3 major, cut from `facts`; None when there is no reading
    facts: NotRequired[dict[str, Any] | None]  # party, deaths, attacks, outage_days, outage_reach, war
    theatre: str | None                 # "abroad" or "home"; None without a conflict
    evidence: list[str]
    quote: str
    note: str
    carried: NotRequired[bool]
    carried_from: NotRequired[str | None]
    carried_model: NotRequired[str | None]
    points: NotRequired[int]            # what it added to score_12m
    score_before: NotRequired[int]      # the composite, before the points
    name: NotRequired[str | None]       # the scale in words


class InvestabilityReading(TypedDict):
    """The investability reading. Built like `ConflictReading`; it never moves a score."""
    status: str | None                  # "open", "restricted" or "barred"; None when the articles say nothing
    evidence: list[str]
    quote: str
    note: str
    carried: NotRequired[bool]
    carried_from: NotRequired[str | None]
    carried_model: NotRequired[str | None]


class ScheduledEvent(TypedDict):
    """A dated future event the scorer cited, with the question it bears on."""
    article_id: str
    date: str
    event: str
    question: str
    direction: str


class MergeRecord(TypedDict):
    """How several calls became one answer. Built by `combine.merge_answers` /
    `vote_merge`; `run_scoring` adds `unanimous`."""
    k: int
    votes: dict[str, list[int | None]]
    addon_votes: NotRequired[dict[str, list[Any]]]   # what each call said of conflict and investability
    extended: bool
    tied: list[str]
    unanimous: NotRequired[bool]


class ModelAnswer(TypedDict):
    """The checklist answer after validation (`validate.validate(...)["answer"]`)
    or after the vote (`merge_answers`, `vote_merge`, which add `merge`). Read
    by `combine.combine`, the canary, replay and the benchmark."""
    questions: dict[str, QuestionAnswer]
    conflict: NotRequired[ConflictReading]        # absent on an answer made before the readings existed
    investability: NotRequired[InvestabilityReading]
    scheduled_events: list[ScheduledEvent]
    condition_flags: dict[str, bool]
    bullet_summary: str
    merge: NotRequired[MergeRecord]


class Violation(TypedDict):
    """One validator finding about a scorer answer."""
    field: str
    problem: str
    raw: Any                            # whatever the model sent in that field


class ScorerCall(TypedDict):
    """One scorer call. Built by `scorer.score_country`; read by
    `combine.run_scoring`, pipeline (`_vote`, the diagnostics), replay and the benchmark."""
    answer: ModelAnswer | None          # None when the call failed
    violations: list[Violation]
    counts: dict[str, int]
    raw: Any                            # the decoded model output, before validation
    meta: dict[str, Any]                # what the provider reported, plus the request parameters
    sent_sha256: str
    prompt_version: str
    instrument: str
    failed: str | None


# =============================================================================
# The arithmetic
# =============================================================================

class ScoredQuestion(TypedDict):
    """A question as `combine.combine` keeps it: the answer plus carry-forward."""
    level: int | None
    evidence: list[str]
    quote: NotRequired[str]             # absent on a question no answer covered
    note: str
    carried: bool
    carried_from: str | None
    carried_model: NotRequired[str | None]


class EventsBlock(TypedDict):
    """The scheduled events' effect on the 3-month score. Built by `combine.combine`."""
    valid: list[ScheduledEvent]
    delta: int
    sum: int
    per_event: list[Any]
    score_3m: int


class CarryRecord(TypedDict):
    """What carry-forward saw and carried. Built by `combine._carry`."""
    ran: bool
    history_rows: int
    usable_rows: int
    carried: int


#: One carried question. Built by `combine.carry_forward`. Functional form: `from` is a keyword.
CarryLogEntry = TypedDict("CarryLogEntry", {
    "question": str,
    "level": int,
    "from": str,
    "model": str | None,
})


class ArticleWeight(TypedDict):
    """An article's weight: the sum of the levels of the questions that cited it."""
    id: str
    weight: int
    questions: list[str]


class ScoringResult(TypedDict):
    """Every number behind a week's score. Built by `combine.combine`; stored
    whole as `Manifest["scoring"]`; read by pipeline, carry-forward next week,
    the canary, replay, reconstruct and the quality report."""
    prompt_version: str
    data_version: NotRequired[str]     # absent on older stored merges
    questions_version: str
    addon_version: NotRequired[str]    # absent on merges stored before conflict and investability
    constants: dict[str, Any]           # instrument.SCORING, whole
    indicators: dict[str, Any]          # data_score's per-indicator record
    unscored_indicators: list[Any]
    data_scores: dict[str, Any]
    n_indicators_by_ledger: dict[str, int]
    questions: dict[str, ScoredQuestion]
    news_scores: dict[str, Any]
    ledgers: dict[str, dict[str, Any]]
    composite: dict[str, Any]
    events: EventsBlock
    conflict: NotRequired[ConflictReading]
    investability: NotRequired[InvestabilityReading]
    score_12m: int                      # the composite plus the conflict points, clamped to 0..100
    score_3m: int
    ledger_ints: dict[str, int | None]
    article_weights: list[ArticleWeight]
    subscore_text: dict[str, str]
    condition_flags: dict[str, bool]
    bullet_summary: str
    validation: dict[str, Any]          # {"violations", "counts"} when given, else {}
    carry: CarryRecord
    carry_log: list[CarryLogEntry]
    merge: MergeRecord | None


# =============================================================================
# The snapshot row and its manifest
# =============================================================================

class TopArticle(TypedDict):
    """Built by `pipeline._top_articles`; stored in the snapshot, pooled for the alerts."""
    rank: int
    id: str | None
    url: str
    title: str
    source: str
    published_at: str | None
    impact: int | None
    summary: str
    image: str | None


class ManifestArticle(TypedDict):
    """A selected article as the manifest keeps it."""
    id: str | None
    url: str | None
    content_sha256: str
    body_status: str | None
    body_quality: str | None
    title: str | None
    themes: list[str]


class ManifestSameStory(TypedDict):
    """The same-story check as the manifest keeps it."""
    method: str
    problem: str | None
    articles: list[SameStory]


class ManifestIndicator(TypedDict):
    """An indicator's period and vintage as the manifest keeps them."""
    code: str
    period: int | str | None
    source: NotRequired[str]            # the series scored (IMF or the registry's); absent on older rows
    as_of: str
    as_of_scheme: str


class Manifest(TypedDict):
    """What makes a week re-derivable. Built inline by `pipeline._write_snapshot`;
    stored as `risk_snapshot.manifest`; read by reconstruct, replay, the quality
    report, carry-forward, audit and week-report."""
    census: Census
    selected: list[ManifestArticle]
    rejected: list[Rejection]
    same_story: ManifestSameStory
    indicators: list[ManifestIndicator]
    scoring: ScoringResult


class SnapshotRow(TypedDict):
    """One country's week. Built inline by `pipeline._write_snapshot`; written by `store.upsert_snapshot`."""
    country_iso2: str
    run_date: dt.date
    score_12m: int
    score_3m: int
    friction_score: int | None
    order_score: int | None
    information_score: int | None
    edge_score: int | None
    condition_flags: dict[str, bool]
    bullet_summary: str
    subscore_evidence: dict[str, str]
    article_scores: list[ArticleWeight]
    top_articles: list[TopArticle]
    evidence_coverage: int
    coverage_components: CoverageComponents
    payload_fingerprint: str
    prompt_version: str | None
    data_version: str | None
    scoring_model: str | None
    digest_model: str | None
    gate_model: str | None
    seed: int | None
    git_sha: str | None
    payload_tokens: int
    scorer_input_sha256: str
    scoring_params: str
    restricted_badge: dict[str, Any] | None
    manifest: Manifest


# =============================================================================
# The outlook and the watch list
# =============================================================================

class OutlookHorizon(TypedDict):
    """One horizon after `outlook/validate.py`."""
    direction: str
    score_low: int
    score_high: int
    p_band: dict[str, float]


class OutlookRow(TypedDict):
    """One country's forecast. Built by `outlook/run._build_row`; written by
    `store.write_outlook`; read back by the forecast ledger and the frontend."""
    country_iso2: str
    run_date: dt.date
    horizon_4w: OutlookHorizon
    horizon_12w: OutlookHorizon
    ledger_direction: dict[str, str]
    drivers: list[dict[str, Any]]       # validated drivers: question, ledger, direction, why, evidence
    base_case: str
    upside_risk: str
    downside_risk: str
    headed_text: str
    confidence: float
    key_uncertainties: list[str]
    changes_since_last: str
    outlook_prompt_version: str
    outlook_model: str
    git_sha: str | None
    payload_fingerprint: str | None
    lessons_version: str | None
    inputs_fingerprint: str
    payload_tokens: int
    manifest: dict[str, Any]            # the assembled blocks spread in, then the call's record: open


class WatchItem(TypedDict):
    """A watch-list item as ingested. Built by `watch._row`; written by `store.upsert_watch_items`."""
    country_iso2: str
    item_id: str
    kind: str
    title: str
    title_masked: str
    due_date: dt.date | None
    window_end: dt.date
    question: str | None
    expected_direction: str
    source: dict[str, Any]              # which answer or calendar row proposed it
    first_seen_run_date: dt.date
    last_seen_run_date: dt.date
    seen_count: int
    importance: float

