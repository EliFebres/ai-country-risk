"""
The story check: one article per story among the gate's `relevant` articles,
before selection and again on the selected set, and the title-overlap report
of what it missed.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Sequence

from langchain_core.messages import SystemMessage

from backend.llm import client, prompt_files
from backend.llm.gate import DEFAULT_INPUT_MODE, relevance_key
from backend.llm.selection import _published_sort_key
from backend.util import usage
from backend.util.hashing import content_hash
from backend.util.shapes import StoryCheck

logger = logging.getLogger(__name__)

__all__ = [
    "story_clusters",
    "dedupe_stories",
    "dedupe_selected",
    "duplicate_story_report",
]


# --- One story, one article -------------------------------------------------
#
# Sending the scorer one event from five outlets makes one incident look like a
# trend. Title overlap cannot catch a rewrite: "Shot dead the journalist and
# regional candidate..." and "Two arrested for murder of journalist and
# candidate..." share almost no words and are one story. So a cheap model reads
# the gate's own one-sentence account of each eligible article and groups them,
# before the budget is filled, and one article per story goes forward.

STORY_SPEC = client.spec_for("story")
STORY_MODEL = STORY_SPEC.model
STORY_MAX_OUTPUT_TOKENS = client.max_tokens_for("story")

# The fallback, when the model's answer cannot be read as one story per id.
STORY_TITLE_JACCARD = 0.6

STORY_PROMPT = prompt_files.load("story")

#: Added 2026-11-29 (step 7a): the story check had no stamp, so a change to
#: its prompt moved nothing a week records. Stamped in the census.
STORY_PROMPT_VERSION = content_hash(STORY_PROMPT)


def _story_schema(ids: Sequence[str]) -> Dict[str, Any]:
    """Every id is a required key, so an answer that skips one cannot be
    decoded. A list of clusters cannot require that, and on the first test run
    gpt-4o-mini left one to five ids out of every country's list."""
    return {
        "name": "story_clusters",
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "same_story_as": {
                    "type": "object",
                    "additionalProperties": False,
                    # No enum on the values: strict mode allows 1,000 enum
                    # values in a whole schema, and 48 ids would need 2,304.
                    # `_clusters_from_links` checks them instead.
                    "properties": {sid: {"type": "string"} for sid in ids},
                    "required": list(ids),
                },
            },
            "required": ["same_story_as"],
        },
        "strict": True,
    }


def _clusters_from_links(links: Any, ids: Sequence[str]) -> Any:
    """Join ``{id: id of the same story}`` into clusters, or return why not."""
    if not isinstance(links, dict):
        return "no answer"
    missing = [i for i in ids if i not in links]
    unknown = sorted({v for v in links.values() if v not in ids} | (set(links) - set(ids)))
    if missing or unknown:
        return f"missing {missing[:5]}, unknown {unknown[:5]}"
    parent = {i: i for i in ids}

    def root(i: str) -> str:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in links.items():
        ri, rj = root(i), root(j)
        if ri != rj:
            parent[max(ri, rj, key=ids.index)] = min(ri, rj, key=ids.index)
    groups: Dict[str, List[str]] = {}
    for i in ids:
        groups.setdefault(root(i), []).append(i)
    return list(groups.values())


def _title_clusters(items: Sequence[Dict[str, Any]], threshold: float) -> List[List[int]]:
    """Index groups whose titles overlap by at least `threshold`, as
    `duplicate_story_report` measures it. Every index is in exactly one group."""
    def tokens(a):
        return {w for w in (a.get("title") or "").lower().split() if len(w) > 3}

    toks = [tokens(a) for a in items]
    seen = set()
    groups: List[List[int]] = []
    for i in range(len(items)):
        if i in seen:
            continue
        group = [i]
        seen.add(i)
        if toks[i]:
            for j in range(i + 1, len(items)):
                if j in seen or not toks[j]:
                    continue
                if len(toks[i] & toks[j]) / len(toks[i] | toks[j]) >= threshold:
                    group.append(j)
                    seen.add(j)
        groups.append(group)
    return groups


def story_clusters(
    items: Sequence[Dict[str, Any]],
    country_name: str,
    *,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    seed: int = 42,
    spec: Optional[client.ModelSpec] = None,
    meter: Optional[usage.Meter] = None,
    line_of: Optional[Any] = None,
) -> Dict[str, Any]:
    """Group `items` by story, in one call.

    Each item carries ``what_happened`` (the gate's sentence) and ``title``.
    The model names, for every id, the first item telling the same story, and
    the links are joined into clusters here. An unreadable answer or a failed
    call falls back to title overlap, and says so. `line_of` builds the text
    shown for an item; the default is the gate's sentence, or the title when
    there is none.

    Returns:
        ``{"clusters": [[index, ...], ...], "method": "llm" | "title_jaccard",
        "problem": str | None}``. Every index is in exactly one cluster.
    """
    if len(items) < 2:
        return {"clusters": [[i] for i in range(len(items))], "method": "llm", "problem": None}

    if line_of is None:
        def line_of(a: Dict[str, Any]) -> str:
            return (a.get("what_happened") or a.get("title") or "").strip()

    ids = [f"s{i + 1}" for i in range(len(items))]
    problem: Optional[str] = None
    spec = spec or (client.ModelSpec(model, seed=seed) if model else STORY_SPEC)
    api_key = api_key or os.getenv("OPENAI_API_KEY")
    if not api_key:
        problem = "OPENAI_API_KEY not set"
    else:
        lines = "\n".join(f"{sid}: {line_of(a)}" for sid, a in zip(ids, items))
        structured = client.make_client(
            spec, api_key=api_key, max_tokens=STORY_MAX_OUTPUT_TOKENS,
        ).with_structured_output(schema=_story_schema(ids), strict=True, include_raw=True)
        prompt = STORY_PROMPT.replace("{country}", country_name).replace("{items}", lines)
        try:
            response = structured.invoke([SystemMessage(content=prompt)])
            if meter is not None:
                meter.add_response(spec.model, response)
            parsed = response.get("parsed") if isinstance(response, dict) else response
            links = parsed.get("same_story_as") if isinstance(parsed, dict) else None
            clusters = _clusters_from_links(links, ids)
            if isinstance(clusters, str):
                problem = clusters
            else:
                index = {sid: i for i, sid in enumerate(ids)}
                return {"clusters": [[index[m] for m in c] for c in clusters],
                        "method": "llm", "problem": None}
        except Exception as e:
            problem = f"call failed: {e}"[:300]

    logger.warning("story clustering fell back to title overlap: %s", problem)
    return {"clusters": _title_clusters(items, STORY_TITLE_JACCARD),
            "method": "title_jaccard", "problem": problem}


def _keep_order(members: Sequence[Dict[str, Any]], publishers_used: Dict[str, int]) -> List[Dict[str, Any]]:
    """A full body first, then the newest, then an unused publisher, then the
    URL. Stable sorts, least important first."""
    out = sorted(members, key=lambda a: a.get("publisher_link") or a.get("link") or "")
    out.sort(key=lambda a: publishers_used.get((a.get("source") or "").strip(), 0) > 0)
    out.sort(key=_published_sort_key, reverse=True)
    out.sort(key=lambda a: a.get("body_quality") != "full")
    return out


def dedupe_stories(
    articles: Sequence[Dict[str, Any]],
    labels: Dict[str, Dict[str, Any]],
    country_name: str,
    iso2: str,
    *,
    input_mode: str = DEFAULT_INPUT_MODE,
    meter: Optional[usage.Meter] = None,
    **kwargs: Any,
) -> StoryCheck:
    """One article per story among the gate's `relevant` articles.

    Runs after the gate and before selection, so a slot freed here goes to the
    next eligible article. The article kept from each story has, in order: a
    body a previous digest called `full`, the newest date, a publisher no other
    kept article has, the first URL. The scorer is not told how many outlets
    carried a story.

    `body_quality` is known this early only from the digest cache, as it is for
    the gate, so a story no previous run digested is decided on date.

    Returns:
        ``{"same_story_as": {url: kept url}, "method", "problem", "counts":
        {"eligible", "stories", "multi", "dropped"}}``.
    """
    eligible = []
    for a in articles:
        verdict = labels.get(relevance_key(a, iso2, input_mode))
        if verdict and verdict.get("label") == "relevant":
            eligible.append({**a, "what_happened": verdict.get("what_happened", "")})

    got = story_clusters(eligible, country_name, meter=meter, **kwargs)
    groups = [[eligible[i] for i in c] for c in got["clusters"]]
    same_story_as, multi = _same_story_from_groups(groups)

    return {
        "same_story_as": same_story_as,
        "method": got["method"],
        "problem": got["problem"],
        "counts": {
            "eligible": len(eligible),
            "stories": len(groups),
            "multi": multi,
            "dropped": len(same_story_as),
        },
    }


def _same_story_from_groups(groups: Sequence[Sequence[Dict[str, Any]]]):
    """Apply the keep rule to each multi-article group. Returns
    ``({dropped url: kept url}, number of multi-article groups)``."""
    publishers_used: Dict[str, int] = {}
    for g in groups:
        if len(g) == 1:
            pub = (g[0].get("source") or "").strip()
            publishers_used[pub] = publishers_used.get(pub, 0) + 1

    same_story_as: Dict[str, str] = {}
    multi = sorted((g for g in groups if len(g) > 1),
                   key=lambda g: max(_published_sort_key(a) for a in g), reverse=True)
    for g in multi:
        ranked = _keep_order(g, publishers_used)
        kept = ranked[0]
        pub = (kept.get("source") or "").strip()
        publishers_used[pub] = publishers_used.get(pub, 0) + 1
        kept_url = kept.get("publisher_link") or kept.get("link")
        for other in ranked[1:]:
            same_story_as[other.get("publisher_link") or other.get("link")] = kept_url
    return same_story_as, len(multi)


def dedupe_selected(
    selected: Sequence[Dict[str, Any]],
    country_name: str,
    *,
    meter: Optional[usage.Meter] = None,
    **kwargs: Any,
) -> StoryCheck:
    """The story check again, on the selected articles only (step 5e, Fix 1).

    The first pass works from the gate's `what_happened` sentences, which can
    be wrong for a headline-only article (one read "Kuwait's federal cabinet"
    when the story was Pakistan's). Here each item is its **title and** the
    gate's sentence, and the keep rule is the same, now with the digest's
    `body_quality` known for every article. Returns the same shape as
    `dedupe_stories`, with ``counts.eligible`` the number of selected articles.
    """
    items = [{**a, "what_happened": (a.get("relevance") or {}).get("what_happened", "")}
             for a in selected]

    def line_of(a: Dict[str, Any]) -> str:
        title = (a.get("title") or "").strip().rstrip(".")
        what = (a.get("what_happened") or "").strip()
        return f"{title}. {what}".strip(". ") if title and what else (title or what)

    got = story_clusters(items, country_name, meter=meter, line_of=line_of, **kwargs)
    groups = [[items[i] for i in c] for c in got["clusters"]]
    same_story_as, multi = _same_story_from_groups(groups)
    return {
        "same_story_as": same_story_as,
        "method": got["method"],
        "problem": got["problem"],
        "counts": {
            "eligible": len(items),
            "stories": len(groups),
            "multi": multi,
            "dropped": len(same_story_as),
        },
    }


# --- Reported, not fixed ----------------------------------------------------


def duplicate_story_report(selected: Sequence[Dict[str, Any]], *, threshold: float = 0.6):
    """Report how often the selected set holds one story from several outlets.

    `dedupe_stories` acts before selection. What this still finds afterwards,
    by title overlap, is what the story model missed.

    Returns:
        ``{"clusters": [[title, ...], ...], "duplicated_slots": int}`` — clusters
        of two or more, and how many budget slots they cost beyond one each.
    """
    def tokens(a):
        return {w for w in (a.get("title") or "").lower().split() if len(w) > 3}

    items = list(selected)
    seen = set()
    clusters = []
    for i, a in enumerate(items):
        if i in seen:
            continue
        group = [i]
        ta = tokens(a)
        if not ta:
            continue
        for j in range(i + 1, len(items)):
            if j in seen:
                continue
            tb = tokens(items[j])
            if not tb:
                continue
            overlap = len(ta & tb) / len(ta | tb)
            if overlap >= threshold:
                group.append(j)
        if len(group) > 1:
            seen.update(group)
            clusters.append([items[k].get("title") for k in group])

    return {
        "clusters": clusters,
        "duplicated_slots": sum(len(c) - 1 for c in clusters),
    }
