# Bonus assignment audit — 26 December 2026

Compared against the three optional tasks on page 4 of the original assignment.

| Assignment bonus | Implementation | Verification | Status |
|---|---|---|---|
| Speak the command instead of typing | `app/voice.py`, `POST /voice/transcribe`, `scripts/voice_demo.py` | `tests/test_voice.py`: provider contract (original multipart Groq, now inline Gemini JSON), authenticated upload, review boundary, explicit confirmation, size/type limits, missing key and malformed/failing provider; `verify_bonuses.py --local` | Implemented; mocked integration PASS; live audio not run (no key) |
| Second specialist and a router that picks between them | `app/router.py`, `app/expenses.py`, `Expense` model, `/expenses` and `/expenses/summary` | `tests/test_expenses.py`: English/Hinglish, routing and context reset, ambiguity, injection, decimal boundaries, concurrent idempotency, isolation, additive upgrade; local bonus verification | PASS locally |
| Detect and report duplicates, a double-charge and missing confirmation in a transaction log | `app/reconciliation.py`, `POST /reconciliation`, `examples/reconciliation.json` | `tests/test_reconciliation.py`: all expected anomalies, pending/clean logs, late confirmation, repeated or conflicting identifiers and amounts, invalid input; local bonus verification | PASS locally |

## Actual execution evidence

All runs used Python 3.14.4, Pytest 8.3.3 and file-backed SQLite unless noted.

| Verification | Observed result |
|---|---|
| Unmodified baseline | 53 passed in 37.05s |
| Voice milestone | 61 passed in 33.91s |
| Expense milestone | 75 passed in 28.35s |
| All three bonuses | 88 passed in 46.35s (35 additional tests; original 53 unchanged) |
| `python scripts/verify.py --local` | PASS: original conversation, quote/confirmation replay, exact amounts, three instalments, repeat run, pause/cancel, ledger, isolation and correlated JSON logs |
| `python scripts/verify_bonuses.py --local` | PASS: mocked speech, reviewed command, expenses/idempotency/summary, router, user isolation and read-only four-anomaly sample |
| `python scripts/check_rounding_mutation.py` | Expected failure with HALF_UP: 0.0020 vs 0.0019; correct ROUND_DOWN restored and test passed |
| `docker compose config --quiet` | PASS |
| Docker engine inspection | Not available: Linux engine named pipe missing |

After the Gemini migration on the same date: **95 tests passed in 65.53s**,
including seven additional configuration and speech HTTP failure cases. Both
local verification scripts and Compose configuration validation exited 0 again.
The Gemini API itself remains unverified with live credentials.

## Limits and safe deployment

- Voice now uses optional Gemini credentials; the default backend still starts without them. Audio is sent to the configured provider only on explicit upload. Recognition accuracy (including Hindi script vs transliteration, accents and noisy recordings) is not verified locally; review/edit the transcript before using chat. No audio recording or screenshot evidence is fabricated.
- Expense specialist is deliberately conservative, rule-based and runs without an API key. It records past spending only; no financial transaction is executed. Only an all-time summary is provided. Category aliases and language coverage are finite. Deliberate identical expense entries need separate idempotency keys.
- Reconciliation depends on chronological, complete source events and stable processor charge IDs. It cannot infer an external debit absent from the log, and conflicting IDs are reported instead of automatically resolving/refunding them.
- Existing transaction tests and core verification remain unchanged. The provider-specific HTTP boundary tests were migrated from Groq to Gemini. No hidden-test or production guarantee is claimed. Live Docker/PostgreSQL, continuous scheduler polling and real provider calls are not verified in this environment; the earlier manual check is the applicant's own observation.
