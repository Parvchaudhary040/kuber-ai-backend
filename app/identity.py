import hashlib
import hmac
import re

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.errors import DomainError
from app.config import Settings
from app.models import User


def validate_user(user_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", user_id):
        raise DomainError("invalid_user", "X-User-ID must be 1–64 letters, digits, underscores or hyphens.")
    return user_id


def authenticate_user(settings: Settings, user_id: str, authorization: str | None) -> str:
    user_id = validate_user(user_id)
    if settings.auth_mode == "token":
        expected = settings.user_tokens.get(user_id)
        scheme, _, supplied = (authorization or "").partition(" ")
        # Use constant-time comparison for tokens, including non-ASCII rejects.
        valid = hmac.compare_digest(supplied.encode("utf-8"), (expected or "").encode("utf-8"))
        if scheme.lower() != "bearer" or not expected or not valid:
            raise DomainError("unauthorized", "Valid bearer authentication is required.", 401)
    return user_id


def request_key(supplied: str | None, *parts: object) -> str:
    if supplied is not None:
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", supplied):
            raise DomainError("invalid_idempotency_key", "Use 1–128 safe characters for the idempotency key.")
        return supplied
    payload = "\x1f".join(map(str, parts))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def lock_user(db: Session, user_id: str) -> None:
    user_id = validate_user(user_id)
    dialect = db.get_bind().dialect.name
    insert = pg_insert if dialect == "postgresql" else sqlite_insert
    db.execute(insert(User).values(id=user_id).on_conflict_do_nothing(index_elements=["id"]))
    db.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one()
