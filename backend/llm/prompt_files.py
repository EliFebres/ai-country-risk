"""Read one prompt template from `backend/llm/prompts/`, exactly as it is on disk.

Every prompt's text lives in its own `.txt` file there. The text is hashed into
the versions every row is stamped with and every cache is keyed on, so the
loader changes nothing: no stripping, no newline translation. A file checked
out with Windows line endings would move every hash, so a carriage return is
refused rather than quietly removed (`.gitattributes` pins the folder to LF).
"""
from pathlib import Path

PROMPTS_DIR = Path(__file__).with_name("prompts")


def path_of(name: str) -> Path:
    """Where the prompt called `name` lives."""
    return PROMPTS_DIR / f"{name}.txt"


def load(name: str) -> str:
    """The prompt called `name`, byte for byte. Raises if it is missing, empty or not LF."""
    path = path_of(name)
    with open(path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    return checked(text, str(path))


def checked(text: str, where: str) -> str:
    """`text` if it can be a prompt; raises on an empty one or a carriage return."""
    if not text:
        raise ValueError(f"prompt file {where} is empty")
    if "\r" in text:
        raise ValueError(f"prompt file {where} contains a carriage return; prompts are LF only "
                         "(see .gitattributes), and a CRLF copy would change every prompt hash")
    return text
