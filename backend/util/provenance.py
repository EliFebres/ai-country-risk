"""Which version of everything produced a row: derived at runtime, never remembered.

Prompt versions are hashes of the prompt text and the commit is read from git, so neither can go stale.
"""

from __future__ import annotations

import subprocess
from functools import lru_cache
from typing import Any

from backend.util import paths

__all__ = ["git_sha", "run_versions"]


@lru_cache(maxsize=1)
def git_sha() -> str | None:
    """Return the current commit, read from git once per process.

    Returns:
        The 40-character sha, or None outside a git working tree (never a plausible guess).
    """
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(paths.PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    sha = (out.stdout or "").strip()
    return sha if out.returncode == 0 and len(sha) == 40 else None


def run_versions(
    *,
    scoring_model: str,
    digest_model: str,
    gate_model: str,
    prompt_version: str,
    digest_prompt_version: str,
    relevance_prompt_version: str,
    seed: int,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the version block stamped on every census row.

    It holds everything that could change an answer without the country changing.

    Args:
        scoring_model: The scorer's model id.
        digest_model: The digest's model id.
        gate_model: The relevance gate's model id.
        prompt_version: The scorer prompt's version.
        digest_prompt_version: The digest prompt's version.
        relevance_prompt_version: The gate prompt's version.
        seed: The sampling seed sent to the models.
        extra: Further versions, added after the fixed keys in their own order.

    Returns:
        The block, ``git_sha`` first, then the fixed keys, then `extra`.
    """
    block: dict[str, Any] = {
        "git_sha": git_sha(),
        "scoring_model": scoring_model,
        "digest_model": digest_model,
        "gate_model": gate_model,
        "prompt_version": prompt_version,
        "digest_prompt_version": digest_prompt_version,
        "relevance_prompt_version": relevance_prompt_version,
        "seed": seed,
    }
    if extra:
        block.update(extra)
    return block
