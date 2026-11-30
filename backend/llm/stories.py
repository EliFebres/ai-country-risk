"""The story check: one article per story among the gate's `relevant` articles,
before selection and again on the selected set, and the title-overlap report
of what it missed.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import SystemMessage

from backend.llm import client, prompt_files
from backend.llm.gate import DEFAULT_INPUT_MODE, relevance_key
from backend.llm.selection import _published_sort_key
from backend.util import usage
from backend.util.hashing import content_hash
from backend.util.shapes import Article, StoryCheck

logger = logging.getLogger(__name__)

__all__ = [
    "story_clusters",
    "dedupe_stories",
    "dedupe_selected",
    "duplicate_story_report",
]


# --- One story, one article -------------------------------------------------
#
# One event from five outlets makes one incident look like a trend, and title
# overlap cannot catch a rewrite, so a model groups the gate's one-sentence accounts.

STORY_SPEC = client.spec_for("story")
STORY_MODEL = STORY_SPEC.model
STORY_MAX_OUTPUT_TOKENS = client.max_tokens_for("story")

# The fallback, when the model's answer cannot be read as one story per id.
STORY_TITLE_JACCARD = 0.6

STORY_PROMPT = prompt_files.load("story")

#: The story prompt's own hash, stamped in the census so a prompt change shows in the week's record.
STORY_PROMPT_VERSION = content_hash(STORY_PROMPT)


def _story_schema(ids: Sequence[str]) -> dict[str, Any]:
    """The answer's schema: every id a required key, so an answer that skips one cannot decode.

    A list of clusters cannot require that, and models do leave ids out.
    """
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


def _clusters_from_links(links: Any, ids: Sequence[str]) -> list[list[str]] | str:
    """Join `{id: id of the same story}` into clusters, or return why not."""
    if not isinstance(links, dict):
        return "no answer"
    missing = [i for i in ids if i not in links]
    unknown = sorted({v for v in links.values() if v not in ids} | (set(links) - set(ids)))
    if missing or unknown:
        return f"missing {missing[:5]}, unknown {unknown[:5]}"
    parent = {i: i for i in ids}

    def root(i: str) -> str:
        """The id at the root of i's cluster, halving the path as it goes."""
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in links.items():
        ri, rj = root(i), root(j)
        if ri != rj:
            parent[max(ri, rj, key=ids.index)] = min(ri, rj, key=ids.index)
    groups: dict[str, list[str]] = {}
    for i in ids:
        groups.setdefault(root(i), []).append(i)
    return list(groups.values())


def _title_words(a: Article) -> set[str]:
    """The title's lower-cased words longer than three letters."""
    return {w for w in (a.get("title") or "").lower().split() if len(w) > 3}


def _title_clusters(items: Sequence[Article], threshold: float) -> list[list[int]]:
    """Index groups whose titles overlap by at least `threshold`, as
    `duplicate_story_report` measures it. Every index is in exactly one group."""
    toks = [_title_words(a) for a in items]
    seen = set()
    groups: list[list[int]] = []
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
    items: Sequence[Article],
    country_name: str,
    *,
    model: str | None = None,
    api_key: str | None = None,
    seed: int = 42,
    spec: client.ModelSpec | None = None,
    meter: usage.Meter | None = None,
    line_of: Callable[[Article], str] | None = None,
) -> dict[str, Any]:
    """Group `items` by story, in one call, falling back to title overlap.

    The model names, for every id, the first item telling the same story; the
    links are joined into clusters here.

    Args:
        items: Articles carrying `what_happened` (the gate's sentence) and `title`.
        country_name: The display name put to the model.
        model: Dated model id, used when `spec` is not given.
        api_key: The OpenAI key; defaults to `OPENAI_API_KEY`.
        seed: The seed for a spec built from `model`.
        spec: The model and its request parameters; defaults to the `story` role.
        meter: Records real token usage if supplied.
        line_of: Builds the text shown for an item; defaults to the gate's
            sentence, or the title when there is none.

    Returns:
        `{"clusters": [[index, ...], ...], "method": "llm" | "title_jaccard",
        "problem": str | None}`. Every index is in exactly one cluster.
    """
    if len(items) < 2:
        return {"clusters": [[i] for i in range(len(items))], "method": "llm", "problem": None}

    if line_of is None:
        def line_of(a: Article) -> str:
            """The gate's sentence, or the title when there is none."""
            return (a.get("what_happened") or a.get("title") or "").strip()

    ids = [f"s{i + 1}" for i in range(len(items))]
    problem: str | None = None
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


def _keep_order(members: Sequence[Article], publishers_used: dict[str, int]) -> list[Article]:
    """A full body first, then the newest, then an unused publisher, then the
    URL. Stable sorts, least important first."""
    out = sorted(members, key=lambda a: a.get("publisher_link") or a.get("link") or "")
    out.sort(key=lambda a: publishers_used.get((a.get("source") or "").strip(), 0) > 0)
    out.sort(key=_published_sort_key, reverse=True)
    out.sort(key=lambda a: a.get("body_quality") != "full")
    return out


def dedupe_stories(
    articles: Sequence[Article],
    labels: dict[str, dict[str, Any]],
    country_name: str,
    iso2: str,
    *,
    input_mode: str = DEFAULT_INPUT_MODE,
    meter: usage.Meter | None = None,
    **kwargs: Any,
) -> StoryCheck:
    """Keep one article per story among the gate's `relevant` articles, before selection.

    The kept article has a body a previous digest called `full` (known this early
    only from the digest cache), then the newest date, an unused publisher, the first URL.

    Args:
        articles: The candidate pool.
        labels: The gate's verdicts, keyed by `relevance_key`.
        country_name: The display name put to the model.
        iso2: The country the verdicts were given for.
        input_mode: The gate's input mode, needed to rebuild each key.
        meter: Records real token usage if supplied.
        **kwargs: Passed to `story_clusters` (model, api_key, seed, spec).

    Returns:
        `{"same_story_as": {url: kept url}, "method", "problem", "counts":
        {"eligible", "stories", "multi", "dropped"}}`.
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


def _same_story_from_groups(groups: Sequence[Sequence[Article]]) -> tuple[dict[str, str], int]:
    """Apply the keep rule to each multi-article group. Returns
    `({dropped url: kept url}, number of multi-article groups)`."""
    publishers_used: dict[str, int] = {}
    for g in groups:
        if len(g) == 1:
            pub = (g[0].get("source") or "").strip()
            publishers_used[pub] = publishers_used.get(pub, 0) + 1

    same_story_as: dict[str, str] = {}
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
    selected: Sequence[Article],
    country_name: str,
    *,
    meter: usage.Meter | None = None,
    **kwargs: Any,
) -> StoryCheck:
    """Run the story check again on the selected articles, each shown as title and gate sentence.

    The gate's sentence alone can be wrong for a headline-only article; the keep
    rule is the same, now with every article's `body_quality` known.

    Args:
        selected: The selected articles, each carrying the gate's `relevance`.
        country_name: The display name put to the model.
        meter: Records real token usage if supplied.
        **kwargs: Passed to `story_clusters` (model, api_key, seed, spec).

    Returns:
        The shape of `dedupe_stories`, with `counts.eligible` the number selected.
    """
    items = [{**a, "what_happened": (a.get("relevance") or {}).get("what_happened", "")}
             for a in selected]

    def line_of(a: Article) -> str:
        """The title and the gate's sentence, joined by one full stop."""
        title =(a.get("title") or "").strip().rstrip(".")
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


def duplicate_story_report(selected: Sequence[Article], *, threshold: float = 0.6) -> dict[str, Any]:
    """Report the stories the selected set still holds from several outlets, by title overlap.

    What this finds is what the story model missed.

    Args:
        selected: The selected articles.
        threshold: The title-word Jaccard overlap at which two titles are one story.

    Returns:
        `{"clusters": [[title, ...], ...], "duplicated_slots": int}`: clusters
        of two or more, and how many budget slots they cost beyond one each.
    """
    items = list(selected)
    seen = set()
    clusters = []
    for i, a in enumerate(items):
        if i in seen:
            continue
        group = [i]
        ta = _title_words(a)
        if not ta:
            continue
        for j in range(i + 1, len(items)):
            if j in seen:
                continue
            tb = _title_words(items[j])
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
