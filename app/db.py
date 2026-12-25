from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.logging import event
from app.models import Base


def make_engine(url: str) -> Engine:
    options = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url:
            options["poolclass"] = StaticPool
    return create_engine(url, **options)


def make_sessions(engine: Engine):
    return sessionmaker(engine, expire_on_commit=False)


def initialize(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("""
                CREATE OR REPLACE FUNCTION reject_ledger_mutation() RETURNS trigger AS $$
                BEGIN RAISE EXCEPTION 'ledger is append-only'; END;
                $$ LANGUAGE plpgsql;
            """))
            conn.execute(text("DROP TRIGGER IF EXISTS ledger_immutable ON ledger"))
            conn.execute(text("""
                CREATE TRIGGER ledger_immutable BEFORE UPDATE OR DELETE ON ledger
                FOR EACH ROW EXECUTE FUNCTION reject_ledger_mutation()
            """))
        elif engine.dialect.name == "sqlite":
            for operation in ("UPDATE", "DELETE"):
                conn.execute(text(f"""
                    CREATE TRIGGER IF NOT EXISTS ledger_no_{operation.lower()}
                    BEFORE {operation} ON ledger BEGIN
                    SELECT RAISE(ABORT, 'ledger is append-only'); END
                """))
    event("database_initialized", dialect=engine.dialect.name)


if __name__ == "__main__":
    initialize(make_engine(Settings.from_env().database_url))
