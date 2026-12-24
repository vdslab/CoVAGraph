import contextlib
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

load_dotenv()

POSTGRES_USER = os.getenv("POSTGRES_USER", "postgres")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "postgres")
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = os.getenv("POSTGRES_PORT", "5432")
POSTGRES_DB = os.getenv("POSTGRES_DB", "graphvis")

SQLALCHEMY_DATABASE_URL = f"postgresql+psycopg2://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"

engine = create_engine(SQLALCHEMY_DATABASE_URL, pool_pre_ping=True, pool_recycle=3600)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# First key of the advisory locks taken by `lock_attribute_writes`; the second
# is the network id. Any constant works, as long as no other lock uses it.
ATTRIBUTE_WRITE_LOCK = 1
# A save holds the lock for its own SQL only, never for a computation, so a
# wait this long means something is stuck. Failing beats waiting forever.
LOCK_TIMEOUT = "60s"


def lock_attribute_writes(db, network_id: int) -> None:
    """Wait until no other transaction is saving attributes of this network.

    Held until `db` commits or rolls back; taking it again meanwhile is free.
    Take it after the computation. One lock per network, not per attribute, so
    transactions that save several attributes cannot deadlock.
    """
    if db.get_bind().dialect.name != "postgresql":
        return
    db.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    db.execute(
        text("SELECT pg_advisory_xact_lock(:kind, :network)"),
        {"kind": ATTRIBUTE_WRITE_LOCK, "network": network_id},
    )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextlib.contextmanager
def get_db_context():
    """Context manager for database sessions.

    Example:
        with get_db_context() as db:
            db.query(...)
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
