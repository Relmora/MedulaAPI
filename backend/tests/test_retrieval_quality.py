from uuid import uuid4

import pytest
from test_context_retrieval import fact
from test_hybrid_retrieval import hit
from test_relation_extraction import FakeProvider, chunked_document

from backend.ingestion.relation_extraction import (
    CandidateChunkExtraction,
    CandidateEntity,
    CandidateRelation,
    DocumentRelationExtractor,
)
from backend.ingestion.relation_extraction.grounding import supports_relation
from backend.retrieval.context import assemble
from backend.retrieval.schemas import ContextRequest


@pytest.mark.parametrize(
    "source,predicate,target,evidence,expected",
    [
        (
            "Arjun",
            "LEADS",
            "Orion",
            "Arjun leads the security review for Orion.",
            False,
        ),
        (
            "Arjun",
            "LEADS",
            "security review",
            "Arjun leads the security review for Orion.",
            True,
        ),
        ("Meera", "LEADS", "Orion", "Meera leads the Orion project.", True),
        (
            "Daniel",
            "LEADS",
            "Atlas",
            "Atlas is a separate project led by Daniel.",
            True,
        ),
        ("Meera", "LEADS", "Orion", "Orion is led by Meera.", True),
        (
            "Kavya",
            "OWNS",
            "Orion",
            "Kavya owns the CSV export feature for Orion.",
            False,
        ),
        (
            "Kavya",
            "OWNS",
            "CSV export feature",
            "Kavya owns the CSV export feature for Orion.",
            True,
        ),
        ("Meera", "LEADS", "Orion", "Meera does not lead Orion.", False),
        ("Meera", "LEADS", "Orion", "Meera may lead Orion.", False),
        ("Meera", "LEADS", "Orion", "Meera leads Orion's security review.", False),
    ],
)
def test_scope_guard(source, predicate, target, evidence, expected):
    assert supports_relation(source, predicate, target, evidence) is expected


def test_extractor_rejects_broadened_role_and_keeps_scoped_role():
    text = "Arjun leads the security review for Orion. Meera leads the Orion project."
    candidates = CandidateChunkExtraction(
        entities=tuple(
            CandidateEntity(name=name, type=kind)
            for name, kind in [
                ("Arjun", "PERSON"),
                ("Orion", "PROJECT"),
                ("security review", "EVENT"),
                ("Meera", "PERSON"),
            ]
        ),
        relations=(
            CandidateRelation(
                source_entity_index=0,
                target_entity_index=1,
                type="LEADS",
                evidence="Arjun leads the security review for Orion.",
            ),
            CandidateRelation(
                source_entity_index=0,
                target_entity_index=2,
                type="LEADS",
                evidence="Arjun leads the security review for Orion.",
            ),
            CandidateRelation(
                source_entity_index=3,
                target_entity_index=1,
                type="LEADS",
                evidence="Meera leads the Orion project.",
            ),
        ),
    )
    result = DocumentRelationExtractor(FakeProvider([candidates])).extract_document(
        chunked_document(text),
        source_object_key="chunks.json",
        source_storage_version="1",
    )
    assert result.statistics.relation_count == 2
    assert result.statistics.dropped_relation_count == 1
    assert result.configuration.prompt_version == "v2-scoped-relations"


def test_duplicate_content_retains_both_sources_and_spends_budget_once():
    text = "Meera leads Orion. " * 30
    first = hit(1).model_copy(update={"text": text})
    second = first.model_copy(update={"document_id": uuid4(), "chunk_id": uuid4()})
    edge = fact().model_copy(
        update={
            "document_id": second.document_id,
            "chunk_id": second.chunk_id,
            "evidence": text,
        }
    )
    result = assemble(
        uuid4(),
        ContextRequest(query="Orion", max_characters=1500),
        [first, second],
        [edge],
    )
    assert len(result.passages) == 1
    assert len(result.evidence) == 1
    assert len(result.evidence[0].sources) == 2
    assert len(result.facts) == 1
    assert (
        result.facts[0].evidence_id
        == result.passages[0].evidence_id
        == result.evidence[0].evidence_id
    )
    assert result.text_context.count(text) == 1
    assert result.characters_used == len(result.text_context) <= 1500
    assert not result.budget_exhausted


def test_failed_evidence_addition_leaves_no_dangling_fact_or_source():
    edge = fact().model_copy(update={"evidence": "large evidence " * 200})
    result = assemble(
        uuid4(), ContextRequest(query="Orion", max_characters=400), [hit(1)], [edge]
    )
    assert len(result.passages) == 1
    assert result.facts == []
    assert len(result.evidence) == 1
    assert result.budget_exhausted
    assert result.characters_used == len(result.text_context) <= 400
