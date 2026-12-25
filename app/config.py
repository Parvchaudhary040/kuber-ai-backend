import os
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation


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
    auth_mode: str = "demo"
    user_tokens: dict[str, str] = field(default_factory=dict, repr=False)

    def __post_init__(self):
        if not 1 <= self.sip_poll_seconds <= 3600:
            raise ValueError("SIP_POLL_SECONDS must be between 1 and 3600")
        if self.gold_price_mode not in ("fixed", "fail"):
            raise ValueError("GOLD_PRICE_MODE must be fixed or fail")
        if self.llm_provider not in ("none", "groq"):
            raise ValueError("LLM_PROVIDER must be none or groq")
        if self.auth_mode not in ("demo", "token"):
            raise ValueError("AUTH_MODE must be demo or token")
        tokens = self.user_tokens
        if not isinstance(tokens, dict) or any(
            not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", user)
            or not isinstance(token, str) or not re.fullmatch(r"[!-~]{16,256}", token)
            for user, token in tokens.items()
        ):
            raise ValueError("USER_TOKENS_JSON must map valid user IDs to 16-256 character tokens")
        if len(set(tokens.values())) != len(tokens) or (self.auth_mode == "token" and not tokens):
            raise ValueError("Token authentication requires distinct configured tokens")

    @classmethod
    def from_env(cls) -> "Settings":
        try:
            price = Decimal(os.getenv("GOLD_PRICE_INR") or str(cls.gold_price_inr))
        except InvalidOperation:
            raise ValueError("GOLD_PRICE_INR must be a decimal") from None
        try:
            interval = int(os.getenv("SIP_POLL_SECONDS") or str(cls.sip_poll_seconds))
        except ValueError:
            raise ValueError("SIP_POLL_SECONDS must be an integer") from None
        try:
            tokens = json.loads(os.getenv("USER_TOKENS_JSON") or "{}")
        except ValueError:
            raise ValueError("USER_TOKENS_JSON must contain a JSON object") from None
        return cls(
            database_url=os.getenv("DATABASE_URL") or cls.database_url,
            gold_price_inr=price,
            gold_price_mode=os.getenv("GOLD_PRICE_MODE") or cls.gold_price_mode,
            llm_provider=os.getenv("LLM_PROVIDER") or cls.llm_provider,
            groq_api_key=os.getenv("GROQ_API_KEY", ""),
            groq_model=os.getenv("GROQ_MODEL") or cls.groq_model,
            sip_poll_seconds=interval,
            demo_mode=os.getenv("DEMO_MODE", "false").lower() == "true",
            auth_mode=os.getenv("AUTH_MODE") or cls.auth_mode,
            user_tokens=tokens,
        )
