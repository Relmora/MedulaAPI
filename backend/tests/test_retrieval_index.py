"""Check model DDL and query expression alignment without running migrations."""

from uuid import uuid4

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

from backend.models import IndexedChunk
from backend.retrieval.lexical import search_statement
from backend.retrieval.schemas import SearchRequest


def test_gin_ddl_matches_query_configuration_without_binding_user_text():
    index = next(
        index
        for index in IndexedChunk.__table__.indexes
        if index.name == "ix_chunk_embeddings_text_gin"
    )
    ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    assert "USING gin (to_tsvector('english'::regconfig, chunk_text))" in ddl
    query_text = "Orion'; DROP TABLE documents; --"
    compiled = search_statement(
        uuid4(), uuid4(), SearchRequest(query=query_text)
    ).compile(dialect=postgresql.dialect())
    assert "to_tsvector('english'::regconfig, chunk_embeddings.chunk_text)" in str(
        compiled
    )
    assert query_text not in str(compiled)
    assert query_text in compiled.params.values()
