# Working conventions

How I build, and how I want you (the AI) to work with me. General to any project —
this is my standing setup, not anything specific to today's task.

## How we work together
- Ask clarifying questions about edge cases BEFORE writing code.
- Work in vertical slices: one workflow end-to-end, then run the tests, then move on.
- Plan before building: for non-trivial work, capture the requirements, the design, and a
  step plan as short documents, then build against them. Keep that context on the
  filesystem so the work can be picked up cleanly in a brand-new session.
- **Adversarial review at every step.** Before moving on from any step, actively try to
  break what we just built: hostile and edge-case inputs, boundary conditions, failure
  modes, and "what would a malicious caller or a buggy agent do here?" Treat it as a
  red-team pass, not a rubber stamp. Fix whatever it surfaces — and add a test for it —
  before continuing.
- Narrate decisions and trade-offs as we go.
- Commit after each working slice.
- Model routing: correctness-critical logic on the strong model; boilerplate on the
  fast/cheap model.
- Upon completion of a slice, include instruction on manual verification, such as a curl command, Postman instructions, UI navigation instructions, etc., as dictated by the nature of the change 

## Code style
- Clarity over cleverness: descriptive names, full braces, small focused modules,
  business logic kept separate from the transport/HTTP layer.
- Type the boundaries: typed request/response contracts, no untyped dicts at the edge.
- Comments explain *why*, and are written for a **junior engineer with little Python,
  API, or domain (accounting/ERP) background**: clear, simple, and self-contained. If a
  line leans on a non-obvious language or library idiom, or a domain term (e.g.
  "three-way match", "AP", "GL"), explain it in a few plain words — assume the reader is
  learning it from the comment.

## Designing for machine consumers
- When an agent or another program is the primary consumer of an interface, default to a
  consistent response shape, machine-readable error codes, next-action recovery hints, and
  idempotent mutations.

## Data / correctness
- Money is always Decimal, never float. Render as a fixed 2 dp.
- Validate input at the boundary; fail with clear, specific, machine-readable errors.
- Enforce invariants in code (don't trust callers) — and assert them in tests.

## Testing
- Tests after each slice, especially around money and state transitions.
- Pin edge cases and adversarial ("red-team") inputs, not just the happy path.
- Every adversarial review (see above) should leave behind at least one new test.
- Validate each step by hand as well as with tests: run a real request or command against
  the running system and confirm the expected result. Keep steps small enough to verify on
  their own.
