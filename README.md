# Text2KB

Text2KB turns long-form Markdown into a source-grounded knowledge base.

It creates three complementary views:

- Obsidian chunks for direct source reading.
- Synthesized wiki pages for navigation and explanation.
- A canonical graph JSON for structural queries over claims, entities, evidence, and dependencies.

The current graph backend is local JSON. Neo4j or another graph database can be added later as a rebuildable projection from the canonical artifacts.

## Install

```bash
cd /home/jan/projects/personalWiki/Text2KB
python -m pip install -e ".[dev]"
```

Text2KB calls an external LLM command. The default config uses:

```bash
claude -p
```

Override `llm.command` in [conf/config.yaml](conf/config.yaml) or on the command line if you use another model wrapper.

## Quick Start

Put a Markdown source at `input/source.md`, or override `source=...`.

Prepare chunks:

```bash
python scripts/text2kb.py stage=prepare
```

Run the wiki pipeline:

```bash
python scripts/text2kb.py stage=extract llm.timeout=1800
python scripts/text2kb.py stage=merge llm.timeout=1800
python scripts/text2kb.py stage=organize llm.timeout=1800
python scripts/text2kb.py stage=render-wiki llm.timeout=1800
```

Infer a graph schema:

```bash
python scripts/text2kb.py stage=infer-schema llm.timeout=1800
```

Review and approve the schema:

```bash
python scripts/review_ui.py --vault text2kb_vault --port 8765
```

Open `http://127.0.0.1:8765/schema`.

Extract and merge graph records:

```bash
python scripts/text2kb.py stage=extract-graph llm.timeout=1800
python scripts/text2kb.py stage=merge-graph llm.timeout=1800
```

Run the first built-in graph query:

```bash
python scripts/text2kb.py stage=query-graph query.name=statements_without_proofs
```

## Configuration

Main config: [conf/config.yaml](conf/config.yaml)

Important overrides:

```bash
python scripts/text2kb.py stage=prepare source=/path/to/source.md vault=/path/to/vault
python scripts/text2kb.py stage=extract llm.command='your-llm-command' llm.limit=10
python scripts/text2kb.py stage=infer-schema schema_inference.sampling.mode=random schema_inference.sampling.random_proportion=0.25
```

## Prompt Files

Prompts are plain files so the behavior can be edited without changing Python code.

- [prompts/extract_chunk.md](prompts/extract_chunk.md)
- [prompts/merge_concepts.md](prompts/merge_concepts.md)
- [prompts/organize_wiki.md](prompts/organize_wiki.md)
- [prompts/render_wiki_page.md](prompts/render_wiki_page.md)
- [prompts/base_graph_schema.json](prompts/base_graph_schema.json)
- [prompts/infer_schema_batch.md](prompts/infer_schema_batch.md)
- [prompts/merge_domain_schema.md](prompts/merge_domain_schema.md)
- [prompts/extract_graph_chunk.md](prompts/extract_graph_chunk.md)
- [prompts/merge_graph.md](prompts/merge_graph.md)

See [docs/knowledge_base_overview.md](docs/knowledge_base_overview.md) for the high-level architecture and artifact layout.

## Test

```bash
python -m pytest -q
```
