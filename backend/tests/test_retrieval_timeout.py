import os
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from test_retrieval import setup_search
from test_workspace_routes import clients as clients

from backend.config import Settings
from backend.errors import AppError
from backend.retrieval import lexical
from backend.retrieval.timeout import retrieval_timeout


class Cancelled(Exception):
    sqlstate = "57014"


def test_timeout_setting_validation():
    for value in (0, -1, 120001):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, retrieval_statement_timeout_ms=value)


def test_success_restores_existing_setting(monkeypatch):
    monkeypatch.setenv("RETRIEVAL_STATEMENT_TIMEOUT_MS", "1500")
    db = MagicMock()
    db.get_bind.return_value.dialect.name = "postgresql"
    db.scalar.return_value = "7s"
    with retrieval_timeout(db):
        pass
    assert [call.args[1] for call in db.execute.call_args_list] == [
        {"value": "1500ms"},
        {"value": "7s"},
    ]
    db.begin_nested.assert_called_once()


def test_other_database_errors_are_not_mislabeled():
    db = MagicMock()
    db.get_bind.return_value.dialect.name = "sqlite"
    failure = OperationalError("private SQL", {}, Exception("connection lost"))
    with pytest.raises(OperationalError) as result:
        with retrieval_timeout(db):
            raise failure
    assert result.value is failure


def test_search_and_context_return_safe_timeout_error(clients, monkeypatch):
    alice, _, _ = clients
    path, _ = setup_search(alice)
    failure = OperationalError("private SQL", {}, Cancelled("private details"))
    monkeypatch.setattr(lexical, "search", MagicMock(side_effect=failure))
    for target in (path, path.removesuffix("search") + "context"):
        response = alice.post(target, json={"query": "Orion", "mode": "lexical"})
        assert response.status_code == 504
        assert response.json()["error"]["code"] == "RETRIEVAL_QUERY_CANCELLED"
        assert "private" not in response.text


def test_postgresql_timeout_rollback_and_pool_reuse(monkeypatch):
    url = os.getenv("TEST_POSTGRESQL_URL")
    if not url:
        pytest.skip("TEST_POSTGRESQL_URL is not configured")
    monkeypatch.setenv("RETRIEVAL_STATEMENT_TIMEOUT_MS", "20")
    engine = create_engine(url, pool_size=1, max_overflow=0)
    try:
        with Session(engine) as db:
            original = db.scalar(text("SHOW statement_timeout"))
            with retrieval_timeout(db):
                assert db.scalar(text("SHOW statement_timeout")) == "20ms"
            assert db.scalar(text("SHOW statement_timeout")) == original
            with pytest.raises(AppError) as result:
                with retrieval_timeout(db):
                    db.execute(text("SELECT pg_sleep(0.1)"))
            assert result.value.status_code == 504
            assert db.scalar(text("SELECT 1")) == 1
            assert db.scalar(text("SHOW statement_timeout")) == original
            db.commit()
        with Session(engine) as reused:
            assert reused.scalar(text("SHOW statement_timeout")) == original
    finally:
        engine.dispose()
