Merge per-chunk graph extraction records into one canonical graph.

Return a single valid JSON object and nothing else.
The first character of your response must be `{` and the last character must be `}`.

Rules:
- Merge duplicate nodes by stable identity.
- Preserve source_chunk_ids.
- Use only schema-approved node types/subtypes and relation types.
- Keep provenance on every node and edge.
- Do not add unsupported facts.

Domain schema:
{{domain_schema_json}}

Graph records:
{{graph_records_json}}

Schema:
{
  "nodes": [],
  "edges": []
}
