"""Scoped cosine retrieval using compatible Vertex AI query embeddings."""

from uuid import UUID

from google.auth.exceptions import GoogleAuthError
from httpx import TransportError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.errors import AppError
from backend.ingestion.embedding.embedder import VertexAIEmbeddingProvider
from backend.ingestion.embedding.interface import (
    EmbeddingError,
    EmbeddingTransientError,
)
from backend.models import Document, IndexedChunk
from backend.retrieval.schemas import SearchHit, SearchRequest


def candidates(workspace_id: UUID, knowledge_base_id: UUID, settings: Settings):
    return (
        select(
            IndexedChunk.id,
            IndexedChunk.document_id,
            Document.original_filename.label("document_name"),
            IndexedChunk.chunk_id,
            IndexedChunk.chunk_index,
            IndexedChunk.chunk_text.label("text"),
            IndexedChunk.embedding,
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
            IndexedChunk.embedding_provider == "vertex-ai",
            IndexedChunk.embedding_model == settings.embedding_model,
            IndexedChunk.embedding_dimensions == settings.embedding_dimensions,
        )
    )


def search_statement(workspace_id, knowledge_base_id, request, settings, vector):
    # Materialize the authorized candidates for exact ranking. This avoids ANN
    # post-filtering dropping valid tenant results; benchmark before scaling.
    scoped = (
        candidates(workspace_id, knowledge_base_id, settings)
        .cte("scoped_chunks")
        .prefix_with("MATERIALIZED")
    )
    distance = scoped.c.embedding.cosine_distance(list(vector))
    return (
        select(
            scoped.c.document_id,
            scoped.c.document_name,
            scoped.c.chunk_id,
            scoped.c.chunk_index,
            scoped.c.text,
            (1 - distance).label("score"),
            scoped.c.content_hash,
            scoped.c.embedding_config_hash,
        )
        .order_by(distance.asc(), scoped.c.id.asc())
        .offset(request.offset)
        .limit(request.limit + 1)
    )


def search(
    db: Session, workspace_id: UUID, knowledge_base_id: UUID, request: SearchRequest
) -> list[SearchHit]:
    settings = Settings()
    # Empty/incompatible indexes do not need a paid embedding request.
    if (
        db.execute(
            candidates(workspace_id, knowledge_base_id, settings)
            .with_only_columns(IndexedChunk.id)
            .limit(1)
        ).first()
        is None
    ):
        return []
    if not settings.gcp_project_id:
        raise AppError(
            "SEARCH_EMBEDDING_UNAVAILABLE", "Query embeddings are not configured.", 503
        )
    provider = None
    try:
        provider = VertexAIEmbeddingProvider(
            project_id=settings.gcp_project_id,
            location=settings.embedding_location,
            model_name=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            timeout_seconds=settings.embedding_timeout_seconds,
        )
        vector = provider.embed_query(request.query)
    except (
        EmbeddingTransientError,
        GoogleAuthError,
        TransportError,
        TimeoutError,
        ConnectionError,
    ) as error:
        raise AppError(
            "SEARCH_EMBEDDING_UNAVAILABLE",
            "Query embeddings are temporarily unavailable.",
            503,
        ) from error
    except (EmbeddingError, ValueError) as error:
        raise AppError(
            "SEARCH_EMBEDDING_FAILED", "Query embedding generation failed.", 502
        ) from error
    finally:
        if provider is not None:
            provider.close()
    rows = db.execute(
        search_statement(workspace_id, knowledge_base_id, request, settings, vector)
    ).mappings()
    return [SearchHit.model_validate(dict(row)) for row in rows]
