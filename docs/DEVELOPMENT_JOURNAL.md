# Factual development journal

This records decisions and observations made during implementation, not the applicant's personal experiences.

1. **Database:** PostgreSQL in Compose; rejected memory-only lists because retries and worker restarts must remain durable. SQLite is a local adapter for supported tests, not equivalent proof of PostgreSQL locking.
2. **Price provider:** fixed configurable INR/gram and an explicit failing provider; rejected silently using zero or stale quotes. Newly created quotes/instalments fail closed while an already issued quote uses its unexpired locked-in price.
3. **Rounding and limits:** floor gold to four decimals (never credit more grams than bought); INR values are exact and must have at most two decimals. Rejected floating-point math and silent currency rounding. Initially used an arbitrary INR 100,000 ceiling; after the real screenshots were reviewed, changed to the observed INR 50,000 maximum. The app inconsistently said INR 10 then INR 1 minimum; chose the latter explicitly and consistently.
4. **Duplicate requests:** stable default key by amount (purchase), with explicit key for intended repeats. Rejected random IDs on every retry because a client could lose the first response; avoid accidental repeat purchases even after a confirmation.
5. **Confirmation:** immutable ledger keyed by quote, user/quote locked in one transaction. Rejected LLM-triggered or implicit charging, mutable balance-only records, and a second charge on confirmation retry.
6. **SIP cadence:** calendar-day recurrence in India time, with monthly original anchor retained after a short month (Jan 31 → Feb 28/29 → Mar 31). Rejected adding 30 days or permanently moving the anchor to 28.
7. **Misses and pause:** each worker tick inspects persisted due dates, replays missed active instalments at current simulated price, bounded to 100 per SIP per tick; explicit pause means no back-charge for missed days when resumed. Rejected scheduler-only job history and catch-up during a pause.
8. **Concurrency:** use owner row locks plus quote/SIP row locks, unique ledger execution keys, and atomic state/ledger writes. Rejected process-local mutexes because the API and worker are separate containers.
9. **Language-provider safety:** classify to a closed Pydantic type, keep injection filtering and mutation evidence deterministic. Rejected unrestricted LLM tool calling and relying on LLM-only amounts or confirmations. The model is optional and can add read-only semantic understanding; malformed/unavailable providers fall back. After reviewing screenshots, retained the question → recommendation → explicit purchase → amount → quote journey with 15-minute owner-scoped context. Rejected changing a bare "yes" into a debit.
10. **Test runner:** maintained the tests in unittest-compatible form so they run with Pytest and in a constrained local environment. The actual Pytest run became possible using a cached Pytest 8.3.3 package; no claim of installed container dependencies is made.

## Actual AI output error and correction observed

Initial smoke check (Python 3.14 / local SQLite) did not pass: a confirmed receipt and its replay had the same ledger ID but their JSON timestamps differed. The initial ORM response had a UTC `Z` suffix while SQLite persisted a naive timestamp. The original schema merely declared `created_at: datetime`. The equality assertion failed in the local smoke test.

Correction: the response validators normalize timestamps to UTC, restoring timezone metadata only for the known SQLite adapter. The corrected receipt and replay must be checked byte-for-byte at the JSON object level. This is an actual generated-code flaw, not a user-written correction or invented interview experience.

## Environment observations

- Initial workspace was empty, with no repository. Initialized a new repository named `kuber-ai-backend` and used an explicit AI commit identity to avoid impersonating the applicant.
- Python on this machine is 3.14.4; the container pins Python 3.11.
- Docker CLI is installed, but initial engine connection failed (Docker Desktop Linux pipe missing).
- Pytest and APScheduler were not installed; the initial pip installation returned no matching distributions.
- The assignment was parsed completely (5 pages); the journey PDF had no text and attachment materialization initially failed. Later found the exact filename and byte size (2,868,345 bytes) in Downloads, rendered all 10 pages, and visually reviewed them before writing conversation orchestration. Screenshot pages display chat but not a completed purchase receipt.
- Local purchase/SIP suite: 14 tests passed under unittest, then 14 passed using cached Pytest 8.3.3.
- Intent classifier suite: six tests passed under unittest, including all 16 supplied examples and SIP command forms.
- Real mutation check changed the rounding from DOWN to HALF_UP, causing `Decimal('0.0020') != Decimal('0.0019')`. The script restored the original source in a finally block and the test passed.
- Python 3.11.15 is also present in a managed installation but lacks the needed dependencies. Package installation failed and Docker Desktop start was requested but the Linux server remained unreachable.
- Subsequent local milestones: 20 passed; 23 passed after worker-process restart and concurrent create tests; 30 passed after connecting conversation and testing relative days; final 31 passed in 18.56s after adding a recurring paraphrase and adversarial model policy test.
- Full local verification script passed: the conversation prompted for amount; INR 333.33 recorded exactly 0.0333 g once; 3 instalments dated Dec 26–28 2026, no duplicates, pause/cancel and empty other-owner ledger.
- `docker compose config --quiet` exited 0; `docker compose up --build --detach` exited 1 due to missing Docker Desktop Linux pipe. Python 3.11 syntax compilation exited 0 (not a Python 3.11 runtime test).

## Independent review follow-up (actual decisions and observations)

- Re-ran the original unmodified suite: 31 passed in 21.40s. Added adversarial tests before repairs: 13 cases yielded 37 failed subtests/assertions and 3 errors (not 40 distinct defects). After first repairs all 13 passed. Follow-up probes yielded 8 failures and 2 errors across 15 tests, then all 15 passed. Two further reported-speech SIP examples failed before the positive-authorization gate was added.
- Rejected trying to enumerate only forbidden words: negative and reported sentences kept slipping through. Retained the required bare SIP command and explicit affirmative requests, with clarification for other forms. Rejected guesses about currency, amount units and dates.
- Chose durable aliases for equivalent default-key SIP dates rather than changing the established request fingerprints. The aliases preserve replay behavior across midnight and process restarts. An explicit unique request key remains the opt-in for deliberately identical new schedules.
- Chose a purchase-origin partial unique index in addition to the existing unique execution key because the nullable due date allowed a second purchase origin with a different execution key; added database-side source/due-date validation. Existing initialization upgrades these constraints without dropping data. PostgreSQL execution could not be tested.
- Chose an optional static token check rather than replacing the evaluator's header contract or adding an identity-provider service. Demo mode is intentionally untrusted and localhost-only. Tokens are never included in request log fields.
- Rejected visual inspection of printed logs as verification. Added assertions on correlated request IDs, exact money, purchase receipt IDs, three worker due dates/ledger IDs, and pause/cancel events. Still not a transactional outbox.
- The strengthened consent guard temporarily regressed the original `Tell me about digital gold` education test: 52 passed, 1 failed. Restored read-only education precedence without weakening the assertion. Final expanded suite: 53 passed in 29.52s. Default and custom INR 12345.67 local verification passed; rounding mutation reproduced the failure and restored correct source. Docker Compose config and Python 3.11.15 syntax passed; actual Docker boot still failed because its named pipe was unavailable.

## Simplification review

- After the applicant reported that the project worked in their manual check, reviewed all tracked code for unnecessary complexity. Reused one UTC timestamp validator for the three response models and the context/expiry checks; removed an unreachable provider-selection branch already covered by validated configuration; shortened relative-date and idempotency-key handling; removed an unused exception binding and verification callback parameter. Kept every feature, dependency, database constraint, test and log assertion. The fixed-price provider retains its own validation contract.
- Actual post-cleanup results: 53 tests passed in 24.74s, `scripts/verify.py --local` passed with correlated JSON logs, Compose configuration validation and Python 3.11.15 syntax compilation passed. This execution environment was denied Docker engine access; the applicant's reported manual success is distinct from independently executed evidence.
- The applicant approved six valid, unused branch names: `setup`, `purchases`, `sips`, `chat`, `hardening`, `cleanup`. Preserved the original commits and used cumulative milestone branches rather than rewriting or manufacturing history. The new cleanup commit is on `cleanup`, not `main`.

## Optional bonus follow-up (26 December 2026)

- Reread the assignment's exact three bonus tasks. Applicant approved cumulative branch names `voice`, `expenses`, `reconciliation` after Git validation, and selected Groq speech recognition. The previous public main was the starting point. Baseline 53/53 passed.
- Chose raw bounded audio uploads and existing HTTPX instead of a new multimedia stack or frontend. Rejected automatically forwarding recognized words into chat because speech-recognition mistakes could create a schedule or confirmation. The transcript has an explicit review/correction step and no transactional access. Voice tests passed with a mock, not real speech recognition (61 total).
- Chose a separate expense table and deterministic specialist router rather than expanding the gold LLM schema or allowing an LLM to create expenses. Amount and category are the minimum viable recording contract, with existing owner locks/idempotency. Existing gold quote context resets when changing specialists. Chose all-time totals rather than guessing requested date filters, and clarified mixed commands. An additive upgrade test retained an existing gold receipt (75 total tests passed).
- Chose explicit processor charge IDs and chronological event ordering for reconciliation instead of guessing whether identical amounts indicated a second debit. The analyzer distinguishes replays, double charges, missing prior confirmation and conflicts, and never writes to the ledger. The example is synthetic and not a source of actual payment evidence. All 88 tests passed; original and bonus local verification scripts passed; mutation check reproduced incorrect rounding and restored correct source. Compose configuration passed, but Docker engine named pipe was unavailable. The detailed bonus audit is retained separately with submission documents; subsequent live evidence is in [LIVE_VERIFICATION.md](LIVE_VERIFICATION.md).

## Gemini provider migration (26 December 2026)

- The applicant has a Gemini key rather than a Groq key and requested switching both language and speech providers. Verified the configurable default `gemini-3.5-flash-lite` supports audio input and structured outputs in Google's model documentation. Kept HTTPX and the two provider protocols, using a small shared REST request instead of adding an SDK dependency.
- Chose native inline audio JSON (10 MiB original upload limit remains below the documented 20 MB inline request limit after base64 expansion). Normalized MIME aliases without changing supported uploads. The review-before-chat boundary and gold confirmation semantics are unchanged. Gemini response text is validated locally, incomplete/blocked responses fail safely, and no credential is logged or included in the URL.
- Migrated the existing provider-specific tests to the Gemini response format without removing their malformed-data, rate-limit, timeout or invented-action assertions; added seven cases for configuration and speech failures. Actual run: 95 passed in 65.53s; `verify.py --local`, `verify_bonuses.py --local`, and `docker compose config --quiet` all exited 0. The local environment had no configured Gemini key, so no live Google request or real speech-accuracy test was claimed. The old Groq commits remain in history.

## Live verification follow-up (26 December 2026)

- Applicant populated the ignored `.env` and provided successful `docker compose up --build -d` terminal output. Direct Docker CLI access in the assistant's environment was denied; the independently accessible HTTP API returned health 200 with a ready database. Fresh local 95 tests passed in 34.04s, local verification and mutation tests passed, and testing used isolated synthetic users.
- Observed live model-influenced classification (`ambiguous` locally, `education` from the running API), four concurrent quote and confirmation retries returning a single receipt, expense replay and isolation, the four-anomaly reconciliation sample, an actual scheduler instalment, and the SIP's final cancellation. Generated a short synthetic spoken WAV using Windows SAPI; the live voice endpoint returned HTTP 200 and `What is the price of gold?`, requiring review. No secret, applicant recording, or real payment data was retained. See LIVE_VERIFICATION.md for evidence and remaining full-container coverage limits. No implementation change was necessary.

## Submission publication (27 December 2026)

- At the applicant's explicit instruction, retain the separate AI disclosure, audits and walkthrough outline in a local submission backup and remove them from the current published tree. Keep the decision journal and factual verification evidence. With the applicant's approval, standardize Git author and committer metadata to the verified repository-owner account while retaining the original commit order, messages, dates and content in a verified history backup. This metadata change does not alter the documented AI-assisted development process.
