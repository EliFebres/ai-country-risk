"""Google News RSS search: one query's items, resolved to publisher links, with each
article's body text and its page's own publication date. Called by `retrieval`
once per theme query; denylisted publishers are dropped here, before any fetch.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import html
import re
from typing import Any
from urllib.parse import quote_plus, urlencode, urlparse

import feedparser
import httpx
import trafilatura

from backend.news_fetching.source_filter import is_blocked_url
from backend.news_fetching.url_resolver import resolve_google_news_url
from backend.util.shapes import Article

UA = "Mozilla/5.0 (compatible; ai-country-risk/1.0)"


def _gnews_url(query: str, lang: str = "en", country: str = "US") -> str:
    """Build a properly encoded Google News RSS search URL."""
    base = "https://news.google.com/rss/search"
    hl = f"{lang}-{country}"
    ceid = f"{country}:{lang}"
    params = {"q": query, "hl": hl, "gl": country, "ceid": ceid}
    return f"{base}?{urlencode(params, quote_via=quote_plus)}"


def _strip_html(s: str) -> str:
    """Remove all HTML (including <a> links) and unescape entities."""
    if not s:
        return ""
    s = re.sub(r"<a[^>]*>.*?</a>", "", s, flags=re.S | re.I)  # drop anchors
    s = re.sub(r"<[^>]+>", "", s)                              # drop remaining tags
    s = html.unescape(s)                                       # unescape entities
    s = re.sub(r"\s+", " ", s).strip()                         # collapse whitespace
    return s


def _clip_words(s: str, max_words: int) -> str:
    """Return the first max_words of s (by whitespace)."""
    if not s or max_words <= 0:
        return ""
    parts = s.split()
    if len(parts) <= max_words:
        return s.strip()
    return " ".join(parts[:max_words]).strip()


# --- The article's own date ------------------------------------------------
#
# The feed's date is not the article's date: Google News dates a republished
# piece to the day it was re-listed, so a window on the feed date admits
# years-old material. Where the page states its own date, that date wins.
#
# Ordered by how deliberately publishers fill them: Open Graph
# `article:published_time`, JSON-LD `datePublished`, a pubdate meta, and last a
# bare `<time datetime=...>`, which is often a "last updated" stamp.

_PAGE_DATE_PATTERNS = (
    re.compile(
        r'<meta[^>]+(?:property|name)=["\'](?:og:)?article:published_time["\'][^>]+'
        r'content=["\']([^"\']+)["\']',
        re.I,
    ),
    re.compile(
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)='
        r'["\'](?:og:)?article:published_time["\']',
        re.I,
    ),
    re.compile(r'"datePublished"\s*:\s*"([^"]+)"', re.I),
    re.compile(
        r'<meta[^>]+(?:property|name)=["\'](?:pubdate|publishdate|publication_date)["\']'
        r'[^>]+content=["\']([^"\']+)["\']',
        re.I,
    ),
    re.compile(r'<time[^>]+datetime=["\']([^"\']+)["\']', re.I),
)


def _page_published_at(html_text: str) -> str | None:
    """Return the publication date the article's own page states, or None.

    Args:
        html_text: The raw HTML of the article page.

    Returns:
        An ISO8601 UTC string, or None if the page states no usable date.
    """
    if not html_text:
        return None
    head = html_text[:20000]  # every one of these lives in <head> or early JSON-LD
    for pattern in _PAGE_DATE_PATTERNS:
        m = pattern.search(head)
        if not m:
            continue
        raw = (m.group(1) or "").strip()
        if not raw:
            continue
        try:
            parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        # A page claiming to be from the future is a template, not a date.
        if parsed > dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1):
            continue
        return parsed.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    return None


# --- Fetching the bodies ---------------------------------------------------

async def _fetch_text_async(
    url: str, client: httpx.AsyncClient, max_chars: int = 3000
) -> tuple[str, str | None]:
    """Fetch one article and return ``(body text, page date)``, or ``("", None)`` on any failure."""
    try:
        # A link still wrapped by Google News is resolved here too.
        if "news.google.com" in urlparse(url).netloc:
            try:
                url = resolve_google_news_url(url)
            except Exception:
                pass

        r = await client.get(url, timeout=15)
        r.raise_for_status()
        # The final URL helps trafilatura's extraction heuristics.
        text = trafilatura.extract(r.text, url=str(r.url)) or ""
        return text[:max_chars], _page_published_at(r.text)
    except Exception:
        return "", None


def _fetch_text_sync(
    url: str, client: httpx.Client, max_chars: int = 3000
) -> tuple[str, str | None]:
    """The synchronous `_fetch_text_async`, for when an event loop is already running."""
    try:
        if "news.google.com" in urlparse(url).netloc:
            try:
                url = resolve_google_news_url(url)
            except Exception:
                pass

        r = client.get(url, timeout=15)
        r.raise_for_status()
        text = trafilatura.extract(r.text, url=str(r.url)) or ""
        return text[:max_chars], _page_published_at(r.text)
    except Exception:
        return "", None


async def _expand_items_async(entries: list[Article], max_articles: int, max_chars: int) -> list[Article]:
    """Copy the first ``max_articles`` entries with their body text, word count and page date, fetched concurrently."""
    urls = [
        (e.get("publisher_link") or e.get("link"))
        for e in entries[:max_articles]
        if (e.get("publisher_link") or e.get("link"))
    ]
    async with httpx.AsyncClient(follow_redirects=True, headers={"User-Agent": UA}) as client:
        texts = await asyncio.gather(
            *(_fetch_text_async(u, client, max_chars) for u in urls),
            return_exceptions=True
        )
    out = []
    for e, t in zip(entries[:max_articles], texts):
        text, page_date = ("", None) if isinstance(t, Exception) else t
        e2 = dict(e)
        e2["text"] = text or ""
        e2["word_count"] = len((text or "").split())
        e2["page_published_at"] = page_date
        out.append(e2)
    return out + entries[max_articles:]


def _expand_items_sync(entries: list[Article], max_articles: int, max_chars: int) -> list[Article]:
    """The synchronous `_expand_items_async`, one fetch at a time."""
    urls = [
        (e.get("publisher_link") or e.get("link"))
        for e in entries[:max_articles]
        if (e.get("publisher_link") or e.get("link"))
    ]
    with httpx.Client(follow_redirects=True, headers={"User-Agent": UA}) as client:
        texts = [_fetch_text_sync(u, client, max_chars) for u in urls]
    out = []
    for e, (text, page_date) in zip(entries[:max_articles], texts):
        e2 = dict(e)
        e2["text"] = text or ""
        e2["word_count"] = len((text or "").split())
        e2["page_published_at"] = page_date
        out.append(e2)
    return out + entries[max_articles:]


# --- The search ------------------------------------------------------------

def gnews_rss(
    query: str,
    *,
    max_results: int = 10,
    expand: bool = True,
    extract_chars: int = 3000,
    lang: str = "en",
    country: str = "US",
    build_summary: bool = True,
    summary_words: int = 240,
    max_age_days: int | None = 30,
    skip: int = 0,
) -> list[Article]:
    """Return one Google News RSS search's items, optionally with each article's body.

    Every item has ``title``, ``link`` (the Google News link), ``publisher_link``,
    ``published`` (ISO8601 or None), ``source``, ``snippet`` (plain text) and
    ``snippet_html``; ``expand`` adds ``text``, ``word_count`` and
    ``page_published_at``, ``build_summary`` adds ``summary`` and
    ``summary_word_count``, and ``max_age_days`` adds ``stale_republication``
    (the page's own date is outside the window although the feed's is not).

    Args:
        query: The search query.
        max_results: Items to keep.
        expand: Fetch each kept item's body text and page date.
        extract_chars: Body text cap, in characters.
        lang: Feed language.
        country: Feed country.
        build_summary: Add a plain-text summary from the body, else the snippet.
        summary_words: Summary length, in words.
        max_age_days: Discard items older than this (and items with no date); None for no filter.
        skip: Pass over the first ``skip`` items that would have been kept, unexpanded:
            ``skip=10, max_results=10`` is results 11-20 (the feed has no paging).

    Returns:
        The kept items, in feed order.
    """
    url = _gnews_url(query, lang=lang, country=country)
    feed = feedparser.parse(url)

    cutoff = None
    if max_age_days is not None:
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max_age_days)

    items = _feed_items(feed, cutoff, max_results, skip)

    # Expand only the kept items.
    if expand and items:
        try:
            _ = asyncio.get_running_loop()  # raises RuntimeError if none
            # Inside a running event loop, asyncio.run would fail: fetch synchronously.
            items = _expand_items_sync(items, max_articles=len(items), max_chars=extract_chars)
        except RuntimeError:
            items = asyncio.run(_expand_items_async(items, max_articles=len(items), max_chars=extract_chars))

    if build_summary and items:
        for e in items:
            base = e.get("text") or e.get("snippet") or ""
            summary = _clip_words(base, summary_words)
            e["summary"] = summary
            e["summary_word_count"] = len(summary.split())

    if max_age_days is not None:
        _mark_stale(items, max_age_days)

    return items


def _feed_items(feed: Any, cutoff: dt.datetime | None, max_results: int, skip: int) -> list[Article]:
    """The feed's entries inside the window, resolved, denylist-filtered, past ``skip``, up to ``max_results``."""
    items: list[Article] = []
    skipped = 0
    for e in feed.entries:
        published_dt = None
        if getattr(e, "published_parsed", None):
            published_dt = dt.datetime(*e.published_parsed[:6], tzinfo=dt.timezone.utc)

        if cutoff is not None:
            if (published_dt is None) or (published_dt < cutoff):
                continue

        raw_summary = getattr(e, "summary", "") or ""
        plain_summary = _strip_html(raw_summary)

        source_title = ""
        src = getattr(e, "source", None)
        if src and hasattr(src, "title"):
            source_title = getattr(src, "title", "") or ""
        elif isinstance(src, str):
            source_title = src

        raw_link = getattr(e, "link", "") or ""
        try:
            publisher_link = resolve_google_news_url(raw_link)
        except Exception:
            publisher_link = raw_link

        # Denylisted publishers are never fetched, scored or stored.
        if is_blocked_url(publisher_link) or is_blocked_url(raw_link):
            continue

        if skipped < skip:
            skipped += 1
            continue

        items.append({
            "title": getattr(e, "title", "") or "",
            "link": raw_link,
            "publisher_link": publisher_link,
            "published": published_dt.isoformat().replace("+00:00", "Z") if published_dt else None,
            "source": source_title,
            "snippet": plain_summary,
            "snippet_html": raw_summary,
        })

        if len(items) >= max_results:
            break
    return items


def _mark_stale(items: list[Article], max_age_days: int) -> None:
    """Set ``stale_republication`` on each item whose page states a date outside the window.

    Only after expansion is the page's own date known, so this is where a
    years-old republication is caught. Marked, not dropped: the caller counts them.
    """
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max_age_days)
    for e in items:
        page_date = e.get("page_published_at")
        e["stale_republication"] = False
        if not page_date:
            continue
        try:
            parsed = dt.datetime.fromisoformat(page_date.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed < cutoff:
            e["stale_republication"] = True
