from datetime import date, datetime, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

INDIA = ZoneInfo("Asia/Kolkata")


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class FrozenClock:
    def __init__(self, value: datetime):
        if value.tzinfo is None:
            raise ValueError("Clock needs a timezone-aware timestamp")
        self.value = value

    def now(self) -> datetime:
        return self.value


def today(clock: Clock) -> date:
    return clock.now().astimezone(INDIA).date()
