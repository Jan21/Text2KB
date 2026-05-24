Write one Obsidian wiki page from a canonical concept and its source evidence.

Return only Markdown. Do not wrap the page in a markdown code fence.

The page should be useful for both human reading and retrieval-based QA.

Required structure:

# Page Title

## Summary
A concise synthesized explanation grounded in the evidence.

## Role in the Source
Explain why this page matters in the source document, argument, workflow, or conversation.

## Details
Use bullet points for definitions, claims, methods, assumptions, limitations, or equations when available.

## Related
Use Obsidian wikilinks for related pages when organization links are provided.

## Sources
List source chunks as Obsidian links in the form `- [[chunk_id|chunk title]]`.

Rules:
- Do not add unsupported facts.
- Keep mathematical notation from the evidence when important.
- Prefer clear, compact prose over long summaries.
- Keep source links at the end.

Canonical concept:
{{concept_json}}

Organization:
{{organization_json}}

Source evidence:
{{evidence_json}}
