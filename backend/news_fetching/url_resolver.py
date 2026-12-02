"""Resolve a Google News wrapper link to the publisher's own article URL.

Called by `fetch_links` for every feed item and by `settle` for the selected ones.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup

# A realistic UA: some endpoints return different HTML otherwise.
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/132.0.0.0 Safari/537.36"
)


def resolve_google_news_url(
    gnews_url: str,
    session: requests.Session | None = None,
    timeout: float = 8.0,
) -> str:
    """Return the publisher URL behind a ``news.google.com/rss/articles/...`` link.

    Tries, in order: a ``url=`` query parameter, the page's batchexecute payload,
    a meta refresh, the first external link. Never raises.

    Args:
        gnews_url: The link from the feed; a non-Google URL is returned unchanged.
        session: A session to reuse connections; a new one is made if None.
        timeout: Seconds per request.

    Returns:
        The publisher URL, or ``gnews_url`` itself if resolution fails.
    """
    try:
        parsed = urlparse(gnews_url)
        if "news.google.com" not in parsed.netloc:
            return gnews_url

        qs = parse_qs(parsed.query)
        if "url" in qs and qs["url"]:
            return qs["url"][0]

        s = session or requests.Session()
        r = s.get(gnews_url, headers={"user-agent": _UA}, timeout=timeout)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")

        final_url = _via_batchexecute(soup, s, timeout)
        if final_url:
            return final_url

        meta = soup.find("meta", attrs={"http-equiv": "refresh"})
        if meta:
            content = (meta.get("content") or "")
            parts = content.split("url=", 1)
            if len(parts) == 2 and parts[1].strip().startswith("http"):
                return parts[1].strip()

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.startswith("http") and "news.google.com" not in href:
                return href

    except Exception:
        # Resolution is best effort: the wrapper link still works as a link.
        pass

    return gnews_url


def _via_batchexecute(soup: BeautifulSoup, s: requests.Session, timeout: float) -> str | None:
    """Ask Google's batchexecute endpoint for the final URL, from the page's hidden ``data-p`` payload."""
    cwiz = soup.select_one("c-wiz[data-p]")
    if cwiz and cwiz.has_attr("data-p"):
        data_p = cwiz["data-p"]
        # The payload has a non-JSON prefix; rewritten into JSON, then into the f.req form.
        obj = json.loads(data_p.replace('%.@.', '["garturlreq",'))
        payload = {
            "f.req": json.dumps([[["Fbv4je", json.dumps(obj[:-6] + obj[-2:]), "null", "generic"]]])
        }
        resp2 = s.post(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            headers={
                "content-type": "application/x-www-form-urlencoded;charset=UTF-8",
                "user-agent": _UA,
            },
            data=payload,
            timeout=timeout,
        )
        txt = resp2.text.lstrip(")]}'\n")
        array_string = json.loads(txt)[0][2]
        final_url = json.loads(array_string)[1]
        if isinstance(final_url, str) and final_url.startswith("http"):
            return final_url
    return None
