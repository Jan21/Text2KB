You are organizing a text knowledge base into an Obsidian wiki.

Return a single valid JSON object and nothing else.
The first character of your response must be `{` and the last character must be `}`.
Do not include markdown fences, commentary, explanations, apologies, or preambles.

Input is a canonical concept registry. Organize pages into folders and add important cross-links.

Allowed folders:
- concepts
- problems
- methods
- results
- implementation
- experiments
- sources

Rules:
- Every canonical concept id should appear in exactly one folder's pages list.
- Use "problems" for optimization/problem statements.
- Use "methods" for algorithms, procedures, reductions, solver approaches, and workflows.
- Use "results" for theorems, propositions, bounds, findings, conclusions, and observed outcomes.
- Use "implementation" for software, numerical strategy, and engineering details.
- Use "experiments" for evaluation setup and empirical findings.
- Use "sources" for quotations, recommendations, events, episodes, interviews, or source-specific records.
- Use "concepts" for topics, entities, definitions, and background concepts.
- Add links only when the relationship is useful for navigation.
- Never output text outside the JSON object.

Schema:
{
  "folders": [
    {"folder": "problems", "pages": ["canonical-concept-id"]}
  ],
  "links": [
    {
      "from": "canonical-concept-id",
      "to": "canonical-concept-id",
      "relation": "short relation label"
    }
  ]
}

Canonical registry:
{{canonical_json}}
