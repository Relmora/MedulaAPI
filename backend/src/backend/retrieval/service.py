"""Authorize before invoking any retrieval channel."""

from uuid import UUID

from sqlalchemy.orm import Session

from backend.knowledge_bases.service import get_knowledge_base
from backend.models import User
from backend.retrieval import context, dense, fusion, graph, lexical
from backend.retrieval.schemas import (
    ContextRequest,
    ContextResponse,
    SearchRequest,
    SearchResponse,
)
from backend.retrieval.timeout import retrieval_timeout


def search(
    db: Session,
    user: User,
    workspace_id: UUID,
    knowledge_base_id: UUID,
    request: SearchRequest,
) -> SearchResponse:
    with retrieval_timeout(db):
        return _search(db, user, workspace_id, knowledge_base_id, request)


def _search(
    db: Session,
    user: User,
    workspace_id: UUID,
    knowledge_base_id: UUID,
    request: SearchRequest,
) -> SearchResponse:
    get_knowledge_base(db, user, workspace_id, knowledge_base_id)
    if request.mode == "hybrid":
        # Fetch the same candidate window for every page; paginate only after
        # fusion. Each channel returns one lookahead row, excluded from fusion.
        candidates = request.model_copy(
            update={"offset": 0, "limit": fusion.HYBRID_CANDIDATE_LIMIT}
        )
        lexical_hits = lexical.search(
            db,
            workspace_id,
            knowledge_base_id,
            candidates.model_copy(update={"mode": "lexical"}),
        )
        dense_hits = dense.search(
            db,
            workspace_id,
            knowledge_base_id,
            candidates.model_copy(update={"mode": "dense"}),
        )
        hits = fusion.combine(
            lexical_hits[: fusion.HYBRID_CANDIDATE_LIMIT],
            dense_hits[: fusion.HYBRID_CANDIDATE_LIMIT],
        )[request.offset :]
    else:
        channel = dense if request.mode == "dense" else lexical
        hits = channel.search(db, workspace_id, knowledge_base_id, request)
    return SearchResponse(
        knowledge_base_id=knowledge_base_id,
        mode=request.mode,
        items=hits[: request.limit],
        limit=request.limit,
        offset=request.offset,
        has_more=len(hits) > request.limit,
    )


def _retrieve_context(db, user, workspace_id, knowledge_base_id, request):
    result = _search(
        db,
        user,
        workspace_id,
        knowledge_base_id,
        SearchRequest(
            query=request.query,
            mode=request.mode,
            limit=request.max_passages,
        ),
    )
    facts = graph.expand(
        db,
        workspace_id,
        knowledge_base_id,
        result.items,
        request.max_facts,
        query=request.query,
    )
    return context.assemble(knowledge_base_id, request, result.items, facts)


def retrieve_context(
    db: Session,
    user: User,
    workspace_id: UUID,
    knowledge_base_id: UUID,
    request: ContextRequest,
) -> ContextResponse:
    with retrieval_timeout(db):
        return _retrieve_context(db, user, workspace_id, knowledge_base_id, request)
