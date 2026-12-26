from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def uid() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)


class ChatState(Base):
    __tablename__ = "chat_states"
    __table_args__ = (CheckConstraint("stage IN ('gold_context', 'await_amount', 'quote_ready', 'idle')"),)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    stage: Mapped[str] = mapped_column(String(16))
    quote_id: Mapped[str | None] = mapped_column(String(36))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PurchaseQuote(Base):
    __tablename__ = "purchase_quotes"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key"),
        CheckConstraint("amount > 0 AND grams > 0 AND price > 0"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(128))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    grams: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Sip(Base):
    __tablename__ = "sips"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key"),
        CheckConstraint("amount > 0"),
        CheckConstraint("frequency IN ('daily', 'weekly', 'monthly')"),
        CheckConstraint("status IN ('active', 'paused', 'cancelled')"),
        CheckConstraint("anchor_day >= 1 AND anchor_day <= 31"),
        Index("ix_sips_due", "status", "next_due"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(128))
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    frequency: Mapped[str] = mapped_column(String(7))
    anchor_day: Mapped[int]
    start_date: Mapped[date] = mapped_column(Date)
    next_due: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SipRequestAlias(Base):
    """Preserve equivalent default-key retries, even when a relative date changes."""
    __tablename__ = "sip_request_aliases"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    request_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    sip_id: Mapped[str] = mapped_column(ForeignKey("sips.id"), index=True)


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key"),
        CheckConstraint("amount >= 0.01 AND amount <= 1000000"),
        CheckConstraint("category IN ('food', 'transport', 'shopping', 'bills', 'health', 'entertainment', 'other')"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(128))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    category: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Ledger(Base):
    __tablename__ = "ledger"
    __table_args__ = (
        UniqueConstraint("source", "origin_id", "due_date"),
        UniqueConstraint("execution_key"),
        Index("uq_ledger_purchase_origin", "origin_id", unique=True,
              postgresql_where=text("source = 'purchase'"),
              sqlite_where=text("source = 'purchase'")),
        CheckConstraint("source IN ('purchase', 'sip') AND amount > 0 AND grams > 0 AND price > 0"),
        CheckConstraint("(source = 'purchase' AND due_date IS NULL) OR (source = 'sip' AND due_date IS NOT NULL)"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    source: Mapped[str] = mapped_column(String(8))
    origin_id: Mapped[str] = mapped_column(String(36))
    # Global unique stable keys also cover purchase entries whose due_date is NULL.
    execution_key: Mapped[str] = mapped_column(String(80))
    due_date: Mapped[date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    grams: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
