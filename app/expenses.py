"""Expense tracking is independent of simulated investment transactions."""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import Clock
from app.errors import DomainError
from app.identity import lock_user, request_key
from app.logging import event
from app.models import Expense
from app.money import PAISE, decimal_value
from app.schemas import ExactDecimal, InputModel, UtcTimestamp

Category = Literal["food", "transport", "shopping", "bills", "health", "entertainment", "other"]


class ExpenseRequest(InputModel):
    amount: ExactDecimal
    category: Category


class ExpenseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    amount: Decimal
    category: Category
    created_at: UtcTimestamp


class ExpenseSummary(BaseModel):
    total: Decimal
    count: int
    by_category: dict[Category, Decimal]


class ExpenseChatResponse(BaseModel):
    intent: Literal["expense_record", "expense_summary", "expense_ambiguous"]
    reply: str
    action: str | None = None
    code: str | None = None
    expense: ExpenseResponse | None = None
    summary: ExpenseSummary | None = None


def validate_expense_amount(value) -> Decimal:
    amount = decimal_value(value)
    if not PAISE <= amount <= Decimal("1000000.00"):
        raise DomainError("amount_out_of_range", "Expense must be INR 0.01 to INR 1000000.00.")
    if amount != amount.quantize(PAISE):
        raise DomainError("invalid_precision", "Enter no more than two decimal places.")
    return amount.quantize(PAISE)


def record_expense(db: Session, user_id: str, body: ExpenseRequest, key: str | None,
                   clock: Clock, request_id: str) -> ExpenseResponse:
    amount = validate_expense_amount(body.amount)
    key = request_key(key, "expense", amount, body.category)
    with db.begin():
        lock_user(db, user_id)
        row = db.scalar(select(Expense).where(Expense.user_id == user_id, Expense.request_key == key))
        duplicate = row is not None
        if row is None:
            row = Expense(user_id=user_id, request_key=key, amount=amount,
                          category=body.category, created_at=clock.now())
            db.add(row)
            db.flush()
        elif row.amount != amount or row.category != body.category:
            raise DomainError("idempotency_conflict", "This key belongs to another expense.", 409)
        result = ExpenseResponse.model_validate(row)
    event("expense_reused" if duplicate else "expense_recorded", user_id=user_id, request_id=request_id,
          expense_id=result.id, amount=result.amount, category=result.category)
    return result


def list_expenses(db: Session, user_id: str) -> list[ExpenseResponse]:
    rows = db.scalars(select(Expense).where(Expense.user_id == user_id).order_by(Expense.created_at, Expense.id))
    return [ExpenseResponse.model_validate(row) for row in rows]


def summarize_expenses(db: Session, user_id: str) -> ExpenseSummary:
    rows = list_expenses(db, user_id)
    categories = {}
    for row in rows:
        categories[row.category] = categories.get(row.category, Decimal("0.00")) + row.amount
    return ExpenseSummary(total=sum(categories.values(), Decimal("0.00")), count=len(rows), by_category=categories)
