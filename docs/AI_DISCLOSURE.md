# AI disclosure — factual record, applicant to review

## Tool use

ChatGPT/Codex was used to read the written assignment, plan the backend, generate the code and tests, run local Python verification, inspect failures, correct actual mistakes, and draft technical documentation. Actual code commits use the explicitly configured OpenAI Codex identity for transparency. No applicant-authored fix or subjective experience is asserted.

The classifier initially used Groq via a validated provider abstraction and was subsequently migrated to Gemini at the applicant's request. No live credential was available during local tests; fake providers exercised valid results, invalid structured results, timeouts, injection bypass and invented transaction fields. The default mode needs no LLM key.

## One concrete generated-code mistake

The initial receipt-response schema only declared:

```python
created_at: datetime
```

On the first local SQLite purchase smoke check, the first receipt serialized a timezone-aware UTC timestamp with a `Z` suffix. The replay read its persisted timestamp as naive and serialized a different string. The same receipt ID existed, but the assertion `first.json() == second.json()` failed. This was a genuine observed failure.

Corrected version:

```python
@field_validator("created_at")
@classmethod
def normalize_timestamp(cls, value: datetime) -> datetime:
    return utc_timestamp(value)

def utc_timestamp(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
```

The corrected test passed. The change preserves idempotent API responses across the SQLite test adapter and PostgreSQL's timezone-aware timestamps. It does not weaken the ledger lock or permit another charge.

## What the applicant must personalize

The assignment asks for an example where the applicant recognized AI output as wrong or worse than their own output. The above is the AI's actual mistake and actual correction, not a claim about work independently written by the applicant. Review the code, reproduce the failure/mutation and write your own honest assessment of the trade-off and what you personally changed, if anything.

Do not claim to have authored a particular fix, run a tool, seen a screenshot, received feedback, or completed a recording unless you did. The observed code-generation history and technical choices are available in the Git commits and development journal.

## Independent review: another actual generated-code error

The first implementation recognized any sufficiently complete SIP-shaped sentence as an authorization. The review executed a regression with `I don't want to start a SIP of Rs 500 daily`, `Explain a SIP of Rs 500 monthly` and later `Someone suggested a SIP of Rs 100 daily`. These probes actually returned active schedules before the corresponding fixes. Since scheduled executions can occur automatically, this was a critical consent flaw in the generated code. The correction was to reject negation, hypothetical/reported language and unsupported assets, and require positive command evidence before creating a schedule. The original assignment's explicit `SIP of Rs 100 daily` form remains accepted. Regression tests assert both the response and absence of a saved plan. The applicant should use this factual evidence to review the AI's work, not claim they personally discovered or repaired it unless they did.
