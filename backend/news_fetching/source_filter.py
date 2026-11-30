"""The news-source denylist: blocked publishers never reach the model or the website.

`fetch_links.gnews_rss` and `settle` drop any article whose host `is_blocked_url` matches.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

BLOCKLIST_PATH = Path(__file__).with_name("blocked_sources.txt")


def _normalize_host(value: str) -> str:
    """Reduce a denylist line (URL or bare domain) to a comparable host, or '' for a blank or comment.

    Drops scheme, path, port and a leading ``www.``, and lowercases.
    """
    v = (value or "").strip().lower()
    if not v or v.startswith("#"):
        return ""
    if "://" in v:
        v = urlparse(v).netloc
    else:
        v = v.split("/", 1)[0]  # strip any path on a bare-domain entry
    v = v.split(":", 1)[0]       # strip port
    if v.startswith("www."):
        v = v[4:]
    return v


@lru_cache(maxsize=1)
def load_blocked_domains() -> frozenset[str]:
    """Load and normalize the denylist, once per process.

    The file is ``blocked_sources.txt`` beside this module (one domain or URL per
    line, ``#`` for comments). A missing file blocks nothing, silently.

    Returns:
        The normalized hosts, or an empty set if the file is absent or unreadable.
    """
    try:
        lines = BLOCKLIST_PATH.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return frozenset()
    except Exception as e:  # noqa: BLE001 - never let config IO break the pipeline
        logger.warning("Could not read blocked_sources.txt: %s", e)
        return frozenset()

    domains = {_normalize_host(line) for line in lines}
    domains.discard("")
    if domains:
        logger.info("Loaded %d blocked news source(s).", len(domains))
    return frozenset(domains)


def _host_of(url: str) -> str:
    """Extract a normalized host (no port, no leading ``www.``) from a URL."""
    try:
        host = (urlparse(url).netloc or "").lower()
    except Exception:
        return ""
    host = host.split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def is_blocked_url(url: str | None) -> bool:
    """Return whether a URL's host is on the denylist.

    Matching ignores case and a leading ``www.``, and includes subdomains: an
    entry ``whalesbook.com`` also blocks ``m.whalesbook.com``.

    Args:
        url: The article URL, or None.

    Returns:
        True if the host or any parent domain is denylisted; False for an empty URL.
    """
    if not url:
        return False
    blocked = load_blocked_domains()
    if not blocked:
        return False

    host = _host_of(url)
    if not host:
        return False

    parts = host.split(".")
    for i in range(len(parts) - 1):
        if ".".join(parts[i:]) in blocked:
            return True
    return False
