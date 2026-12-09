from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    mode: Literal["lexical", "dense", "hybrid"] = "lexical"
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10000)


class SearchHit(BaseModel):
    document_id: UUID
    document_name: str
    chunk_id: UUID
    chunk_index: int
    text: str
    score: float
    content_hash: str
    embedding_config_hash: str


class SearchResponse(BaseModel):
    knowledge_base_id: UUID
    mode: Literal["lexical", "dense", "hybrid"] = "lexical"
    items: list[SearchHit]
    limit: int
    offset: int
    has_more: bool
