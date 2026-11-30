"""The dict shapes that cross folders, defined once.

Every shape here is a `TypedDict`: at runtime a plain `dict`, so annotating a
function with one changes nothing that is computed, sent or stored. Keys are
listed in the order the builder writes them (documentation: the order is the
builder's, not the type's). `NotRequired` marks a key the builder writes only
on some paths; `X | None` a value that can be null; `Any` a block whose content
is genuinely open (model output, a registry spread, a stamp set that grows),
each with its reason. `backend/testing/test_shapes.py` holds every shape
against real objects: the live wiring run and the stored fixtures. (Under
`from __future__ import annotations` the runtime's `__required_keys__` cannot
see a `NotRequired`; type checkers can, and the test reads the hints.)

This file imports `typing` and `datetime` and nothing from the product, so any
module can import it without a cycle.

How to use (the builder of each shape is annotated with it; take the rest
from here rather than writing a new `Dict[str, Any]`):

    news_fetching/retrieval.fetch_candidates  -> CandidatePool (items: List[Article], report: PoolReport)
    news_fetching/gather.gather_candidates    -> Gathered  (econ, candidates, pool_report, labels, stories)
    llm/stories.dedupe_stories                -> StoryCheck
    llm/selection.select                      -> GateResult (selected/ranked/eligible: List[Article])
    llm/scorer_payload.build_economics_block  -> Economics
    llm/census.build_census                   -> Census  (pipeline adds keys to Census["versions"])
    llm/scorer_payload.build_scoring_payload  -> ScorerPayload
    llm/assemble.assemble_country             -> AssembledCountry
    llm/scorer.score_country                  -> ScorerCall  (its "answer" is a ModelAnswer)
    llm/combine.merge_answers / vote_merge    -> ModelAnswer (with "merge")
    llm/combine.combine                       -> ScoringResult
    util/pipeline._write_snapshot             builds SnapshotRow and its Manifest inline (not annotated:
                                              the row is a literal in the call); store.upsert_snapshot reads it
    llm/outlook/run._build_row                -> OutlookRow; store.write_outlook reads it
    llm/watch._row                            -> WatchItem | None; store.upsert_watch_items reads a list of them

Not typed, on purpose: `store.write_ledger` (keyword arguments only, never a
dict passed around), the model's raw answer before validation (the schema
in `llm/instrument.py` is its contract), the gate's verdict per article
(`Article["relevance"]`: model fields plus a few the gate adds), digests.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, NotRequired, Optional, Tuple, TypedDict

__all__ = [
    "Article", "PoolReport", "CandidatePool", "StoryCheck", "Rejection", "SameStory", "GateLabel",
    "GateCounts", "GateResult", "Gathered",
    "HistoryPoint", "EconomicsIndicator", "EconomicsLedger", "DroppedIndicator", "Resolution", "Economics",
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
    themes: List[str]
    relevance: Dict[str, Any]           # the gate's verdict: model fields plus label, ledgers, input_mode
    _resolved: bool
    wall_override: bool
    body_quality_digest: str
    body_quality: str
    digest: Dict[str, Any] | None       # the digest model's answer, as decoded
    body_status: str
    body_clipped: bool
    body_chars_original: int
    masked_digest: Dict[str, Any] | None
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
    per_theme: Dict[str, int]
    fetched: int
    stale_republications: int
    after_dedupe: int
    top_publishers: List[Tuple[str, int]]
    errors: Dict[str, str]
    digests: NotRequired[Dict[str, int]]
    body_status: NotRequired[Dict[str, int]]
    gate: NotRequired[GateCounts]
    per_ledger: NotRequired[Dict[str, int]]
    rejected: NotRequired[List[Rejection]]
    duplicate_slots: NotRequired[int]
    same_story: NotRequired[Dict[str, Any]]     # method, problem and the story counts spread in
    selection: NotRequired[Dict[str, Any]]      # settle's own tallies, which grow with each selection fix
    mask: NotRequired[Dict[str, Any]]           # the masking census, likewise


class CandidatePool(TypedDict):
    """What `retrieval.fetch_candidates` returns; `gather.fetch_candidate_pool` splits it."""
    items: List[Article]
    report: PoolReport


class StoryCheck(TypedDict):
    """One story, one article. Built by `stories.dedupe_stories` (and
    `dedupe_selected`); read by selection, settle, assemble and the manifest."""
    same_story_as: Dict[str, str]       # url set aside -> url kept
    method: str
    problem: str | None
    counts: NotRequired[Dict[str, int]]


class Rejection(TypedDict):
    """An article the gate turned away. Built in `selection.select`; stored in the manifest."""
    url: str
    title: str
    publisher: str
    themes: List[str]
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
    url: str
    content_sha256: str
    label: str
    reason: str
    ledgers: List[str]
    what_happened: str
    exclusion: str
    test: str
    high_impact_event: bool
    ledger: str
    input_mode: str
    themes: List[str]


class GateCounts(TypedDict):
    candidates: int
    classified: int
    eligible: int
    same_story: int
    selected: int
    budget: int
    t5_selected: int
    rejected_by_label: Dict[str, int]


class GateResult(TypedDict):
    """The selection. Built by `selection.select`, refilled in place by
    `selection.refill`; read by settle, assemble, census, scorer_payload and pipeline."""
    selected: List[Article]
    ranked: List[Article]
    excluded: Dict[str, str]            # url -> why it was excluded after the first cut
    t5_cap: int
    eligible: List[Article]
    rejected: List[Rejection]
    same_story: List[SameStory]
    gate_labels: List[GateLabel]
    per_theme: Dict[str, int]
    per_ledger: Dict[str, int]
    counts: GateCounts


class Gathered(TypedDict):
    """Everything before selection. Built by `gather.gather_candidates`; read by assemble."""
    econ: Economics
    candidates: List[Article]
    pool_report: PoolReport
    labels: Dict[str, Dict[str, Any]]   # relevance key -> the gate's verdict
    stories: StoryCheck


# =============================================================================
# The data half: the economics block
# =============================================================================

class HistoryPoint(TypedDict):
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
    history: List[HistoryPoint]
    direction: str
    accelerating: bool | None
    observed: int
    missing: int


class EconomicsLedger(TypedDict):
    question: str
    indicators: List[EconomicsIndicator]
    note: NotRequired[str]              # only on a ledger that resolved nothing


class DroppedIndicator(TypedDict):
    code: str
    ledger: str
    source: str
    label: str
    reason: str


class Resolution(TypedDict):
    """What resolved against what the registry promised. Built by
    `build_economics_block`; copied whole into `Census["indicators"]`."""
    expected_by_ledger: Dict[str, int]
    resolved_by_ledger: Dict[str, int]
    empty_ledgers: List[str]
    by_source: Dict[str, Dict[str, int]]
    dropped: List[DroppedIndicator]
    as_of_schemes: Dict[str, int]


class Economics(TypedDict):
    """Built by `scorer_payload.build_economics_block`; read by census,
    data_score, panels, assemble and pipeline (the manifest's indicator list)."""
    ledgers: Dict[str, EconomicsLedger]
    resolution: Resolution


# =============================================================================
# The census
# =============================================================================

class CoverageComponents(TypedDict):
    components: Dict[str, float]
    weights: Dict[str, float]


class CensusArticles(TypedDict):
    fetched: int
    stale_republications: int
    after_dedupe: int
    per_theme_fetched: Dict[str, int]
    passed_gate: int
    selected: int
    budget: int
    rejected_by_label: Dict[str, int]
    gate_labels: List[GateLabel]
    per_theme_selected: Dict[str, int]
    per_ledger_selected: Dict[str, int]
    body_status: Dict[str, int]
    body_quality: Dict[str, int]
    digests_generated: int
    digests_cached: int
    digests_clipped: int
    digests_truncated_retry: int
    digests_failed: int
    duplicate_slots: int
    query_name: str | None
    selection: Dict[str, Any]           # settle's tallies, as in PoolReport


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
    mask: Dict[str, Any]                # masking tallies; grows with the masking rules
    versions: Dict[str, Any]            # every version stamp, then the pipeline's additions: open by design


# =============================================================================
# The scorer's input
# =============================================================================

class PayloadCountry(TypedDict):
    iso2: str
    name: str


class ArticleCoverage(TypedDict):
    note: str
    selected_per_theme: Dict[str, int]
    selected_per_ledger: Dict[str, int]
    candidates_fetched: int
    passed_the_gate: int
    selected: int
    budget: int


class PayloadDigest(TypedDict):
    what_happened: str | None
    institutions: List[Any]             # as the digest model wrote them
    direction: str | None
    numbers: List[Any]


class PayloadArticle(TypedDict):
    id: str
    publisher: NotRequired[str | None]  # named payloads, and masked ones rebuilt from before 2026-11-28
    published: str
    title: str | None
    themes: List[str]
    ledgers: List[str]
    body_status: str
    digest: NotRequired[PayloadDigest]  # only where the article was digested


class PayloadFullText(TypedDict):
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
    reconstruct and the benchmark. There is no economics block in it since
    step 5c: the data half is scored in code (`Economics` is in the manifest)."""
    country: NotRequired[PayloadCountry]  # named payloads only
    as_of: str
    window: str
    structural_facts: Dict[str, Any]    # the country's facts from structural_facts.py, or a note; open
    article_coverage: ArticleCoverage
    articles: List[PayloadArticle]
    full_texts: List[PayloadFullText]
    evidence_coverage_components: Dict[str, Any]  # a note, then the coverage components key-sorted


class AssembledCountry(TypedDict):
    """One country ready to score. Built by `assemble.assemble_country`; read by pipeline."""
    items: List[Article]
    gate: GateResult
    stories: StoryCheck
    econ: Economics
    census: Census
    scoring_payload: ScorerPayload
    scoring_payload_named: ScorerPayload
    article_ids: List[str]
    payload_tokens: int
    candidates: List[Article]
    labels: Dict[str, Dict[str, Any]]
    mask: Dict[str, Any]
    selection: Dict[str, Any]
    post_selection_same_story: List[SameStory]


# =============================================================================
# The scorer's answer, validated, and the vote
# =============================================================================

class QuestionAnswer(TypedDict):
    """One question's validated answer. Built by `validate.validate` and the merges."""
    level: int | None
    evidence: List[str]
    quote: str
    note: str


class ScheduledEvent(TypedDict):
    article_id: str
    date: str
    event: str
    question: str
    direction: str


class MergeRecord(TypedDict):
    """How several calls became one answer. Built by `combine.merge_answers` /
    `vote_merge`; `run_scoring` adds `unanimous`."""
    k: int
    votes: Dict[str, List[int | None]]
    extended: bool
    tied: List[str]
    unanimous: NotRequired[bool]


class ModelAnswer(TypedDict):
    """The checklist answer after validation (`validate.validate(...)["answer"]`)
    or after the vote (`merge_answers`, `vote_merge`, which add `merge`). Read
    by `combine.combine`, the canary, replay and the benchmark."""
    questions: Dict[str, QuestionAnswer]
    scheduled_events: List[ScheduledEvent]
    condition_flags: Dict[str, bool]
    bullet_summary: str
    merge: NotRequired[MergeRecord]


class Violation(TypedDict):
    field: str
    problem: str
    raw: Any                            # whatever the model sent in that field


class ScorerCall(TypedDict):
    """One scorer call. Built by `scorer.score_country`; read by
    `combine.run_scoring`, pipeline (`_vote`, the diagnostics), replay and the benchmark."""
    answer: ModelAnswer | None          # None when the call failed
    violations: List[Violation]
    counts: Dict[str, int]
    badge: Dict[str, Any] | None        # the sanctions badge from legal_restrictions.yaml
    raw: Any                            # the decoded model output, before validation
    meta: Dict[str, Any]                # what the provider reported, plus the request parameters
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
    evidence: List[str]
    quote: NotRequired[str]             # absent on a question no answer covered
    note: str
    carried: bool
    carried_from: str | None
    carried_model: NotRequired[str | None]


class EventsBlock(TypedDict):
    valid: List[ScheduledEvent]
    delta: int
    sum: int
    per_event: List[Any]
    score_3m: int


class CarryRecord(TypedDict):
    ran: bool
    history_rows: int
    usable_rows: int
    carried: int


#: One carried question. Built by `combine.carry_forward`. Functional form: `from` is a keyword.
CarryLogEntry = TypedDict("CarryLogEntry", {
    "question": str,
    "level": int,
    "from": str,
    "model": Optional[str],
})


class ArticleWeight(TypedDict):
    id: str
    weight: int
    questions: List[str]


class ScoringResult(TypedDict):
    """Every number behind a week's score. Built by `combine.combine`; stored
    whole as `Manifest["scoring"]`; read by pipeline, carry-forward next week,
    the canary, replay, reconstruct and the quality report."""
    prompt_version: str
    questions_version: str
    constants: Dict[str, Any]           # instrument.SCORING, whole
    indicators: Dict[str, Any]          # data_score's per-indicator record
    unscored_indicators: List[Any]
    data_scores: Dict[str, Any]
    n_indicators_by_ledger: Dict[str, int]
    questions: Dict[str, ScoredQuestion]
    news_scores: Dict[str, Any]
    ledgers: Dict[str, Dict[str, Any]]
    composite: Dict[str, Any]
    events: EventsBlock
    score_12m: int
    score_3m: int
    ledger_ints: Dict[str, int | None]
    article_weights: List[ArticleWeight]
    subscore_text: Dict[str, str]
    condition_flags: Dict[str, bool]
    bullet_summary: str
    validation: Dict[str, Any]          # {"violations", "counts"} when given, else {}
    carry: CarryRecord
    carry_log: List[CarryLogEntry]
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
    id: str | None
    url: str | None
    content_sha256: str
    body_status: str | None
    body_quality: str | None
    title: str | None
    themes: List[str]


class ManifestSameStory(TypedDict):
    method: str
    problem: str | None
    articles: List[SameStory]


class ManifestIndicator(TypedDict):
    code: str
    period: int | str | None
    as_of: str
    as_of_scheme: str


class Manifest(TypedDict):
    """What makes a week re-derivable. Built inline by `pipeline._write_snapshot`;
    stored as `risk_snapshot.manifest`; read by reconstruct, replay, the quality
    report, carry-forward, audit and week-report."""
    census: Census
    selected: List[ManifestArticle]
    rejected: List[Rejection]
    same_story: ManifestSameStory
    indicators: List[ManifestIndicator]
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
    condition_flags: Dict[str, bool]
    bullet_summary: str
    subscore_evidence: Dict[str, str]
    article_scores: List[ArticleWeight]
    top_articles: List[TopArticle]
    evidence_coverage: int
    coverage_components: CoverageComponents
    payload_fingerprint: str
    prompt_version: str | None
    scoring_model: str | None
    digest_model: str | None
    gate_model: str | None
    seed: int | None
    git_sha: str | None
    payload_tokens: int
    scorer_input_sha256: str
    scoring_params: str
    restricted_badge: Dict[str, Any] | None
    manifest: Manifest


# =============================================================================
# The outlook and the watch list
# =============================================================================

class OutlookHorizon(TypedDict):
    """One horizon after `outlook/validate.py`."""
    direction: str
    score_low: int
    score_high: int
    p_band: Dict[str, float]


class OutlookRow(TypedDict):
    """One country's forecast. Built by `outlook/run._build_row`; written by
    `store.write_outlook`; read back by the forecast ledger and the frontend."""
    country_iso2: str
    run_date: dt.date
    horizon_4w: OutlookHorizon
    horizon_12w: OutlookHorizon
    ledger_direction: Dict[str, str]
    drivers: List[Dict[str, Any]]       # validated drivers: question, ledger, direction, why, evidence
    base_case: str
    upside_risk: str
    downside_risk: str
    headed_text: str
    confidence: float
    key_uncertainties: List[str]
    changes_since_last: str
    outlook_prompt_version: str
    outlook_model: str
    git_sha: str | None
    payload_fingerprint: str | None
    lessons_version: str | None
    inputs_fingerprint: str
    payload_tokens: int
    manifest: Dict[str, Any]            # the assembled blocks spread in, then the call's record: open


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
    source: Dict[str, Any]              # which answer or calendar row proposed it
    first_seen_run_date: dt.date
    last_seen_run_date: dt.date
    seen_count: int
    importance: float

