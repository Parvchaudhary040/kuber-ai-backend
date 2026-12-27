# Independent adversarial review — 25 December 2026

Historical review snapshot. Subsequent live Compose HTTP/PostgreSQL, worker and Gemini verification is recorded in [LIVE_VERIFICATION.md](LIVE_VERIFICATION.md); remaining full-container test limits are stated there.

## Verdict

The original repository was **not ready for submission** despite its passing tests. The review independently reread the five-page assignment and inspected the existing tracked source, tests and documentation. It reproduced critical unintended schedule creation, high-severity duplicate schedule and amount interpretation defects, and weaker-than-claimed audit/constraint coverage. The technical repairs are locally verified; **final acceptance remains conditional** on real PostgreSQL/Docker execution and applicant-only deliverables. No hidden evaluator tests were available.

## Findings and corrective evidence

Severity refers to the original implementation's potential behavior in the simulator, not real money lost. No real payment was made.

| Severity | Reproduction / finding | Correction and regression evidence |
|---|---|---|
| Critical | Negated, informational and reported SIP text could create active plans: `I don't want to start a SIP of Rs 500 daily`, `Explain a SIP of Rs 500 monthly`, `Someone suggested a SIP of Rs 100 daily`. Unsupported assets could become gold SIPs. | Positive command evidence required, injection/negation/information/asset guards, ambiguity without mutation. Tests inspect both response and persisted plans. |
| High | Omitted start date, `tomorrow` and explicit ISO date resolving to the same schedule created separate plans; potential repeated instalments. | Serialize owner writes, match effective schedule and persist durable alias. Concurrent mixed routes and relative retries across days tested. |
| High | Unicode/spaced negatives, exponents, INR scales and foreign currencies could be interpreted as different positive amounts; `50 paise` became INR 50 and `10 million` became INR 10. | Normalize punctuation/signs, parse supported scales exactly, refuse ambiguous/non-INR units, ordinary Decimal API strings only, reject invalid ranges; test both valid and rejected amounts. |
| High | `Pause SIP 1234` or contradictory actions could change the only unrelated schedule. | Single clear action plus either no qualified target or an exact UUID; ambiguous instructions do not mutate. Polite English/Hinglish management tested. |
| High (defense in depth) | Nullable purchase due date let a duplicate origin with a different execution key bypass the composite unique constraint. Invalid source/due-date combinations were accepted by direct DB insert. | Partial unique purchase-origin index, source/due validation, SQLite FK enforcement, PostgreSQL truncate protection. Direct insert tests passed on SQLite; PostgreSQL DDL remains unverified. |
| High (deployment scope) | Demo callers could spoof `X-User-ID`. Owner scoping alone is not authentication. | Optional token mode rejects wrong/missing bearer credentials, validates settings and does not attribute unauthorized calls to victim owner. Default remains demo for the evaluator; this is not a production identity system. |
| Medium | Confirmed/expired quote replays looked pending; a bare `yes` after direct confirmation incorrectly said nothing had been purchased. | Quote state snapshot with receipt ID, scoped current-state lookup and truthful reply. Tests cover direct API and chat replays, expiry and no duplicate ledger. |
| Medium | Abandoned purchase context could leak into later amount-only text. | Reset context on unrelated/negated/blocked requests; tests show no quote created after abandonment. |
| Medium | Unrecognized or absurd start date could silently default or eventually overflow. | Unsupported start-date descriptions clarify; explicit dates over 3660 days rejected; past-date and monthly-anchor behavior preserved. |
| Medium | Verification accepted arbitrary gold quantity at nondefault price and merely printed logs. Direct price/history and deferred worker details were incomplete. | Exact Decimal checks for all quote/ledger outputs, correlation of user/request/run/receipt/SIP and due-date events, expected counts, explicit log events and errors. Default and custom-price local flows executed. |
| Medium | Worker failure during per-plan SQL processing could abort the whole tick; health only queried one table. | Log and retain failed due date, retry; check all tables and report unavailable DB on missing schema. Synthetic error and reinitialization tested. |
| Low | Bad/zero poll interval and blank env values were not clearly handled; some valid punctuated currency and polite commands were rejected. | Validated settings/defaults, ordinary money grammar, punctuation and polite paraphrases covered. |

## Executed evidence (not assertions from inspection)

- Baseline: `python -m pytest -q` → **31 passed in 21.40s**.
- New independent probes before fixes: `python -m unittest tests.test_adversarial_review -q` → 13 tests, **37 failures and 3 errors** (including subtests/cascading assertions; not 40 independent defects). After first fixes, all 13 passed.
- Follow-up probes before fixes: 15 tests, **8 failures and 2 errors**; after fixes, 15 passed. Two additional reported-speech phrases reproduced active unwanted schedules before the affirmative gate. During the next full run, the new guard caused one original education test to fail (52 passed, 1 failed); fixed classification ordering rather than weakening the original test.
- Expanded full suite: **53 passed in 29.52s** (`python -m pytest -q`). The original 31 tests remain unchanged; 22 new tests covering multiple subcases are in `tests/test_adversarial_review.py`.
- `python scripts/verify.py --local`: **PASS**, including asserted correlated JSON logs, with default simulated INR 10000.00/g; also **PASS** with INR 12345.67/g.
- `python scripts/check_rounding_mutation.py`: deliberate `ROUND_HALF_UP` over-credit reproduced `Decimal('0.0020') != Decimal('0.0019')`; **mutation caught** and correct `ROUND_DOWN` restored and test passed.
- Python **3.11.15** `compileall` exit 0, syntax only. Actual API/test execution: Python **3.14.4**, cached Pytest **8.3.3**, SQLite files, installed local dependencies.
- `docker compose config --quiet`: exit 0. `docker compose up --build --detach`: exit 1, Docker Desktop Linux Engine named pipe not found. This did not run PostgreSQL, container initialization or scheduler interval jobs.
- Groq HTTP boundary tested with mocked 429, malformed response, fabricated mutation fields, and timeout. No paid key, real live request, or live-model accuracy claim.

## Assignment requirement-by-requirement re-audit

PASS below means tested using the available local simulator, unless explicitly described as document or mock evidence. The original detailed audit is retained separately with the submission documents for the exact per-message map, Task 0/1 source evidence, and every submission line.

| Requirement | Result | Evidence / remaining work |
|---|---|---|
| Task 0 complete app profile, three referrals, honest feedback/one-pager, social follows | NOT VERIFIED / NOT DONE | Applicant-only actions and personal feedback; not fabricated. |
| Task 1 actual journey screenshots, nudges, 1–2-page teardown, friction and three improvements | PARTIAL | Ten pages reviewed before conversation flow in original build; `JOURNEY_REVIEW.md` contains observations, quotes and engineering changes. Applicant must add own truthful feedback. |
| Task 1 actual INR 10 transaction timestamp | NOT VERIFIED | Screenshot time is a chat message, not a receipt; need authentic payment evidence. |
| Task 2 A: language→intent→reply→appropriate path | PASS LOCAL | All 16 supplied inputs plus unseen English/Hinglish; `test_intents.py`, `test_chat.py`, adversarial cases. |
| Education, price, ambiguous/unsupported, advice | PASS LOCAL | Original examples and journey verification; safe education, no transaction without clear action. |
| Injection, malformed LLM and unavailable provider | PASS MOCKED/LOCAL | No model-only mutation, exact quote-ID confirmation, validated closed outputs, provider HTTP mock tests. |
| Task 2 B: purchase with amount, price and gold, history | PASS LOCAL | Exact quote, locked price, one ledger receipt; API/worker tests. |
| Explicit confirmation, single use, replay and expiry | PASS LOCAL | Confirm true or exact chat UUID; bare yes never commits; cross-user/wrong/expired/replay cases. |
| Durable duplicate prevention and transactions | PASS LOCAL / PG UNVERIFIED | Existing concurrent purchase requests and confirmation tests; new API/database reopen tests; SQLite file results. |
| Two-decimal INR and four-decimal gold; no float; rounding mutation | PASS LOCAL | Decimal validation, round down, invalid precision/limits, custom-price verification, deliberate mutation caught. SQLite is not production exact-numeric storage. |
| Price failure deliberate | PASS LOCAL | Fixed/fail provider, 503 or structured reply, no partial new ledger, locked quote confirmation, deferred instalment. |
| Task 2 C: daily, weekly and monthly schedules | PASS LOCAL | Calendar tests, create/manage via chat/direct API, start dates and anchors. |
| Pause/resume/cancel and missed runs | PASS LOCAL | Terminal cancellation, skip due dates before resume, catch-up limit, real one-shot subprocess restart tests, pause race. |
| Month-end, leap year, past/far future dates | PASS LOCAL | Original leap/month-end tests, additional date rejection. |
| Duplicate SIP creation and instalment execution | PASS LOCAL / PG UNVERIFIED | Concurrent equivalent date creation, explicit intentional key, per-origin/due uniqueness and original repeated worker tests. |
| Read one user's journey from logs | PASS LOCAL | JSON owner/request/run correlation and ledger IDs/dates asserted; deferred and DB error events; not crash-atomic. |
| User isolation | PASS LOCAL (DEMO SCOPING + TOKEN MODE) | Other owner quote/history/SIP access rejected; optional spoof prevention. Default header is not authentication. |
| Database health/config/init and restart | PASS LOCAL / PG UNVERIFIED | Missing table health 503, reinitialize, file DB reopen receipt replay, invalid config and worker recovery. |
| APScheduler dedicated worker | IMPLEMENTED / UNVERIFIED RUNTIME | Separate Compose worker, one-shot real subprocess tested; continuous scheduling blocked locally. |
| One command clean Docker boot; Python 3.11/PostgreSQL | BLOCKED | Compose syntax and Python 3.11 compilation pass, Docker daemon unavailable; no container or PG results. |
| Verification script demonstrates three instalments, duplicate prevention, pause/cancel, ledger, logs | PASS LOCAL / COMPOSE UNVERIFIED | Both default/custom local prices checked, exact dates and correlated logs; Compose path not executed. |
| README under five minutes, architecture, API, decisions, unfinished list | PROVIDED / BOOT TIME UNVERIFIED | README and docs; no unsupported startup-time claim. |
| Test all provided prompts, unseen variants, mutation, concurrency, dependencies | PASS LOCAL | Preserved original tests, added independent regressions; hidden tests themselves unavailable. |
| Git history, decision log 8–10, truthful AI disclosure | PROVIDED | Original ten genuine commits, independent review commits, journal and specific observed AI errors; applicant personal disclosure must be truthful. |
| Submission repo ZIP/link, walkthrough video, CV, email | PARTIAL | Local Git repository; reviewed archive delivered separately. No public repository push, applicant video, CV or submission email claimed. |
| Optional voice / additional domain / reconciliation | IMPLEMENTED IN FOLLOW-UP | See [live verification](LIVE_VERIFICATION.md) for subsequent observed Gemini and bonus smoke tests and remaining limits. |

## Remaining risks / acceptance gates

1. Run `docker compose up --build` on a machine with Docker Engine running; require health and separate scheduler service. Then run `python scripts/verify.py` and the PostgreSQL `TEST_DATABASE_URL` test command in README. Do not reuse a production database for tests.
2. Test PostgreSQL initialization against both a new database and the earlier schema. Existing bad data would cause the new unique index to reject duplicates rather than silently deleting historical rows. Full schema migration/least-privilege DB roles are outside this simulator.
3. Exercise real continuous background scheduling, actual DB downtime and restart, and real Gemini (if using it). The SQLite failure mocks and one-shot subprocesses are not substitutes for that runtime environment.
4. Default demo identity is intentionally spoofable by callers who know an ID. Use token mode for controlled local access demonstrations; production requires verified identities/TLS. Log privacy and crash-atomic event delivery need a production design. Free-form fallback has finite language coverage; clarification is deliberately safer than guessing payment instructions.
5. Complete applicant-only Task 0/1 evidence, real transaction timestamp, recording, CV and submission. Do not represent the simulated ledger as real purchase proof.
