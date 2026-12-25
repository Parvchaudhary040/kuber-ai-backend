from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictBool, field_validator

from app.money import decimal_value
from app.intents import Intent

# Decimal strings and integer JSON values are accepted. Floats are rejected before
# Pydantic conversion; a client should send "333.33", not 333.33.
def exact_decimal(value):
    try:
        return decimal_value(value)
    except Exception as exc:
        raise ValueError(str(exc)) from exc


ExactDecimal = Annotated[Decimal, BeforeValidator(exact_decimal)]
Frequency = Literal["daily", "weekly", "monthly"]
SipAction = Literal["pause", "resume", "cancel"]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuoteRequest(InputModel):
    amount: ExactDecimal


class ConfirmRequest(InputModel):
    confirm: StrictBool


class QuoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    amount: Decimal
    price: Decimal
    grams: Decimal
    created_at: datetime
    expires_at: datetime
    status: Literal["pending", "confirmed", "expired"] = "pending"
    requires_confirmation: bool = True
    receipt_id: str | None = None

    @field_validator("created_at", "expires_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        return utc_timestamp(value)


class LedgerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    source: Literal["purchase", "sip"]
    origin_id: str
    due_date: date | None
    amount: Decimal
    grams: Decimal
    price: Decimal
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        return utc_timestamp(value)


class PriceResponse(BaseModel):
    price: Decimal
    currency: Literal["INR"] = "INR"
    unit: Literal["gram"] = "gram"
    simulated: Literal[True] = True


class SipRequest(InputModel):
    amount: ExactDecimal
    frequency: Frequency
    start_date: date | None = None
    anchor_day: int | None = Field(default=None, ge=1, le=31, strict=True)


class SipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    amount: Decimal
    frequency: Frequency
    start_date: date
    anchor_day: int
    next_due: date
    status: Literal["active", "paused", "cancelled"]
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        return utc_timestamp(value)


class ChatRequest(InputModel):
    message: str = Field(min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be blank")
        return value


class ChatResponse(BaseModel):
    intent: Intent
    reply: str
    action: str | None = None
    code: str | None = None
    quote: QuoteResponse | None = None
    receipt: LedgerResponse | None = None
    sip: SipResponse | None = None
    sips: list[SipResponse] | None = None
    price: Decimal | None = None
    amount: Decimal | None = None
    grams: Decimal | None = None


def utc_timestamp(value: datetime) -> datetime:
    # SQLite drops timezone metadata, while Postgres preserves it.
    # Return stable UTC timestamps for both the initial and replayed receipts.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
