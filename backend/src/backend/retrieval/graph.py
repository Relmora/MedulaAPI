"""Bounded one-hop expansion with current, ready chunk evidence."""

from uuid import UUID

from sqlalchemy import and_, case, or_, select, tuple_
from sqlalchemy.orm import Session, aliased

from backend.ingestion.relation_extraction.grounding import (
    contains_name,
    supports_relation,
)
from backend.models import Document, Entity, EntityRelationship, IndexedChunk
from backend.retrieval.schemas import GraphFact, SearchHit


def expand(
    db: Session,
    workspace_id: UUID,
    knowledge_base_id: UUID,
    passages: list[SearchHit],
    max_facts: int,
    *,
    query: str = "",
) -> list[GraphFact]:
    if not passages or max_facts == 0:
        return []
    # Only edges supported by retrieved document/chunk pairs establish seeds.
    seed_edges = db.execute(
        select(
            EntityRelationship.subject_entity_id,
            EntityRelationship.object_entity_id,
        )
        .where(
            EntityRelationship.knowledge_base_id == knowledge_base_id,
            tuple_(EntityRelationship.document_id, EntityRelationship.chunk_id).in_(
                [(hit.document_id, hit.chunk_id) for hit in passages]
            ),
        )
        .order_by(EntityRelationship.id)
        .limit(100)
    ).all()
    seeds = {entity for edge in seed_edges for entity in edge}
    if query:
        candidates = db.execute(
            select(Entity.id, Entity.name).where(
                Entity.knowledge_base_id == knowledge_base_id,
                Entity.id.in_(seeds),
            )
        ).all()
        seeds = {
            entity_id for entity_id, name in candidates if contains_name(query, name)
        }
    if not seeds:
        return []
    leadership = any(
        contains_name(query, word)
        for word in (
            "who leads",
            "who manages",
            "who owns",
            "owner",
            "leader",
            "ownership",
            "in charge",
        )
    )
    preferred = ("LEADS", "OWNS", "HAS_ROLE") if leadership else ()
    subject, target = aliased(Entity), aliased(Entity)
    statement = (
        select(
            EntityRelationship.id.label("relationship_id"),
            subject.id.label("subject_id"),
            subject.name.label("subject"),
            EntityRelationship.predicate,
            target.id.label("object_id"),
            target.name.label("object"),
            EntityRelationship.document_id,
            EntityRelationship.chunk_id,
            IndexedChunk.chunk_text.label("evidence"),
            IndexedChunk.content_hash,
        )
        .join(subject, subject.id == EntityRelationship.subject_entity_id)
        .join(
            target,
            target.id == EntityRelationship.object_entity_id,
        )
        .join(
            IndexedChunk,
            and_(
                IndexedChunk.document_id == EntityRelationship.document_id,
                IndexedChunk.chunk_id == EntityRelationship.chunk_id,
            ),
        )
        .join(Document, Document.id == IndexedChunk.document_id)
        .where(
            EntityRelationship.knowledge_base_id == knowledge_base_id,
            subject.knowledge_base_id == knowledge_base_id,
            target.knowledge_base_id == knowledge_base_id,
            IndexedChunk.workspace_id == workspace_id,
            IndexedChunk.knowledge_base_id == knowledge_base_id,
            Document.knowledge_base_id == knowledge_base_id,
            Document.upload_status == "STORED",
            Document.processing_status == "READY",
            or_(subject.id.in_(seeds), target.id.in_(seeds)),
        )
        .order_by(
            case((EntityRelationship.predicate.in_(preferred), 0), else_=1),
            EntityRelationship.id,
            IndexedChunk.id,
        )
        .limit(min(200, max_facts * 4))
    )
    facts = {}
    for row in db.execute(statement).mappings():
        fact = GraphFact.model_validate(dict(row))
        if leadership and fact.predicate not in preferred:
            continue
        if not supports_relation(
            fact.subject, fact.predicate, fact.object, fact.evidence
        ):
            continue
        facts.setdefault(fact.relationship_id, fact)
        if len(facts) == max_facts:
            break
    return list(facts.values())
