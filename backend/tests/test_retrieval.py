from uuid import UUID, uuid4

import pytest
from sqlalchemy.dialects import postgresql
from test_workspace_routes import clients as clients

from backend.retrieval import lexical
from backend.retrieval.schemas import SearchRequest


def setup_search(client):
    workspace = client.post("/workspaces", json={"name": "Workspace"}).json()["id"]
    base = client.post(
        f"/workspaces/{workspace}/knowledge-bases", json={"name": "Docs"}
    ).json()["id"]
    return f"/workspaces/{workspace}/knowledge-bases/{base}/search", base


def test_search_pagination_and_provenance(clients, monkeypatch):
    alice, _, _ = clients
    path, base = setup_search(alice)
    hit = dict(
        document_id=str(uuid4()),
        document_name="orion.txt",
        chunk_id=str(uuid4()),
        chunk_index=0,
        text="Meera leads Orion",
        score=0.1,
        content_hash="a" * 64,
        embedding_config_hash="b" * 64,
    )

    def search(db, workspace_id, knowledge_base_id, request):
        assert knowledge_base_id == UUID(base)
        assert request.query == "Orion"
        return [lexical.SearchHit(**hit), lexical.SearchHit(**hit)]

    monkeypatch.setattr(lexical, "search", search)
    response = alice.post(path, json={"query": " Orion ", "limit": 1})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["items"] == [hit]
    assert response.json()["has_more"] is True


def test_search_denies_foreign_and_mismatched_scopes_before_query(clients, monkeypatch):
    alice, bob, _ = clients
    path, _ = setup_search(alice)
    other, _ = setup_search(alice)

    def forbidden(*args):
        pytest.fail("Unauthorized request reached retrieval")

    monkeypatch.setattr(lexical, "search", forbidden)
    assert bob.post(path, json={"query": "private"}).status_code == 404
    wrong = (
        other.split("/knowledge-bases/")[0]
        + "/knowledge-bases/"
        + path.split("/knowledge-bases/")[1]
    )
    assert alice.post(wrong, json={"query": "private"}).status_code == 404
    alice.cookies.clear()
    assert alice.post(path, json={"query": "private"}).status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"query": " "},
        {"query": "x" * 2001},
        {"query": "x", "limit": 101},
        {"query": "x", "offset": -1},
        {"query": "x", "mode": "invalid"},
    ],
)
def test_search_rejects_invalid_requests(clients, payload):
    alice, _, _ = clients
    path, _ = setup_search(alice)
    assert alice.post(path, json=payload).status_code == 422


def test_empty_search(clients, monkeypatch):
    alice, _, _ = clients
    path, _ = setup_search(alice)
    monkeypatch.setattr(lexical, "search", lambda *args: [])
    result = alice.post(path, json={"query": "unknown"}).json()
    assert result["items"] == []
    assert result["has_more"] is False


def test_query_is_parameterized_and_scoped():
    query = "Orion'); DROP TABLE documents; --"
    statement = lexical.search_statement(uuid4(), uuid4(), SearchRequest(query=query))
    compiled = statement.compile(dialect=postgresql.dialect())
    assert query not in str(compiled)
    assert query in compiled.params.values()
    assert "chunk_embeddings.workspace_id =" in str(compiled)
    assert "documents.knowledge_base_id =" in str(compiled)
