# Knowledge Base Pipeline Overview

Text2KB builds a source-grounded knowledge base from long-form Markdown. It is designed for papers, books, reports, transcripts, podcast notes, meeting notes, and other source collections that benefit from both readable wiki pages and structured graph queries.

The pipeline has three complementary outputs:

- Obsidian chunks: readable, source-grounded text units for manual browsing.
- Wiki pages: rewritten thematic pages for human reading and navigation.
- Graph JSON: structured nodes and edges for precise queries such as "which statements do not have proofs?"

The graph is stored as local JSON for now. Neo4j can be added later as a backend generated from the same canonical graph artifacts.

## Main Flow

1. Prepare chunks from the source Markdown.
2. Skip non-technical chunks using deterministic filtering.
3. Extract wiki concepts from each chunk with an LLM.
4. Merge concepts into a canonical registry.
5. Organize and render wiki pages for Obsidian.
6. Infer a domain-specific graph schema from chunks.
7. Review and approve that schema.
8. Extract graph nodes and edges from chunks using the approved schema.
9. Merge graph records into a canonical graph.
10. Query chunks, wiki pages, and graph artifacts.

The schema approval step is intentional. Graph extraction depends strongly on the chosen node types, relation types, and entity taxonomy, so extraction stops unless `kb/domain_schema.json` has a matching approval marker in `kb/domain_schema.approved.json`.

## Configuration

The main configuration is [conf/config.yaml](../conf/config.yaml).

Important sections:

- `source`: input Markdown file.
- `vault`: output vault directory.
- `llm.command`: command used for LLM calls, currently `claude -p`.
- `chunking`: chunk size, semantic splitting, heading repair, and cleanup options.
- `prompts`: paths to all prompt templates.
- `schema_inference`: domain schema inference mode and sampling options.
- `graph_extraction`: graph extraction safety settings.
- `graph_merge`: whether graph canonicalization uses the LLM.
- `query`: selected local graph query.

## Prompt Index

Wiki pipeline prompts:

- [prompts/extract_chunk.md](../prompts/extract_chunk.md): extracts concepts, methods, results, problems, implementation details, equations, and evidence from one chunk.
- [prompts/merge_concepts.md](../prompts/merge_concepts.md): merges duplicate or overlapping extracted concepts into a canonical registry.
- [prompts/organize_wiki.md](../prompts/organize_wiki.md): proposes wiki page organization and cross-links from the canonical registry.
- [prompts/render_wiki_page.md](../prompts/render_wiki_page.md): renders final Obsidian wiki pages from canonical concepts and organization.

Graph and taxonomy prompts:

- [prompts/base_graph_schema.json](../prompts/base_graph_schema.json): fixed backbone schema with general node and relation types.
- [prompts/infer_schema_batch.md](../prompts/infer_schema_batch.md): infers candidate domain-specific schema extensions from a batch of chunk previews.
- [prompts/merge_domain_schema.md](../prompts/merge_domain_schema.md): merges candidate schemas into one reviewable domain schema.
- [prompts/extract_graph_chunk.md](../prompts/extract_graph_chunk.md): extracts graph nodes and edges from one chunk using the approved schema.
- [prompts/merge_graph.md](../prompts/merge_graph.md): canonicalizes per-chunk graph extraction records into one graph.

These prompts are intentionally stored as plain files so the extraction behavior can be changed without editing Python code.

## Core Modules

- [text2kb/chunking.py](../text2kb/chunking.py): creates source-grounded chunks, repairs heading paths, removes table-of-contents artifacts, and performs semantic splitting.
- [text2kb/filtering.py](../text2kb/filtering.py): skips deterministic non-technical chunks such as title pages, acknowledgements, contents, and references.
- [text2kb/pipeline.py](../text2kb/pipeline.py): runs wiki extraction, concept merging, wiki organization, and wiki rendering.
- [text2kb/graph_pipeline.py](../text2kb/graph_pipeline.py): runs schema inference, schema approval checks, graph extraction, graph merging, validation, and local graph queries.
- [text2kb/review_app.py](../text2kb/review_app.py): serves the local schema review UI.

CLI entry points:

- [scripts/text2kb.py](../scripts/text2kb.py): Hydra-based runner for the main configurable pipeline.
- [scripts/build_text2kb.py](../scripts/build_text2kb.py): older argparse runner for the wiki pipeline.
- [scripts/review_ui.py](../scripts/review_ui.py): local FastAPI review UI for schema approval.

## Artifacts

Inside the configured vault, currently `text2kb_vault/`:

- `chunks/`: Obsidian-readable source chunks.
- `manifest.jsonl`: metadata for each chunk, including paths and content hashes.
- `kb/skipped.jsonl`: skipped chunks and skip reasons.
- `kb/raw/`: per-chunk wiki extraction JSON.
- `kb/canonical.json`: merged concept registry.
- `kb/organization.json`: wiki organization plan.
- `wiki/`: rendered Obsidian wiki pages.
- `kb/schema_raw/`: intermediate schema candidates.
- `kb/domain_schema.json`: inferred domain schema awaiting review.
- `kb/domain_schema.approved.json`: approval marker tied to the schema hash.
- `kb/graph_raw/`: per-chunk graph extraction JSON.
- `kb/graph_canonical.json`: validated canonical graph.
- `kb/validation/graph_warnings.jsonl`: graph records excluded during validation.

## Typical Commands

Prepare chunks:

```bash
python scripts/text2kb.py stage=prepare
```

Run wiki extraction and rendering stages:

```bash
python scripts/text2kb.py stage=extract llm.timeout=1800
python scripts/text2kb.py stage=merge llm.timeout=1800
python scripts/text2kb.py stage=organize llm.timeout=1800
python scripts/text2kb.py stage=render-wiki llm.timeout=1800
```

Infer a graph schema from all non-skipped chunks:

```bash
python scripts/text2kb.py stage=infer-schema llm.timeout=1800
```

Infer a graph schema from a deterministic random sample:

```bash
python scripts/text2kb.py \
  stage=infer-schema \
  schema_inference.sampling.mode=random \
  schema_inference.sampling.random_proportion=0.25 \
  schema_inference.sampling.seed=42 \
  llm.timeout=1800
```

Review and approve the schema:

```bash
python scripts/review_ui.py --vault text2kb_vault --port 8765
```

Open `http://127.0.0.1:8765/schema`.

Extract and merge graph data:

```bash
python scripts/text2kb.py stage=extract-graph llm.timeout=1800
python scripts/text2kb.py stage=merge-graph llm.timeout=1800
```

Run the first local graph query:

```bash
python scripts/text2kb.py stage=query-graph query.name=statements_without_proofs
```

## Query Direction

The intended query system should eventually choose among three information sources:

- chunks, when the user needs exact source-grounded text;
- wiki pages, when the user needs synthesized explanations;
- graph JSON or Neo4j, when the user needs structural queries over claims, entities, proofs, dependencies, and evidence.

The current implemented graph query is `statements_without_proofs`. It scans theorem-like claim nodes and returns those that are not the target of a `PROVES` edge.

## Design Boundaries

The current implementation keeps the durable source of truth in JSON files. This makes each stage inspectable, reviewable, and rebuildable. A database backend should be treated as a projection from these artifacts, not as the only copy of the knowledge base.

Schema inference is configurable because different sources need different entity taxonomies. A mathematical document may emphasize theorems, proofs, algorithms, datasets, and experiments. A podcast corpus may emphasize people, organizations, claims, topics, episodes, quotations, and recommendations. The fixed base graph schema gives the pipeline stable concepts, while the inferred domain schema supplies project-specific detail.
