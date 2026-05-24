from __future__ import annotations

import dataclasses
import json
import re
import shutil
from pathlib import Path
from typing import Any

from text2kb.filtering import strip_inline_markup


HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
ANCHOR_RE = re.compile(r'<span\s+id="([^"]+)"\s*></span>')
NUMBERED_TITLE_RE = re.compile(r"^(\d+(?:\.\d+)*)\b")
CHAPTER_RE = re.compile(r"^Chapter\s+(\d+)\b", re.IGNORECASE)
SEMANTIC_MARKER_RE = re.compile(
    r"(?=(?:^|\n)(?:<span[^>]*></span>)?\s*(?:\*\*)?"
    r"(?:Definition|Proposition|Theorem|Corollary|Lemma|Algorithm|Remark)\s+\d+(?:\.\d+)*\b)",
    re.MULTILINE,
)
TOC_ARTIFACT_RE = re.compile(
    r"^[ \t]*(?:(?:\*\*)?[ \t]*(?:\d+(?:\.\d+)*\.[ \t]*)?[A-Z][^|\n]{0,80}?\*{0,2}\.{8,}\*{0,2}[ \t]*(?:\d+(?:\.\d+)*\.?[ \t]*)?[A-Z]?[^\n]*|\*\*\.{8,}\*\*[^\n]*)$",
    re.MULTILINE,
)


@dataclasses.dataclass
class ChunkingConfig:
    max_chars: int = 6000
    min_semantic_chars: int = 900
    short_context_chars: int = 900
    attach_parent_context: bool = True
    clean_toc_artifacts: bool = True
    semantic_split: bool = True
    repair_heading_paths: bool = True
    clean_output: bool = True


def load_chunking_config(config: dict[str, Any] | ChunkingConfig | None) -> ChunkingConfig:
    if config is None:
        return ChunkingConfig()
    if isinstance(config, ChunkingConfig):
        return config
    return ChunkingConfig(**config)


def parse_sections(markdown: str, config: ChunkingConfig | None = None) -> list[dict[str, Any]]:
    config = config or ChunkingConfig()
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    char_pos = 0
    hierarchy = NumberedHierarchy()

    for line in markdown.splitlines():
        match = HEADING_RE.match(line)
        if match and len(match.group(1)) <= 4:
            if current and current["body"].strip():
                current["end_char"] = char_pos
                current["body"] = postprocess_body(current["body"], config)
                sections.append(current)

            raw_title = match.group(2).strip()
            anchor_match = ANCHOR_RE.search(raw_title)
            title = strip_inline_markup(raw_title)
            heading_path = hierarchy.push(title) if config.repair_heading_paths else [title]
            current = {
                "level": len(match.group(1)),
                "title": title,
                "heading_path": heading_path,
                "page_anchor": anchor_match.group(1) if anchor_match else "",
                "start_char": char_pos,
                "body": "",
            }
        elif current:
            current["body"] += line + "\n"
        char_pos += len(line) + 1

    if current and current["body"].strip():
        current["end_char"] = char_pos
        current["body"] = postprocess_body(current["body"], config)
        sections.append(current)
    return sections


class NumberedHierarchy:
    def __init__(self) -> None:
        self.chapter: str | None = None
        self.chapter_title: str | None = None
        self.numbered: dict[int, str] = {}

    def push(self, title: str) -> list[str]:
        chapter = CHAPTER_RE.match(title)
        if chapter:
            self.chapter = f"Chapter {chapter.group(1)}"
            self.chapter_title = None
            self.numbered.clear()
            return [self.chapter]

        numbered = NUMBERED_TITLE_RE.match(title)
        if numbered:
            number = numbered.group(1)
            top = number.split(".")[0]
            if self.chapter != f"Chapter {top}":
                self.chapter = f"Chapter {top}"
                self.chapter_title = None
                self.numbered.clear()
            depth = number.count(".") + 1
            for key in list(self.numbered):
                if key >= depth:
                    self.numbered.pop(key)
            self.numbered[depth] = title
            path = [self.chapter] if self.chapter else []
            if self.chapter_title:
                path.append(self.chapter_title)
            path.extend(self.numbered[i] for i in sorted(self.numbered) if i <= depth)
            return path

        if self.chapter:
            if self.chapter_title is None and not self.numbered:
                self.chapter_title = title
                return [self.chapter, title]
            return self.base_path() + [title]
        return [title]

    def base_path(self) -> list[str]:
        path = [self.chapter] if self.chapter else []
        if self.chapter_title:
            path.append(self.chapter_title)
        path.extend(self.numbered[i] for i in sorted(self.numbered))
        return path


def postprocess_body(body: str, config: ChunkingConfig) -> str:
    body = body.strip()
    if config.clean_toc_artifacts:
        body = TOC_ARTIFACT_RE.sub("", body)
        body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip()


def chunk_section_body(body: str, config: ChunkingConfig) -> list[str]:
    if not body.strip():
        return []
    if config.semantic_split:
        semantic = semantic_chunks(body, config)
        if semantic:
            return semantic
    return paragraph_chunks(body, config.max_chars)


def semantic_chunks(body: str, config: ChunkingConfig) -> list[str]:
    starts = [m.start() for m in SEMANTIC_MARKER_RE.finditer(body)]
    if not starts:
        return []
    starts = sorted(set([0] + starts + [len(body)]))
    blocks = [body[starts[i] : starts[i + 1]].strip() for i in range(len(starts) - 1)]
    blocks = [block for block in blocks if block]
    if len(blocks) <= 1:
        return []

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for block in blocks:
        block_len = len(block)
        if current and current_len + block_len + 2 > config.max_chars and current_len >= config.min_semantic_chars:
            chunks.append("\n\n".join(current))
            current = []
            current_len = 0
        if block_len > config.max_chars:
            if current:
                chunks.append("\n\n".join(current))
                current = []
                current_len = 0
            chunks.extend(paragraph_chunks(block, config.max_chars))
            continue
        current.append(block)
        current_len += block_len + 2
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def paragraph_chunks(text: str, max_chars: int) -> list[str]:
    paragraphs = re.split(r"\n\s*\n", text.strip())
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for paragraph in paragraphs:
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if current and current_len + len(paragraph) + 2 > max_chars:
            chunks.append("\n\n".join(current))
            current = []
            current_len = 0
        if len(paragraph) > max_chars:
            if current:
                chunks.append("\n\n".join(current))
                current = []
                current_len = 0
            chunks.extend(split_long_paragraph(paragraph, max_chars))
            continue
        current.append(paragraph)
        current_len += len(paragraph) + 2
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def split_long_paragraph(paragraph: str, max_chars: int) -> list[str]:
    parts = []
    start = 0
    while start < len(paragraph):
        end = min(start + max_chars, len(paragraph))
        if end < len(paragraph):
            boundary = paragraph.rfind(" ", start, end)
            if boundary > start + max_chars // 2:
                end = boundary
        parts.append(paragraph[start:end].strip())
        start = end
    return [part for part in parts if part]


def nearest_parent_context(sections: list[dict[str, Any]], index: int, config: ChunkingConfig) -> str:
    if not config.attach_parent_context:
        return ""
    current = sections[index]
    current_path = current.get("heading_path", [])
    for previous in reversed(sections[:index]):
        previous_body = previous.get("body", "").strip()
        previous_path = previous.get("heading_path", [])
        if not previous_body or len(previous_body) > config.short_context_chars:
            continue
        if len(previous_path) < len(current_path) and current_path[: len(previous_path)] == previous_path:
            return previous_body
    return ""


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")


def reset_generated_chunks(vault_dir: Path) -> None:
    chunks_dir = vault_dir / "chunks"
    if chunks_dir.exists():
        shutil.rmtree(chunks_dir)
    for path in [vault_dir / "chunks.md", vault_dir / "manifest.jsonl"]:
        path.unlink(missing_ok=True)
