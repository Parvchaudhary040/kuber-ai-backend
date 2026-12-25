from datetime import timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import Clock
from app.errors import DomainError
from app.identity import lock_user, request_key
from app.logging import event
from app.models import Ledger, PurchaseQuote
from app.money import gold_quantity, validate_amount
from app.price import GoldPriceProvider, get_price
from app.schemas import QuoteResponse, utc_timestamp


def quote_state(db: Session, quote: PurchaseQuote, clock: Clock) -> QuoteResponse:
    receipt = db.scalar(select(Ledger).where(
        Ledger.execution_key == f"purchase:{quote.id}", Ledger.user_id == quote.user_id,
    ))
    status = ("confirmed" if receipt is not None else
              "expired" if clock.now() >= utc_timestamp(quote.expires_at) else "pending")
    return QuoteResponse.model_validate(quote).model_copy(update={
        "status": status, "requires_confirmation": status == "pending",
        "receipt_id": receipt.id if receipt else None,
    })


def lookup_quote(db: Session, user_id: str, quote_id: str, clock: Clock) -> QuoteResponse:
    quote = db.scalar(select(PurchaseQuote).where(PurchaseQuote.user_id == user_id,
                                                  PurchaseQuote.id == quote_id))
    if quote is None:
        raise DomainError("quote_not_found", "Quote not found.", 404)
    return quote_state(db, quote, clock)


def create_quote(db: Session, user_id: str, amount: Decimal, key: str | None,
                 provider: GoldPriceProvider, clock: Clock, request_id: str) -> QuoteResponse:
    amount = validate_amount(amount)
    key = request_key(key, "purchase", amount)
    with db.begin():
        lock_user(db, user_id)
        quote = db.scalar(select(PurchaseQuote).where(
            PurchaseQuote.user_id == user_id, PurchaseQuote.request_key == key,
        ))
        if quote:
            if quote.amount != amount:
                raise DomainError("idempotency_conflict", "This key already belongs to another amount.", 409)
            duplicate = True
        else:
            price = get_price(provider)
            now = clock.now()
            quote = PurchaseQuote(user_id=user_id, request_key=key, amount=amount,
                                  price=price, grams=gold_quantity(amount, price),
                                  created_at=now, expires_at=now + timedelta(minutes=10))
            db.add(quote)
            db.flush()
            duplicate = False
        result = quote_state(db, quote, clock)
    event("purchase_quote_reused" if duplicate else "purchase_quote_created",
          user_id=user_id, request_id=request_id, quote_id=quote.id,
          amount=quote.amount, price=quote.price, grams=quote.grams,
          quote_status=result.status, receipt_id=result.receipt_id, expires_at=result.expires_at)
    return result


def confirm_quote(db: Session, user_id: str, quote_id: str, confirmed: bool,
                  clock: Clock, request_id: str) -> Ledger:
    if confirmed is not True:
        raise DomainError("confirmation_required", "Explicit confirmation is required.")
    with db.begin():
        lock_user(db, user_id)
        quote = db.scalar(select(PurchaseQuote).where(
            PurchaseQuote.id == quote_id, PurchaseQuote.user_id == user_id,
        ).with_for_update())
        if quote is None:
            raise DomainError("quote_not_found", "Quote not found.", 404)
        execution_key = f"purchase:{quote.id}"
        receipt = db.scalar(select(Ledger).where(
            Ledger.execution_key == execution_key, Ledger.user_id == user_id))
        duplicate = receipt is not None
        if receipt is None:
            expires = quote.expires_at
            if expires.tzinfo is None:  # SQLite test adapter returns naive UTC
                expires = expires.replace(tzinfo=timezone.utc)
            if clock.now() >= expires:
                raise DomainError("quote_expired", "Quote expired; request a new quote with a new key.", 409)
            receipt = Ledger(user_id=user_id, source="purchase", origin_id=quote.id,
                             execution_key=execution_key, amount=quote.amount,
                             price=quote.price, grams=quote.grams, created_at=clock.now())
            db.add(receipt)
            db.flush()
    event("purchase_confirmation_replayed" if duplicate else "purchase_confirmed",
          user_id=user_id, request_id=request_id, quote_id=quote_id, ledger_id=receipt.id,
          amount=receipt.amount, price=receipt.price, grams=receipt.grams)
    return receipt


def ledger_entries(db: Session, user_id: str, purchases_only: bool = False) -> list[Ledger]:
    query = select(Ledger).where(Ledger.user_id == user_id)
    if purchases_only:
        query = query.where(Ledger.source == "purchase")
    return list(db.scalars(query.order_by(Ledger.created_at, Ledger.id)))
