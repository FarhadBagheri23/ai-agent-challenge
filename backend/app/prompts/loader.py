from functools import lru_cache
from pathlib import Path

TEMPLATES = (Path(__file__).parent / "templates").resolve()


@lru_cache
def load_prompt(name: str) -> str:
    """Prompts are .md files you can diff and review, not Python strings."""
    path = (TEMPLATES / f"{name}.md").resolve()
    if path.parent != TEMPLATES:  # a name is never allowed to walk out of here
        raise ValueError(f"invalid prompt name: {name!r}")
    return path.read_text(encoding="utf-8").strip()


def render(name: str, **values: str) -> str:
    """`{{placeholder}}` substitution only. Not str.format: prompts are full of
    braces, and no template engine is worth a dependency here."""
    text = load_prompt(name)
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text
