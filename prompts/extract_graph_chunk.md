Extract graph nodes and edges from this chunk using the approved domain schema.

Return a single valid JSON object and nothing else.
The first character of your response must be `{` and the last character must be `}`.

Rules:
- Use only node types, subtypes, and relation types allowed by the schema.
- Every node and edge must include source_chunk_ids.
- Extract at medium granularity.
- Separate Claim nodes from Evidence nodes.
- Use stable id hints in kebab-case when possible.
- Do not invent unsupported facts.

Domain schema:
{{domain_schema_json}}

Chunk metadata:
{{metadata_json}}

Chunk markdown:
"""
{{chunk_markdown}}
"""

Schema:
{
  "nodes": [
    {
      "id": "stable-node-id",
      "type": "Claim",
      "subtype": "Theorem",
      "label": "Theorem 3.7",
      "properties": {},
      "source_chunk_ids": ["chunk-id"]
    }
  ],
  "edges": [
    {
      "source": "source-node-id",
      "relation": "PROVES",
      "target": "target-node-id",
      "properties": {},
      "source_chunk_ids": ["chunk-id"]
    }
  ]
}
