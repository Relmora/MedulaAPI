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


class ContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    mode: Literal["lexical", "dense", "hybrid"] = "hybrid"
    max_passages: int = Field(default=10, ge=1, le=30)
    max_facts: int = Field(default=20, ge=0, le=50)
    max_characters: int = Field(default=12000, ge=100, le=50000)


class GraphFact(BaseModel):
    relationship_id: UUID
    subject_id: UUID
    subject: str
    predicate: str
    object_id: UUID
    object: str
    document_id: UUID
    chunk_id: UUID
    evidence: str
    content_hash: str


class EvidenceSource(BaseModel):
    document_id: UUID
    chunk_id: UUID
    content_hash: str


class ContextEvidence(BaseModel):
    evidence_id: str
    text: str
    sources: list[EvidenceSource]


class ContextPassage(BaseModel):
    document_id: UUID
    document_name: str
    chunk_id: UUID
    chunk_index: int
    score: float
    content_hash: str
    embedding_config_hash: str
    evidence_id: str


class ContextFact(BaseModel):
    relationship_id: UUID
    subject_id: UUID
    subject: str
    predicate: str
    object_id: UUID
    object: str
    document_id: UUID
    chunk_id: UUID
    content_hash: str
    evidence_id: str


class ContextResponse(BaseModel):
    knowledge_base_id: UUID
    mode: Literal["lexical", "dense", "hybrid"]
    passages: list[ContextPassage]
    facts: list[ContextFact]
    evidence: list[ContextEvidence]
    text_context: str
    characters_used: int
    budget_exhausted: bool
