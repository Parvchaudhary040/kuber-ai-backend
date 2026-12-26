# Live backend verification — 26 December 2026

The applicant supplied the terminal output of `docker compose up --build -d`: all three Python 3.11 images built, the initialization container completed, PostgreSQL became healthy, and API/worker containers started. Independently, the assistant reached the running HTTP API at `127.0.0.1:8000`; `/health` returned HTTP 200 with `{"status":"ok","database":"ready"}`. The assistant's Docker CLI still returned permission denied, so no claim is made about direct Docker command execution from that session.

## Observed live HTTP results

All requests used isolated synthetic demo users, not the applicant's real financial data. The run's synthetic user ID was `live-audit-64c5e26d982f` (use it to filter API and worker logs).

| Verification | Observed result |
|---|---|
| Health and request correlation | HTTP 200, database ready; every successful API response included a request ID |
| Live Gemini classification | `Describe gold as a store of value.`: local intent `ambiguous`, running API intent `education`; proves successful model-influenced classification rather than fallback alone |
| Concurrent purchases | Four concurrent quote requests with the same key returned one quote ID; four concurrent confirmations returned the same receipt; exact Decimal amount/quantity, one ledger entry |
| Cross-user access | Other owner could not confirm the quote (404) and saw an empty ledger, expenses and SIP list |
| Expense specialist | Recorded INR 125.50 groceries; repeat returned the same expense, summary matched and isolation passed |
| Reconciliation | Sample returned four anomalies and three unique charges, without changing the investment ledger |
| Background worker | A due daily INR 100 test instalment was actually executed, observed through GET /ledger; repeated SIP creation returned one schedule ID; pause, resume and cancellation passed. The synthetic plan was cancelled at the end. |
| Live Gemini voice | A short Windows speech-synthesizer WAV saying `What is the price of gold?` was submitted to `/voice/transcribe`. HTTP 200, exact transcript `What is the price of gold?`, `requires_review=true`. This is synthetic test speech, not an applicant recording or real payment. |

## Regression evidence and boundaries

- Fresh local Pytest run: **95 passed in 34.04s**. Both local verification scripts, the rounding mutation test/restoration, and a temporary Uvicorn HTTP verification passed. Three instalments and correlated logs were tested locally; one instalment was independently observed from the live worker. The live HTTP smoke uses the running Compose/PostgreSQL stack, not the temporary SQLite fixture.
- No API credentials were printed, recorded in this report or committed. No actual money was moved. The running live backend was left running.
- Full `TEST_DATABASE_URL` PostgreSQL Pytest execution, three accelerated instalments in Compose, Docker/DB restart and failure simulations, raw API/worker Compose log correlation, broad speech accuracy, and undisclosed evaluator tests have not been independently rerun in the live stack. The Docker CLI access denial prevents the assistant from invoking container commands; the applicant can run the README commands from their own terminal.
