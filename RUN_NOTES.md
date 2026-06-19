# Test Run 1 — Process Notes

A shared, living scratchpad for this test run of the coding challenge. **Either of us
may add to this file at any time.** It is not the challenge deliverable — it's our
meta-log about *how the run goes*, so we can debrief at the end and decide what to
change (CLAUDE.md, prompt style, workflow, etc.).

- **Branch:** `test-run-1` (based on `main`, **never merged to main**)
- **Started:** 2026-06-19
- **Purpose of this run:** dry run / rehearsal. The *real* challenge run happens later
  on a separate branch and *will* be merged.

---

## How to use this file
- Add observations as they happen — friction points, good moments, surprises,
  ambiguities in the prompt, places where CLAUDE.md helped or got in the way.
- Keep entries short and timestamped-ish (rough ordering is fine).
- Don't edit each other's entries; append.

---

## Running log
<!-- Append entries below. Format: short bullet, who noted it (A = Aaron, C = Claude). -->

- (C) Set up branch `test-run-1` and this notes file before reading any challenge
  material, per Aaron's instruction.
- (C) Step 1: wrote REQUIREMENTS.md (Core C1–C14, Stretch S1–S3) then ran a 6-lens
  adversarial red-team workflow (financial, state-machine, agent-API, brief-fidelity,
  testability, scope/clarity) with an independent skeptic verifying every finding.
  Result: 52 raised → 34 confirmed real (0 blocker, 3 major, 24 minor, 7 nit), 18 rejected.
  The 3 majors: (1) money serialized "string or number" contradicted the 2dp regex;
  (2) Idempotency-Key behavior under-specified for `receive` (the double-count-prone call);
  (3) duplicate-SKU lines clashed with SKU-keyed receive. All applied in a rewrite.
- (C) Process observation for debrief: the adversarial-review-as-workflow pass was high
  value — it caught real internal contradictions a single read would likely miss. Two
  genuine product forks surfaced that need Aaron (match equality; 60-min Core scope), which
  is exactly the "ask before building" loop CLAUDE.md wants — but they surfaced at review
  time, not up front. Worth deciding: should I ask edge-case questions BEFORE the first
  draft, or is draft→review→ask (what happened here) the better rhythm?
- (C) Ran THREE adversarial rounds to convergence: round 1 (34 confirmed) on the first
  draft, round 2 (13 confirmed, incl. 4 NEW contradictions the big rewrite introduced) on
  the rewrite, round 3 (5 confirmed, all stale-table/wording from round-2 edits). Round 0
  raised→confirmed funnel each time, final automated cross-checks clean. Decisions locked:
  match = EXACT equality; ALL of C1–C14 must-ship (Aaron deliberately raised above the
  brief's "tests are a bonus").
- (C) Debrief candidate: a large rewrite is itself a source of new bugs — round 2 caught 4
  contradictions my own rewrite created. Lesson: after a big consolidation edit, always
  re-review; prefer smaller targeted edits where feasible. The verify-each-finding step kept
  noise low (18, then 1, then 0 rejected) — worth keeping.
- (C) Step 1 COMPLETE: REQUIREMENTS.md converged + committed on `test-run-1`. Manual
  verification for Aaron: open REQUIREMENTS.md; sanity-check §0 deviation callouts, the
  Open Questions block (Q1/Q7 resolved, Q2–Q6 defaults to confirm), and Appendix A.
- (C) Step 2 COMPLETE: wrote ARCHITECTURE.md, GUARDRAILS.md, EVALS.md (each: purpose /
  strategy / execution). Per Aaron's PROCESS NOTE, dialed effort down: ONE adversarial review
  pass (4 lenses, no verify stage, no iteration). 11 findings (0 blocker, 4 major incl. a
  dup), all real, all applied in a single fix pass. The review also surfaced a latent
  REQUIREMENTS bug (Appendix A claimed every Core code reachable, but
  NO_EXPENSE_ACCOUNT_FOR_CATEGORY is a deliberately-unreachable defensive code) — fixed with a
  carve-out.
- (C) PROCESS NOTE worked well: single-pass review (no iterate-to-dry) was much cheaper and
  still caught everything material. Debrief candidate: for doc work, default to ONE review
  round + apply, reserve multi-round convergence for the highest-stakes artifact (e.g.
  REQUIREMENTS). Most round-2/3 findings on docs are cheap consistency nits, not show-stoppers.
- (C) Step 3 COMPLETE: wrote PLAN.md (10 core steps + 3 stretch; goal/files/validation each,
  coverage map). ONE review pass (3 lenses) → 14 findings (1 blocker, 8 major), all applied:
  the big lesson was that "independently verifiable" validation checks reused already-consumed
  fixtures ($PO/$INV) — fixed with reusable shell helpers (mk_po/recv_full/mk_inv) so each
  adversarial case builds fresh state. Also plugged two genuinely missing Core codes from the
  plan (PO_ALREADY_INVOICED, IDEMPOTENCY_KEY_REUSED) and a Step-1 forward dependency, and added
  a DUPLICATE-vs-PO_ALREADY precedence clause to REQUIREMENTS C10.
- (C) Debrief candidate: when asking for "independently verifiable" steps, the review's highest
  value was checking that each manual command is actually *runnable in sequence* — fixture reuse
  bugs are easy to miss when writing and exactly what a builder hits live. Worth keeping a
  "verifiability" lens in any plan review.

---

## Debrief — to fill in at the end
Things to decide once the run is done:

### What worked
-

### Implementation log (core build)
- (C) Step 1 (C1/C5/C14) DONE: FastAPI scaffold, C1 envelope, AppError handler, /health,
  trace middleware. Adversarial review (1 agent, single pass — non-financial) caught a real
  **security blocker**: `re.match` + `$` let a *trailing newline* bypass the trace allow-list
  (log/header injection) → fixed with `fullmatch`. Also flagged that framework errors
  (404/405/422/500) and unhandled exceptions weren't using the envelope — fixed by handling
  them in the middleware + exception handlers, adding 4 transport codes (VALIDATION_ERROR,
  NOT_FOUND, METHOD_NOT_ALLOWED, INTERNAL_ERROR) to the registry + Appendix A. 12 tests green.
- (C) Debrief candidate: the adversarial reviewer was high-value even on a "boring" scaffold
  step — the `$`-vs-`fullmatch` newline bypass is a classic bug I'd written straight past.
  Worth keeping the per-step review even for non-financial slices.
- (C) Step 2 (C2) DONE: money (Decimal/HALF_UP/2dp), enums, state machine, full error
  registry. Money is financial → iterated review to convergence (2 passes). Pass 1 found
  BLOCKERS: `Decimal('NaN')`/`'Infinity'` rendered as "NaN"/"Infinity" on the wire; oversized
  values + `is_positive(NaN)` raised raw `InvalidOperation` (→500 not clean 422); permissive
  strings (" 12.50 ","+12.50","1e9","1_000"). Fixed: finite-guard + strict ASCII regex +
  quantize overflow→MoneyError. Pass 2 confirmed those closed, found one more: `\d` matched
  Unicode numerals ("١٢.٥٠") → fixed to `[0-9]`. 54 tests green.
- (C) Debrief: "iterate to convergence on financial logic" earned its keep — pass 2 caught a
  real bug (Unicode-digit bypass) that pass 1 missed. The money primitive is now hostile-input
  hardened before any caller exists, which is the right order (boundary safe first).
- (C) Step 3 (C4) DONE: ORM schema, MoneyType (Decimal-as-TEXT, exact), per-app in-memory DB,
  deterministic seed (4 vendors incl. active SERVICES + inactive, 3 accounts, 7 SKUs), vendor/
  SKU reads. Review caught two LATER-step landmines, fixed now: (1) money-as-TEXT means SQL
  ORDER BY/WHERE on money is LEXICOGRAPHIC — guardrail comment + hazard test + discipline to
  do all money math in Python/Decimal; (2) SQLite FK enforcement was OFF — enabled
  PRAGMA foreign_keys=ON per connection (+ orphan-insert test). 66 tests green.
- (C) Debrief: the reviewer's most valuable catches were "won't break today, will bite a
  later step" (lexicographic money sort, FK off). Worth explicitly asking the per-step review
  to look for latent landmines, not just current-step breakage.
- (C) Step 4 (C6/C9) DONE: POST /purchase-orders + GET detail. KEY money decision: parse the
  body with json.loads(parse_float=Decimal) (NOT FastAPI's default float binding) so JSON
  numbers stay exact. Financial → iterated review to convergence (2 passes). Pass 1 found 3
  real issues: oversized unit_cost/qty crashed to 500 (not clean 422); JSON true→qty 1. Fixed
  with MAX_AMOUNT/MAX_QTY caps + bool-reject validators. Pass 2 verified SOUND, flagged a
  trailing-zero false-reject (10.5000) → fixed has_max_2dp to normalize. 83 tests green.
- (C) Debrief: the parse_float=Decimal insight is the single most important money decision in
  the whole build — without it every JSON money number would round-trip through float. Worth
  capturing as a reusable pattern note for future API work.
- (C) Step 6 (C3/C8) DONE: idempotency store (identity = method+resolved-path+key, body-hash
  with numeric normalization, replay-before-state-gate) + goods receipt (partial/cumulative,
  atomic multi-line, qty cap, ambiguous-SKU). Reviewed hard (double-count surface). Review
  verdict: NO double-count/qty/idempotency must-fix — cap is SUM-based, receipts atomic,
  failed ops never stored, replays are snapshots — all empirically verified. Fixed 2 minors:
  whitespace-only Idempotency-Key now treated as missing (+ length cap); defensive db.rollback
  on teardown; added a dedicated canonical_body_hash test. 106 tests green.
- (C) Debrief: the most complex step had the FEWEST real defects — because the design doc
  (REQUIREMENTS C3) had already been hammered through 3 adversarial rounds, so the
  implementation just followed a hardened spec. Front-loading the spec review paid off here.
- (C) Step 7 (C10) DONE: POST /invoices + GET. Review found a financial must-fix: the DB
  UNIQUE backstop surfaced a duplicate as 500 → wrapped commit to translate IntegrityError →
  DUPLICATE_INVOICE. Hardened the duplicate-payment guard: trim + length-bound invoice_number,
  case-insensitive dedup (" INV-1 "/"inv-1" now caught). Added collision-precedence test. 120
  tests green.
- (C) Step 8 (C11) 3-WAY MATCH DONE — the headline overpayment control. Iterated review:
  verdict NO must-fix — exact-equality (reject over AND under), partial-blocks per-line (not
  sum), received value in Python/Decimal, all structurally sound. Added a per-line-not-sum
  regression test. 130 tests green.
- (C) Step 9 (C12) APPROVE + GL DONE — GAAP debit-Expense/credit-AP, balanced, atomic
  (invoice+GL+PO-close one txn), re-approve noop. Iterated review: NO must-fix on balance/
  direction/double-post/atomicity (all verified). Fixed 1 defensive gap: missing AP account
  now fails clean (not raw FK 500). 138 tests green.
- (C) Debrief: the two FINANCIAL-CORE steps (match, GL) had ZERO must-fix defects on first
  review — the spec had nailed the rules (exact match, GAAP direction, balance invariant) and
  the money primitive was already hardened, so the services were thin and correct. The earlier
  the correctness work (spec + money primitive), the cheaper the financial core.
- (C) Step 10 (C13) DONE: consolidated red-team module (full P2P happy path + state-unchanged-
  after-rejection), strict registry==Appendix-A contract test, pytest markers. Holistic
  completeness review found the per-step suite was comprehensive but the DOCS over-promised a
  few tests that didn't exist — closed all: NO_EXPENSE_ACCOUNT_FOR_CATEGORY test,
  received_goods_value helper isolation (received≠ordered), receive-by-unique-SKU + unknown-SKU,
  GL-balance property test. 150 tests green, 98%+ coverage.
- (C) CORE BUILD COMPLETE: all 10 core steps (C1–C14) shipped on `test-run-1`, 150 tests,
  ~98% coverage, every step adversarially reviewed (financial steps iterated to convergence).
  Stretch S1–S3 not built (out of this run's scope).
- (C) Debrief headline: the per-step adversarial review caught a real defect or hardening in
  EVERY step except the two financial-core ones — and those were clean precisely because the
  spec + money primitive were already hardened upstream. Net: front-load correctness into the
  spec and the lowest-level primitive; the higher layers then mostly "fall out" correct.
- (C) Follow-up patch (DUPLICATE_INVOICE backstop): a task flagged the IntegrityError→500 gap.
  The commit-wrap was already in place from Step 7, BUT it was too broad (caught all
  IntegrityError as DUPLICATE_INVOICE). Tightened it to translate only the (vendor,number)
  UNIQUE violation and re-raise unrelated ones (SQLite reports columns, not the constraint
  name — matched on the column signature). Extracted the dedup into a helper so the race could
  be tested; added the API-level "force the constraint → 409 not 500" regression test + a
  discriminator unit test. Confirmed po_service has no business UNIQUE (FK races correctly →
  INTERNAL_ERROR via middleware; documented). 152 tests green.
- (C) Debrief: good example of "look before you overwrite" — the reported fix was already
  applied (from an earlier review's spawned chip), so the value was in the SECOND-order issues
  the report also raised (over-broad catch, missing regression test), not the headline ask.

### What didn't / friction
-

### Proposed process changes
- [ ] CLAUDE.md tweaks:
- [ ] Prompt-writing changes:
- [ ] Workflow / tooling changes:
- [ ] Other:
