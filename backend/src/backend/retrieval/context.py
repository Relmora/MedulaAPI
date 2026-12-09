"""Assemble evidence without generating an answer or cutting citations."""

from uuid import UUID

from backend.retrieval.schemas import (
    ContextRequest,
    ContextResponse,
    GraphFact,
    SearchHit,
)


def assemble(
    knowledge_base_id: UUID,
    request: ContextRequest,
    passages: list[SearchHit],
    facts: list[GraphFact],
) -> ContextResponse:
    blocks: list[str] = []
    selected_passages: list[SearchHit] = []
    selected_facts: list[GraphFact] = []
    used = 0
    exhausted = False

    def include(block: str) -> bool:
        nonlocal used, exhausted
        size = len(block) + (2 if blocks else 0)
        if used + size > request.max_characters:
            exhausted = True
            return False
        blocks.append(block)
        used += size
        return True

    for hit in passages[: request.max_passages]:
        block = f"[document:{hit.document_id} chunk:{hit.chunk_id}]\n{hit.text}"
        if include(block):
            selected_passages.append(hit)
    for fact in facts[: request.max_facts]:
        block = (
            f"[relationship:{fact.relationship_id} document:{fact.document_id} chunk:{fact.chunk_id}]\n"
            f"{fact.subject} — {fact.predicate} → {fact.object}\nEvidence: {fact.evidence}"
        )
        if include(block):
            selected_facts.append(fact)
    return ContextResponse(
        knowledge_base_id=knowledge_base_id,
        mode=request.mode,
        passages=selected_passages,
        facts=selected_facts,
        text_context="\n\n".join(blocks),
        characters_used=used,
        budget_exhausted=exhausted,
    )
