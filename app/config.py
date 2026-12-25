import os
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Settings:
    database_url: str = "postgresql+psycopg2://kuber:kuber_demo@localhost:5432/kuber"
    gold_price_inr: Decimal = Decimal("10000.00")
    gold_price_mode: str = "fixed"
    llm_provider: str = "none"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    sip_poll_seconds: int = 10
    demo_mode: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv("DATABASE_URL", cls.database_url),
            gold_price_inr=Decimal(os.getenv("GOLD_PRICE_INR", str(cls.gold_price_inr))),
            gold_price_mode=os.getenv("GOLD_PRICE_MODE", cls.gold_price_mode),
            llm_provider=os.getenv("LLM_PROVIDER", cls.llm_provider),
            groq_api_key=os.getenv("GROQ_API_KEY", ""),
            groq_model=os.getenv("GROQ_MODEL", cls.groq_model),
            sip_poll_seconds=int(os.getenv("SIP_POLL_SECONDS", "10")),
            demo_mode=os.getenv("DEMO_MODE", "false").lower() == "true",
        )
