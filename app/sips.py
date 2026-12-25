from calendar import monthrange
from datetime import date, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.clock import Clock, today
from app.errors import DomainError
from app.identity import lock_user, request_key
from app.logging import event
from app.models import Ledger, Sip, SipRequestAlias
from app.money import gold_quantity, validate_amount
from app.price import GoldPriceProvider, get_price
from app.schemas import SipAction, SipRequest

CATCH_UP_LIMIT = 100
MAX_START_DAYS = 3660


def month_date(year: int, month: int, anchor: int) -> date:
    return date(year, month, min(anchor, monthrange(year, month)[1]))


def next_date(current: date, frequency: str, anchor: int) -> date:
    if frequency == "daily":
        return current + timedelta(days=1)
    if frequency == "weekly":
        return current + timedelta(days=7)
    if frequency != "monthly":
        raise ValueError("Invalid frequency")
    year, month = current.year + (current.month == 12), current.month % 12 + 1
    return month_date(year, month, anchor)


def initial_date(body: SipRequest, now: date) -> tuple[date, int]:
    if body.anchor_day is not None and body.frequency != "monthly":
        raise DomainError("invalid_anchor", "An anchor day only applies to monthly SIPs.")
    if body.start_date is not None:
        if body.start_date < now:
            raise DomainError("past_start_date", "Choose today or a future start date.")
        if (body.start_date - now).days > MAX_START_DAYS:
            raise DomainError("start_date_too_far", "Choose a start date within the next ten years.")
        anchor = body.anchor_day or body.start_date.day
        if body.anchor_day and body.start_date != month_date(body.start_date.year, body.start_date.month, anchor):
            raise DomainError("invalid_anchor", "Start date must match the monthly anchor day.")
        return body.start_date, anchor
    if body.anchor_day is not None:
        start = month_date(now.year, now.month, body.anchor_day)
        if start < now:
            start = next_date(start, "monthly", body.anchor_day)
        return start, body.anchor_day
    # No date supplied: start tomorrow, not an immediate surprise charge.
    start = now + timedelta(days=1)
    return start, start.day


def create_sip(db: Session, user_id: str, body: SipRequest, key: str | None,
               provider: GoldPriceProvider, clock: Clock, request_id: str,
               start_identity: str | None = None) -> Sip:
    amount = validate_amount(body.amount)
    # Keep retries of a relative chat date stable even after midnight.
    fingerprint = request_key(None, "sip", amount, body.frequency,
                              start_identity if start_identity is not None else body.start_date,
                              body.anchor_day)
    explicit_key = key is not None
    key = request_key(key, fingerprint) if key is not None else fingerprint
    with db.begin():
        lock_user(db, user_id)
        sip = db.scalar(select(Sip).where(Sip.user_id == user_id, Sip.request_key == key))
        alias = db.get(SipRequestAlias, (user_id, key)) if sip is None else None
        if alias is not None:
            sip = db.scalar(select(Sip).where(Sip.user_id == user_id, Sip.id == alias.sip_id))
            if sip is None:
                raise DomainError("sip_not_found", "The saved schedule is unavailable.", 409)
        duplicate = sip is not None
        if sip is not None:
            if (alias.request_fingerprint if alias else sip.request_fingerprint) != fingerprint:
                raise DomainError("idempotency_conflict", "This key already belongs to another schedule.", 409)
        else:
            start, anchor = initial_date(body, today(clock))
            # Default requests for the same effective schedule are retries even
            # if one description uses a relative date and another an ISO date.
            # Preserve the raw alias so later retries remain stable across days.
            if not explicit_key:
                sip = db.scalar(select(Sip).where(
                    Sip.user_id == user_id, Sip.amount == amount, Sip.frequency == body.frequency,
                    Sip.start_date == start, Sip.anchor_day == anchor,
                ).order_by(Sip.created_at, Sip.id).limit(1))
                if sip is not None:
                    db.add(SipRequestAlias(user_id=user_id, request_key=key,
                                           request_fingerprint=fingerprint, sip_id=sip.id))
                    duplicate = True
            if sip is None:
                # Validate nonzero gold at the current simulated price for a new plan.
                gold_quantity(amount, get_price(provider))
                sip = Sip(user_id=user_id, request_key=key, request_fingerprint=fingerprint,
                          amount=amount, frequency=body.frequency, anchor_day=anchor,
                          start_date=start, next_due=start, status="active", created_at=clock.now())
                db.add(sip)
                db.flush()
    event("sip_reused" if duplicate else "sip_created", user_id=user_id, request_id=request_id,
          sip_id=sip.id, amount=sip.amount, frequency=sip.frequency, next_due=sip.next_due,
          status=sip.status)
    return sip


def list_sips(db: Session, user_id: str) -> list[Sip]:
    return list(db.scalars(select(Sip).where(Sip.user_id == user_id).order_by(Sip.created_at, Sip.id)))


def change_sip(db: Session, user_id: str, sip_id: str, action: SipAction,
               clock: Clock, request_id: str) -> Sip:
    with db.begin():
        lock_user(db, user_id)
        sip = db.scalar(select(Sip).where(Sip.id == sip_id, Sip.user_id == user_id).with_for_update())
        if sip is None:
            raise DomainError("sip_not_found", "SIP not found.", 404)
        old_status = sip.status
        if sip.status == "cancelled" and action != "cancel":
            raise DomainError("sip_cancelled", "Cancelled SIPs cannot be restarted.", 409)
        if action == "pause":
            sip.status = "paused"
        elif action == "cancel":
            sip.status = "cancelled"
        elif action == "resume":
            if sip.status == "paused":
                # Do not back-charge missed instalments during a pause; keep the original cadence.
                while sip.next_due < today(clock):
                    sip.next_due = next_date(sip.next_due, sip.frequency, sip.anchor_day)
            sip.status = "active"
        else:
            raise DomainError("invalid_action", "Choose pause, resume or cancel.")
    event("sip_status_changed", user_id=user_id, request_id=request_id, sip_id=sip.id,
          action=action, previous_status=old_status, status=sip.status, next_due=sip.next_due)
    return sip


def execute_one(sessions, user_id: str, sip_id: str, as_of: date,
                provider: GoldPriceProvider, clock: Clock, run_id: str) -> bool:
    with sessions.begin() as db:
        # Same lock ordering as management, so a pause and execution serialize.
        lock_user(db, user_id)
        sip = db.scalar(select(Sip).where(Sip.id == sip_id, Sip.user_id == user_id).with_for_update())
        if sip is None or sip.status != "active" or sip.next_due > as_of:
            return False
        due = sip.next_due
        execution_key = f"sip:{sip.id}:{due.isoformat()}"
        event("sip_instalment_attempted", user_id=user_id, run_id=run_id,
              sip_id=sip_id, due_date=due, as_of=as_of, amount=sip.amount)
        receipt = db.scalar(select(Ledger).where(Ledger.execution_key == execution_key))
        already_recorded = receipt is not None
        if receipt is None:
            try:
                price = get_price(provider)
                grams = gold_quantity(sip.amount, price)
            except DomainError as exc:
                event("sip_instalment_deferred", user_id=user_id, run_id=run_id,
                      sip_id=sip_id, due_date=due, as_of=as_of, code=exc.code)
                raise
            receipt = Ledger(user_id=sip.user_id, source="sip", origin_id=sip.id,
                             execution_key=execution_key, due_date=due,
                             amount=sip.amount, price=price, grams=grams,
                             created_at=clock.now())
            db.add(receipt)
            db.flush()
        sip.next_due = next_date(due, sip.frequency, sip.anchor_day)
    event("sip_instalment_replayed" if already_recorded else "sip_instalment_executed",
          user_id=user_id, run_id=run_id, sip_id=sip_id, due_date=due,
          ledger_id=receipt.id, amount=receipt.amount, grams=receipt.grams,
          price=receipt.price, next_due=sip.next_due)
    return True


def process_due(sessions, provider: GoldPriceProvider, clock: Clock,
                as_of: date | None = None, user_id: str | None = None) -> dict[str, int]:
    as_of = as_of or today(clock)
    run_id = str(uuid4())
    with sessions() as db:
        query = select(Sip.id, Sip.user_id).where(Sip.status == "active", Sip.next_due <= as_of)
        if user_id is not None:
            query = query.where(Sip.user_id == user_id)
        candidates = list(db.execute(query.order_by(Sip.next_due, Sip.id)))
    executed = failed = 0
    for sip_id, owner in candidates:
        for _ in range(CATCH_UP_LIMIT):
            try:
                if not execute_one(sessions, owner, sip_id, as_of, provider, clock, run_id):
                    break
                executed += 1
            except DomainError as exc:
                # No ledger or next-date update survives a failed price lookup/calculation.
                failed += 1
                break
            except SQLAlchemyError as exc:
                failed += 1
                event("sip_database_error", user_id=owner, run_id=run_id,
                      sip_id=sip_id, as_of=as_of, error_type=type(exc).__name__)
                break
    event("sip_run_completed", run_id=run_id, as_of=as_of,
          user_id=user_id, executed=executed, failed=failed)
    return {"executed": executed, "failed": failed}
