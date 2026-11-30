"""Read one prompt template from `backend/llm/prompts/`, exactly as it is on disk.

The text is hashed into every version stamp and cache key, so the loader changes nothing:
no stripping, no newline translation, and a carriage return is refused rather than removed.
"""

from __future__ import annotations

from pathlib import Path

PROMPTS_DIR = Path(__file__).with_name("prompts")


def path_of(name: str) -> Path:
    """Return where the prompt called `name` lives.

    Args:
        name: The prompt's file name without `.txt`.

    Returns:
        The path of `prompts/<name>.txt`.
    """
    return PROMPTS_DIR / f"{name}.txt"


def load(name: str) -> str:
    """Return the prompt called `name`, byte for byte.

    Args:
        name: The prompt's file name without `.txt`.

    Returns:
        The file's text, unchanged.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is empty or contains a carriage return.
    """
    path = path_of(name)
    with open(path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    return checked(text, str(path))


def checked(text: str, where: str) -> str:
    """Return `text` unchanged if it can be a prompt.

    A CRLF copy would move every hash, so it is refused (`.gitattributes` pins the folder to LF).

    Args:
        text: The prompt text as read.
        where: Where it came from, for the error message.

    Returns:
        `text`, unchanged.

    Raises:
        ValueError: If `text` is empty or contains a carriage return.
    """
    if not text:
        raise ValueError(f"prompt file {where} is empty")
    if "\r" in text:
        raise ValueError(f"prompt file {where} contains a carriage return; prompts are LF only "
                         "(see .gitattributes), and a CRLF copy would change every prompt hash")
    return text
