from __future__ import annotations

import re
import unicodedata
from typing import Any


def strip_inline_markup(value: str) -> str:
    value = re.sub(r"<[^>]+>", "", value)
    value = re.sub(r"\*\*([^*]+)\*\*", r"\1", value)
    value = re.sub(r"\*([^*]+)\*", r"\1", value)
    value = re.sub(r"`([^`]+)`", r"\1", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def normalize_ascii(value: str) -> str:
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")


def classify_chunk(metadata: dict[str, Any]) -> tuple[str, str]:
    title = strip_inline_markup(str(metadata.get("title", ""))).lower()
    normalized_title = normalize_ascii(title)
    heading_path = " ".join(strip_inline_markup(str(item)).lower() for item in metadata.get("heading_path", []))
    text = f"{title} {heading_path}"

    front_matter_exact = {
        "research project",
        "title page",
        "cover",
        "cover page",
        "acknowledgements declaration",
        "acknowledgements",
        "declaration",
    }
    navigation_exact = {"contents", "figures", "tables", "list of figures", "list of tables"}

    if title in front_matter_exact:
        return "skip", "front_matter"
    if normalized_title in {"title", "document title"}:
        return "skip", "title_page"
    if title in navigation_exact:
        return "skip", "navigation"
    if "bibliography" in text or title.startswith("references"):
        return "skip", "references"
    return "keep", "technical"
