Merge candidate domain schemas into one approved-review-ready schema.

Return a single valid JSON object and nothing else.
The first character of your response must be `{` and the last character must be `}`.

Preserve examples and rationale. Prefer the common base graph schema plus compact domain-specific extensions. Merge duplicate node subtypes and relation types.

Base graph schema:
{{base_schema_json}}

Candidate schemas:
{{candidate_schemas_json}}
