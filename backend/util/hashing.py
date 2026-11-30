"""The one place a content hash is computed: every cache key hashes the exact text a model read.

Normalisation is NFC, trimmed, whitespace runs collapsed; never case or punctuation,
so a reflowed re-scrape keeps its hash and text the model never saw cannot share one.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

__all__ = ["content_hash", "normalize"]


_WHITESPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Return `text` in the canonical form that :func:`content_hash` hashes.

    Public so a caller can store or compare the exact string behind a hash.

    Args:
        text: Any string. ``None`` is not accepted; an empty string is.

    Returns:
        NFC-normalized, whitespace-collapsed, trimmed text.
    """
    if text is None:
        raise TypeError("content hashing needs a string, not None")
    return _WHITESPACE.sub(" ", unicodedata.normalize("NFC", text)).strip()


def content_hash(text: str) -> str:
    """Return the SHA-256 hex digest of `text` after normalization.

    Args:
        text: The exact text a model read, or is about to read.

    Returns:
        A 64-character lowercase hex digest.
    """
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()
