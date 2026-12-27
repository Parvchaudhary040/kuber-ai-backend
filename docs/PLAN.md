# Assignment implementation plan

Source: Simplify Money, Software Engineering Intern (Gen AI, Python), 5-page assignment. All pages read. Initially the separate 10-page journey PDF was image-only and attachment retrieval failed; a matching local copy was then located and all ten image pages reviewed before conversation orchestration. See JOURNEY_REVIEW.md. No final purchase receipt was visible. Conversation copy is this implementation's original wording.

## Requirements and verification map

| Assignment requirement | Implementation | Verification |
|---|---|---|
| Task 0: download/profile, three referrals, honest one-pager/screenshots, social follows | Applicant-only; no fabricated completion | Applicant supplies artifacts |
| Task 1: gold question through actual ₹10 purchase; screenshots, exact nudge, friction, three changes, timestamp | Applicant screenshot journey/teardown; separate from simulation | Review actual pages before flow implementation; applicant verifies timestamp |
| Task 2 A: conversations and sensible gold purchase nudge | typed classifications, gold education, quotes, safe clarification, unrelated and injection handling | parameterized assignment examples and unseen paraphrases |
| Task 2 B: execute and record purchase against user | explicit quote/confirmation, fixed or failing price source, atomic immutable ledger | exact money, duplicate and concurrent confirmation, ownership |
| Task 2 C: recurring purchase | daily/weekly/monthly SIP, pause/resume/cancel, dedicated worker, due execution | three instalments, month-end/leap day, failures, pause/cancel, restart/concurrency |
| Exact rupee 2dp; gold 4dp | Decimal and NUMERIC columns, explicit rounding | boundary tests and intentional rounding mutation |
| Never double charge | scoped durable request keys, confirmation lock, unique ledger origin and SIP/date | retries, competing sessions, duplicate chat/SIP requests |
| Full story from logs | structured JSON events with user, correlation, action, ids and results | verification script and log inspection |
| Price dependency failure | fail closed for new quotes/instalments, retry due SIP next tick | price failure test, no ledger side effect |
| Hidden variants and sequences | bilingual rule fallback with structured LLM provider; state validation independent of LLM | additional categories, ambiguity and edge cases |
| One command boot | Docker Compose: postgres, init, API, separate worker | docker compose up --build / health |
| Verify script | standalone HTTP client and worker demo | run against clean compose |
| Walkthrough recording <=5 minutes | applicant records actual demo; script/outline supplied | applicant submits real link |
| README <5 min, 8–10 judgment entries, AI disclosure (real mistake vs corrected), unfinished | README, journal, disclosure and audit | actual commands/results only |
| Optional bonus | initially deferred; later voice, expense specialist and reconciliation added (no frontend or deployment) | [live bonus verification](LIVE_VERIFICATION.md) |
| Submission | Git repo (or zip), recording, docs, Task 0/1, CV | applicant checks email package; no upload/email assumed |

## Architecture

    Caller -> FastAPI -> conversation orchestration -> classifier (optional LLM / local rules)
                    |-> quote / confirmation -> SQLAlchemy -> PostgreSQL
                    |-> SIP management -> SQLAlchemy -> PostgreSQL
    APScheduler worker -> due SIP processor -> same PostgreSQL and price provider
    All services -> JSON event logs (user_id, request_id, event and relevant ids)

The LLM never calls tools or observes secret config, identity tokens, balances or transaction APIs. Classifier output is Pydantic validated; application policy is the only path to persisting actions. Confirmations are explicit and bound to owner and quote. No real payment or financial account integration.

## Schema

* users: id (demo identity, PK); lock row serializes creation of an owner's requests.
* chat_states: user_id (PK), stage, quote_id, updated_at; short-lived user-specific context.
* purchase_quotes: id, user_id, request_key, INR/gram price, INR amount, gold grams, created/expires; confirmed status is represented by the uniquely keyed ledger receipt. UNIQUE(user_id, request_key).
* sips: id, user_id, request_key, INR amount, frequency, anchor day, next_due, status, created; UNIQUE(user_id, request_key).
* ledger: id, user_id, source (purchase/sip), origin_id, due_date, INR amount and price, gold grams, created. Unique source identity (purchase quote or SIP+due date). DB trigger forbids updates/deletes. Transactions and locks bind ledger and state mutation.

## API contract

Every private endpoint uses X-User-ID (demo identity, not production authentication); Idempotency-Key is optional for create requests and defaults to stable request fingerprints. Reuse it only for retries; use a new unique key for deliberate repeat actions.

| Method & path | Input | Result |
|---|---|---|
| GET /health | none | service + DB readiness |
| POST /chat | message | intent, reply, optional quote or SIP |
| GET /gold/price | none | price |
| POST /purchases/quote | amount | explicit quote and confirmation ID |
| POST /purchases/{id}/confirm | confirm=true | one receipt (same for repeat) |
| GET /purchases | none | user's one-time receipts |
| POST /sips | amount, frequency, start_date or anchor_day | schedule |
| GET /sips | none | user's schedules |
| POST /sips/{id}/{action} | pause/resume/cancel | resulting schedule |
| GET /ledger | none | user's immutable simulated receipts |

Worker supports a one-shot supervised demo with an explicit as-of date. Normal execution uses the application's clock; no public time-travel endpoint.

## Milestones

1. Traceable plan + environment and foundation.
2. Monetary kernel, quote and confirm, database invariants and history.
3. SIP calendar/execution and separate worker.
4. Conversation classification and routing (classifier created first; routing after viewing real journey).
5. Tests, rounding mutation, verification, README and audit.

Production exclusions: real payments, auth/token verification, investment personalization, actual market data, migrations for pre-existing schemas, cloud hosting. Database init is for this fresh simulation. 
