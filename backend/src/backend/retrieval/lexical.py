"""PostgreSQL English full-text ranking (not BM25)."""

from uuid import UUID

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from backend.models import Document, IndexedChunk
from backend.retrieval.schemas import SearchHit, SearchRequest


def search_statement(
    workspace_id: UUID, knowledge_base_id: UUID, request: SearchRequest
):
    # Explicit configuration gives consistent stemming independent of DB defaults.
    # Keep the configuration literal so generic prepared plans can match the
    # expression index; user-provided query text remains a bound parameter.
    configuration = literal_column("'english'::regconfig")
    vector = func.to_tsvector(configuration, IndexedChunk.chunk_text)
    query = func.plainto_tsquery(configuration, request.query)
    score = func.ts_rank_cd(vector, query).label("score")
    return (
        select(
            IndexedChunk.document_id,
            Document.original_filename.label("document_name"),
            IndexedChunk.chunk_id,
            IndexedChunk.chunk_index,
            IndexedChunk.chunk_text.label("text"),
            score,
            IndexedChunk.content_hash,
            IndexedChunk.embedding_config_hash,
        )
        .join(Document, Document.id == IndexedChunk.document_id)
        .where(
            IndexedChunk.workspace_id == workspace_id,
            IndexedChunk.knowledge_base_id == knowledge_base_id,
            Document.knowledge_base_id == knowledge_base_id,
            Document.upload_status == "STORED",
            Document.processing_status == "READY",
            vector.op("@@")(query),
        )
        .order_by(score.desc(), IndexedChunk.id.asc())
        .offset(request.offset)
        .limit(request.limit + 1)
    )


def search(
    db: Session, workspace_id: UUID, knowledge_base_id: UUID, request: SearchRequest
) -> list[SearchHit]:
    rows = db.execute(
        search_statement(workspace_id, knowledge_base_id, request)
    ).mappings()
    return [SearchHit.model_validate(dict(row)) for row in rows]
