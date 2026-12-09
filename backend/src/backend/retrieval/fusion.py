"""Deterministic reciprocal-rank fusion of bounded retrieval candidates."""

from uuid import UUID

from backend.retrieval.schemas import SearchHit

RRF_K = 60
HYBRID_CANDIDATE_LIMIT = 100


def combine(*rankings: list[SearchHit]) -> list[SearchHit]:
    """One vote per document/chunk per channel; input scores are not comparable.

    Keep the first channel's evidence for overlapping hits. Ingestion currently
    maintains a single current chunk projection per document. Do not mutate hits.
    """
    scores: dict[tuple[UUID, UUID], float] = {}
    hits: dict[tuple[UUID, UUID], SearchHit] = {}
    for ranking in rankings:
        seen: set[tuple[UUID, UUID]] = set()
        for hit in ranking:
            key = (hit.document_id, hit.chunk_id)
            if key in seen:
                continue
            seen.add(key)
            rank = len(seen)
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank)
            hits.setdefault(key, hit)
    ordered = sorted(scores, key=lambda key: (-scores[key], key[0], key[1]))
    return [hits[key].model_copy(update={"score": scores[key]}) for key in ordered]
