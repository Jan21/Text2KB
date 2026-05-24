import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from text2kb.graph_pipeline import (
    SchemaInferenceConfig,
    approve_domain_schema,
    assert_domain_schema_approved,
    extract_graph_chunks,
    infer_domain_schema,
    merge_graph,
    query_statements_without_proofs,
    sample_schema_chunks,
)
from text2kb.review_app import create_app


def make_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    chunks = vault / "chunks"
    chunks.mkdir(parents=True)
    manifest = []
    for idx, title in enumerate(["Abstract", "Theorem Chunk", "Proof Chunk", "Contents"], start=1):
        chunk_id = f"{idx:04d}-{title.lower().replace(' ', '-')}"
        source_path = f"chunks/{chunk_id}.md"
        manifest.append(
            {
                "chunk_id": chunk_id,
                "title": title,
                "source_path": source_path,
                "heading_path": ["Chapter 1", title],
                "content_hash": f"hash-{idx}",
            }
        )
        (vault / source_path).write_text(f"# {title}\nTheorem 1.1 has a proof.", encoding="utf-8")
    (vault / "manifest.jsonl").write_text("\n".join(json.dumps(row) for row in manifest) + "\n", encoding="utf-8")
    return vault


def write_json_llm(path: Path, payload: dict) -> str:
    path.write_text("#!/usr/bin/env python3\nimport json\nprint(json.dumps(%r))\n" % payload, encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def test_sample_schema_chunks_is_deterministic_and_excludes_skipped(tmp_path):
    vault = make_vault(tmp_path)
    config = SchemaInferenceConfig(random_proportion=0.5, seed=7, include_skipped_chunks=False)

    first = sample_schema_chunks(vault, config)
    second = sample_schema_chunks(vault, config)

    assert [row["chunk_id"] for row in first] == [row["chunk_id"] for row in second]
    assert all(row["title"] != "Contents" for row in first)


def test_infer_schema_approve_extract_merge_and_query(tmp_path):
    vault = make_vault(tmp_path)
    schema_batch = tmp_path / "schema_batch.md"
    schema_merge = tmp_path / "schema_merge.md"
    graph_extract = tmp_path / "graph_extract.md"
    graph_merge = tmp_path / "graph_merge.md"
    for prompt in [schema_batch, schema_merge, graph_extract, graph_merge]:
        prompt.write_text("{{chunks_json}}{{candidate_schemas_json}}{{domain_schema_json}}{{chunk_markdown}}{{graph_records_json}}", encoding="utf-8")

    schema_payload = {
        "domain": {"id": "mathematical_notes", "label": "Mathematical Notes"},
        "node_types": [
            {"type": "Claim", "subtypes": ["Theorem", "Proposition", "Lemma", "Corollary"]},
            {"type": "Evidence", "subtypes": ["Proof"]},
        ],
        "relation_types": [{"type": "PROVES"}, {"type": "USES"}],
    }
    schema_cmd = write_json_llm(tmp_path / "schema.py", schema_payload)
    graph_payload = {
        "nodes": [
            {"id": "theorem-1-1", "type": "Claim", "subtype": "Theorem", "label": "Theorem 1.1", "source_chunk_ids": ["0002-theorem-chunk"]},
            {"id": "proof-theorem-1-1", "type": "Evidence", "subtype": "Proof", "label": "Proof of Theorem 1.1", "source_chunk_ids": ["0003-proof-chunk"]},
            {"id": "claim-without-proof", "type": "Claim", "subtype": "Proposition", "label": "Proposition without proof", "source_chunk_ids": ["0002-theorem-chunk"]},
        ],
        "edges": [
            {"source": "proof-theorem-1-1", "relation": "PROVES", "target": "theorem-1-1", "source_chunk_ids": ["0003-proof-chunk"]}
        ],
    }
    graph_cmd = write_json_llm(tmp_path / "graph.py", graph_payload)

    infer_domain_schema(
        vault,
        schema_cmd,
        config=SchemaInferenceConfig(batch_size=2),
        batch_prompt=schema_batch,
        merge_prompt=schema_merge,
    )
    with pytest.raises(PermissionError):
        assert_domain_schema_approved(vault)
    approval = approve_domain_schema(vault)
    assert approval["schema_hash"]

    extract_graph_chunks(vault, graph_cmd, prompt_template=graph_extract, limit=1)
    canonical = merge_graph(vault, graph_cmd, prompt_template=graph_merge)
    results = query_statements_without_proofs(vault)

    assert canonical["nodes"]
    assert [node["id"] for node in results] == ["claim-without-proof"]


def test_review_ui_approves_schema(tmp_path):
    vault = make_vault(tmp_path)
    (vault / "kb").mkdir(exist_ok=True)
    (vault / "kb" / "domain_schema.json").write_text(
        json.dumps({"domain": {"id": "test"}, "node_types": [], "relation_types": []}),
        encoding="utf-8",
    )

    client = TestClient(create_app(vault))
    response = client.get("/schema")
    assert response.status_code == 200
    assert "Domain Schema Review" in response.text
    approval = client.post("/schema/approve")
    assert approval.status_code == 200
    assert (vault / "kb" / "domain_schema.approved.json").exists()
