from sqlalchemy import create_engine, event as sqlalchemy_event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.logging import event
from app.models import Base


def make_engine(url: str) -> Engine:
    options = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False, "timeout": 10}
        if ":memory:" in url:
            options["poolclass"] = StaticPool
    engine = create_engine(url, **options)
    if engine.dialect.name == "sqlite":
        @sqlalchemy_event.listens_for(engine, "connect")
        def enable_sqlite_foreign_keys(connection, _):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


def make_sessions(engine: Engine):
    return sessionmaker(engine, expire_on_commit=False)


def initialize(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        # IF NOT EXISTS also upgrades the earlier submission's existing ledger
        # without recreating or deleting historical records.
        conn.execute(text("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_ledger_purchase_origin
            ON ledger (origin_id) WHERE source = 'purchase'
        """))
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
            conn.execute(text("DROP TRIGGER IF EXISTS ledger_no_truncate ON ledger"))
            conn.execute(text("""
                CREATE TRIGGER ledger_no_truncate BEFORE TRUNCATE ON ledger
                FOR EACH STATEMENT EXECUTE FUNCTION reject_ledger_mutation()
            """))
            conn.execute(text("""
                CREATE OR REPLACE FUNCTION validate_ledger_due_date() RETURNS trigger AS $$
                BEGIN
                    IF (NEW.source = 'purchase' AND NEW.due_date IS NOT NULL)
                        OR (NEW.source = 'sip' AND NEW.due_date IS NULL) THEN
                        RAISE EXCEPTION 'invalid ledger due date';
                    END IF;
                    RETURN NEW;
                END;
                $$ LANGUAGE plpgsql;
            """))
            conn.execute(text("DROP TRIGGER IF EXISTS ledger_validate_insert ON ledger"))
            conn.execute(text("""
                CREATE TRIGGER ledger_validate_insert BEFORE INSERT ON ledger
                FOR EACH ROW EXECUTE FUNCTION validate_ledger_due_date()
            """))
        elif engine.dialect.name == "sqlite":
            for operation in ("UPDATE", "DELETE"):
                conn.execute(text(f"""
                    CREATE TRIGGER IF NOT EXISTS ledger_no_{operation.lower()}
                    BEFORE {operation} ON ledger BEGIN
                    SELECT RAISE(ABORT, 'ledger is append-only'); END
                """))
            conn.execute(text("""
                CREATE TRIGGER IF NOT EXISTS ledger_validate_insert BEFORE INSERT ON ledger
                WHEN (NEW.source = 'purchase' AND NEW.due_date IS NOT NULL)
                    OR (NEW.source = 'sip' AND NEW.due_date IS NULL)
                BEGIN SELECT RAISE(ABORT, 'invalid ledger due date'); END
            """))
    event("database_initialized", dialect=engine.dialect.name)


if __name__ == "__main__":
    initialize(make_engine(Settings.from_env().database_url))
