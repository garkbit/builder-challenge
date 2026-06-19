# Purchase-to-Pay (P2P) API

An agent-first Purchase-to-Pay REST API for a building-materials distributor: PO lifecycle →
goods receipt → 3-way invoice match → GL posting. Designed so an **AI agent** is the primary
consumer — consistent response envelope, machine-readable error codes with recovery hints,
typed contracts, idempotent mutations.

Design docs live in [`docs/`](docs/): `requirements.md`, `architecture.md`, `guardrails.md`,
`eval.md`, `implementation-plan.md`.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # if you don't already have the venv
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API comes up on http://localhost:8000. Interactive docs (and the OpenAPI tool manifest an
agent can consume) are at http://localhost:8000/docs and http://localhost:8000/openapi.json.

## Test it

```bash
pytest -q
```

## Response shape

Every endpoint — success or error — returns the same envelope:

```jsonc
{ "ok": true, "data": { /* ... */ }, "error": null,
  "meta": { "request_id": "req_…", "trace_id": null, "idempotent_replay": false } }
```

On failure, `ok` is `false`, `data` is `null`, and `error` carries a stable `code`, a `message`,
an actionable `hint`, structured `details`, and a `retriable` flag.

## Manual checks (Slice 0 — foundation)

```bash
# health -> success envelope
curl -s localhost:8000/healthz
# unknown route -> NOT_FOUND envelope (not HTML)
curl -s localhost:8000/nope
# workflow correlation: pass a trace id and see it echoed in meta + headers
curl -si localhost:8000/healthz -H 'x-trace-id: wf_demo' | grep -i x-trace-id
```

_Endpoints for the PO lifecycle, invoice matching, GL posting, and the agent wrapper are added
in subsequent slices; this README's manual-check section grows with each one._
