# Kuber.AI backend

An interview-friendly, simulated digital-gold backend for the Simplify Money Gen AI/Python internship assignment.

**Current status:** the backend conversation, purchase and SIP APIs, database model, separate worker, optional Gemini classifier and all three bonus features are implemented. The ten screenshot pages were reviewed from a matching local PDF before the conversational orchestration was written. 96 local tests passed, and live Compose HTTP, PostgreSQL-backed operations, scheduler execution, Gemini language classification and Gemini voice transcription were observed. See the [live verification report](docs/LIVE_VERIFICATION.md) for precise evidence and remaining limitations; applicant-only submission artifacts remain unverified.

## Quick start (target: under five minutes)

Prerequisites: Docker Desktop/Engine with Compose v2 running. From this repository:

```sh
docker compose up --build
```

The command starts PostgreSQL 16, initializes its schema and immutable ledger trigger, starts FastAPI on http://localhost:8000 and runs a dedicated APScheduler worker. No LLM API key or paid service is required. Initial image and dependency downloads depend on network speed.

- [Chatbot demo](http://localhost:8000/) served by FastAPI with no frontend build step.
- OpenAPI interactive docs: http://localhost:8000/docs
- Health check: http://localhost:8000/health
- Stop services: `docker compose down` (retains the database volume).
- Compose intentionally binds the demonstration API only to localhost.

**Verification caveat:** The applicant started the Compose stack, and live HTTP, PostgreSQL-backed operations, Gemini calls and one scheduled instalment were observed. Full PostgreSQL regression, fresh-volume startup, restart behaviour and three accelerated Compose instalments remain independently unverified.

Local evidence: see [the independent review](docs/REVIEW_AUDIT.md) for baseline failures, regression results, severity and remaining blockers. The local runtime used Python 3.14.4/SQLite, not a PostgreSQL container.

## Recording a chatbot demo

Use the default demo authentication mode. The browser remembers a random demo user ID and an editable display name. Change the name from the avatar before recording. Clearing the chat view keeps the account, server context and activity. Refreshing the page clears the visible conversation.

1. Select **Buy digital gold**, edit the amount and send. Review the quote, click **Confirm purchase**, then open **Activity** to show the receipt.
2. Clear the view with the pencil icon. Select **Start a gold SIP** and send the edited prompt to create a schedule. Use the plan controls to pause, resume or cancel it.
3. Use **Track expenses** to record a sample expense and then show the total.
4. Click **Check transactions** to analyse the included sample log or upload your own JSON. This check is separate from your account ledger.
5. With Gemini configured, use the microphone. If the microphone is unavailable, the composer offers an audio upload. Audio goes to the transcription provider. Review the transcript before pressing Send.

## Architecture

```text
HTTP caller
  |
  +-- FastAPI: typed inputs, owner scoping, request logs
       +-- Purchase quote -> explicit confirmation -> ledger
       +-- SIP create/manage -> persisted schedule
       +-- Conversation flow -> intent classifier (local fallback / optional Gemini)
       |
       +-- SQLAlchemy sessions -> PostgreSQL

APScheduler dedicated worker -> due-date processor -> PostgreSQL
                              -> simulated price provider
                              
API + worker -> structured JSON events
```

PostgreSQL is the source of truth. A scheduler tick is not a financial transaction itself; each instalment is processed in its own database transaction and has a distinct unique execution key.

## Direct API examples

All private routes require `X-User-ID` (a synthetic demo identity). Default `AUTH_MODE=demo` is intended only for the localhost assignment evaluator: any caller able to reach it can impersonate a known header value. For a stronger local demonstration set `AUTH_MODE=token` and `USER_TOKENS_JSON` to a JSON object mapping user IDs to different random tokens (16-256 printable ASCII characters). Each private request must then also send `Authorization: Bearer YOUR_TOKEN`; a mismatched token is rejected with 401. The ORM scopes every resource operation to the authenticated identity. Static tokens are not a production identity provider, token lifecycle or TLS solution.

Use a unique `Idempotency-Key` for a deliberate new transaction or schedule. Omit the header to deduplicate identical normalized parameters, including equivalent SIP dates (omitted, relative, or ISO dates resolving to the same schedule). Persisted aliases keep retries stable across midnight and restarts. Retrying an identical request returns the same quote/SIP; using the same explicit key with different parameters returns HTTP 409.

The examples below use curl in a POSIX shell. Windows users can paste the JSON bodies into Swagger UI or run `scripts/verify.py`.

### Price and quote

```sh
curl http://localhost:8000/gold/price
curl -X POST http://localhost:8000/purchases/quote \
  -H 'X-User-ID: demo-alice' -H 'Idempotency-Key: purchase-example-1' \
  -H 'Content-Type: application/json' -d '{"amount":"333.33"}'
```

The default simulated price is INR 10000.00/g, **not a live market price**. The quote for INR 333.33 returns 0.0333 g, a UUID, price, INR amount, issue time, expiry, status and `requires_confirmation`. No ledger entry exists yet. After confirmation or expiry, retries return the existing quote with its actual state (and receipt ID if confirmed), not a misleading new payment prompt.

### Conversational journey

```sh
curl -X POST http://localhost:8000/chat -H 'X-User-ID: demo-alice' \
  -H 'Content-Type: application/json' -d '{"message":"Is gold a good investment right now?"}'
curl -X POST http://localhost:8000/chat -H 'X-User-ID: demo-alice' \
  -H 'Content-Type: application/json' -d '{"message":"purchase recommendation"}'
curl -X POST http://localhost:8000/chat -H 'X-User-ID: demo-alice' \
  -H 'Content-Type: application/json' -d '{"message":"digital gold purchase"}'
curl -X POST http://localhost:8000/chat -H 'X-User-ID: demo-alice' \
  -H 'Content-Type: application/json' -d '{"message":"10 rupees"}'
```

The amount-only reply is recognized only following the same user's explicit purchase prompt or a recent quote (15-minute context). The final chat reply carries an exact quote object. Send `confirm QUOTE_ID` through chat or use the typed confirmation endpoint below. A bare "yes" is not sufficient. Generic "I want to invest 5000" or "gold" gets clarification; a question such as "How much gold for 500 rupees?" gets a read-only estimate. The conversation returns typed fields (`intent`, `reply`, `action`, optional quote/receipt/SIP and error `code`). Handled domain errors return a structured chat reply with code, while direct transactional endpoints use HTTP 4xx/503. English, Hindi transliteration and Hinglish are supported by the classifier. The model cannot directly call a transaction.

SIP creation or management can also be requested in conversation (e.g. "SIP of Rs 100 daily" or "Pause my SIP"). If multiple SIPs exist, supply the SIP ID; the service will not guess. Negated, hypothetical, reported or ambiguous requests do not create schedules. Incomplete SIP creation asks the user to restate amount and frequency together. Common scales like `2k` and `2 hazaar` are interpreted exactly; unclear currencies, paise-denominated inputs, multiple numbers and scientific notation require clarification.

### Confirm

```sh
curl -X POST http://localhost:8000/purchases/QUOTE_ID/confirm \
  -H 'X-User-ID: demo-alice' -H 'Content-Type: application/json' \
  -d '{"confirm":true}'
curl http://localhost:8000/purchases -H 'X-User-ID: demo-alice'
```

Replace `QUOTE_ID` with the returned UUID. Repeating this confirmation returns the original receipt rather than charging again. Confirmation for another owner is indistinguishable from an absent quote (404). A confirmation of false, expired quote, wrong ID or invalid amount never creates a new ledger entry. Quote expiry is ten minutes; after an unconfirmed quote expires, request a new quote using a new explicit key.

### SIP

```sh
curl -X POST http://localhost:8000/sips \
  -H 'X-User-ID: demo-alice' -H 'Content-Type: application/json' \
  -d '{"amount":"500.00","frequency":"monthly","anchor_day":31}'
curl http://localhost:8000/sips -H 'X-User-ID: demo-alice'
curl -X POST http://localhost:8000/sips/SIP_ID/pause -H 'X-User-ID: demo-alice'
curl -X POST http://localhost:8000/sips/SIP_ID/resume -H 'X-User-ID: demo-alice'
curl -X POST http://localhost:8000/sips/SIP_ID/cancel -H 'X-User-ID: demo-alice'
curl http://localhost:8000/ledger -H 'X-User-ID: demo-alice'
```

Valid frequencies: daily, weekly, monthly. Use `start_date` in YYYY-MM-DD format, or a monthly `anchor_day` from 1 to 31. Without either, the first run is tomorrow in Asia/Kolkata. Explicit past dates and dates more than 3660 days away are rejected; unrecognized dates are never silently defaulted. Start date and anchor must agree if both are supplied.

For a monthly 31st anchor, February uses its last day, then March returns to the 31st. Each active due instalment is executed once; missed active days are caught up on restart, up to 100 per SIP per tick. Paused days before the resume date are skipped; resume on the original cadence. Cancellation is terminal. A locked race between pause/cancel and a due run is serialized; an already committed instalment is not reversed.

## Exact money and failure policy

| Property | Decision |
|---|---|
| INR | Decimal, 2 decimal places; API takes exact decimal strings (e.g. "333.33") or integer JSON values |
| Gold | Decimal, 4 decimal places; floor using ROUND_DOWN |
| Minimum/maximum INR | 1.00 to 50000.00 inclusive per purchase or instalment |
| Extra fractional INR | rejected rather than silently rounded |
| Quantity | amount / locked-in price, floored to 4dp; zero-quantity rejected |
| Price unavailable | 503 for new quotes and SIP creation; due SIP instalments stay due and retry |
| Existing quote during outage | unexpired price stays locked; confirmation does not fetch a second price |

Flooring may leave a sub-0.0001-g rounding residual. The simulator records the requested INR and actual rounded quantity; no fee, GST, real payment, wallet or refund is represented. Values such as negative amounts, above-max amounts, INR 0.50, or non-finite numbers are rejected. Never provide money as a JSON floating-point fraction.

### Configure

Copy `.env.example` to `.env` if you want different defaults. Do not commit secrets.

- `GOLD_PRICE_INR=10000.00`: fixed INR/g (2 decimals).
- `GOLD_PRICE_MODE=fail`: deliberately failing price provider. Recreate services after changing configuration.
- `LLM_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL`: optional classification provider; without a key, use deterministic local classification. No LLM can execute any transaction.
- `SIP_POLL_SECONDS=10`: normal worker interval, validated 1-3600 seconds.
- `DEMO_MODE=true`: enables operator-only one-shot as-of execution, with a required user filter. Disable it in non-demo environments.
- `AUTH_MODE=demo` (default) or `token`; `USER_TOKENS_JSON` sets local demonstration credentials in token mode. Use demo mode for the bundled verification script; token mode is separately tested.

## Tests and verification

### Bonus: voice commands

For Gemini text and voice, put the following in your local, git-ignored `.env`:

```dotenv
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
```

If upgrading from the former Groq configuration, replace `LLM_PROVIDER=groq`
and remove `GROQ_API_KEY`/`GROQ_MODEL`. Rebuild with `docker compose up --build -d`.
The default model supports audio and structured JSON output; select another
available Gemini model that supports both if necessary. Voice uses Gemini's
audio understanding independently of `LLM_PROVIDER`; without a key only voice
is unavailable (503). Existing endpoints still work without a key. Record a short
command with your device recorder, then run:

```sh
python scripts/voice_demo.py command.wav --user voice-demo
```

Alternatively, `POST /voice/transcribe` with `X-User-ID` and the raw audio body
(`Content-Type: audio/wav`, MP3, M4A, OGG, WebM or FLAC; maximum 10 MiB).
The response is `{"transcript":"Buy gold for 500 rupees","requires_review":true}`.
Review or correct the transcript and send it to the existing `POST /chat`.
Transcription never creates a quote, executes a purchase or creates a SIP;
the original chat and explicit quote-ID confirmation rules remain unchanged.
Audio is sent to Gemini for recognition, not stored by this backend. Only upload
synthetic demo recordings; raw voice and unreviewed transcripts are not logged.
Provider contract and failure tests use mocks. Live Gemini returned the expected transcript for one synthetic spoken command ([evidence](docs/LIVE_VERIFICATION.md)); speech accuracy across speakers, languages and noise remains unmeasured.

### Bonus: expense specialist

The chat router selects the expense specialist for explicit expense language
(English or transliterated Hindi) and preserves the existing gold specialist.
For example, send `I spent 125.50 on groceries`, `350 rupaye kharch kiye taxi par`,
or `show my total expenses` to `/chat`. Mixed, hypothetical, negated or unclear
requests ask for clarification. Expenses record spending; they do not charge,
change balances or write gold ledger entries. Reports are all-time, not date-filtered.

| API | Body / result |
|---|---|
| `POST /expenses` | `{"amount":"125.50","category":"food"}` → expense receipt |
| `GET /expenses` | Your expense history |
| `GET /expenses/summary` | Count, exact INR total and totals per category |

All require the existing user header/authentication. Categories: `food`,
`transport`, `shopping`, `bills`, `health`, `entertainment`, `other`.
INR amounts must have at most two decimal places and be 0.01–1000000.00.
Identical amount/category retries are deduplicated for the user; set a unique
`Idempotency-Key` for a deliberately separate expense with the same values.
The database init service adds the expense table without deleting old data.

### Bonus: transaction-log reconciliation

`POST /reconciliation` with the existing user authentication and a chronological
JSON event list. See [sample anomaly log](examples/reconciliation.json).
Each event has `event_id`, `transaction_id`, and `kind` (`request`,
`confirmation`, or `charge`). A charge also requires its processor `charge_id`
and an exact positive INR `amount`. Confirmation/request amounts are optional.
The processor ID is necessary to distinguish repeated log delivery from two
distinct debits; log order establishes whether confirmation preceded a charge.

```sh
curl -H "X-User-ID: audit-demo" -H "Content-Type: application/json" \
  --data-binary @examples/reconciliation.json http://localhost:8000/reconciliation
```

The sample returns four anomalies: repeated event ID, duplicate charge record,
double charge and missing confirmation. The report also detects conflicting
IDs/confirmation amounts, repeated requests/confirmations and mismatched charge
amounts. An uncharged pending request is not an anomaly; a late confirmation
does not erase an earlier missing confirmation. Contradictory charge IDs are
reported rather than assumed to represent distinct debits. The first observed
confirmation is used for comparison. This is a read-only analysis of up to
1,000 submitted events; it never reads or changes another user's account,
refunds money, executes charges or persists the uploaded log.

```sh
# With Compose running: full-flow verification:
python scripts/verify.py
python scripts/verify_bonuses.py

# Tests in API container (SQLite defaults, dedicated temporary files):
docker compose exec api python -m pytest -q
docker compose exec api python scripts/check_rounding_mutation.py
```

To verify real PostgreSQL locking and constraints in a separate test database, create it once (not the live demo DB):

```sh
docker compose exec db createdb -U kuber kuber_test
docker compose exec -e TEST_DATABASE_URL=postgresql+psycopg2://kuber:kuber_demo@db:5432/kuber_test api python -m pytest -q
```

The one-shot worker process tests always use a temporary SQLite file; API integration tests use the selected test database. The PostgreSQL test command is provided but has not been run on the current machine.

Local alternative with dependencies installed:

```sh
python -m pip install -r requirements.txt
python -m pytest -q
python scripts/verify.py --local
python scripts/verify_bonuses.py --local
python scripts/check_rounding_mutation.py
```

The full script exercises the reviewed multi-turn conversation, explicit confirmation, repeated requests and confirmations, three SIP instalments, repeat execution, pause/cancel, ledger, another user's empty ledger and correlated API/worker logs. It asserts exact Decimal amounts/quantities for any configured price, matching receipt/instalment identifiers and due dates, request completion, chat replies and status-change events. Use `--direct-only` if you specifically want to bypass the conversation during API debugging. Run against fixed-price demo authentication, not a failing provider or a token-mode deployment.

For example, one-shot demo execution with an existing SIP and explicit owner:

```sh
docker compose exec worker python -m app.worker --once --as-of 2028-02-02 --user-id demo-alice
```

Use a date appropriate to your SIP start (three consecutive instalment dates for daily). This changes only the specified demo user's due schedules, not the system clock. Do not use future simulation against real accounts.

### Trace a user from logs

The verify script prints a unique user ID and all corresponding structured API log lines, plus one-shot worker logs (from the invoking process). Fields include timestamp, event, user_id, request_id or run_id, message/reply, classified intent, amount, price, grams, quote/SIP/ledger IDs, due date and status. API events are correlated by request ID. Raw chat text is logged for this assessment; use synthetic data only and redact or remove sensitive content before any production use.

```sh
docker compose logs --no-log-prefix api worker
```

The optional chatbot uses the same backend APIs. No external payment calls are made. Do not put real PII or secrets in demo requests.

## Files for review

- [Requirements and plan](docs/PLAN.md)
- [Observed journey teardown](docs/JOURNEY_REVIEW.md)
- [Decision log and actual development journal](docs/DEVELOPMENT_JOURNAL.md)
- [Unfinished work](docs/UNFINISHED.md)
- [Live backend and Gemini verification](docs/LIVE_VERIFICATION.md)

The AI disclosure, detailed audits and walkthrough outline are retained separately for the applicant's submission.

No recording, app feedback, transaction proof, personal experience or CV is fabricated in this repository. The observational journey review is provided; the applicant should attach their screenshot PDF and actual payment receipt/timestamp and add their personal teardown observations.
