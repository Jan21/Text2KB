Extract reusable wiki knowledge from this source chunk.

Return a single valid JSON object and nothing else.
The first character of your response must be `{` and the last character must be `}`.
Do not include markdown fences, commentary, explanations, apologies, or preambles.
If the chunk contains no reusable technical knowledge, return:
{"concepts": [], "claims": [], "open_questions": []}

Schema:
{
  "concepts": [
    {
      "name": "canonical concept name",
      "type": "concept | topic | entity | claim | problem | method | algorithm | process | result | implementation_detail | experiment | quote | recommendation | event",
      "definition": "precise definition if present",
      "summary": "1-3 sentence explanation",
      "aliases": ["alternative names"],
      "related": ["related concept names"]
    }
  ],
  "claims": [
    {
      "statement": "specific claim, theorem, design decision, or observation",
      "concepts": ["concept names this claim belongs to"]
    }
  ],
  "open_questions": [
    {
      "question": "question that this chunk raises or partially answers",
      "concepts": ["related concept names"]
    }
  ]
}

Rules:
- Use the source wording faithfully.
- Prefer fewer, higher-quality concepts over many shallow ones.
- Include equations or symbols only when they are essential.
- If a field is unknown, use an empty string or empty list.
- Keep every item grounded in this chunk.
- Never output text outside the JSON object.

Chunk metadata:
{{metadata_json}}

Chunk markdown:
"""
{{chunk_markdown}}
"""
