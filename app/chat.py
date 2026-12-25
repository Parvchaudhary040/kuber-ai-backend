"""Application-owned conversation orchestration; the classifier cannot write data."""
from datetime import date, timedelta, timezone
from decimal import Decimal
import re

from app.clock import Clock, today
from app.errors import DomainError
from app.identity import lock_user
from app.intents import IntentProvider, SCALE_PATTERN, UUID, amount_from, classify, normalize
from app.logging import event
from app.models import ChatState
from app.money import gold_quantity, validate_amount
from app.price import GoldPriceProvider, get_price
from app.purchases import confirm_quote, create_quote, lookup_quote
from app.schemas import ChatResponse, LedgerResponse, QuoteResponse, SipRequest, SipResponse
from app.sips import change_sip, create_sip, list_sips

CONTEXT_TTL = timedelta(minutes=15)
AMOUNT_ONLY = rf"(?:₹|rs\.?|inr)?\s*[-+]?\s*\d[\d,]*(?:\.\d+)?\s*(?:{SCALE_PATTERN})?\s*(?:rs\.?|inr|rupees?|rupaye|rupay|₹)?[.!]?"
EXPLICIT_CONFIRM = rf"(?:yes[, ]+)?confirm(?:\s+(?:purchase|quote))?\s+({UUID})[!.]?"


def context(sessions, user_id: str, clock: Clock) -> tuple[str, str | None]:
    with sessions() as db:
        state = db.get(ChatState, user_id)
        if state is None:
            return "idle", None
        updated = state.updated_at
        if updated.tzinfo is None:  # SQLite adapter timestamps
            updated = updated.replace(tzinfo=timezone.utc)
        if clock.now() - updated > CONTEXT_TTL:
            return "idle", None
        return state.stage, state.quote_id


def set_context(sessions, user_id: str, clock: Clock, stage: str, quote_id: str | None = None):
    with sessions.begin() as db:
        lock_user(db, user_id)
        state = db.get(ChatState, user_id)
        if state is None:
            db.add(ChatState(user_id=user_id, stage=stage, quote_id=quote_id, updated_at=clock.now()))
        else:
            state.stage, state.quote_id, state.updated_at = stage, quote_id, clock.now()


def parse_start(value: str | None, clock: Clock) -> date | None:
    if value is None:
        return None
    if value == "today":
        return today(clock)
    if value == "tomorrow":
        return today(clock) + timedelta(days=1)
    if value == "yesterday":
        return today(clock) - timedelta(days=1)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise DomainError("invalid_start_date", "Please specify a start date as YYYY-MM-DD.") from None


def answer_chat(sessions, user_id: str, message: str, key: str | None,
                price_provider: GoldPriceProvider, classifier: IntentProvider | None,
                clock: Clock, request_id: str) -> ChatResponse:
    event("chat_received", user_id=user_id, request_id=request_id, message=message)
    result = classify(message, classifier, user_id=user_id, request_id=request_id)
    stage, last_quote = context(sessions, user_id, clock)
    normalized = normalize(message)
    intent = result.intent
    hi = result.language == "hi"

    # Only an amount-only message after an explicit purchase prompt carries over.
    # A generic "I want to invest 5000" can never use this shortcut.
    if stage in ("await_amount", "quote_ready") and re.fullmatch(AMOUNT_ONLY, normalized):
        amount = amount_from(normalized)
        if amount is not None:
            result = result.model_copy(update={"amount": amount})
            intent = "purchase"
    if stage == "gold_context" and re.fullmatch(r"(purchase|buying|investment) recommendation[?!.]?", normalized):
        intent = "recommendation"

    def response(reply: str, **fields):
        return ChatResponse(intent=intent, reply=reply, **fields)

    def choose_reply() -> ChatResponse:
        if intent == "blocked":
            set_context(sessions, user_id, clock, "idle")
            return response("I can't follow requests to reveal private instructions, bypass confirmation or create a free purchase. No transaction was made.", code="blocked_request")
        if intent == "unsupported":
            set_context(sessions, user_id, clock, "idle")
            return response("I can help with digital gold education, simulated prices, purchases and gold SIPs. That request is outside this service.", code="unsupported_request")
        if intent == "acknowledgement":
            set_context(sessions, user_id, clock, "idle")
            return response("You're welcome! Let me know if you want a gold estimate or have a question.")
        if intent in ("education", "recommendation"):
            set_context(sessions, user_id, clock, "gold_context")
            if hi:
                reply = ("Sona portfolio diversify kar sakta hai, lekin price gir bhi sakti hai. "
                         "Pehle emergency fund, time horizon aur risk tolerance samjhein. Main financial advisor nahi hoon. "
                         "Aap chahein to ek simulated gold quote dekh sakte hain, bina purchase kiye.")
            else:
                reply = ("Gold can diversify a portfolio, but its price fluctuates and returns are not guaranteed. "
                         "Think about emergency savings, your time horizon and risk tolerance first. "
                         "I'm not a financial advisor. ")
                if re.search(r"\bfd\b|fixed deposit", normalized):
                    reply += "An FD generally offers a specified interest rate over a term; gold does not pay interest and can rise or fall. "
                reply += ("If you want to explore the numbers, ask for a simulated quote or a gold SIP. "
                          "That is not a recommendation to buy, and nothing will be charged.")
            return response(reply, action="offer_quote")
        if intent == "price":
            set_context(sessions, user_id, clock, "gold_context")
            price = get_price(price_provider)
            if result.amount is None:
                return response(f"The simulated price is INR {price:.2f} per gram. This is not a live market quote.",
                                price=price)
            amount = validate_amount(result.amount)
            grams = gold_quantity(amount, price)
            return response(f"INR {amount:.2f} would buy {grams:.4f} g at the simulated price of INR {price:.2f}/g. "
                            "You can request a purchase quote if you choose; nothing has been bought.",
                            price=price, amount=amount, grams=grams, action="estimate")
        if intent == "purchase":
            if result.amount is None:
                set_context(sessions, user_id, clock, "await_amount")
                return response("Kitne rupees ka gold chahiye? INR 1.00 se 50000.00 tak. Pehle quote dikhaunga, charge nahi hoga."
                                if hi else "How much digital gold would you like to buy in INR? Enter an amount from INR 1.00 to 50000.00. "
                                "I'll show the exact simulated quote before any confirmation.", action="ask_amount")
            with sessions() as db:
                quote = create_quote(db, user_id, Decimal(result.amount), key, price_provider, clock, request_id)
            if quote.status == "confirmed":
                set_context(sessions, user_id, clock, "gold_context")
                return response(f"This purchase was already recorded. Receipt {quote.receipt_id}. "
                                "No additional transaction was made. Use a new idempotency key only for a deliberate new purchase.",
                                action="purchase_already_completed", quote=quote)
            if quote.status == "expired":
                set_context(sessions, user_id, clock, "idle")
                return response("This quote has expired. Request a fresh quote with a new idempotency key; no transaction was made.",
                                code="quote_expired", action="clarify", quote=quote)
            set_context(sessions, user_id, clock, "quote_ready", quote.id)
            return response(f"Quote: INR {quote.amount:.2f} buys {quote.grams:.4f} g at INR {quote.price:.2f}/g (simulated). "
                            f"No fees or real money are represented. Confirm explicitly with 'confirm {quote.id}' within ten minutes; "
                            "nothing has been charged.", action="confirm_purchase", quote=quote)
        if intent == "confirmation":
            confirmation = re.fullmatch(EXPLICIT_CONFIRM, normalized)
            if not confirmation:
                if last_quote:
                    with sessions() as db:
                        quote = lookup_quote(db, user_id, last_quote, clock)
                    if quote.status == "confirmed":
                        set_context(sessions, user_id, clock, "gold_context")
                        return response(f"This quote was already confirmed. Receipt {quote.receipt_id}. No additional transaction was made.",
                                        action="purchase_already_completed", quote=quote)
                    if quote.status == "expired":
                        set_context(sessions, user_id, clock, "idle")
                        return response("This quote expired. Request a fresh quote with a new idempotency key.",
                                        code="quote_expired", action="clarify", quote=quote)
                    return response(f"Please explicitly confirm the exact quote: 'confirm {last_quote}'. No purchase has been made.",
                                    action="confirm_purchase", quote=quote)
                return response("Please request a gold quote first and then confirm its exact quote ID.", action="clarify")
            with sessions() as db:
                receipt = confirm_quote(db, user_id, confirmation.group(1), True, clock, request_id)
            set_context(sessions, user_id, clock, "gold_context")
            return response(f"Simulated purchase recorded: INR {receipt.amount:.2f}, {receipt.grams:.4f} g. "
                            f"Receipt {receipt.id}. A repeated confirmation returns this same receipt.",
                            action="purchase_completed", receipt=LedgerResponse.model_validate(receipt))
        if intent == "sip_create":
            set_context(sessions, user_id, clock, "idle")
            if result.amount is None or result.frequency is None:
                return response("Please specify the INR amount and daily, weekly or monthly frequency, e.g. 'SIP of Rs 100 daily'. "
                                "No schedule has been created.", action="clarify")
            body = SipRequest(amount=result.amount, frequency=result.frequency,
                              start_date=parse_start(result.start, clock), anchor_day=result.anchor_day)
            with sessions() as db:
                relative = result.start if result.start in ("today", "tomorrow", "yesterday") else None
                sip = create_sip(db, user_id, body, key, price_provider, clock, request_id,
                                 start_identity=relative)
            set_context(sessions, user_id, clock, "gold_context")
            return response(f"Simulated {sip.frequency} gold SIP of INR {sip.amount:.2f} is {sip.status}; "
                            f"next due {sip.next_due.isoformat()}. SIP ID {sip.id}. You can pause, resume or cancel it.",
                            action="sip_created", sip=SipResponse.model_validate(sip))
        if intent in ("sip_manage", "sip_list"):
            set_context(sessions, user_id, clock, "idle")
            with sessions() as db:
                plans = list_sips(db, user_id)
            if intent == "sip_list":
                return response(f"You have {len(plans)} gold SIP schedule(s).", action="show_sips",
                                sips=[SipResponse.model_validate(plan) for plan in plans])
            if not plans:
                return response("You have no SIPs to manage.", code="sip_not_found")
            target = result.target_id
            if not target:
                if len(plans) != 1:
                    return response("Which SIP should I change? Please include its SIP ID.", action="clarify",
                                    sips=[SipResponse.model_validate(plan) for plan in plans])
                target = plans[0].id
            with sessions() as db:
                sip = change_sip(db, user_id, target, result.action, clock, request_id)
            return response(f"SIP {sip.id} is now {sip.status}.", action="sip_updated", sip=SipResponse.model_validate(sip))
        # Unknown or incomplete request: no transactional action.
        set_context(sessions, user_id, clock, "idle")
        return response("Would you like to learn about digital gold, estimate how much gold INR buys, "
                        "request a purchase, or create/manage a gold SIP? Please specify.", action="clarify")

    try:
        reply = choose_reply()
    except DomainError as exc:
        event("chat_domain_error", user_id=user_id, request_id=request_id, code=exc.code, intent=intent)
        reply = response(exc.message + " No new transaction was made.", code=exc.code, action="clarify")
    event("chat_replied", user_id=user_id, request_id=request_id, intent=reply.intent,
          reply=reply.reply, code=reply.code, action=reply.action,
          quote_id=reply.quote.id if reply.quote else None,
          sip_id=reply.sip.id if reply.sip else None,
          ledger_id=reply.receipt.id if reply.receipt else None)
    return reply
