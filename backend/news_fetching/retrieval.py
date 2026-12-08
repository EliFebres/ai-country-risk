"""Retrieval: eight theme queries per country (the four ledgers, security, conflict,
investability, a catch-all), ten deep, deduplicated on the resolved publisher link. The queries are the instrument:
everything downstream (`gather`, the gate, selection) can only rank what they bring back.
"""

from __future__ import annotations

import re

from backend.news_fetching import fetch_links
from backend.util.shapes import Article, CandidatePool, PoolReport

__all__ = [
    "THEMES",
    "THEME_QUERIES",
    "DEPTH",
    "WINDOW_DAYS",
    "QUERY_NAME_OVERRIDES",
    "COLLOQUIAL_CANDIDATES",
    "query_name",
    "build_queries",
    "headline_key",
    "dedupe",
    "fetch_candidates",
    "format_pool_report",
]


# --- The eight questions ----------------------------------------------------
#
# A query for the country's name alone returns mostly sport, travel and culture.
# Four themes match ledgers, so no ledger goes unasked; `broad` catches what they
# miss. `security` has no ledger (conflict scores through `order`) but needs its
# own query: security reporting does not share the other themes' vocabulary.
# `conflict` and `investability` feed the two readings the scorer makes beside the
# questions (`instrument.ADDONS`): a conflict's size (armed or by other means, cyberattacks included) and whether foreign investors are
# barred are read from the news each week, so each needs articles that say so.

THEMES = ("friction", "order", "security", "conflict", "investability", "information", "edge", "broad")

THEME_QUERIES: dict[str, str] = {
    "friction": '"{c}" (tax OR taxation OR fiscal OR inflation OR currency OR '
                'corruption OR regulation OR tariff OR subsidy)',
    "order": '"{c}" (government OR election OR parliament OR cabinet OR coup OR '
             'protest OR "rule of law" OR court OR judiciary OR "state of emergency")',
    "security": '"{c}" (conflict OR military OR sanctions OR terrorism OR '
                'insurgency OR border OR unrest)',
    "conflict": '"{c}" (war OR invasion OR airstrike OR offensive OR ceasefire OR casualties OR '
                '"armed conflict" OR insurgency OR cyberattack OR sabotage)',
    "investability": '"{c}" (sanctions OR "investment ban" OR "foreign investors" OR '
                     '"capital controls" OR "asset freeze" OR delisting OR divestment OR "index removal")',
    "information": '"{c}" ("press freedom" OR journalist OR censorship OR '
                   'transparency OR "statistics office" OR audit OR "digital government")',
    "edge": '"{c}" ("business formation" OR investment OR startup OR education OR '
            'university OR "skilled migration" OR research)',
    "broad": '"{c}" (economy OR politics)',
}

# Ten per theme: the depth the 20-article budget and the gate are sized for, since
# the gate reads every candidate and pays for a deeper sweep.
DEPTH = 10

WINDOW_DAYS = 30


# --- Query names ------------------------------------------------------------
#
# The roster carries World Bank labels, quoted exactly in each query, and some
# (`"Hong Kong SAR, China"`) are phrases no headline contains. These are the
# colloquial forms that were measured against the roster names (read only by
# tests now); a country whose roster name is what the press writes is in neither map.

COLLOQUIAL_CANDIDATES: dict[str, str] = {
    "HK": "Hong Kong",
    "AE": "UAE",
    "GB": "Britain",
    "US": "America",
    "KR": "South Korea",
    "TR": "Turkey",
    "CZ": "Czech Republic",
    "NL": "Netherlands",
    "RU": "Russia",
}

# Only the names whose colloquial form retrieved materially more (articles across
# all six themes, 10 deep, 30 days):
#
#   HK  'Hong Kong SAR, China'   1  vs  'Hong Kong'       60   x60.00
#   AE  'United Arab Emirates'  41  vs  'UAE'             59   x1.44
#   CZ  'Czechia'               31  vs  'Czech Republic'  44   x1.42
#
# GB ('Britain', x1.15) and US ('America', x1.09) gained inside the noise band and
# are not overridden: "America" also matches Latin, South and Central America.
QUERY_NAME_OVERRIDES: dict[str, str] = {
    "HK": "Hong Kong",
    "AE": "UAE",
    "CZ": "Czech Republic",
}


def query_name(iso2: str, roster_name: str) -> str:
    """Return the name to put in a query for this country.

    Args:
        iso2: The roster's ISO-2 code.
        roster_name: The roster's display name.

    Returns:
        The measured override where one exists, otherwise the roster name.
    """
    return QUERY_NAME_OVERRIDES.get(iso2, roster_name)


def build_queries(name: str) -> dict[str, str]:
    """Return the eight theme queries for one country name.

    Args:
        name: The name to quote in each query (from `query_name`).

    Returns:
        ``{theme: query}``, in ``THEME_QUERIES`` order.
    """
    return {theme: tpl.format(c=name) for theme, tpl in THEME_QUERIES.items()}


# --- Dedupe -----------------------------------------------------------------

_PUNCT = re.compile(r"[^a-z0-9 ]+")
_SPACE = re.compile(r"\s+")


def headline_key(title: str, publisher: str = "") -> str:
    """Return a cheap identity key for a story: the headline, lowercased, without punctuation.

    The publisher is deliberately not part of the key: two outlets running the
    same wire headline are one story, and two slots spent on one fact.

    Args:
        title: The feed title.
        publisher: The outlet's name, stripped from the title's end where Google News appended it.

    Returns:
        The normalized headline.
    """
    t = _PUNCT.sub(" ", (title or "").lower())
    # Google News suffixes the outlet onto the title: "Headline - Reuters".
    if publisher:
        p = _PUNCT.sub(" ", publisher.lower()).strip()
        if p and t.strip().endswith(p):
            t = t.strip()[: -len(p)]
    return _SPACE.sub(" ", t).strip()


def dedupe(items: list[Article]) -> list[Article]:
    """Collapse duplicate stories (same publisher link, or same headline), merging their themes.

    A story found by two theme queries is genuinely about both, so the survivor
    keeps every theme that found it.

    Args:
        items: Candidates, each with a ``themes`` list.

    Returns:
        Copies of the first occurrence of each story, in input order.
    """
    by_key: dict[str, Article] = {}
    out: list[Article] = []
    for item in items:
        link = (item.get("publisher_link") or item.get("link") or "").strip()
        key = link or headline_key(item.get("title", ""), item.get("source", ""))
        hkey = headline_key(item.get("title", ""), item.get("source", ""))
        seen = by_key.get(key) or (by_key.get(hkey) if hkey else None)
        if seen is not None:
            for theme in item.get("themes", []):
                if theme not in seen["themes"]:
                    seen["themes"].append(theme)
            continue
        kept = dict(item)
        kept["themes"] = list(item.get("themes", []))
        by_key[key] = kept
        if hkey:
            by_key.setdefault(hkey, kept)
        out.append(kept)
    return out


# --- The pool ---------------------------------------------------------------

def _fetch_themes(queries: dict[str, str], depth: int, window_days: int, extract_chars: int,
                  skip: int) -> tuple[list[Article], dict[str, int], dict[str, str]]:
    """Run each theme's query, tagging its items: ``(items, count per theme, error per failed theme)``."""
    collected: list[Article] = []
    per_theme: dict[str, int] = {}
    errors: dict[str, str] = {}

    for theme, query in queries.items():
        try:
            items = fetch_links.gnews_rss(
                query,
                max_results=depth,
                expand=True,
                extract_chars=extract_chars,
                max_age_days=window_days,
                skip=skip,
            )
        except Exception as e:  # one theme failing must not cost the others
            per_theme[theme] = 0
            errors[theme] = str(e)
            continue
        for item in items:
            item["themes"] = [theme]
        per_theme[theme] = len(items)
        collected.extend(items)
    return collected, per_theme, errors


def fetch_candidates(
    country_name: str,
    iso2: str,
    *,
    depth: int = DEPTH,
    window_days: int = WINDOW_DAYS,
    extract_chars: int = 24000,
    skip: int = 0,
) -> CandidatePool:
    """Fetch and deduplicate one country's candidate pool.

    No ranking and no relevance filter: that is the gate's job. A theme whose
    fetch fails counts zero and its error is reported; the others go on.

    Args:
        country_name: The roster display name.
        iso2: The roster ISO-2 code, used to look up a measured query name.
        depth: Results requested per theme.
        window_days: Age window, applied to the feed date and then again to the
            article's own date.
        extract_chars: Body extraction cap passed to `fetch_links`.
        skip: Results to pass over per theme: `skip=depth` is the second page
            (results 11-20), which only the thin-pool rule asks for.

    Returns:
        The deduplicated fresh items and the pool report (per-theme counts, the
        count after dedupe, stale republications, top publishers, errors).
    """
    name = query_name(iso2, country_name)
    queries = build_queries(name)

    collected, per_theme, errors = _fetch_themes(queries, depth, window_days, extract_chars, skip)

    stale =[i for i in collected if i.get("stale_republication")]
    fresh = [i for i in collected if not i.get("stale_republication")]
    deduped = dedupe(fresh)

    publishers: dict[str, int] = {}
    for item in deduped:
        pub = (item.get("source") or "").strip() or "(unknown)"
        publishers[pub] = publishers.get(pub, 0) + 1

    return {
        "items": deduped,
        "report": {
            "country_iso2": iso2,
            "query_name": name,
            "query_name_overridden": name != country_name,
            "per_theme": per_theme,
            "fetched": len(collected),
            "stale_republications": len(stale),
            "after_dedupe": len(deduped),
            "top_publishers": sorted(
                publishers.items(), key=lambda kv: (-kv[1], kv[0])
            )[:10],
            "errors": errors,
        },
    }


def format_pool_report(report: PoolReport) -> str:
    """Render one country's pool report as its ``[pool]`` line in the run log.

    Args:
        report: The report from `fetch_candidates`.

    Returns:
        One line, without a newline.
    """
    themes = " ".join(f"{t}={report['per_theme'].get(t, 0)}" for t in THEMES)
    top = ", ".join(f"{p}({n})" for p, n in report["top_publishers"][:5])
    name_note = f" as {report['query_name']!r}" if report["query_name_overridden"] else ""
    return (
        f"[pool] {report['country_iso2']}{name_note}: {themes} | "
        f"fetched={report['fetched']} stale={report['stale_republications']} "
        f"deduped={report['after_dedupe']} | top: {top}"
    )
