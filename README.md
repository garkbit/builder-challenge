# Purchase-to-Pay (P2P) API

A clean, **agent-first** Purchase-to-Pay REST API (the tool-calling interface for an
agentic procurement workflow). See [REQUIREMENTS.md](REQUIREMENTS.md) for the contract,
[ARCHITECTURE.md](ARCHITECTURE.md) for the design, [GUARDRAILS.md](GUARDRAILS.md) for the
invariants, [EVALS.md](EVALS.md) for the test strategy, and [PLAN.md](PLAN.md) for the build
steps.

## Run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Then the API is at `http://localhost:8000`. Quick check:

```bash
curl -s localhost:8000/health | jq
```

## Test

```bash
pytest -q
```

No external infrastructure: the database is in-memory SQLite, seeded deterministically on
startup.
