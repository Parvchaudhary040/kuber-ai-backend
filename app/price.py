from decimal import Decimal
from typing import Protocol

from app.config import Settings
from app.errors import DomainError
from app.money import validate_price


class GoldPriceProvider(Protocol):
    def price(self) -> Decimal: ...


class FixedPriceProvider:
    def __init__(self, price: Decimal):
        self.value = price

    def price(self) -> Decimal:
        return validate_price(self.value)


class FailingPriceProvider:
    def price(self) -> Decimal:
        raise DomainError("price_unavailable", "Gold price is unavailable. Please try again later.", 503)


def price_provider(settings: Settings) -> GoldPriceProvider:
    if settings.gold_price_mode == "fixed":
        return FixedPriceProvider(settings.gold_price_inr)
    if settings.gold_price_mode == "fail":
        return FailingPriceProvider()
    raise ValueError("GOLD_PRICE_MODE must be fixed or fail")


def get_price(provider: GoldPriceProvider) -> Decimal:
    try:
        return validate_price(provider.price())
    except Exception:
        # Provider failures have one deliberate public outcome; no stale or zero quote.
        raise DomainError("price_unavailable", "Gold price is unavailable. Please try again later.", 503) from None
