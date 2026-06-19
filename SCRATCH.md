# Scratch — fill in LIVE (this is a template, not pre-written answers)

## 1. Clarifying questions to open with (pick the sharpest 4–6)
- Scope: breadth (all endpoints) or depth (fewer, rock-solid)? How much weight on stretch?
- GL direction: brief says "Dr AP / Cr Expense" — GAAP-correct is the reverse. Which do you want?
- 3-way match: exact, or a tolerance band? Partial receipt → block the match, or flag and continue?
- Tax / freight on the invoice vs the PO line totals?
- Agent consumer: want machine-readable error codes + recovery hints? idempotency? a tool/OpenAPI schema?

## 2. Design — sketch this live, AFTER the questions
- Entities + state machine:
- Response shape / error model:
- 3-way match rule:
- GL posting rule:
- Endpoint list:

## 3. Build plan (vertical slices)
1. Scaffold + seed data + /health (run it)
2. PO lifecycle (create / submit / receive) + tests
3. Invoice + 3-way match + tests
4. GL posting (balanced) + tests
5. Validation sweep
6. Stretch: exposure → agent wrapper → (more if time)

## 4. Notes / decisions made during the call
-
