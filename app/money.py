from decimal import Decimal, InvalidOperation, ROUND_DOWN, localcontext
import re

from app.errors import DomainError

PAISE = Decimal("0.01")
GRAM = Decimal("0.0001")
MIN_AMOUNT = Decimal("1.00")
MAX_AMOUNT = Decimal("50000.00")
MAX_PRICE = Decimal("999999999999.99")


def decimal_value(value) -> Decimal:
    if isinstance(value, (bool, float)):
        raise DomainError("invalid_amount", "Use an exact INR decimal string or integer.")
    if isinstance(value, str) and not re.fullmatch(r"[+-]?[0-9]{1,40}(?:\.[0-9]{1,20})?", value):
        raise DomainError("invalid_amount", "Use an ordinary INR decimal string without separators or exponents.")
    try:
        result = Decimal(value)
    except (InvalidOperation, ValueError, TypeError):
        raise DomainError("invalid_amount", "Enter a valid INR amount.") from None
    if not result.is_finite():
        raise DomainError("invalid_amount", "Amount must be finite.")
    return result


def validate_amount(value) -> Decimal:
    amount = decimal_value(value)
    if not MIN_AMOUNT <= amount <= MAX_AMOUNT:
        raise DomainError("amount_out_of_range", "Amount must be between INR 1.00 and INR 50000.00.")
    if amount != amount.quantize(PAISE):
        raise DomainError("invalid_precision", "Enter no more than two decimal places.")
    return amount.quantize(PAISE)


def validate_price(value) -> Decimal:
    try:
        price = decimal_value(value)
        if not PAISE <= price <= MAX_PRICE or price != price.quantize(PAISE):
            raise ValueError("invalid price")
        return price.quantize(PAISE)
    except (DomainError, InvalidOperation, ValueError):
        raise DomainError("price_unavailable", "Gold price is unavailable. Please try again later.", 503) from None


def gold_quantity(amount: Decimal, price: Decimal) -> Decimal:
    # Floor to four decimals: never credit more gold than the exact INR buys.
    with localcontext() as context:
        context.prec = 40
        quantity = (validate_amount(amount) / validate_price(price)).quantize(GRAM, rounding=ROUND_DOWN)
    if quantity <= 0:
        raise DomainError("zero_gold_quantity", "Amount is too small to buy 0.0001 g at this price.")
    return quantity
