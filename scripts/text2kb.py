#!/usr/bin/env python
from __future__ import annotations

import sys
import json
from pathlib import Path

import hydra
from hydra.utils import get_original_cwd
from omegaconf import DictConfig, OmegaConf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from text2kb.chunking import ChunkingConfig
from text2kb.graph_pipeline import (
    SchemaInferenceConfig,
    approve_domain_schema,
    extract_graph_chunks,
    infer_domain_schema,
    merge_graph,
    query_statements_without_proofs,
)
from text2kb.pipeline import (
    extract_chunks,
    merge_concepts,
    organize_wiki_llm,
    prepare_chunks,
    render_wiki_llm,
)


def project_path(value: str | Path) -> Path:
    path = Path(str(value))
    if path.is_absolute():
        return path
    return Path(get_original_cwd()) / path


def chunking_config(cfg: DictConfig) -> ChunkingConfig:
    return ChunkingConfig(**OmegaConf.to_container(cfg.chunking, resolve=True))


def schema_inference_config(cfg: DictConfig) -> SchemaInferenceConfig:
    return SchemaInferenceConfig(
        mode=str(cfg.schema_inference.mode),
        sampling_mode=str(cfg.schema_inference.sampling.mode),
        random_proportion=float(cfg.schema_inference.sampling.random_proportion),
        seed=int(cfg.schema_inference.sampling.seed),
        chunk_preview_chars=int(cfg.schema_inference.chunk_preview_chars),
        batch_size=int(cfg.schema_inference.batch_size),
        include_skipped_chunks=bool(cfg.schema_inference.include_skipped_chunks),
        base_schema_path=project_path(cfg.schema_inference.base_schema_path),
    )


@hydra.main(version_base=None, config_path="../conf", config_name="config")
def main(cfg: DictConfig) -> None:
    source = project_path(cfg.source)
    vault = project_path(cfg.vault)
    llm_command = str(cfg.llm.command)
    timeout = float(cfg.llm.timeout)
    stage = str(cfg.stage)

    if stage in {"prepare", "all"}:
        manifest = prepare_chunks(
            source,
            vault,
            max_chars=int(cfg.chunking.max_chars),
            chunking_config=chunking_config(cfg),
        )
        print(f"Wrote {len(manifest)} chunks to {vault / 'chunks'}")

    if stage in {"extract", "all"}:
        extract_chunks(
            vault,
            llm_command,
            limit=None if cfg.llm.limit is None else int(cfg.llm.limit),
            force=bool(cfg.llm.force),
            prompt_template=project_path(cfg.prompts.extract),
            timeout=timeout,
        )
        print(f"Wrote extraction JSON to {vault / 'kb' / 'raw'}")

    if stage in {"merge", "all"}:
        merge_concepts(vault, llm_command, prompt_template=project_path(cfg.prompts.merge), timeout=timeout)
        print(f"Wrote canonical registry to {vault / 'kb' / 'canonical.json'}")

    if stage in {"organize", "all"}:
        organize_wiki_llm(vault, llm_command, prompt_template=project_path(cfg.prompts.organize), timeout=timeout)
        print(f"Wrote wiki organization to {vault / 'kb' / 'organization.json'}")

    if stage in {"render-wiki", "all"}:
        render_wiki_llm(vault, llm_command, prompt_template=project_path(cfg.prompts.render), timeout=timeout)
        print(f"Wrote LLM-rendered wiki pages to {vault / 'wiki'}")

    if stage == "infer-schema":
        infer_domain_schema(
            vault,
            llm_command,
            config=schema_inference_config(cfg),
            batch_prompt=project_path(cfg.prompts.infer_schema_batch),
            merge_prompt=project_path(cfg.prompts.merge_domain_schema),
            timeout=timeout,
        )
        print(f"Wrote inferred domain schema to {vault / 'kb' / 'domain_schema.json'}")

    if stage == "approve-schema":
        approval = approve_domain_schema(vault)
        print(f"Approved domain schema with hash {approval['schema_hash']}")

    if stage == "extract-graph":
        extract_graph_chunks(
            vault,
            llm_command,
            prompt_template=project_path(cfg.prompts.extract_graph),
            limit=None if cfg.llm.limit is None else int(cfg.llm.limit),
            force=bool(cfg.llm.force),
            timeout=timeout,
            require_schema_approval=bool(cfg.graph_extraction.require_schema_approval),
        )
        print(f"Wrote graph extraction JSON to {vault / 'kb' / 'graph_raw'}")

    if stage == "merge-graph":
        graph_llm_command = llm_command if bool(cfg.graph_merge.use_llm) else None
        merge_graph(
            vault,
            llm_command=graph_llm_command,
            prompt_template=project_path(cfg.prompts.merge_graph),
            timeout=timeout,
        )
        print(f"Wrote canonical graph to {vault / 'kb' / 'graph_canonical.json'}")

    if stage == "query-graph":
        query_name = str(cfg.query.name)
        if query_name != "statements_without_proofs":
            raise ValueError("Only query.name=statements_without_proofs is implemented")
        results = query_statements_without_proofs(vault)
        print(json.dumps({"query": query_name, "results": results}, ensure_ascii=False, indent=2))

    valid = {
        "prepare",
        "extract",
        "merge",
        "organize",
        "render-wiki",
        "infer-schema",
        "approve-schema",
        "extract-graph",
        "merge-graph",
        "query-graph",
        "all",
    }
    if stage not in valid:
        raise ValueError(f"Unknown stage {stage!r}. Expected one of {sorted(valid)}")


if __name__ == "__main__":
    main()
