from unittest.mock import MagicMock
from uuid import UUID

import pytest
from test_retrieval import setup_search
from test_workspace_routes import clients as clients

from backend.errors import AppError
from backend.retrieval import dense, fusion, lexical
from backend.retrieval.schemas import SearchHit


def hit(number, score=0.5):
    return SearchHit(
        document_id=UUID(int=1),
        document_name="notes.txt",
        chunk_id=UUID(int=number),
        chunk_index=number,
        text=f"Passage {number}",
        score=score,
        content_hash="a" * 64,
        embedding_config_hash="b" * 64,
    )


def test_overlap_wins_and_input_scores_are_not_added():
    a, b, c = hit(1, 100), hit(2, 0.01), hit(3, 0.99)
    result = fusion.combine([a, b], [c, b])
    assert [row.chunk_id.int for row in result] == [2, 1, 3]
    assert result[0].score == pytest.approx(2 / 62)
    assert result[0].content_hash == b.content_hash
    assert b.score == 0.01


def test_duplicates_do_not_get_extra_votes_and_ties_are_stable():
    result = fusion.combine([hit(2), hit(2), hit(1)], [hit(1), hit(2)])
    assert [row.chunk_id.int for row in result] == [1, 2]
    assert result[0].score == pytest.approx(1 / 61 + 1 / 62)
    assert fusion.combine([], []) == []
    assert len(fusion.combine([], [hit(1)])) == 1
    other_document = hit(1).model_copy(update={"document_id": UUID(int=2)})
    assert len(fusion.combine([hit(1), other_document])) == 2


def test_hybrid_paginates_after_fusion_and_bounds_candidates(clients, monkeypatch):
    alice, _, _ = clients
    path, _ = setup_search(alice)
    calls = []

    def channel(db, workspace_id, kb_id, request):
        calls.append(request)
        return [hit(i) for i in range(1, 102)]

    monkeypatch.setattr(lexical, "search", channel)
    monkeypatch.setattr(dense, "search", channel)
    first = alice.post(
        path, json={"query": "owner", "mode": "hybrid", "limit": 2}
    ).json()
    second = alice.post(
        path, json={"query": "owner", "mode": "hybrid", "limit": 2, "offset": 2}
    ).json()
    assert first["mode"] == "hybrid"
    assert [UUID(row["chunk_id"]).int for row in first["items"]] == [1, 2]
    assert [UUID(row["chunk_id"]).int for row in second["items"]] == [3, 4]
    assert first["has_more"] is True
    end = alice.post(
        path, json={"query": "owner", "mode": "hybrid", "offset": 99}
    ).json()
    assert len(end["items"]) == 1
    assert end["has_more"] is False
    assert all(request.offset == 0 and request.limit == 100 for request in calls)
    assert {request.mode for request in calls} == {"lexical", "dense"}


def test_hybrid_authorization_precedes_both_channels(clients, monkeypatch):
    alice, bob, _ = clients
    path, _ = setup_search(alice)
    lexical_mock, dense_mock = MagicMock(), MagicMock()
    monkeypatch.setattr(lexical, "search", lexical_mock)
    monkeypatch.setattr(dense, "search", dense_mock)
    assert bob.post(path, json={"query": "secret", "mode": "hybrid"}).status_code == 404
    lexical_mock.assert_not_called()
    dense_mock.assert_not_called()


def test_hybrid_provider_failure_does_not_silently_fall_back(clients, monkeypatch):
    alice, _, _ = clients
    path, _ = setup_search(alice)
    monkeypatch.setattr(lexical, "search", lambda *args: [hit(1)])
    monkeypatch.setattr(
        dense,
        "search",
        MagicMock(
            side_effect=AppError("SEARCH_EMBEDDING_UNAVAILABLE", "Unavailable", 503)
        ),
    )
    response = alice.post(path, json={"query": "owner", "mode": "hybrid"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SEARCH_EMBEDDING_UNAVAILABLE"
