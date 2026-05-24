from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import re
import shlex
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from text2kb.chunking import (
    ChunkingConfig,
    chunk_section_body,
    nearest_parent_context,
    parse_sections as parse_markdown_sections,
    reset_generated_chunks,
)
from text2kb.filtering import classify_chunk, normalize_ascii, strip_inline_markup


HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
ANCHOR_RE = re.compile(r'<span\s+id="([^"]+)"\s*></span>')
MARKDOWN_LINK_UNSAFE_RE = re.compile(r"[^a-z0-9]+")
DEFAULT_PROMPT_TEMPLATE = Path(__file__).resolve().parents[1] / "prompts" / "extract_chunk.md"
DEFAULT_MERGE_PROMPT_TEMPLATE = Path(__file__).resolve().parents[1] / "prompts" / "merge_concepts.md"
DEFAULT_ORGANIZE_PROMPT_TEMPLATE = Path(__file__).resolve().parents[1] / "prompts" / "organize_wiki.md"
DEFAULT_RENDER_PROMPT_TEMPLATE = Path(__file__).resolve().parents[1] / "prompts" / "render_wiki_page.md"


def slugify(value: str) -> str:
    value = strip_inline_markup(value).lower()
    value = normalize_ascii(value)
    value = value.replace("*", " ")
    value = MARKDOWN_LINK_UNSAFE_RE.sub("-", value)
    return value.strip("-") or "untitled"


def yaml_scalar(value: Any) -> str:
    if value is None:
        return '""'
    text = str(value).replace('"', '\\"')
    return f'"{text}"'


def chunk_text(text: str, max_chars: int) -> list[str]:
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


def parse_sections(markdown: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    heading_stack: list[str] = []
    char_pos = 0

    for line in markdown.splitlines():
        match = HEADING_RE.match(line)
        if match and len(match.group(1)) <= 4:
            if current and current["body"].strip():
                current["end_char"] = char_pos
                sections.append(current)

            level = len(match.group(1))
            raw_title = match.group(2).strip()
            anchor_match = ANCHOR_RE.search(raw_title)
            title = strip_inline_markup(raw_title)
            heading_stack = heading_stack[: level - 1]
            heading_stack.append(title)
            current = {
                "level": level,
                "title": title,
                "heading_path": list(heading_stack),
                "page_anchor": anchor_match.group(1) if anchor_match else "",
                "start_char": char_pos,
                "body": "",
            }
        elif current:
            current["body"] += line + "\n"
        char_pos += len(line) + 1

    if current and current["body"].strip():
        current["end_char"] = char_pos
        sections.append(current)
    return sections


def prepare_chunks(
    source: Path,
    vault_dir: Path,
    max_chars: int | None = 6000,
    chunking_config: ChunkingConfig | None = None,
) -> list[dict[str, Any]]:
    config = chunking_config or ChunkingConfig(max_chars=max_chars or 6000)
    if max_chars is not None:
        config.max_chars = max_chars
    markdown = source.read_text(encoding="utf-8")
    if config.clean_output:
        reset_generated_chunks(vault_dir)
    chunks_dir = vault_dir / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, Any]] = []
    sections = parse_markdown_sections(markdown, config)

    for section_index, section in enumerate(sections, start=1):
        body_chunks = chunk_section_body(section["body"], config)
        context_before = nearest_parent_context(sections, section_index - 1, config)
        for part_index, body in enumerate(body_chunks, start=1):
            base_slug = slugify(section["title"])
            chunk_id = f"{section_index:04d}-{base_slug}"
            if len(body_chunks) > 1:
                chunk_id = f"{chunk_id}-part-{part_index:02d}"
            rel_path = Path("chunks") / f"{chunk_id}.md"
            metadata = {
                "chunk_id": chunk_id,
                "source_file": source.name,
                "title": section["title"],
                "heading_path": section["heading_path"],
                "page_anchor": section["page_anchor"],
                "part": part_index,
                "parts": len(body_chunks),
                "char_start": section["start_char"],
                "char_end": section.get("end_char", section["start_char"] + len(body)),
                "source_path": rel_path.as_posix(),
                "context_before": context_before,
                "content_hash": chunk_content_hash(body, context_before),
            }
            (vault_dir / rel_path).write_text(render_chunk(metadata, body), encoding="utf-8")
            manifest.append(metadata)

    write_jsonl(vault_dir / "manifest.jsonl", manifest)
    write_chunk_index(vault_dir, manifest)
    return manifest


def render_chunk(metadata: dict[str, Any], body: str) -> str:
    lines = ["---"]
    for key in ["chunk_id", "source_file", "title", "page_anchor", "part", "parts", "char_start", "char_end"]:
        lines.append(f"{key}: {yaml_scalar(metadata[key])}")
    lines.append("heading_path:")
    for item in metadata["heading_path"]:
        lines.append(f"  - {yaml_scalar(item)}")
    if metadata.get("context_before"):
        lines.append("context_before: |")
        for line in str(metadata["context_before"]).splitlines():
            lines.append(f"  {line}")
    lines.extend(["---", "", f"# {metadata['title']}", "", body.strip(), ""])
    return "\n".join(lines)


def write_chunk_index(vault_dir: Path, manifest: list[dict[str, Any]]) -> None:
    lines = ["# Knowledge Base Chunks", ""]
    for item in manifest:
        lines.append(f"- [[{item['chunk_id']}|{item['title']}]]")
    (vault_dir / "chunks.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")


def read_manifest(vault_dir: Path) -> list[dict[str, Any]]:
    path = vault_dir / "manifest.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def chunk_content_hash(body: str, context_before: str = "") -> str:
    digest = hashlib.sha256()
    digest.update(context_before.encode("utf-8"))
    digest.update(b"\n---BODY---\n")
    digest.update(body.encode("utf-8"))
    return digest.hexdigest()


def write_skip_manifest(vault_dir: Path, skipped: list[dict[str, Any]]) -> None:
    path = vault_dir / "kb" / "skipped.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    if skipped:
        write_jsonl(path, skipped)
    else:
        path.write_text("", encoding="utf-8")


def save_failed_llm_artifacts(vault_dir: Path, chunk_id: str, prompt: str, output: str) -> None:
    failed_dir = vault_dir / "kb" / "failed"
    failed_dir.mkdir(parents=True, exist_ok=True)
    (failed_dir / f"{chunk_id}.prompt.md").write_text(prompt, encoding="utf-8")
    (failed_dir / f"{chunk_id}.output.txt").write_text(output, encoding="utf-8")


def build_extraction_prompt(
    chunk_text_value: str,
    metadata: dict[str, Any],
    prompt_template_path: Path = DEFAULT_PROMPT_TEMPLATE,
) -> str:
    template = prompt_template_path.read_text(encoding="utf-8")
    return (
        template.replace("{{metadata_json}}", json.dumps(metadata, ensure_ascii=False, indent=2))
        .replace("{{chunk_markdown}}", chunk_text_value)
    )


def render_prompt_template(prompt_template_path: Path, values: dict[str, str]) -> str:
    template = prompt_template_path.read_text(encoding="utf-8")
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    return template


def extract_json_object(output: str) -> dict[str, Any]:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", output, flags=re.DOTALL)
    candidates = [fenced.group(1)] if fenced else []
    stripped = output.strip()
    if stripped:
        candidates.append(stripped)
    first = output.find("{")
    last = output.rfind("}")
    if first != -1 and last != -1 and first < last:
        candidates.append(output[first : last + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("Model output did not contain a valid JSON object")


def run_llm(prompt: str, llm_command: str, timeout: int = 300) -> str:
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as handle:
        handle.write(prompt)
        prompt_file = Path(handle.name)
    try:
        try:
            if "{prompt_file}" in llm_command:
                command = llm_command.format(prompt_file=shlex.quote(str(prompt_file)))
                result = subprocess.run(
                    command,
                    shell=True,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=timeout,
                    check=False,
                )
            elif should_run_with_shell_stdin(llm_command):
                result = subprocess.run(
                    llm_command,
                    input=prompt,
                    shell=True,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=timeout,
                    check=False,
                )
            else:
                args = shlex.split(llm_command) + [prompt]
                result = subprocess.run(
                    args,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=timeout,
                    check=False,
                )
        except FileNotFoundError as exc:
            missing = shlex.split(llm_command)[0] if llm_command.strip() else llm_command
            raise RuntimeError(
                f"LLM command not found: {missing!r}. If this is a shell alias or function, "
                "wrap it in bash and use the {prompt_file} placeholder, for example: "
                """--llm-command 'bash -ic '"'"'claude-glm -p "$(cat "$1")"'"'"' _ {prompt_file}'"""
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"LLM command timed out after {timeout} seconds: {llm_command}") from exc
        if result.returncode != 0:
            raise RuntimeError(f"LLM command failed with code {result.returncode}:\n{result.stderr}")
        return result.stdout
    finally:
        prompt_file.unlink(missing_ok=True)


def should_run_with_shell_stdin(llm_command: str) -> bool:
    return re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]*=", llm_command) is not None


@dataclasses.dataclass
class ExtractionRecord:
    chunk_id: str
    title: str
    source_path: str
    payload: dict[str, Any]
    content_hash: str = ""

    def to_json(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "ExtractionRecord":
        return cls(
            chunk_id=data["chunk_id"],
            title=data["title"],
            source_path=data["source_path"],
            payload=data["payload"],
            content_hash=data.get("content_hash", ""),
        )


def extract_chunks(
    vault_dir: Path,
    llm_command: str,
    limit: int | None = None,
    force: bool = False,
    prompt_template: Path = DEFAULT_PROMPT_TEMPLATE,
    timeout: float = 300,
) -> None:
    raw_dir = vault_dir / "kb" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest(vault_dir)
    skipped = []
    processed = 0
    for metadata in manifest:
        decision, reason = classify_chunk(metadata)
        if decision == "skip":
            skipped.append(
                {
                    "chunk_id": metadata["chunk_id"],
                    "title": metadata["title"],
                    "source_path": metadata["source_path"],
                    "reason": reason,
                }
            )
            print(f"Skipping {metadata['chunk_id']} ({reason}): {metadata['title']}")
            continue
        if limit is not None and processed >= limit:
            break
        out_path = raw_dir / f"{metadata['chunk_id']}.json"
        if out_path.exists() and not force:
            existing = ExtractionRecord.from_json(json.loads(out_path.read_text(encoding="utf-8")))
            if existing.content_hash and existing.content_hash == metadata.get("content_hash", ""):
                print(f"Already processed {metadata['chunk_id']}: {metadata['title']}")
                continue
            print(f"Reprocessing stale extraction {metadata['chunk_id']}: {metadata['title']}")
        chunk_markdown = (vault_dir / metadata["source_path"]).read_text(encoding="utf-8")
        prompt = build_extraction_prompt(chunk_markdown, metadata, prompt_template)
        try:
            output = run_llm(prompt, llm_command, timeout=timeout)
        except TimeoutError as exc:
            save_failed_llm_artifacts(vault_dir, metadata["chunk_id"], prompt, "")
            raise TimeoutError(
                f"LLM extraction timed out for {metadata['chunk_id']} ({metadata['title']}) after {timeout} seconds. "
                f"Saved prompt under {vault_dir / 'kb' / 'failed'}."
            ) from exc
        try:
            payload = extract_json_object(output)
        except ValueError as exc:
            save_failed_llm_artifacts(vault_dir, metadata["chunk_id"], prompt, output)
            raise ValueError(
                f"Model output for {metadata['chunk_id']} did not contain valid JSON. "
                f"Saved prompt/output under {vault_dir / 'kb' / 'failed'}."
            ) from exc
        record = ExtractionRecord(
            chunk_id=metadata["chunk_id"],
            title=metadata["title"],
            source_path=metadata["source_path"],
            payload=payload,
            content_hash=metadata.get("content_hash", ""),
        )
        out_path.write_text(json.dumps(record.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
        processed += 1
    write_skip_manifest(vault_dir, skipped)


def load_extractions(vault_dir: Path) -> list[ExtractionRecord]:
    raw_dir = vault_dir / "kb" / "raw"
    if not raw_dir.exists():
        return []
    records = []
    for path in sorted(raw_dir.glob("*.json")):
        records.append(ExtractionRecord.from_json(json.loads(path.read_text(encoding="utf-8"))))
    return records


def extraction_records_for_prompt(records: list[ExtractionRecord]) -> list[dict[str, Any]]:
    return [record.to_json() for record in records]


def merge_concepts(
    vault_dir: Path,
    llm_command: str,
    prompt_template: Path = DEFAULT_MERGE_PROMPT_TEMPLATE,
    timeout: float = 300,
) -> dict[str, Any]:
    records = load_extractions(vault_dir)
    prompt = render_prompt_template(
        prompt_template,
        {
            "raw_extractions_json": json.dumps(extraction_records_for_prompt(records), ensure_ascii=False, indent=2),
        },
    )
    payload = extract_json_object(run_llm(prompt, llm_command, timeout=timeout))
    if not isinstance(payload.get("canonical_concepts"), list):
        raise ValueError("merge_concepts output must contain canonical_concepts list")
    out_path = vault_dir / "kb" / "canonical.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def load_canonical(vault_dir: Path) -> dict[str, Any]:
    return json.loads((vault_dir / "kb" / "canonical.json").read_text(encoding="utf-8"))


def organize_wiki_llm(
    vault_dir: Path,
    llm_command: str,
    prompt_template: Path = DEFAULT_ORGANIZE_PROMPT_TEMPLATE,
    timeout: float = 300,
) -> dict[str, Any]:
    canonical = load_canonical(vault_dir)
    prompt = render_prompt_template(
        prompt_template,
        {
            "canonical_json": json.dumps(canonical, ensure_ascii=False, indent=2),
        },
    )
    payload = extract_json_object(run_llm(prompt, llm_command, timeout=timeout))
    if not isinstance(payload.get("folders"), list):
        raise ValueError("organize_wiki_llm output must contain folders list")
    if not isinstance(payload.get("links", []), list):
        raise ValueError("organize_wiki_llm output links must be a list")
    out_path = vault_dir / "kb" / "organization.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def load_organization(vault_dir: Path) -> dict[str, Any]:
    return json.loads((vault_dir / "kb" / "organization.json").read_text(encoding="utf-8"))


def folder_for_page(page_id: str, organization: dict[str, Any], concept_type_value: str = "") -> str:
    for folder_spec in organization.get("folders", []):
        if page_id in folder_spec.get("pages", []):
            return folder_spec.get("folder", "concepts")
    return concept_folder(concept_type_value)


def evidence_for_concept(concept: dict[str, Any], records: list[ExtractionRecord]) -> list[dict[str, Any]]:
    source_chunks = set(concept.get("source_chunks", []))
    if not source_chunks:
        source_chunks = {item.get("chunk_id") for item in concept.get("merged_from", [])}
    evidence = []
    for record in records:
        if not source_chunks or record.chunk_id in source_chunks:
            evidence.append(record.to_json())
    return evidence


def render_wiki_llm(
    vault_dir: Path,
    llm_command: str,
    prompt_template: Path = DEFAULT_RENDER_PROMPT_TEMPLATE,
    timeout: float = 300,
) -> None:
    records = load_extractions(vault_dir)
    canonical = load_canonical(vault_dir)
    organization = load_organization(vault_dir)
    wiki_dir = vault_dir / "wiki"
    wiki_dir.mkdir(parents=True, exist_ok=True)

    for concept in canonical.get("canonical_concepts", []):
        page_id = concept["id"]
        folder = folder_for_page(page_id, organization, concept.get("type", ""))
        out_dir = wiki_dir / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        prompt = render_prompt_template(
            prompt_template,
            {
                "concept_json": json.dumps(concept, ensure_ascii=False, indent=2),
                "organization_json": json.dumps(organization, ensure_ascii=False, indent=2),
                "evidence_json": json.dumps(evidence_for_concept(concept, records), ensure_ascii=False, indent=2),
            },
        )
        markdown = extract_markdown_page(run_llm(prompt, llm_command, timeout=timeout))
        (out_dir / f"{page_id}.md").write_text(markdown.rstrip() + "\n", encoding="utf-8")

    write_llm_wiki_index(wiki_dir, canonical, organization)


def extract_markdown_page(output: str) -> str:
    fenced = re.search(r"```(?:markdown|md)?\s*(.*?)\s*```", output, flags=re.DOTALL)
    return fenced.group(1).strip() if fenced else output.strip()


def write_llm_wiki_index(wiki_dir: Path, canonical: dict[str, Any], organization: dict[str, Any]) -> None:
    concepts_by_id = {concept["id"]: concept for concept in canonical.get("canonical_concepts", [])}
    lines = ["# Knowledge Base Wiki", ""]
    for folder_spec in organization.get("folders", []):
        folder = folder_spec.get("folder", "concepts")
        lines.extend([f"## {folder.title()}", ""])
        for page_id in folder_spec.get("pages", []):
            concept = concepts_by_id.get(page_id, {"title": page_id})
            lines.append(f"- [[{page_id}|{concept['title']}]]")
        lines.append("")
    (wiki_dir / "index.md").write_text("\n".join(lines), encoding="utf-8")


def concept_folder(concept_type: str) -> str:
    normalized = concept_type.strip().lower()
    if normalized in {"method", "algorithm"}:
        return "methods"
    if normalized == "experiment":
        return "experiments"
    if normalized in {"result", "claim", "theorem"}:
        return "results"
    if normalized == "implementation_detail":
        return "implementation"
    if normalized == "problem":
        return "problems"
    if normalized in {"quote", "recommendation", "event"}:
        return "sources"
    return "concepts"


def build_wiki(vault_dir: Path) -> None:
    records = load_extractions(vault_dir)
    wiki_dir = vault_dir / "wiki"
    wiki_dir.mkdir(parents=True, exist_ok=True)
    concepts: dict[str, dict[str, Any]] = {}
    claims_by_concept: dict[str, list[dict[str, str]]] = defaultdict(list)

    for record in records:
        for concept in record.payload.get("concepts", []):
            name = str(concept.get("name", "")).strip()
            if not name:
                continue
            slug = slugify(name)
            entry = concepts.setdefault(
                slug,
                {
                    "name": name,
                    "type": concept.get("type", "concept"),
                    "definitions": [],
                    "summaries": [],
                    "aliases": set(),
                    "related": set(),
                    "sources": [],
                },
            )
            append_unique(entry["definitions"], concept.get("definition", ""))
            append_unique(entry["summaries"], concept.get("summary", ""))
            entry["aliases"].update(filter(None, concept.get("aliases", [])))
            entry["related"].update(filter(None, concept.get("related", [])))
            entry["sources"].append({"chunk_id": record.chunk_id, "title": record.title})

        for claim in record.payload.get("claims", []):
            statement = str(claim.get("statement", "")).strip()
            if not statement:
                continue
            target_names = claim.get("concepts", []) or ["General source claims"]
            for target in target_names:
                claims_by_concept[slugify(str(target))].append(
                    {"statement": statement, "chunk_id": record.chunk_id, "title": record.title}
                )

    for slug, concept in concepts.items():
        folder = wiki_dir / concept_folder(str(concept["type"]))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{slug}.md").write_text(render_wiki_page(concept, claims_by_concept.get(slug, [])), encoding="utf-8")

    write_wiki_index(wiki_dir, concepts)


def append_unique(values: list[str], value: Any) -> None:
    text = str(value or "").strip()
    if text and text not in values:
        values.append(text)


def render_wiki_page(concept: dict[str, Any], claims: list[dict[str, str]]) -> str:
    aliases = sorted(concept["aliases"])
    related = sorted(concept["related"])
    lines = [
        "---",
        f"title: {yaml_scalar(concept['name'])}",
        f"type: {yaml_scalar(concept['type'])}",
        "aliases:",
    ]
    lines.extend(f"  - {yaml_scalar(alias)}" for alias in aliases)
    lines.extend(["---", "", f"# {concept['name']}", ""])
    if concept["definitions"]:
        lines.extend(["## Definition", ""])
        lines.extend(f"- {definition}" for definition in concept["definitions"])
        lines.append("")
    if concept["summaries"]:
        lines.extend(["## Notes", ""])
        lines.extend(f"- {summary}" for summary in concept["summaries"])
        lines.append("")
    if claims:
        lines.extend(["## Claims", ""])
        seen_claims = set()
        for claim in claims:
            key = claim["statement"]
            if key in seen_claims:
                continue
            seen_claims.add(key)
            lines.append(f"- {claim['statement']} [[{claim['chunk_id']}|source]]")
        lines.append("")
    if related:
        lines.extend(["## Related", ""])
        lines.extend(f"- [[{name}]]" for name in related)
        lines.append("")
    lines.extend(["## Sources", ""])
    seen_sources = set()
    for source in concept["sources"]:
        key = source["chunk_id"]
        if key in seen_sources:
            continue
        seen_sources.add(key)
        lines.append(f"- [[{source['chunk_id']}|{source['title']}]]")
    lines.append("")
    return "\n".join(lines)


def write_wiki_index(wiki_dir: Path, concepts: dict[str, dict[str, Any]]) -> None:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for slug, concept in concepts.items():
        grouped[concept_folder(str(concept["type"]))].append({"slug": slug, **concept})
    lines = ["# Knowledge Base Wiki", ""]
    for folder in sorted(grouped):
        lines.extend([f"## {folder.title()}", ""])
        for concept in sorted(grouped[folder], key=lambda item: str(item["name"]).lower()):
            lines.append(f"- [[{concept['slug']}|{concept['name']}]]")
        lines.append("")
    (wiki_dir / "index.md").write_text("\n".join(lines), encoding="utf-8")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build an Obsidian text knowledge base.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare", help="Split Markdown into Obsidian chunks.")
    prepare.add_argument("source", type=Path)
    prepare.add_argument("--vault", type=Path, default=Path("text2kb_vault"))
    prepare.add_argument("--max-chars", type=int, default=6000)

    extract = subparsers.add_parser("extract", help="Run LLM extraction over prepared chunks.")
    extract.add_argument("--vault", type=Path, default=Path("text2kb_vault"))
    extract.add_argument("--llm-command", default="claude-glm -p")
    extract.add_argument("--prompt-template", type=Path, default=DEFAULT_PROMPT_TEMPLATE)
    extract.add_argument("--timeout", type=float, default=300)
    extract.add_argument("--limit", type=int)
    extract.add_argument("--force", action="store_true")

    merge = subparsers.add_parser("merge", help="Use the LLM to merge raw extractions into canonical concepts.")
    merge.add_argument("--vault", type=Path, default=Path("text2kb_vault"))
    merge.add_argument("--llm-command", default="claude-glm -p")
    merge.add_argument("--prompt-template", type=Path, default=DEFAULT_MERGE_PROMPT_TEMPLATE)
    merge.add_argument("--timeout", type=float, default=300)

    organize = subparsers.add_parser("organize", help="Use the LLM to organize canonical concepts into wiki folders.")
    organize.add_argument("--vault", type=Path, default=Path("text2kb_vault"))
    organize.add_argument("--llm-command", default="claude-glm -p")
    organize.add_argument("--prompt-template", type=Path, default=DEFAULT_ORGANIZE_PROMPT_TEMPLATE)
    organize.add_argument("--timeout", type=float, default=300)

    render = subparsers.add_parser("render-wiki", help="Use the LLM to render final Obsidian wiki pages.")
    render.add_argument("--vault", type=Path, default=Path("text2kb_vault"))
    render.add_argument("--llm-command", default="claude-glm -p")
    render.add_argument("--prompt-template", type=Path, default=DEFAULT_RENDER_PROMPT_TEMPLATE)
    render.add_argument("--timeout", type=float, default=300)

    wiki = subparsers.add_parser("build-wiki", help="Generate wiki pages from extraction JSON.")
    wiki.add_argument("--vault", type=Path, default=Path("text2kb_vault"))

    all_cmd = subparsers.add_parser("all", help="Prepare chunks and run the full LLM-driven wiki pipeline.")
    all_cmd.add_argument("source", type=Path)
    all_cmd.add_argument("--vault", type=Path, default=Path("text2kb_vault"))
    all_cmd.add_argument("--max-chars", type=int, default=6000)
    all_cmd.add_argument("--llm-command", default="claude-glm -p")
    all_cmd.add_argument("--timeout", type=float, default=300)
    all_cmd.add_argument("--prompt-template", type=Path, default=DEFAULT_PROMPT_TEMPLATE)
    all_cmd.add_argument("--merge-prompt-template", type=Path, default=DEFAULT_MERGE_PROMPT_TEMPLATE)
    all_cmd.add_argument("--organize-prompt-template", type=Path, default=DEFAULT_ORGANIZE_PROMPT_TEMPLATE)
    all_cmd.add_argument("--render-prompt-template", type=Path, default=DEFAULT_RENDER_PROMPT_TEMPLATE)
    all_cmd.add_argument("--limit", type=int)
    all_cmd.add_argument("--force", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.command == "prepare":
        manifest = prepare_chunks(args.source, args.vault, max_chars=args.max_chars)
        print(f"Wrote {len(manifest)} chunks to {args.vault / 'chunks'}")
    elif args.command == "extract":
        extract_chunks(args.vault, args.llm_command, limit=args.limit, force=args.force, prompt_template=args.prompt_template, timeout=args.timeout)
        print(f"Wrote extraction JSON to {args.vault / 'kb' / 'raw'}")
    elif args.command == "merge":
        merge_concepts(args.vault, args.llm_command, prompt_template=args.prompt_template, timeout=args.timeout)
        print(f"Wrote canonical registry to {args.vault / 'kb' / 'canonical.json'}")
    elif args.command == "organize":
        organize_wiki_llm(args.vault, args.llm_command, prompt_template=args.prompt_template, timeout=args.timeout)
        print(f"Wrote wiki organization to {args.vault / 'kb' / 'organization.json'}")
    elif args.command == "render-wiki":
        render_wiki_llm(args.vault, args.llm_command, prompt_template=args.prompt_template, timeout=args.timeout)
        print(f"Wrote LLM-rendered wiki pages to {args.vault / 'wiki'}")
    elif args.command == "build-wiki":
        build_wiki(args.vault)
        print(f"Wrote wiki pages to {args.vault / 'wiki'}")
    elif args.command == "all":
        manifest = prepare_chunks(args.source, args.vault, max_chars=args.max_chars)
        print(f"Wrote {len(manifest)} chunks to {args.vault / 'chunks'}")
        extract_chunks(args.vault, args.llm_command, limit=args.limit, force=args.force, prompt_template=args.prompt_template, timeout=args.timeout)
        print(f"Wrote extraction JSON to {args.vault / 'kb' / 'raw'}")
        merge_concepts(args.vault, args.llm_command, prompt_template=args.merge_prompt_template, timeout=args.timeout)
        print(f"Wrote canonical registry to {args.vault / 'kb' / 'canonical.json'}")
        organize_wiki_llm(args.vault, args.llm_command, prompt_template=args.organize_prompt_template, timeout=args.timeout)
        print(f"Wrote wiki organization to {args.vault / 'kb' / 'organization.json'}")
        render_wiki_llm(args.vault, args.llm_command, prompt_template=args.render_prompt_template, timeout=args.timeout)
        print(f"Wrote LLM-rendered wiki pages to {args.vault / 'wiki'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
