"""The advanced scraper: page metadata (title, description, image, date) through
Crawlbase, respecting robots.txt. `util/pipeline.py` calls `scrape_one` for the
Top-3 Reuters and Bloomberg links when a Crawlbase token is set.
"""

from __future__ import annotations

import json
import os
import random
import time
from datetime import datetime, timezone
from typing import Any
from urllib import robotparser
from urllib.parse import urlparse

import requests
import tldextract
from bs4 import BeautifulSoup

from backend.util import env

# The Crawlbase tokens live in backend/.env; `main` reads them from the environment.
env.load()

# -------------------- Tuned constants -------------------- #
API_BASE = "https://api.crawlbase.com"

# A connect/read pair gives tighter control than one long timeout.
TIMEOUT_CONNECT_SECS = 5
TIMEOUT_READ_SECS = 20
TIMEOUT_TUPLE: tuple[int, int] = (TIMEOUT_CONNECT_SECS, TIMEOUT_READ_SECS)

# Short Crawlbase render waits: most publishers expose OG/Twitter tags without long JS idle time.
PAGE_WAIT_MS = 1000
AJAX_WAIT_MS = 300

DEFAULT_UA = "NewsMetaScraper/1.0 (AI Country Risk) Python"

# Attempts per URL, counting the first: 1 means no retry.
MAX_ATTEMPTS = 1


# -------------------- Time helper -------------------- #
def now_utc_z() -> str:
    """Return the current time as ISO 8601 UTC with a trailing 'Z'.

    Returns:
        The timestamp, e.g. ``2026-11-29T08:00:00.123456Z``.
    """
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# -------------------- robots.txt compliance (with timeouts & caching) -------------------- #
_robots_cache: dict[str, robotparser.RobotFileParser] = {}
_ROBOTS_TIMEOUT: tuple[int, int] = (3, 3)  # (connect, read)

def _fetch_robots_txt(base: str) -> str | None:
    """Fetch ``/robots.txt`` with short timeouts: its content, or None on failure or a 4xx/5xx."""
    try:
        resp = requests.get(
            f"{base}/robots.txt",
            headers={"User-Agent": DEFAULT_UA, "Accept-Encoding": "gzip"},
            timeout=_ROBOTS_TIMEOUT,
        )
        if resp.status_code >= 400:
            return None
        return resp.text or ""
    except Exception:
        return None

def robots_allowed(url: str, user_agent: str = DEFAULT_UA) -> bool:
    """Return whether the host's robots.txt (fetched once per host, then cached) allows the URL.

    Args:
        url: The page to fetch.
        user_agent: The agent robots.txt is read for.

    Returns:
        True if allowed; False if disallowed or if robots.txt cannot be fetched or parsed.
    """
    parsed = urlparse(url)
    scheme = parsed.scheme or "https"
    host = parsed.netloc
    base = f"{scheme}://{host}"

    rp = _robots_cache.get(base)
    if rp is None:
        txt = _fetch_robots_txt(base)
        if txt is None:
            return False  # conservative: can't fetch robots
        rp = robotparser.RobotFileParser()
        try:
            # .parse() rather than .read(), so the fetch above keeps its timeout.
            rp.parse(txt.splitlines())
            _robots_cache[base] = rp
        except Exception:
            return False

    try:
        return rp.can_fetch(user_agent, url)
    except Exception:
        return False


# -------------------- Crawlbase fetch -------------------- #
def _resolve_token(explicit_token: str | None) -> str | None:
    """Prefer explicit token, then JS token, then standard token."""
    return explicit_token or os.getenv("CRAWLBASE_JS_TOKEN") or os.getenv("CRAWLBASE_TOKEN")

def crawlbase_fetch(url: str, token: str) -> dict[str, Any]:
    """Fetch a page through Crawlbase's JSON format.

    Args:
        url: The page to fetch.
        token: The Crawlbase token.

    Returns:
        Crawlbase's envelope: the page in ``body``, the origin's status in ``original_status``.

    Raises:
        requests.HTTPError: If Crawlbase itself answers with an error status.
    """
    params = {
        "token": token,
        "url": url,
        "format": "json",
        "device": "desktop",
        "page_wait": PAGE_WAIT_MS,
        "ajax_wait": AJAX_WAIT_MS,
    }
    r = requests.get(
        API_BASE,
        params=params,
        headers={"Accept-Encoding": "gzip", "User-Agent": DEFAULT_UA},
        timeout=TIMEOUT_TUPLE,   # (connect, read)
    )
    r.raise_for_status()
    return r.json()


# -------------------- HTML parsing helpers -------------------- #
def _first_meta(soup: BeautifulSoup, *names: str) -> str | None:
    """The content of the first meta tag, by ``property`` or ``name``, among ``names``."""
    for name in names:
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return None

def _parse_json_ld(soup: BeautifulSoup) -> dict[str, Any]:
    """Read headline, date, image, description and publisher from the first Article-like JSON-LD block."""
    out: dict[str, Any] = {}
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            raw = script.string or ""
            if not raw.strip():
                continue
            data = json.loads(raw)
        except Exception:
            continue

        candidates = data if isinstance(data, list) else [data]
        for obj in candidates:
            if not isinstance(obj, dict):
                continue
            typ = obj.get("@type") or obj.get("type")
            if isinstance(typ, list):
                typ = next((t for t in typ if isinstance(t, str)), None)
            if str(typ).lower() in {"article", "newsarticle"} or obj.get("headline") or obj.get("datePublished"):
                out.setdefault("headline", obj.get("headline"))
                out.setdefault("datePublished", obj.get("datePublished") or obj.get("dateCreated"))
                img = obj.get("image")  # a string, a list or an object
                if isinstance(img, str):
                    out.setdefault("image", img)
                elif isinstance(img, list) and img:
                    out.setdefault("image", img[0])
                elif isinstance(img, dict) and img.get("url"):
                    out.setdefault("image", img.get("url"))
                if obj.get("description"):
                    out.setdefault("description", obj["description"])
                pub = obj.get("publisher")
                if isinstance(pub, dict) and pub.get("name"):
                    out.setdefault("source", pub.get("name"))
                return out
    return out

def extract_metadata(html: str, url: str) -> dict[str, Any]:
    """Extract a page's title, description, image and publication date.

    OG and Twitter tags first, JSON-LD where they are missing, and on Reuters a
    ``<time datetime>`` for the date. Bloomberg is covered by OG and JSON-LD.

    Args:
        html: The page's HTML.
        url: The page's URL, for its registrable domain.

    Returns:
        ``title``, ``description``, ``image_url``, ``published_at`` (each possibly None) and ``source_domain``.
    """
    soup = BeautifulSoup(html, "html.parser")
    ext = tldextract.extract(url)
    domain = ".".join([p for p in [ext.domain, ext.suffix] if p])

    title = _first_meta(soup, "og:title", "twitter:title") or (soup.title.string.strip() if soup.title else None)
    description = _first_meta(soup, "og:description", "twitter:description")
    image = _first_meta(soup, "og:image", "twitter:image", "twitter:image:src")
    published = _first_meta(soup, "article:published_time", "og:pubdate", "publish_date", "date")

    ld = _parse_json_ld(soup)
    title = title or ld.get("headline")
    description = description or ld.get("description")
    image = image or ld.get("image")
    published = published or ld.get("datePublished")

    if domain == "reuters.com":
        time_tag = soup.find("time", attrs={"datetime": True})
        if time_tag and time_tag.get("datetime"):
            published = published or time_tag["datetime"].strip()

    return {
        "title": title,
        "description": description,
        "image_url": image,
        "published_at": published,
        "source_domain": domain,
    }


# -------------------- Orchestrator -------------------- #
def scrape_one(url: str, token: str, respect_robots: bool = True) -> dict[str, Any]:
    """Fetch one page through Crawlbase and extract its metadata. Never raises.

    Up to ``MAX_ATTEMPTS`` attempts with a short jittered backoff; an origin 4xx
    is not retried.

    Args:
        url: The page to fetch.
        token: The Crawlbase token.
        respect_robots: Skip the URL when its robots.txt disallows it.

    Returns:
        A record with ``url`` and ``fetched_at``, plus the metadata of
        `extract_metadata`, or ``skipped``/``reason``, or an ``error``.
    """
    if respect_robots and not robots_allowed(url):
        return {
            "url": url,
            "skipped": True,
            "reason": "robots_disallow",
            "fetched_at": now_utc_z(),
        }

    attempts = 0
    last_err = None

    while attempts < MAX_ATTEMPTS:
        attempts += 1
        try:
            cb = crawlbase_fetch(url, token)
            original_status = cb.get("original_status")
            body = cb.get("body") or ""

            if original_status is None or int(original_status) >= 400:
                # A client error at the origin will not succeed on retry.
                if original_status is not None and 400 <= int(original_status) < 500:
                    return {
                        "url": url,
                        "fetched_at": now_utc_z(),
                        "original_status": original_status,
                        "error": f"origin_4xx:{original_status}",
                    }
                # 5xx, or no status: retryable
                raise RuntimeError(f"Upstream status/body invalid: {original_status}, bytes={len(body)}")

            meta = extract_metadata(body, url)
            return {
                "url": url,
                "fetched_at": now_utc_z(),
                "original_status": original_status,
                "html_bytes": len(body),
                **meta,
            }

        except Exception as e:
            last_err = str(e)
            if attempts >= MAX_ATTEMPTS:
                break
            time.sleep(0.4 * attempts + random.random() * 0.4)

    return {
        "url": url,
        "error": f"failed_after_{attempts}_attempts: {last_err}",
        "fetched_at": now_utc_z(),
    }


def _normalize_urls(urls: str | list[str]) -> list[str]:
    """One URL or many, as a list."""
    if isinstance(urls, str):
        return [urls]
    return list(urls)


def main(
    urls: str | list[str],
    outfile: str | None = None,
    token: str | None = None,
    respect_robots: bool = True,
) -> list[dict[str, Any]]:
    """Scrape one or many URLs via Crawlbase, by hand, optionally writing JSONL.

    Args:
        urls: A single URL string or a list of URL strings.
        outfile: Optional path to write newline-delimited JSON.
        token: Explicit Crawlbase token; if None, uses env (CRAWLBASE_JS_TOKEN/CRAWLBASE_TOKEN).
        respect_robots: If True, skip URLs disallowed by robots.txt.

    Returns:
        One `scrape_one` record per URL.

    Raises:
        RuntimeError: If no token is passed or set in the environment.
    """
    tok = _resolve_token(token)
    if not tok:
        raise RuntimeError("Set CRAWLBASE_JS_TOKEN or CRAWLBASE_TOKEN (or pass token=).")

    urls_list = _normalize_urls(urls)
    results: list[dict[str, Any]] = []

    out_fp = open(outfile, "w", encoding="utf-8") if outfile else None
    try:
        for u in urls_list:
            rec = scrape_one(u, tok, respect_robots=respect_robots)
            results.append(rec)
            if out_fp:
                out_fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
                out_fp.flush()
            time.sleep(0.25)  # polite pacing between different hosts
    finally:
        if out_fp:
            out_fp.close()

    return results
