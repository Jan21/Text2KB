Infer candidate domain-specific graph schema extensions from these chunks.

Return a single valid JSON object and nothing else.
The first character of your response must be `{` and the last character must be `}`.

Use the base graph schema as the common backbone. Add only useful domain-specific node subtypes, relation types, properties, examples, and rationale.

Base graph schema:
{{base_schema_json}}

Chunk previews:
{{chunks_json}}

Schema:
{
  "domain": {
    "id": "stable-domain-id",
    "label": "Human Domain Label",
    "description": "short description"
  },
  "node_types": [
    {
      "type": "Claim",
      "subtypes": ["Theorem"],
      "properties": ["label", "text", "status", "source_chunk_ids"],
      "rationale": "why this type/subtype is useful",
      "examples": [{"label": "example", "source_chunk_id": "chunk-id"}]
    }
  ],
  "relation_types": [
    {
      "type": "PROVES",
      "source_types": ["Evidence"],
      "target_types": ["Claim"],
      "rationale": "why this relation is useful"
    }
  ]
}
