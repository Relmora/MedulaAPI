"""Run with TEST_POSTGRESQL_URL against a disposable test database."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from backend.retrieval.lexical import search
from backend.retrieval.schemas import SearchRequest


def test_real_full_text_ranking_scope_and_document_readiness():
    url = os.getenv("TEST_POSTGRESQL_URL")
    if not url:
        pytest.skip("TEST_POSTGRESQL_URL is not configured")
    engine = create_engine(url)
    workspace, kb = uuid4(), uuid4()
    try:
        with engine.connect() as connection, connection.begin():
            # Session-local tables shadow real tables; no persistent schema changes.
            connection.execute(
                text(
                    "CREATE TEMP TABLE documents (id uuid PRIMARY KEY, knowledge_base_id uuid, original_filename text, upload_status text, processing_status text) ON COMMIT DROP"
                )
            )
            connection.execute(
                text(
                    "CREATE TEMP TABLE chunk_embeddings (id uuid PRIMARY KEY, workspace_id uuid, knowledge_base_id uuid, document_id uuid, chunk_id uuid, chunk_index integer, chunk_text text, content_hash text, embedding_config_hash text) ON COMMIT DROP"
                )
            )
            visible_id = uuid4()
            for index, (scope, state, words) in enumerate(
                [
                    (kb, "READY", "Meera leads Orion"),
                    (uuid4(), "READY", "Meera leads Orion"),
                    (kb, "PROCESSING", "Meera leads Orion"),
                    (kb, "READY", "Unrelated information"),
                ]
            ):
                document_id = uuid4()
                connection.execute(
                    text(
                        "INSERT INTO documents VALUES (:id, :kb, 'source.txt', 'STORED', :state)"
                    ),
                    {"id": document_id, "kb": scope, "state": state},
                )
                connection.execute(
                    text(
                        "INSERT INTO chunk_embeddings VALUES (:id, :workspace, :kb, :document, :chunk, 0, :words, :hash, :hash)"
                    ),
                    {
                        "id": uuid4(),
                        "workspace": workspace,
                        "kb": scope,
                        "document": document_id,
                        "chunk": visible_id if index == 0 else uuid4(),
                        "words": words,
                        "hash": "a" * 64,
                    },
                )
            with Session(bind=connection) as db:
                hits = search(db, workspace, kb, SearchRequest(query="Orion"))
                assert [hit.chunk_id for hit in hits] == [visible_id]
                assert hits[0].score > 0
                assert search(db, workspace, kb, SearchRequest(query="the and")) == []
                assert search(db, uuid4(), kb, SearchRequest(query="Orion")) == []
    finally:
        engine.dispose()
