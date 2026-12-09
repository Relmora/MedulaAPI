from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from test_retrieval import setup_search
from test_workspace_routes import clients as clients

from backend.config import Settings
from backend.errors import AppError
from backend.ingestion.embedding.embedder import VertexAIEmbeddingProvider
from backend.ingestion.embedding.interface import (
    EmbeddingError,
    EmbeddingTransientError,
)
from backend.retrieval import dense
from backend.retrieval.schemas import SearchRequest


def provider_with(values):
    models = MagicMock()
    models.embed_content.return_value = SimpleNamespace(
        embeddings=[SimpleNamespace(values=values)]
    )
    provider = VertexAIEmbeddingProvider(
        project_id="test",
        location="global",
        model_name="test",
        dimensions=3,
        timeout_seconds=1,
        client=SimpleNamespace(models=models),
    )
    return provider, models


def test_query_task_does_not_change_document_task():
    provider, models = provider_with([1, 0, 0])
    assert provider.embed_query("owner") == (1, 0, 0)
    assert (
        models.embed_content.call_args.kwargs["config"].task_type == "RETRIEVAL_QUERY"
    )
    provider.embed(("document",))
    assert (
        models.embed_content.call_args.kwargs["config"].task_type
        == "RETRIEVAL_DOCUMENT"
    )


@pytest.mark.parametrize(
    "values", [[0, 0, 0], [1, 2], [float("nan"), 1, 0], [float("inf"), 1, 0]]
)
def test_invalid_query_vectors(values):
    provider, _ = provider_with(values)
    with pytest.raises(EmbeddingError):
        provider.embed_query("question")


def test_dense_route_dispatch_and_authorization(clients, monkeypatch):
    alice, bob, _ = clients
    path, _ = setup_search(alice)
    channel = MagicMock(return_value=[])
    monkeypatch.setattr(dense, "search", channel)
    assert bob.post(path, json={"query": "private", "mode": "dense"}).status_code == 404
    channel.assert_not_called()
    response = alice.post(path, json={"query": "owner", "mode": "dense"})
    assert response.status_code == 200
    assert response.json()["mode"] == "dense"
    channel.assert_called_once()


def test_dense_sql_scope_compatibility_and_cosine():
    settings = Settings(_env_file=None)
    statement = dense.search_statement(
        uuid4(),
        uuid4(),
        SearchRequest(query="owner", mode="dense"),
        settings,
        [1.0] * 768,
    )
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "MATERIALIZED" in sql
    assert "<=>" in sql
    assert "chunk_embeddings.workspace_id =" in sql
    assert "documents.knowledge_base_id =" in sql
    assert "chunk_embeddings.embedding_model =" in sql
    assert "chunk_embeddings.embedding_dimensions =" in sql
    assert "READY" in compiled.params.values()


def test_empty_index_skips_embedding(monkeypatch):
    db = MagicMock()
    db.execute.return_value.first.return_value = None
    provider = MagicMock()
    monkeypatch.setattr(dense, "VertexAIEmbeddingProvider", provider)
    assert (
        dense.search(db, uuid4(), uuid4(), SearchRequest(query="owner", mode="dense"))
        == []
    )
    provider.assert_not_called()


@pytest.mark.parametrize(
    "error,status",
    [
        (EmbeddingTransientError("LIMIT", "private details"), 503),
        (EmbeddingError("BAD", "private details"), 502),
    ],
)
def test_provider_failure_is_safe_and_client_is_closed(monkeypatch, error, status):
    db = MagicMock()
    provider = MagicMock()
    provider.embed_query.side_effect = error
    monkeypatch.setattr(
        dense, "Settings", lambda: Settings(_env_file=None, gcp_project_id="test")
    )
    monkeypatch.setattr(dense, "VertexAIEmbeddingProvider", lambda **kwargs: provider)
    with pytest.raises(AppError) as result:
        dense.search(db, uuid4(), uuid4(), SearchRequest(query="owner", mode="dense"))
    assert result.value.status_code == status
    assert "private details" not in result.value.message
    provider.close.assert_called_once()
