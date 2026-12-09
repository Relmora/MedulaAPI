"""Budget whole evidence once and retain every included source reference."""

import hashlib
from uuid import UUID

from backend.retrieval.schemas import (
    ContextEvidence,
    ContextFact,
    ContextPassage,
    ContextRequest,
    ContextResponse,
    EvidenceSource,
    GraphFact,
    SearchHit,
)


def assemble(
    knowledge_base_id: UUID,
    request: ContextRequest,
    passages: list[SearchHit],
    facts: list[GraphFact],
) -> ContextResponse:
    evidence: dict[str, ContextEvidence] = {}
    selected_passages: list[ContextPassage] = []
    selected_facts: list[ContextFact] = []
    exhausted = False

    def render() -> str:
        blocks = []
        for item in evidence.values():
            citations = " ".join(
                f"[document:{s.document_id} chunk:{s.chunk_id}]" for s in item.sources
            )
            blocks.append(f"[{item.evidence_id}] {citations}\n{item.text}")
        for fact in selected_facts:
            blocks.append(
                f"[relationship:{fact.relationship_id} evidence:{fact.evidence_id}] {fact.subject} — {fact.predicate} → {fact.object}"
            )
        return "\n\n".join(blocks)

    def include(
        text: str, source: EvidenceSource, fact: GraphFact | None = None
    ) -> str | None:
        nonlocal exhausted
        # Use actual text, not a caller-provided hash, to determine equality.
        key = "ev_" + hashlib.sha256(text.encode("utf-8")).hexdigest()
        existing = evidence.get(key)
        added_source = existing is None or source not in existing.sources
        if existing is None:
            evidence[key] = ContextEvidence(
                evidence_id=key, text=text, sources=[source]
            )
        elif added_source:
            existing.sources.append(source)
        if fact is not None:
            selected_facts.append(
                ContextFact(**fact.model_dump(exclude={"evidence"}), evidence_id=key)
            )
        if len(render()) > request.max_characters:
            if fact is not None:
                selected_facts.pop()
            if existing is None:
                del evidence[key]
            elif added_source:
                existing.sources.pop()
            exhausted = True
            return None
        return key

    for hit in passages[: request.max_passages]:
        key = include(
            hit.text,
            EvidenceSource(
                document_id=hit.document_id,
                chunk_id=hit.chunk_id,
                content_hash=hit.content_hash,
            ),
        )
        if key is not None and not any(p.evidence_id == key for p in selected_passages):
            selected_passages.append(
                ContextPassage(**hit.model_dump(exclude={"text"}), evidence_id=key)
            )
    for fact in facts[: request.max_facts]:
        if any(f.relationship_id == fact.relationship_id for f in selected_facts):
            continue
        include(
            fact.evidence,
            EvidenceSource(
                document_id=fact.document_id,
                chunk_id=fact.chunk_id,
                content_hash=fact.content_hash,
            ),
            fact,
        )
    rendered = render()
    return ContextResponse(
        knowledge_base_id=knowledge_base_id,
        mode=request.mode,
        passages=selected_passages,
        facts=selected_facts,
        evidence=list(evidence.values()),
        text_context=rendered,
        characters_used=len(rendered),
        budget_exhausted=exhausted,
    )
