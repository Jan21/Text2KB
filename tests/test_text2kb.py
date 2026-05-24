import json
from pathlib import Path

import pytest

from text2kb.filtering import classify_chunk
from text2kb.chunking import ChunkingConfig, chunk_section_body, parse_sections
from text2kb.pipeline import (
    ExtractionRecord,
    build_wiki,
    extract_chunks,
    extract_json_object,
    merge_concepts,
    organize_wiki_llm,
    prepare_chunks,
    render_wiki_llm,
    slugify,
)


def test_slugify_keeps_ascii_words_and_math_tokens():
    assert slugify("A* Orthogonal Matching Pursuit") == "a-orthogonal-matching-pursuit"
    assert slugify("Weighted L0 Minimization") == "weighted-l0-minimization"
    assert slugify("Gröbner Bases") == "grobner-bases"


def test_prepare_chunks_writes_obsidian_chunks_and_manifest(tmp_path):
    source = tmp_path / "source.md"
    source.write_text(
        "\n".join(
            [
                "## <span id=\"page-10-0\"></span>Chapter 3",
                "## **Linearization via Syzygy Perturbations**",
                "### <span id=\"page-10-1\"></span>3.1 The Syzygy Perturbation Model",
                "The feasible rows are affine shifts of syzygy modules.",
                "",
                "They reduce the search to sparse recovery.",
            ]
        ),
        encoding="utf-8",
    )

    manifest = prepare_chunks(source, tmp_path / "vault", max_chars=2000)

    assert len(manifest) == 1
    chunk_path = tmp_path / "vault" / "chunks" / f"{manifest[0]['chunk_id']}.md"
    text = chunk_path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert 'source_file: "source.md"' in text
    assert 'page_anchor: "page-10-1"' in text
    assert "The feasible rows are affine shifts" in text
    assert manifest[0]["heading_path"] == [
        "Chapter 3",
        "Linearization via Syzygy Perturbations",
        "3.1 The Syzygy Perturbation Model",
    ]


def test_parse_sections_repairs_marker_heading_hierarchy():
    markdown = "\n".join(
        [
            "# <span id=\"page-22-2\"></span>2.2 State-Space Search in a Labelled Transition System",
            "Old chapter text.",
            "## <span id=\"page-24-0\"></span>Chapter 3",
            "## **Linearization via Syzygy Perturbations**",
            "Intro.",
            "## <span id=\"page-24-1\"></span>3.1 The Syzygy Perturbation Model",
            "Technical body.",
        ]
    )

    sections = parse_sections(markdown, ChunkingConfig())
    syzygy = [section for section in sections if section["title"].startswith("3.1")][0]

    assert syzygy["heading_path"] == [
        "Chapter 3",
        "Linearization via Syzygy Perturbations",
        "3.1 The Syzygy Perturbation Model",
    ]


def test_parse_sections_keeps_unnumbered_siblings_from_becoming_ancestors():
    markdown = "\n".join(
        [
            "## Chapter 5",
            "## Elimination Template Optimization",
            "### 5.4 Iterative Reconstruction Algorithm",
            "Body.",
            "#### Algorithm 1 Iterative template construction",
            "Algorithm body.",
            "#### 5.5 Greedy Row-wise Reduction",
            "Greedy body.",
            "#### 5.5.1 Mapping the Martyushev et al. Framework",
            "Mapping body.",
        ]
    )

    sections = parse_sections(markdown, ChunkingConfig())
    mapping = [section for section in sections if section["title"].startswith("5.5.1")][0]

    assert mapping["heading_path"] == [
        "Chapter 5",
        "Elimination Template Optimization",
        "5.5 Greedy Row-wise Reduction",
        "5.5.1 Mapping the Martyushev et al. Framework",
    ]


def test_parse_sections_keeps_unnumbered_variant_headings_as_siblings():
    markdown = "\n".join(
        [
            "## Chapter 6",
            "## Implementation",
            "# 6.4.3 Iterative Reconstruction: Orthogonal and Triangular Variants",
            "Intro.",
            "#### Orthogonal Variant",
            "Orthogonal body.",
            "#### Triangular Variant",
            "Triangular body.",
        ]
    )

    sections = parse_sections(markdown, ChunkingConfig())
    triangular = [section for section in sections if section["title"] == "Triangular Variant"][0]

    assert triangular["heading_path"] == [
        "Chapter 6",
        "Implementation",
        "6.4.3 Iterative Reconstruction: Orthogonal and Triangular Variants",
        "Triangular Variant",
    ]


def test_parse_sections_removes_dotted_toc_artifacts():
    markdown = "\n".join(
        [
            "## 6.3.1 Mixed-Integer Linear Programming",
            "Useful technical paragraph.",
            "6. Implementation**....................................**",
            "**......................................**7.7. Discussion",
            "Another useful paragraph.",
        ]
    )

    sections = parse_sections(markdown, ChunkingConfig(clean_toc_artifacts=True))

    assert "Implementation**" not in sections[0]["body"]
    assert "Discussion" not in sections[0]["body"]
    assert "Another useful paragraph." in sections[0]["body"]


def test_chunk_section_body_splits_on_semantic_markers():
    body = "\n\n".join(
        [
            "Opening context.",
            "**Definition 3.1** First definition. " + "A " * 80,
            "**Theorem 3.2** Main theorem. " + "B " * 80,
            "**Corollary 3.3** Consequence. " + "C " * 80,
        ]
    )

    chunks = chunk_section_body(body, ChunkingConfig(max_chars=260, min_semantic_chars=120))

    assert len(chunks) >= 2
    assert any("**Theorem 3.2**" in chunk for chunk in chunks)
    assert not chunks[1].startswith("B B B")


def test_prepare_chunks_attaches_short_parent_context(tmp_path):
    source = tmp_path / "source.md"
    source.write_text(
        "\n".join(
            [
                "## Chapter 3",
                "## Linearization via Syzygy Perturbations",
                "This chapter introduces syzygy perturbations.",
                "## 3.1 The Syzygy Perturbation Model",
                "The feasible rows are affine shifts.",
            ]
        ),
        encoding="utf-8",
    )

    manifest = prepare_chunks(source, tmp_path / "vault", max_chars=2000)
    child = [item for item in manifest if item["title"].startswith("3.1")][0]
    chunk_text = (tmp_path / "vault" / child["source_path"]).read_text(encoding="utf-8")

    assert "context_before: |" in chunk_text
    assert "This chapter introduces syzygy perturbations." in chunk_text


def test_classify_chunk_skips_bureaucratic_front_matter():
    assert classify_chunk({"title": "Acknowledgements Declaration", "heading_path": ["Acknowledgements Declaration"]}) == (
        "skip",
        "front_matter",
    )
    assert classify_chunk({"title": "Title Page", "heading_path": ["Title Page"]}) == ("skip", "front_matter")
    assert classify_chunk({"title": "Contents", "heading_path": ["Contents"]}) == ("skip", "navigation")
    assert classify_chunk({"title": "Bibliography", "heading_path": ["Bibliography"]}) == ("skip", "references")


def test_classify_chunk_keeps_technical_sections():
    assert classify_chunk({"title": "3.1 The Syzygy Perturbation Model", "heading_path": ["Chapter 3"]}) == (
        "keep",
        "technical",
    )
    assert classify_chunk({"title": "6.3.1 Mixed-Integer Linear Programming", "heading_path": ["Implementation"]}) == (
        "keep",
        "technical",
    )
    assert classify_chunk({"title": "Abstract", "heading_path": ["Abstract"]}) == ("keep", "technical")


def test_extract_json_object_accepts_fenced_model_output():
    output = """Here is the extraction:

```json
{"concepts": [{"name": "Syzygy module"}], "claims": []}
```
"""
    assert extract_json_object(output) == {
        "concepts": [{"name": "Syzygy module"}],
        "claims": [],
    }


def test_run_llm_reports_missing_command_with_alias_hint():
    from text2kb.pipeline import run_llm

    with pytest.raises(RuntimeError, match="not found.*alias"):
        run_llm("hello", "definitely-missing-claude-command -p")


def test_run_llm_pipes_prompt_to_shell_env_command():
    from text2kb.pipeline import run_llm

    output = run_llm("hello from stdin", "TEST_FLAG=1 python -c 'import os, sys; print(os.environ[\"TEST_FLAG\"] + \":\" + sys.stdin.read())'")
    assert output == "1:hello from stdin\n"


def test_run_llm_timeout_has_clear_message():
    from text2kb.pipeline import run_llm

    with pytest.raises(TimeoutError, match="timed out after 0.1 seconds"):
        run_llm("hello", "python -c 'import time; time.sleep(2)'", timeout=0.1)


def test_build_wiki_aggregates_concepts_with_sources(tmp_path):
    raw_dir = tmp_path / "vault" / "kb" / "raw"
    raw_dir.mkdir(parents=True)
    record = ExtractionRecord(
        chunk_id="ch-0001",
        title="3.1 The Syzygy Perturbation Model",
        source_path="chunks/ch-0001.md",
        payload={
            "concepts": [
                {
                    "name": "Syzygy perturbation model",
                    "type": "method",
                    "definition": "Parametrizes feasible rows by adding syzygies.",
                    "summary": "A linear model for feasible change-matrix rows.",
                    "aliases": ["syzygy model"],
                    "related": ["Sparse recovery"],
                }
            ],
            "claims": [
                {
                    "statement": "Feasible rows form an affine space.",
                    "concepts": ["Syzygy perturbation model"],
                }
            ],
        },
    )
    (raw_dir / "ch-0001.json").write_text(
        json.dumps(record.to_json(), indent=2),
        encoding="utf-8",
    )

    build_wiki(tmp_path / "vault")

    page = tmp_path / "vault" / "wiki" / "methods" / "syzygy-perturbation-model.md"
    text = page.read_text(encoding="utf-8")
    assert "# Syzygy perturbation model" in text
    assert "[[ch-0001|3.1 The Syzygy Perturbation Model]]" in text
    assert "Feasible rows form an affine space." in text


def test_extract_limit_counts_kept_chunks_not_skipped_chunks(tmp_path):
    vault = tmp_path / "vault"
    chunks = vault / "chunks"
    chunks.mkdir(parents=True)
    manifest = [
        {
            "chunk_id": "0001-research-project",
            "title": "Research Project",
            "source_path": "chunks/0001-research-project.md",
            "heading_path": ["Research Project"],
        },
        {
            "chunk_id": "0002-technical",
            "title": "3.1 The Syzygy Perturbation Model",
            "source_path": "chunks/0002-technical.md",
            "heading_path": ["Chapter 3"],
        },
        {
            "chunk_id": "0003-technical",
            "title": "3.2 Affine Parametrization",
            "source_path": "chunks/0003-technical.md",
            "heading_path": ["Chapter 3"],
        },
    ]
    (vault / "manifest.jsonl").write_text(
        "\n".join(json.dumps(row) for row in manifest) + "\n",
        encoding="utf-8",
    )
    for row in manifest:
        (vault / row["source_path"]).write_text(f"# {row['title']}\nBody", encoding="utf-8")

    prompt_template = tmp_path / "prompt.md"
    prompt_template.write_text("metadata={{metadata_json}}\nchunk={{chunk_markdown}}\n", encoding="utf-8")

    extract_chunks(
        vault,
        "NOOP=1 python -c 'print(\"{\\\"concepts\\\": [], \\\"claims\\\": [], \\\"open_questions\\\": []}\")'",
        limit=1,
        prompt_template=prompt_template,
    )

    raw_files = sorted(path.name for path in (vault / "kb" / "raw").glob("*.json"))
    assert raw_files == ["0002-technical.json"]
    skipped = (vault / "kb" / "skipped.jsonl").read_text(encoding="utf-8")
    assert "0001-research-project" in skipped


def test_extract_limit_counts_new_chunks_not_existing_outputs(tmp_path):
    vault = tmp_path / "vault"
    chunks = vault / "chunks"
    raw = vault / "kb" / "raw"
    chunks.mkdir(parents=True)
    raw.mkdir(parents=True)
    manifest = [
        {
            "chunk_id": "0001-technical",
            "title": "3.1 First Technical Section",
            "source_path": "chunks/0001-technical.md",
            "heading_path": ["Chapter 3"],
            "content_hash": "same-hash",
        },
        {
            "chunk_id": "0002-technical",
            "title": "3.2 Second Technical Section",
            "source_path": "chunks/0002-technical.md",
            "heading_path": ["Chapter 3"],
        },
    ]
    (vault / "manifest.jsonl").write_text(
        "\n".join(json.dumps(row) for row in manifest) + "\n",
        encoding="utf-8",
    )
    for row in manifest:
        (vault / row["source_path"]).write_text(f"# {row['title']}\nBody", encoding="utf-8")
    (raw / "0001-technical.json").write_text(
        json.dumps(
            ExtractionRecord(
                chunk_id="0001-technical",
                title="3.1 First Technical Section",
                source_path="chunks/0001-technical.md",
                payload={"concepts": [{"name": "Existing"}], "claims": [], "open_questions": []},
                content_hash="same-hash",
            ).to_json()
        ),
        encoding="utf-8",
    )

    extract_chunks(
        vault,
        "NOOP=1 python -c 'print(\"{\\\"concepts\\\": [{\\\"name\\\": \\\"New\\\"}], \\\"claims\\\": [], \\\"open_questions\\\": []}\")'",
        limit=1,
    )

    raw_files = sorted(path.name for path in raw.glob("*.json"))
    assert raw_files == ["0001-technical.json", "0002-technical.json"]
    existing = json.loads((raw / "0001-technical.json").read_text(encoding="utf-8"))
    new = json.loads((raw / "0002-technical.json").read_text(encoding="utf-8"))
    assert existing["payload"]["concepts"][0]["name"] == "Existing"
    assert new["payload"]["concepts"][0]["name"] == "New"


def test_extract_reprocesses_existing_output_when_chunk_hash_changes(tmp_path):
    vault = tmp_path / "vault"
    chunks = vault / "chunks"
    raw = vault / "kb" / "raw"
    chunks.mkdir(parents=True)
    raw.mkdir(parents=True)
    manifest = {
        "chunk_id": "0001-technical",
        "title": "3.1 Technical Section",
        "source_path": "chunks/0001-technical.md",
        "heading_path": ["Chapter 3"],
        "content_hash": "new-hash",
    }
    (vault / "manifest.jsonl").write_text(json.dumps(manifest) + "\n", encoding="utf-8")
    (chunks / "0001-technical.md").write_text("# Technical\nNew content", encoding="utf-8")
    (raw / "0001-technical.json").write_text(
        json.dumps(
            ExtractionRecord(
                chunk_id="0001-technical",
                title="3.1 Technical Section",
                source_path="chunks/0001-technical.md",
                payload={"concepts": [{"name": "Old"}], "claims": [], "open_questions": []},
                content_hash="old-hash",
            ).to_json()
        ),
        encoding="utf-8",
    )

    extract_chunks(
        vault,
        "NOOP=1 python -c 'print(\"{\\\"concepts\\\": [{\\\"name\\\": \\\"New\\\"}], \\\"claims\\\": [], \\\"open_questions\\\": []}\")'",
        limit=1,
    )

    updated = json.loads((raw / "0001-technical.json").read_text(encoding="utf-8"))
    assert updated["payload"]["concepts"][0]["name"] == "New"
    assert updated["content_hash"] == "new-hash"


def test_extract_saves_failed_llm_output_for_debugging(tmp_path):
    vault = tmp_path / "vault"
    chunks = vault / "chunks"
    chunks.mkdir(parents=True)
    manifest = [
        {
            "chunk_id": "0001-technical",
            "title": "3.1 The Syzygy Perturbation Model",
            "source_path": "chunks/0001-technical.md",
            "heading_path": ["Chapter 3"],
        }
    ]
    (vault / "manifest.jsonl").write_text(json.dumps(manifest[0]) + "\n", encoding="utf-8")
    (chunks / "0001-technical.md").write_text("# Technical\nnot json", encoding="utf-8")
    prompt_template = tmp_path / "prompt.md"
    prompt_template.write_text("{{chunk_markdown}}", encoding="utf-8")

    with pytest.raises(ValueError, match="valid JSON"):
        extract_chunks(
            vault,
            "NOOP=1 python -c 'print(\"not json\")'",
            limit=1,
            prompt_template=prompt_template,
        )

    failed_output = vault / "kb" / "failed" / "0001-technical.output.txt"
    failed_prompt = vault / "kb" / "failed" / "0001-technical.prompt.md"
    assert failed_output.read_text(encoding="utf-8").strip() == "not json"
    assert "# Technical" in failed_prompt.read_text(encoding="utf-8")


def test_llm_merge_organize_and_render_pipeline(tmp_path):
    vault = tmp_path / "vault"
    raw_dir = vault / "kb" / "raw"
    raw_dir.mkdir(parents=True)
    records = [
        ExtractionRecord(
            chunk_id="0001",
            title="Problem Formulation",
            source_path="chunks/0001.md",
            payload={
                "concepts": [
                    {
                        "name": "Change matrix",
                        "type": "problem",
                        "definition": "A matrix A satisfying G = AF.",
                        "summary": "Connects generators to a reduced Grobner basis.",
                        "aliases": [],
                        "related": [],
                    }
                ],
                "claims": [{"statement": "The feasible set is affine.", "concepts": ["Change matrix"]}],
            },
        ),
        ExtractionRecord(
            chunk_id="0002",
            title="Change Matrix Optimization",
            source_path="chunks/0002.md",
            payload={
                "concepts": [
                    {
                        "name": "Optimal change matrix problem",
                        "type": "problem",
                        "definition": "Finds a sparse feasible change matrix.",
                        "summary": "Optimizes sparsity of A.",
                        "aliases": ["change matrix optimization"],
                        "related": [],
                    }
                ],
                "claims": [{"statement": "Rows can be optimized separately.", "concepts": ["Optimal change matrix problem"]}],
            },
        ),
    ]
    for record in records:
        (raw_dir / f"{record.chunk_id}.json").write_text(json.dumps(record.to_json()), encoding="utf-8")

    merge_cmd = write_fake_llm(
        tmp_path / "merge_llm.py",
        {
            "canonical_concepts": [
                {
                    "id": "optimal-change-matrix-problem",
                    "title": "Optimal Change Matrix Problem",
                    "type": "problem",
                    "aliases": ["Change matrix", "change matrix optimization"],
                    "summary": "The source problem of finding a sparse A satisfying G = AF.",
                    "source_chunks": ["0001", "0002"],
                }
            ]
        },
    )
    organize_cmd = write_fake_llm(
        tmp_path / "organize_llm.py",
        {
            "folders": [{"folder": "problems", "pages": ["optimal-change-matrix-problem"]}],
            "links": [],
        },
    )
    render_cmd = write_fake_text_llm(
        tmp_path / "render_llm.py",
        "# Optimal Change Matrix Problem\n\nA sparse change matrix page.\n\n## Sources\n- [[0001|Problem Formulation]]\n",
    )

    canonical = merge_concepts(vault, merge_cmd)
    organization = organize_wiki_llm(vault, organize_cmd)
    render_wiki_llm(vault, render_cmd)

    assert canonical["canonical_concepts"][0]["id"] == "optimal-change-matrix-problem"
    assert organization["folders"][0]["folder"] == "problems"
    page = vault / "wiki" / "problems" / "optimal-change-matrix-problem.md"
    assert "A sparse change matrix page." in page.read_text(encoding="utf-8")


def write_fake_llm(path: Path, payload: dict) -> str:
    path.write_text(
        "#!/usr/bin/env python3\n"
        "import json\n"
        f"print(json.dumps({payload!r}))\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return str(path)


def write_fake_text_llm(path: Path, text: str) -> str:
    path.write_text(
        "#!/usr/bin/env python3\n"
        f"print({text!r})\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return str(path)
