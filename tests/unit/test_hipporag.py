"""Unit tests for HippoRAG 2 Read Projection (Triples, Synonyms & Personalized PageRank)."""

from __future__ import annotations

from pathlib import Path
import pytest
import numpy as np

from pkb.models import FrontmatterModel, ParsedDocument, QueryRequest
from pkb.projections.base import IProjectionEngine
from pkb.projections.hipporag import HippoRAGProjection


@pytest.fixture
def doc_flash_attention() -> ParsedDocument:
    return ParsedDocument(
        id="notes/flash_attention.md",
        title="FlashAttention",
        domain="programming-ai",
        frontmatter=FrontmatterModel(title="FlashAttention", domain="programming-ai"),
        content="FlashAttention tiles matrix multiplication to circumvent IO bandwidth bottlenecks in Standard Attention.",
        wikilinks=["Standard Attention", "IO Bandwidth"],
        content_hash="ha",
        mtime=1.0,
    )


@pytest.fixture
def doc_cognitive_load() -> ParsedDocument:
    return ParsedDocument(
        id="notes/attention_psychology.md",
        title="Cognitive Load Bottleneck",
        domain="psychology-philosophy",
        frontmatter=FrontmatterModel(title="Cognitive Load Bottleneck", domain="psychology-philosophy"),
        content="Working memory bottleneck restricts chunk processing capacity similar to hardware IO bandwidth.",
        wikilinks=["Working Memory", "IO Bandwidth"],
        content_hash="hb",
        mtime=1.0,
    )


@pytest.fixture
def doc_active_recall() -> ParsedDocument:
    return ParsedDocument(
        id="notes/active_recall.md",
        title="Active Recall",
        domain="psychology-philosophy",
        frontmatter=FrontmatterModel(title="Active Recall", domain="psychology-philosophy"),
        content="Active retrieval practice strengthens synaptic connections and boosts memory consolidation.",
        wikilinks=["Synaptic Plasticity", "Memory Consolidation"],
        content_hash="hc",
        mtime=1.0,
    )


@pytest.mark.asyncio
async def test_projection_interface_inheritance(tmp_path: Path):
    graph_store = tmp_path / "graph.json"
    projection = HippoRAGProjection(graph_store, use_mock_extractor=True, use_mock_embeddings=True)
    assert isinstance(projection, IProjectionEngine)


def test_triple_extraction_mock():
    graph_store = ":memory:"
    projection = HippoRAGProjection(graph_store, use_mock_extractor=True, use_mock_embeddings=True)
    text = "FlashAttention tiles matrix multiplication to circumvent IO bandwidth bottlenecks in Standard Attention."
    triples = projection.extract_triples(text)
    assert len(triples) >= 1
    # Check that extracted triples have (subject, predicate, object) format
    for s, p, o in triples:
        assert isinstance(s, str) and len(s) > 0
        assert isinstance(p, str) and len(p) > 0
        assert isinstance(o, str) and len(o) > 0


@pytest.mark.asyncio
async def test_synonym_link_formation(tmp_path: Path):
    graph_store = tmp_path / "synonyms.json"
    projection = HippoRAGProjection(
        graph_store,
        use_mock_extractor=True,
        use_mock_embeddings=True,
        synonym_threshold=0.8,
    )
    await projection.init()

    # Create two documents that share semantically similar phrases
    doc1 = ParsedDocument(
        id="notes/doc1.md",
        title="Hardware Limits",
        domain="hardware",
        frontmatter=FrontmatterModel(title="Hardware Limits", domain="hardware"),
        content="Memory bandwidth limits performance.",
        wikilinks=["Memory Bandwidth"],
        content_hash="h1",
        mtime=1.0,
    )
    doc2 = ParsedDocument(
        id="notes/doc2.md",
        title="Computing Bottlenecks",
        domain="hardware",
        frontmatter=FrontmatterModel(title="Computing Bottlenecks", domain="hardware"),
        content="System memory bandwidth restricts execution speed.",
        wikilinks=["System Memory Bandwidth"],
        content_hash="h2",
        mtime=1.0,
    )

    await projection.index_document(doc1)
    await projection.index_document(doc2)

    # Check that synonym edges exist between sufficiently similar phrase nodes
    synonym_edges = [
        edge for edge in projection.get_edges()
        if edge.get("relation") == "synonym"
    ]
    assert len(synonym_edges) > 0


@pytest.mark.asyncio
async def test_ppr_mathematical_convergence(tmp_path: Path, doc_flash_attention: ParsedDocument):
    graph_store = tmp_path / "ppr_math.json"
    projection = HippoRAGProjection(
        graph_store,
        use_mock_extractor=True,
        use_mock_embeddings=True,
        damping_factor=0.85,
        max_ppr_iterations=30,
        ppr_convergence_tol=1e-5,
    )
    await projection.init()
    await projection.index_document(doc_flash_attention)

    # Run PPR directly on a seed node
    seed_nodes = ["FlashAttention"]
    scores = projection.run_ppr(seed_nodes, alpha=0.85)

    assert len(scores) > 0
    # Probabilities should sum to approximately 1.0 (conserving mass)
    total_prob = sum(scores.values())
    assert abs(total_prob - 1.0) < 1e-3
    # Seed node and directly connected passage should have positive probability
    assert scores.get("FlashAttention", 0.0) > 0.0
    assert scores.get("notes/flash_attention.md", 0.0) > 0.0


@pytest.mark.asyncio
async def test_hipporag_associative_diffusion(
    tmp_path: Path,
    doc_flash_attention: ParsedDocument,
    doc_cognitive_load: ParsedDocument,
):
    graph_store = tmp_path / "hipporag_graph.json"
    projection = HippoRAGProjection(
        graph_store,
        use_mock_extractor=True,
        use_mock_embeddings=True,
    )
    await projection.init()

    await projection.index_document(doc_flash_attention)
    await projection.index_document(doc_cognitive_load)

    # Query for FlashAttention should diffuse across IO Bandwidth to discover Cognitive Load Bottleneck
    response = await projection.query(
        QueryRequest(query="FlashAttention hardware limits", mode="associative", top_k=5)
    )

    matched_ids = [m.document_id for m in response.matches]
    assert "notes/flash_attention.md" in matched_ids
    # Multi-hop associative bridge discovered via PPR:
    assert "notes/attention_psychology.md" in matched_ids
    assert len(response.associative_bridges) > 0

    # Verify bridge metadata contains path and hops
    bridge = response.associative_bridges[0]
    assert "path" in bridge
    assert "hops" in bridge
    assert bridge["hops"] >= 2


@pytest.mark.asyncio
async def test_domain_filtering(
    tmp_path: Path,
    doc_flash_attention: ParsedDocument,
    doc_cognitive_load: ParsedDocument,
):
    graph_store = tmp_path / "filter.json"
    projection = HippoRAGProjection(
        graph_store,
        use_mock_extractor=True,
        use_mock_embeddings=True,
    )
    await projection.init()
    await projection.index_document(doc_flash_attention)
    await projection.index_document(doc_cognitive_load)

    # Filter only programming-ai domain
    response = await projection.query(
        QueryRequest(
            query="IO Bandwidth",
            mode="associative",
            top_k=5,
            domain_filter="programming-ai",
        )
    )

    matched_ids = [m.document_id for m in response.matches]
    assert "notes/flash_attention.md" in matched_ids
    assert "notes/attention_psychology.md" not in matched_ids


@pytest.mark.asyncio
async def test_delete_and_clear_document(
    tmp_path: Path,
    doc_flash_attention: ParsedDocument,
    doc_cognitive_load: ParsedDocument,
):
    graph_store = tmp_path / "delete.json"
    projection = HippoRAGProjection(
        graph_store,
        use_mock_extractor=True,
        use_mock_embeddings=True,
    )
    await projection.init()
    await projection.index_document(doc_flash_attention)
    await projection.index_document(doc_cognitive_load)

    # Delete doc_flash_attention
    await projection.delete_document(doc_flash_attention.id)

    response = await projection.query(
        QueryRequest(query="FlashAttention", mode="associative", top_k=5)
    )
    matched_ids = [m.document_id for m in response.matches]
    assert doc_flash_attention.id not in matched_ids

    # Clear everything
    await projection.clear()
    nodes = projection.get_nodes()
    assert len(nodes) == 0


@pytest.mark.asyncio
async def test_persistence_reload_json(
    tmp_path: Path,
    doc_flash_attention: ParsedDocument,
):
    graph_store = tmp_path / "persistence.json"
    proj1 = HippoRAGProjection(graph_store, use_mock_extractor=True, use_mock_embeddings=True)
    await proj1.init()
    await proj1.index_document(doc_flash_attention)

    # Instantiate a second projection with the same JSON file
    proj2 = HippoRAGProjection(graph_store, use_mock_extractor=True, use_mock_embeddings=True)
    await proj2.init()

    nodes = proj2.get_nodes()
    assert doc_flash_attention.id in nodes
    response = await proj2.query(
        QueryRequest(query="FlashAttention", mode="associative", top_k=5)
    )
    assert len(response.matches) > 0
    assert response.matches[0].document_id == doc_flash_attention.id


@pytest.mark.asyncio
async def test_persistence_reload_sqlite(
    tmp_path: Path,
    doc_flash_attention: ParsedDocument,
):
    graph_store = tmp_path / "persistence.sqlite"
    proj1 = HippoRAGProjection(graph_store, use_mock_extractor=True, use_mock_embeddings=True)
    await proj1.init()
    await proj1.index_document(doc_flash_attention)

    # Instantiate a second projection with the same SQLite database
    proj2 = HippoRAGProjection(graph_store, use_mock_extractor=True, use_mock_embeddings=True)
    await proj2.init()

    nodes = proj2.get_nodes()
    assert doc_flash_attention.id in nodes
    response = await proj2.query(
        QueryRequest(query="FlashAttention", mode="associative", top_k=5)
    )
    assert len(response.matches) > 0
    assert response.matches[0].document_id == doc_flash_attention.id


@pytest.mark.asyncio
async def test_empty_graph_and_unknown_query(tmp_path: Path):
    graph_store = tmp_path / "empty.json"
    projection = HippoRAGProjection(graph_store, use_mock_extractor=True, use_mock_embeddings=True)
    await projection.init()

    # Query against completely empty graph
    res_empty = await projection.query(
        QueryRequest(query="nonexistent entity query", mode="associative")
    )
    assert len(res_empty.matches) == 0
    assert len(res_empty.associative_bridges) == 0


@pytest.mark.asyncio
async def test_custom_llm_extractor(tmp_path: Path):
    def custom_extractor(text: str) -> list[tuple[str, str, str]]:
        return [("ConceptAlpha", "transforms into", "ConceptBeta")]

    graph_store = tmp_path / "custom_llm.json"
    projection = HippoRAGProjection(
        graph_store,
        use_mock_extractor=False,
        use_mock_embeddings=True,
        llm_extractor=custom_extractor,
    )
    await projection.init()

    doc = ParsedDocument(
        id="notes/custom.md",
        title="Custom Note",
        domain="general",
        frontmatter=FrontmatterModel(title="Custom Note", domain="general"),
        content="Any text here.",
        wikilinks=[],
        content_hash="hc",
        mtime=1.0,
    )
    await projection.index_document(doc)

    nodes = projection.get_nodes()
    assert "ConceptAlpha" in nodes
    assert "ConceptBeta" in nodes



@pytest.mark.asyncio
@pytest.mark.parametrize("store_name", ["graph.json", "graph.db"])
async def test_reindex_edited_note_drops_stale_links(
    tmp_path: Path,
    store_name: str,
    doc_flash_attention: ParsedDocument,
    doc_cognitive_load: ParsedDocument,
):
    """Editing a note and re-indexing it must remove phrases and edges from its old text."""
    graph_store = tmp_path / store_name
    projection = HippoRAGProjection(graph_store, use_mock_extractor=True, use_mock_embeddings=True)
    await projection.index_document(doc_flash_attention)
    await projection.index_document(doc_cognitive_load)
    assert "Standard Attention" in projection.get_nodes()

    edited = doc_flash_attention.model_copy(
        update={"content": "FlashAttention keeps hot data in SRAM.", "wikilinks": [], "content_hash": "ha2"}
    )
    await projection.index_document(edited)

    nodes = projection.get_nodes()
    # Phrases only the old text produced are gone
    assert "Standard Attention" not in nodes
    # Phrases another note still mentions survive
    assert "IO Bandwidth" in nodes
    # No edge references a removed node, and no old triple edge survives
    for e in projection.get_edges():
        assert e["source"] in nodes and e["target"] in nodes
        assert e["relation"] != "tiles"

    # Persisted state round-trips with provenance
    reloaded = HippoRAGProjection(graph_store, use_mock_extractor=True, use_mock_embeddings=True)
    await reloaded.init()
    assert "Standard Attention" not in reloaded.get_nodes()
    assert all("doc_id" in e for e in reloaded.get_edges())

    # Deleting the other note leaves only the edited note's contributions
    await reloaded.delete_document(doc_cognitive_load.id)
    assert "IO Bandwidth" not in reloaded.get_nodes()
    assert doc_flash_attention.id in reloaded.get_nodes()
