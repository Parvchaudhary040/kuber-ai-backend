# Actual Kuber.AI journey — screenshot observations

Reviewed all ten image-only pages from the matching local copy of the attached PDF (same exact filename and 2,868,345-byte size). This is an evidence-based technical teardown draft, not the applicant's personal feelings or a fabricated transaction receipt.

| Page(s) | What is visible |
|---|---|
| 1 | User asks “Is gold a good investment right now?” at 7:05 PM. |
| 2–4 | Assistant explains gold's diversification role, asks about emergency savings, investment horizon and risk tolerance, acknowledges no live gold rates, and suggests a gold SIP. |
| 4–7 | User enters “purchase recommendation” at 7:06 PM. Assistant requests emergency fund, risk profile, goal and amount; mentions a ₹50,000 transaction ceiling and optional email/SMS linking. |
| 7–8 | User says “digital gold purchase” at 7:07 PM. Assistant asks for rupee amount and describes gold weight, fees and breakdown before proceeding. |
| 9 | User replies “10 rupees” at 7:07 PM. Assistant says it is within range, instructs navigation to checkout, explains weight/price/fees and explicit confirmation. |
| 10 | User says “Thanks” at 7:10 PM. Assistant acknowledges and wishes them luck with the purchase. |

### Exact visible nudges

- Page 4: “Pro tip: If you're feeling gold, start a Gold SIP (₹100+/month) rather than dumping a chunk in at once.”
- Page 8: “How much are you looking to invest? Just give me the rupee amount — anywhere from ₹10 to ₹50,000 per transaction.”
- Page 9: “Tap ACT NOW → INVEST → Digital Gold → Buy to proceed.”
- Page 9: “Then confirm and complete the purchase.”

These are quoted from the user's supplied screenshots for technical analysis. The simulated backend uses original response wording and a different API rather than reproducing the proprietary app interface.

### What works / what could cause hesitation (objective observations)

The educational answer provides context before the purchase invitation, and the user's natural-language request is recognized. The transition from “digital gold purchase” to a requested amount is simple. The deposit and price information are separated from final authorization.

Several things could create friction: the education response is long and the free-question/upgrade banner occupies a large part of each screen. The initial amount range states ₹10 minimum, while the next reply says digital gold starts at ₹1. The final purchase handoff requires navigating several UI actions outside chat.

Three changes implemented in the backend:

1. A single documented ₹1.00–₹50,000.00 range, consistent in every response and validator.
2. A multi-turn amount prompt that persists user-specific context; quote shows exact INR, price and grams without requiring an unrelated navigation path.
3. Explicit quote-ID confirmation (or typed confirm endpoint), no implicit charge, with a durable receipt and unambiguous simulated-price disclosure. Education is concise and not a sales push.

The screenshots show chat timestamps (7:05, 7:06, 7:07, 7:10 PM) but no payment checkout receipt or completed ₹10 transaction timestamp. The applicant needs to verify actual transaction proof separately, provide the personal points of hesitation and attach the screenshots in the submitted teardown. **Do not use the 7:07 PM chat timestamp as a purchase timestamp.**
