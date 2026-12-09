"""Bound each retrieval SQL statement without changing pooled-session defaults."""

from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.errors import AppError


@contextmanager
def retrieval_timeout(db: Session):
    try:
        if db.get_bind().dialect.name != "postgresql":
            yield
            return
        milliseconds = Settings().retrieval_statement_timeout_ms
        # A failed query aborts its transaction. The savepoint lets rollback
        # restore SET LOCAL automatically while preserving the caller's transaction.
        with db.begin_nested():
            previous = db.scalar(text("SELECT current_setting('statement_timeout')"))
            db.execute(
                text("SELECT set_config('statement_timeout', :value, true)"),
                {"value": f"{milliseconds}ms"},
            )
            yield
            db.execute(
                text("SELECT set_config('statement_timeout', :value, true)"),
                {"value": previous},
            )
    except DBAPIError as error:
        # PostgreSQL query_canceled covers statement timeouts and explicit
        # cancellation. Never disclose SQL, parameters, or driver messages.
        if getattr(error.orig, "sqlstate", None) == "57014":
            raise AppError(
                "RETRIEVAL_QUERY_CANCELLED",
                "Retrieval exceeded its database time limit or was cancelled.",
                504,
            ) from error
        raise
