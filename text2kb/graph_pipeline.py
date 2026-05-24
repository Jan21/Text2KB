from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import math
import random
from pathlib import Path
from typing import Any

from text2kb.filtering import classify_chunk
from text2kb.pipeline import extract_json_object, read_manifest, render_prompt_template, run_llm, slugify, write_jsonl


DEFAULT_BASE_SCHEMA = Path(__file__).resolve().parents[1] / "prompts" / "base_graph_schema.json"
DEFAULT_SCHEMA_BATCH_PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "infer_schema_batch.md"
DEFAULT_SCHEMA_MERGE_PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "merge_domain_schema.md"
DEFAULT_GRAPH_EXTRACT_PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "extract_graph_chunk.md"
DEFAULT_GRAPH_MERGE_PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "merge_graph.md"


@dataclasses.dataclass
class SchemaInferenceConfig:
    mode: str = "map_reduce"
    sampling_mode: str = "all"
    random_proportion: float = 1.0
    seed: int = 42
    chunk_preview_chars: int = 2500
    batch_size: int = 12
    include_skipped_chunks: bool = False
    base_schema_path: Path = DEFAULT_BASE_SCHEMA


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def sample_schema_chunks(vault_dir: Path, config: SchemaInferenceConfig) -> list[dict[str, Any]]:
    rows = []
    for row in read_manifest(vault_dir):
        if not config.include_skipped_chunks and classify_chunk(row)[0] == "skip":
            continue
        rows.append(row)
    if config.sampling_mode == "all" or config.random_proportion >= 1:
        return rows
    count = max(1, math.ceil(len(rows) * max(0.0, config.random_proportion)))
    rng = random.Random(config.seed)
    return sorted(rng.sample(rows, min(count, len(rows))), key=lambda item: item["chunk_id"])


def chunk_preview(vault_dir: Path, metadata: dict[str, Any], max_chars: int) -> dict[str, Any]:
    text = (vault_dir / metadata["source_path"]).read_text(encoding="utf-8")
    return {
        "chunk_id": metadata["chunk_id"],
        "title": metadata["title"],
        "heading_path": metadata.get("heading_path", []),
        "preview": text[:max_chars],
    }


def batched(items: list[Any], size: int) -> list[list[Any]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def infer_domain_schema(
    vault_dir: Path,
    llm_command: str,
    config: SchemaInferenceConfig | None = None,
    batch_prompt: Path = DEFAULT_SCHEMA_BATCH_PROMPT,
    merge_prompt: Path = DEFAULT_SCHEMA_MERGE_PROMPT,
    timeout: float = 900,
) -> dict[str, Any]:
    config = config or SchemaInferenceConfig()
    kb_dir = vault_dir / "kb"
    raw_dir = kb_dir / "schema_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    base_schema_json = config.base_schema_path.read_text(encoding="utf-8")
    sampled = sample_schema_chunks(vault_dir, config)
    previews = [chunk_preview(vault_dir, row, config.chunk_preview_chars) for row in sampled]
    batches = [previews] if config.mode == "single" else batched(previews, config.batch_size)
    candidates = []
    for index, batch in enumerate(batches, start=1):
        prompt = render_prompt_template(
            batch_prompt,
            {
                "base_schema_json": base_schema_json,
                "chunks_json": json.dumps(batch, ensure_ascii=False, indent=2),
            },
        )
        payload = extract_json_object(run_llm(prompt, llm_command, timeout=timeout))
        candidates.append(payload)
        (raw_dir / f"batch-{index:04d}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    merge = render_prompt_template(
        merge_prompt,
        {
            "base_schema_json": base_schema_json,
            "candidate_schemas_json": json.dumps(candidates, ensure_ascii=False, indent=2),
        },
    )
    schema = extract_json_object(run_llm(merge, llm_command, timeout=timeout))
    (kb_dir / "domain_schema.json").write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    (kb_dir / "domain_schema.approved.json").unlink(missing_ok=True)
    return schema


def approve_domain_schema(vault_dir: Path) -> dict[str, Any]:
    schema_path = vault_dir / "kb" / "domain_schema.json"
    approval = {
        "approved_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "approved_by": "local-user",
        "schema_hash": file_sha256(schema_path),
        "source_file": "kb/domain_schema.json",
    }
    out = vault_dir / "kb" / "domain_schema.approved.json"
    out.write_text(json.dumps(approval, indent=2), encoding="utf-8")
    return approval


def assert_domain_schema_approved(vault_dir: Path) -> None:
    schema_path = vault_dir / "kb" / "domain_schema.json"
    approval_path = vault_dir / "kb" / "domain_schema.approved.json"
    if not schema_path.exists():
        raise PermissionError("Domain schema is missing. Run infer-schema first.")
    if not approval_path.exists():
        raise PermissionError("Domain schema is not approved. Open the review UI and approve it.")
    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    if approval.get("schema_hash") != file_sha256(schema_path):
        raise PermissionError("Domain schema has changed since approval. Reapprove it in the review UI.")


def extract_graph_chunks(
    vault_dir: Path,
    llm_command: str,
    prompt_template: Path = DEFAULT_GRAPH_EXTRACT_PROMPT,
    limit: int | None = None,
    force: bool = False,
    timeout: float = 900,
    require_schema_approval: bool = True,
) -> None:
    if require_schema_approval:
        assert_domain_schema_approved(vault_dir)
    schema_json = (vault_dir / "kb" / "domain_schema.json").read_text(encoding="utf-8")
    out_dir = vault_dir / "kb" / "graph_raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    processed = 0
    for metadata in read_manifest(vault_dir):
        if classify_chunk(metadata)[0] == "skip":
            continue
        if limit is not None and processed >= limit:
            break
        out_path = out_dir / f"{metadata['chunk_id']}.json"
        if out_path.exists() and not force:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
            if existing.get("content_hash") == metadata.get("content_hash"):
                continue
        chunk_markdown = (vault_dir / metadata["source_path"]).read_text(encoding="utf-8")
        prompt = render_prompt_template(
            prompt_template,
            {
                "domain_schema_json": schema_json,
                "metadata_json": json.dumps(metadata, ensure_ascii=False, indent=2),
                "chunk_markdown": chunk_markdown,
            },
        )
        payload = extract_json_object(run_llm(prompt, llm_command, timeout=timeout))
        record = {
            "chunk_id": metadata["chunk_id"],
            "title": metadata["title"],
            "source_path": metadata["source_path"],
            "content_hash": metadata.get("content_hash", ""),
            "payload": payload,
        }
        out_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        processed += 1


def allowed_schema(schema: dict[str, Any]) -> tuple[set[str], set[str], set[str]]:
    node_types = set()
    subtypes = set()
    for node_type in schema.get("node_types", []):
        if node_type.get("type"):
            node_types.add(node_type["type"])
        subtypes.update(node_type.get("subtypes", []))
    relations = {item.get("type") for item in schema.get("relation_types", []) if item.get("type")}
    return node_types, subtypes, relations


def load_graph_records(vault_dir: Path) -> list[dict[str, Any]]:
    graph_dir = vault_dir / "kb" / "graph_raw"
    if not graph_dir.exists():
        return []
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(graph_dir.glob("*.json"))]


def merge_graph(
    vault_dir: Path,
    llm_command: str | None = None,
    prompt_template: Path = DEFAULT_GRAPH_MERGE_PROMPT,
    timeout: float = 900,
) -> dict[str, Any]:
    schema = json.loads((vault_dir / "kb" / "domain_schema.json").read_text(encoding="utf-8"))
    records = load_graph_records(vault_dir)
    if llm_command:
        prompt = render_prompt_template(
            prompt_template,
            {
                "domain_schema_json": json.dumps(schema, ensure_ascii=False, indent=2),
                "graph_records_json": json.dumps(records, ensure_ascii=False, indent=2),
            },
        )
        candidate = extract_json_object(run_llm(prompt, llm_command, timeout=timeout))
    else:
        candidate = flatten_graph_records(records)
    canonical, warnings = validate_graph(candidate, schema)
    kb_dir = vault_dir / "kb"
    (kb_dir / "graph_canonical.json").write_text(json.dumps(canonical, ensure_ascii=False, indent=2), encoding="utf-8")
    validation_dir = kb_dir / "validation"
    validation_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(validation_dir / "graph_warnings.jsonl", warnings)
    (kb_dir / "graph_canonical.approved.json").unlink(missing_ok=True)
    return canonical


def flatten_graph_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    nodes = []
    edges = []
    for record in records:
        payload = record.get("payload", {})
        nodes.extend(payload.get("nodes", []))
        edges.extend(payload.get("edges", []))
    return {"nodes": nodes, "edges": edges}


def validate_graph(candidate: dict[str, Any], schema: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    node_types, subtypes, relations = allowed_schema(schema)
    nodes_by_id: dict[str, dict[str, Any]] = {}
    edges = []
    warnings = []
    for node in candidate.get("nodes", []):
        node_id = node.get("id") or slugify(node.get("label", ""))
        node_type = node.get("type")
        subtype = node.get("subtype", "")
        if node_type not in node_types:
            warnings.append({"kind": "unknown_node_type", "id": node_id, "value": node_type})
            continue
        if subtype and subtypes and subtype not in subtypes:
            warnings.append({"kind": "unknown_node_subtype", "id": node_id, "value": subtype})
            continue
        if not node.get("source_chunk_ids"):
            warnings.append({"kind": "missing_node_provenance", "id": node_id})
            continue
        merged = nodes_by_id.setdefault(node_id, {**node, "id": node_id})
        merged["source_chunk_ids"] = sorted(set(merged.get("source_chunk_ids", [])) | set(node.get("source_chunk_ids", [])))
    for edge in candidate.get("edges", []):
        if edge.get("relation") not in relations:
            warnings.append({"kind": "unknown_relation_type", "edge": edge})
            continue
        if not edge.get("source_chunk_ids"):
            warnings.append({"kind": "missing_edge_provenance", "edge": edge})
            continue
        if edge.get("source") not in nodes_by_id or edge.get("target") not in nodes_by_id:
            warnings.append({"kind": "edge_endpoint_missing", "edge": edge})
            continue
        edges.append(edge)
    return {"nodes": sorted(nodes_by_id.values(), key=lambda item: item["id"]), "edges": edges}, warnings


def query_statements_without_proofs(vault_dir: Path) -> list[dict[str, Any]]:
    graph = json.loads((vault_dir / "kb" / "graph_canonical.json").read_text(encoding="utf-8"))
    proved = {edge.get("target") for edge in graph.get("edges", []) if edge.get("relation") == "PROVES"}
    theorem_like = {"Theorem", "Proposition", "Lemma", "Corollary"}
    return [
        node
        for node in graph.get("nodes", [])
        if node.get("type") in {"Claim", "Statement"} and node.get("subtype") in theorem_like and node.get("id") not in proved
    ]
