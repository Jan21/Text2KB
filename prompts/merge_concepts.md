You are building a canonical concept registry for an Obsidian wiki from source-grounded extraction JSON.

Return a single valid JSON object and nothing else.
The first character of your response must be `{` and the last character must be `}`.
Do not include markdown fences, commentary, explanations, apologies, or preambles.

Input is a list of per-chunk extraction records. Each record has:
- chunk_id
- title
- source_path
- payload.concepts
- payload.claims
- payload.open_questions

Your job:
- Merge duplicate or near-duplicate concepts.
- Choose one canonical title for each merged concept.
- Keep aliases for alternate names.
- Preserve source chunk IDs for traceability.
- Prefer source-specific concepts over generic background concepts when both appear.
- Do not invent concepts unsupported by the input.
- Never output text outside the JSON object.

Schema:
{
  "canonical_concepts": [
    {
      "id": "stable-kebab-case-id",
      "title": "Canonical Page Title",
      "type": "concept | topic | entity | claim | problem | method | algorithm | process | result | implementation_detail | experiment | quote | recommendation | event",
      "aliases": ["alternate names"],
      "summary": "1-3 sentence synthesized summary grounded in the input",
      "source_chunks": ["chunk_id values that support this concept"],
      "merged_from": [
        {"chunk_id": "source chunk id", "name": "original extracted concept name"}
      ]
    }
  ]
}

Extraction records:
{{raw_extractions_json}}
