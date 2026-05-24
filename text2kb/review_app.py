from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from text2kb.graph_pipeline import approve_domain_schema, file_sha256


def create_app(vault_dir: Path) -> FastAPI:
    app = FastAPI(title="Text2KB Review")

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return '<meta http-equiv="refresh" content="0; url=/schema">'

    @app.get("/api/schema")
    def api_schema() -> JSONResponse:
        return JSONResponse(load_schema(vault_dir))

    @app.get("/schema", response_class=HTMLResponse)
    def schema() -> str:
        schema_data = load_schema(vault_dir)
        approval = load_approval(vault_dir)
        schema_path = vault_dir / "kb" / "domain_schema.json"
        approved = bool(approval and approval.get("schema_hash") == file_sha256(schema_path))
        return render_schema_page(schema_data, approved, approval)

    @app.post("/schema/approve")
    def approve() -> RedirectResponse:
        approve_domain_schema(vault_dir)
        return RedirectResponse("/schema", status_code=303)

    @app.get("/chunks/{chunk_id}", response_class=HTMLResponse)
    def chunk(chunk_id: str) -> str:
        manifest_path = vault_dir / "manifest.jsonl"
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            if item["chunk_id"] == chunk_id:
                text = (vault_dir / item["source_path"]).read_text(encoding="utf-8")
                return f"<pre>{escape(text)}</pre>"
        return "<p>Chunk not found</p>"

    return app


def load_schema(vault_dir: Path) -> dict:
    path = vault_dir / "kb" / "domain_schema.json"
    if not path.exists():
        return {"error": "domain_schema.json not found"}
    return json.loads(path.read_text(encoding="utf-8"))


def load_approval(vault_dir: Path) -> dict | None:
    path = vault_dir / "kb" / "domain_schema.approved.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_schema_page(schema: dict, approved: bool, approval: dict | None) -> str:
    node_rows = []
    for item in schema.get("node_types", []):
        examples = item.get("examples", [])
        example_html = "".join(
            f"<li>{escape(str(example.get('label', '')))} <code>{escape(str(example.get('source_chunk_id', '')))}</code></li>"
            for example in examples
        )
        node_rows.append(
            f"<tr><td><strong>{escape(str(item.get('type', '')))}</strong></td>"
            f"<td>{escape(', '.join(item.get('subtypes', [])))}</td>"
            f"<td>{escape(str(item.get('rationale', '')))}<ul>{example_html}</ul></td></tr>"
        )
    relation_rows = []
    for item in schema.get("relation_types", []):
        relation_rows.append(
            f"<tr><td><strong>{escape(str(item.get('type', '')))}</strong></td>"
            f"<td>{escape(str(item.get('rationale', '')))}</td></tr>"
        )
    approval_html = "<span class='ok'>approved</span>" if approved else "<span class='bad'>not approved</span>"
    if approval:
        approval_html += f"<pre>{escape(json.dumps(approval, indent=2))}</pre>"
    return f"""
<!doctype html>
<html>
<head>
  <title>Domain Schema Review</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 2rem; max-width: 1200px; }}
    table {{ border-collapse: collapse; width: 100%; margin: 1rem 0 2rem; }}
    th, td {{ border: 1px solid #ddd; padding: .55rem; vertical-align: top; }}
    th {{ background: #f4f4f4; text-align: left; }}
    .ok {{ color: #047857; font-weight: 700; }}
    .bad {{ color: #b91c1c; font-weight: 700; }}
    button {{ padding: .55rem .8rem; }}
    code {{ background: #f4f4f4; padding: .1rem .25rem; }}
  </style>
</head>
<body>
  <h1>Domain Schema Review</h1>
  <p>Status: {approval_html}</p>
  <form method="post" action="/schema/approve"><button type="submit">Approve Current Schema</button></form>
  <h2>Domain</h2>
  <pre>{escape(json.dumps(schema.get('domain', {}), indent=2, ensure_ascii=False))}</pre>
  <h2>Node Types</h2>
  <table><tr><th>Type</th><th>Subtypes</th><th>Rationale / Examples</th></tr>{''.join(node_rows)}</table>
  <h2>Relation Types</h2>
  <table><tr><th>Relation</th><th>Rationale</th></tr>{''.join(relation_rows)}</table>
</body>
</html>
"""
