import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

load_dotenv()

POSTGRES_USER = os.getenv("POSTGRES_USER", "postgres")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "postgres")
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = os.getenv("POSTGRES_PORT", "5432")
POSTGRES_DB = os.getenv("POSTGRES_DB", "graphvis")

SQLALCHEMY_DATABASE_URL = f"postgresql+psycopg2://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"

# The default pool (5 + 10) froze the server at eight simultaneous turns: the
# event loop itself waits for a free connection, so nothing could release one.
# `end_transaction` keeps turns from holding connections; the larger pool covers
# bursts, and with networkx-api's own 15 stays under Postgres's default limit of
# 100. The short timeout fails one request instead of freezing all (ADR 0088).
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=3600,
    pool_size=20,
    max_overflow=40,
    pool_timeout=5,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Row locks are short by construction (never held across an await; ADR 0038), so
# a wait this long means something broke that rule. Failing beats freezing.
LOCK_TIMEOUT = "5s"


def for_update(db, query):
    """`query.with_for_update()`, bounded by LOCK_TIMEOUT on Postgres.

    Use for every row lock. The lock lasts until the session commits or rolls
    back; do that before the next await, or a waiter on the event loop freezes
    the whole process (ADR 0038).
    """
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    return query.with_for_update()


def end_transaction(db) -> None:
    """Commit `db`, handing its connection back to the pool until its next query.

    Call before awaiting a model, a tool or a REST call: a session that has run
    even one SELECT otherwise holds a connection for the whole wait (ADR 0088).
    `db` may be None (an agent without a database).
    """
    if db is not None:
        db.commit()


def is_lock_timeout(exc: Exception) -> bool:
    return isinstance(exc, OperationalError) and (
        getattr(exc.orig, "pgcode", None) == "55P03"  # lock_not_available
    )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
