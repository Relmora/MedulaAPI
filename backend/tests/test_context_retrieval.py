from unittest.mock import MagicMock
from uuid import uuid4

from test_graph_storage import add_document
from test_graph_storage import graph_database as graph_database
from test_hybrid_retrieval import hit
from test_retrieval import setup_search
from test_workspace_routes import clients as clients

from backend.models import (
    Document,
    Entity,
    EntityRelationship,
    IndexedChunk,
    KnowledgeBase,
)
from backend.retrieval import context, graph, lexical
from backend.retrieval.schemas import ContextRequest, GraphFact


def fact():
    return GraphFact(
        relationship_id=uuid4(),
        subject_id=uuid4(),
        subject="Meera",
        predicate="LEADS",
        object_id=uuid4(),
        object="Orion",
        document_id=uuid4(),
        chunk_id=uuid4(),
        evidence="Meera leads Orion",
        content_hash="a" * 64,
    )


def test_context_budget_counts_citations_and_never_cuts_evidence():
    request = ContextRequest(query="Orion", max_characters=100)
    result = context.assemble(uuid4(), request, [hit(1)], [fact()])
    assert result.characters_used == len(result.text_context) <= 100
    assert result.budget_exhausted
    request = ContextRequest(query="Orion")
    evidence = fact()
    result = context.assemble(uuid4(), request, [hit(1)], [evidence])
    assert result.passages[0].chunk_id == hit(1).chunk_id
    assert result.facts[0].relationship_id == evidence.relationship_id
    assert evidence.evidence in result.text_context
    assert str(evidence.chunk_id) in result.text_context
    assert result.characters_used == len(result.text_context)
    assert not result.budget_exhausted


def test_context_authorization_and_empty_results(clients, monkeypatch):
    alice, bob, _ = clients
    search_path, _ = setup_search(alice)
    path = search_path.removesuffix("search") + "context"
    channel = MagicMock(return_value=[])
    monkeypatch.setattr(lexical, "search", channel)
    assert (
        bob.post(path, json={"query": "private", "mode": "lexical"}).status_code == 404
    )
    channel.assert_not_called()
    response = alice.post(path, json={"query": "Orion", "mode": "lexical"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["text_context"] == ""
    assert response.json()["facts"] == []
    for extra in (
        {"max_facts": 51},
        {"max_characters": 99},
        {"max_passages": 31},
        {"depth": 5},
    ):
        assert alice.post(path, json={"query": "Orion", **extra}).status_code == 422


def test_graph_uses_ready_scoped_chunk_evidence(graph_database):
    factory = graph_database
    document = add_document(factory, "context")
    foreign = add_document(factory, "foreign")
    with factory() as db, db.begin():
        doc = db.get(Document, document.id)
        doc.processing_status = "READY"
        kb = db.get(KnowledgeBase, doc.knowledge_base_id)
        workspace_id, kb_id = kb.workspace_id, kb.id
        entities = [
            Entity(
                knowledge_base_id=kb_id,
                name=name,
                normalized_name=name.lower(),
                entity_type="THING",
            )
            for name in ("Meera", "Orion", "Security")
        ]
        db.add_all(entities)
        db.flush()
        seeds = []
        for index in range(2):
            chunk_id = uuid4()
            db.add(
                IndexedChunk(
                    workspace_id=workspace_id,
                    knowledge_base_id=kb_id,
                    document_id=doc.id,
                    chunk_id=chunk_id,
                    chunk_index=index,
                    chunk_text="Meera leads Orion. Orion depends on Security.",
                    content_hash="a" * 64,
                    embedding_provider="vertex-ai",
                    embedding_model="test",
                    embedding_dimensions=768,
                    embedding_config_hash="b" * 64,
                    embedding=[1.0] * 768,
                    source_object_key="private-key",
                )
            )
            db.add(
                EntityRelationship(
                    knowledge_base_id=kb_id,
                    subject_entity_id=entities[index].id,
                    object_entity_id=entities[index + 1].id,
                    predicate="RELATED",
                    document_id=doc.id,
                    chunk_id=chunk_id,
                )
            )
            seeds.append(
                hit(index + 1).model_copy(
                    update={"document_id": doc.id, "chunk_id": chunk_id}
                )
            )
        # Stale fact with no current evidence must not be returned.
        db.add(
            EntityRelationship(
                knowledge_base_id=kb_id,
                subject_entity_id=entities[0].id,
                object_entity_id=entities[2].id,
                predicate="STALE",
                document_id=doc.id,
                chunk_id=uuid4(),
            )
        )
    with factory() as db:
        facts = graph.expand(db, workspace_id, kb_id, seeds[:1], 20)
        assert len(facts) == 2
        assert all(
            item.evidence == "Meera leads Orion. Orion depends on Security."
            for item in facts
        )
        assert len(graph.expand(db, workspace_id, kb_id, seeds, 1)) == 1
        assert graph.expand(db, workspace_id, kb_id, seeds, 0) == []
        assert graph.expand(db, uuid4(), kb_id, seeds, 20) == []
        assert (
            graph.expand(db, workspace_id, foreign.knowledge_base_id, seeds, 20) == []
        )
        db.get(Document, document.id).processing_status = "PROCESSING"
        db.flush()
        assert graph.expand(db, workspace_id, kb_id, seeds, 20) == []


def test_question_selects_orion_ownership_and_excludes_stale_wrong_role(graph_database):
    factory = graph_database
    document = add_document(factory, "question")
    text = "Meera leads the Orion project. Arjun leads the security review for Orion. Daniel leads Atlas. Atlas uses MySQL."
    with factory() as db, db.begin():
        doc = db.get(Document, document.id)
        doc.processing_status = "READY"
        kb = db.get(KnowledgeBase, doc.knowledge_base_id)
        workspace_id, kb_id = kb.workspace_id, kb.id
        nodes = {
            name: Entity(
                knowledge_base_id=kb_id,
                name=name,
                normalized_name=name.lower(),
                entity_type="THING",
            )
            for name in ("Meera", "Orion", "Arjun", "Daniel", "Atlas", "MySQL")
        }
        db.add_all(nodes.values())
        db.flush()
        chunk_id = uuid4()
        db.add(
            IndexedChunk(
                workspace_id=workspace_id,
                knowledge_base_id=kb_id,
                document_id=doc.id,
                chunk_id=chunk_id,
                chunk_index=0,
                chunk_text=text,
                content_hash="a" * 64,
                embedding_provider="vertex-ai",
                embedding_model="test",
                embedding_dimensions=768,
                embedding_config_hash="b" * 64,
                embedding=[1.0] * 768,
                source_object_key="private",
            )
        )
        for source, predicate, target in (
            ("Meera", "LEADS", "Orion"),
            ("Arjun", "LEADS", "Orion"),
            ("Daniel", "LEADS", "Atlas"),
            ("Atlas", "USES", "MySQL"),
        ):
            db.add(
                EntityRelationship(
                    knowledge_base_id=kb_id,
                    subject_entity_id=nodes[source].id,
                    object_entity_id=nodes[target].id,
                    predicate=predicate,
                    document_id=doc.id,
                    chunk_id=chunk_id,
                )
            )
        seed = hit(1).model_copy(
            update={"document_id": doc.id, "chunk_id": chunk_id, "text": text}
        )
    with factory() as db:
        facts = graph.expand(
            db, workspace_id, kb_id, [seed], 10, query="Who manages Orion?"
        )
        assert [(f.subject, f.predicate, f.object) for f in facts] == [
            ("Meera", "LEADS", "Orion")
        ]
        assert (
            graph.expand(
                db, workspace_id, kb_id, [seed], 10, query="Who manages Unknown?"
            )
            == []
        )
        assert (
            graph.expand(db, uuid4(), kb_id, [seed], 10, query="Who manages Orion?")
            == []
        )
