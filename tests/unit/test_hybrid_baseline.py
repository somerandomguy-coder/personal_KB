import pytest
from pathlib import Path
from pkb.models import ParsedDocument, FrontmatterModel, QueryRequest, SearchMatch, QueryResponse
from pkb.projections.base import IProjectionEngine
from pkb.projections.hybrid_baseline import HybridBaselineProjection


@pytest.fixture
def sample_doc1() -> ParsedDocument:
    return ParsedDocument(
        id="notes/attention.md",
        title="Attention Mechanism",
        domain="programming-ai",
        frontmatter=FrontmatterModel(title="Attention Mechanism", domain="programming-ai"),
        content="Softmax attention computes alignment weights over key vectors in transformer networks.",
        wikilinks=["Transformers", "Neural Networks"],
        content_hash="h1",
        mtime=100.0,
    )


@pytest.fixture
def sample_doc2() -> ParsedDocument:
    return ParsedDocument(
        id="notes/desirable_difficulties.md",
        title="Desirable Difficulties",
        domain="psychology-philosophy",
        frontmatter=FrontmatterModel(title="Desirable Difficulties", domain="psychology-philosophy"),
        content="Bjork's desirable difficulties show effortful retrieval builds long-term storage strength.",
        wikilinks=["Active Recall", "Spaced Repetition"],
        content_hash="h2",
        mtime=200.0,
    )


@pytest.fixture
def sample_doc3() -> ParsedDocument:
    return ParsedDocument(
        id="notes/active_recall.md",
        title="Active Recall",
        domain="psychology-philosophy",
        frontmatter=FrontmatterModel(title="Active Recall", domain="psychology-philosophy"),
        content="Testing memory through active retrieval practice leads to superior retention compared to passive rereading.",
        wikilinks=["Desirable Difficulties", "Flashcards"],
        content_hash="h3",
        mtime=300.0,
    )


@pytest.mark.asyncio
async def test_projection_interface_inheritance(tmp_path: Path):
    db_path = tmp_path / "hybrid.db"
    projection = HybridBaselineProjection(db_path, use_mock_embeddings=True)
    assert isinstance(projection, IProjectionEngine)
    
    # Verify abstract base class cannot be instantiated directly
    with pytest.raises(TypeError):
        IProjectionEngine()  # type: ignore


@pytest.mark.asyncio
async def test_hybrid_baseline_search(
    tmp_path: Path, sample_doc1: ParsedDocument, sample_doc2: ParsedDocument
):
    db_path = tmp_path / "hybrid.db"
    projection = HybridBaselineProjection(db_path, use_mock_embeddings=True)
    await projection.init()

    await projection.index_document(sample_doc1)
    await projection.index_document(sample_doc2)

    # Exact keyword query (BM25)
    res_bm25 = await projection.query(QueryRequest(query="Softmax alignment key", mode="exact"))
    assert isinstance(res_bm25, QueryResponse)
    assert len(res_bm25.matches) > 0
    assert res_bm25.matches[0].document_id == "notes/attention.md"
    assert res_bm25.query_time_ms >= 0

    # Hybrid query (BM25 + Vector + RRF)
    res_hybrid = await projection.query(
        QueryRequest(query="effortful retrieval Bjork", mode="hybrid")
    )
    assert len(res_hybrid.matches) > 0
    assert res_hybrid.matches[0].document_id == "notes/desirable_difficulties.md"

    # Clear projection
    await projection.clear()
    res_after_clear = await projection.query(
        QueryRequest(query="Softmax alignment key", mode="exact")
    )
    assert len(res_after_clear.matches) == 0


@pytest.mark.asyncio
async def test_vector_search(
    tmp_path: Path, sample_doc1: ParsedDocument, sample_doc2: ParsedDocument
):
    db_path = tmp_path / "hybrid.db"
    projection = HybridBaselineProjection(db_path, use_mock_embeddings=True)
    await projection.init()

    await projection.index_document(sample_doc1)
    await projection.index_document(sample_doc2)

    res_vector = await projection.query(
        QueryRequest(query="transformer vectors softmax", mode="vector", top_k=5)
    )
    assert len(res_vector.matches) > 0
    assert res_vector.matches[0].document_id == "notes/attention.md"
    # Cosine similarity score should be positive
    assert res_vector.matches[0].score > 0.0


@pytest.mark.asyncio
async def test_domain_filtering(
    tmp_path: Path, sample_doc1: ParsedDocument, sample_doc2: ParsedDocument, sample_doc3: ParsedDocument
):
    db_path = tmp_path / "hybrid.db"
    projection = HybridBaselineProjection(db_path, use_mock_embeddings=True)
    await projection.init()

    await projection.index_document(sample_doc1)
    await projection.index_document(sample_doc2)
    await projection.index_document(sample_doc3)

    # Query matching retrieval in psychology
    res_psych = await projection.query(
        QueryRequest(
            query="retrieval",
            mode="hybrid",
            domain_filter="psychology-philosophy",
        )
    )
    for m in res_psych.matches:
        assert m.document_id in ["notes/desirable_difficulties.md", "notes/active_recall.md"]
        assert m.document_id != "notes/attention.md"

    # Query with non-matching domain
    res_none = await projection.query(
        QueryRequest(
            query="retrieval",
            mode="exact",
            domain_filter="non-existent-domain",
        )
    )
    assert len(res_none.matches) == 0


@pytest.mark.asyncio
async def test_delete_and_update_document(
    tmp_path: Path, sample_doc1: ParsedDocument
):
    db_path = tmp_path / "hybrid.db"
    projection = HybridBaselineProjection(db_path, use_mock_embeddings=True)
    await projection.init()

    await projection.index_document(sample_doc1)
    res = await projection.query(QueryRequest(query="Softmax", mode="exact"))
    assert len(res.matches) == 1

    # Update document with new content and title
    updated_doc = ParsedDocument(
        id=sample_doc1.id,
        title="Scaled Dot-Product Attention",
        domain=sample_doc1.domain,
        frontmatter=sample_doc1.frontmatter,
        content="Calculates attention matrix using scaled dot products of queries and keys.",
        wikilinks=["Transformers"],
        content_hash="h1_updated",
        mtime=150.0,
    )
    await projection.index_document(updated_doc)

    res_new = await projection.query(QueryRequest(query="scaled dot products", mode="exact"))
    assert len(res_new.matches) == 1
    assert res_new.matches[0].title == "Scaled Dot-Product Attention"

    # Delete document
    await projection.delete_document(sample_doc1.id)
    res_deleted = await projection.query(QueryRequest(query="scaled dot products", mode="exact"))
    assert len(res_deleted.matches) == 0

    res_deleted_vec = await projection.query(QueryRequest(query="scaled dot products", mode="vector"))
    assert len(res_deleted_vec.matches) == 0


@pytest.mark.asyncio
async def test_special_characters_and_empty_queries(
    tmp_path: Path, sample_doc2: ParsedDocument
):
    db_path = tmp_path / "hybrid.db"
    projection = HybridBaselineProjection(db_path, use_mock_embeddings=True)
    await projection.init()

    await projection.index_document(sample_doc2)

    # Apostrophe, quotes, colons, hyphens, and brackets
    complex_query = "Bjork's \"desirable: difficulties\" (retrieval-based) [strength]"
    res = await projection.query(QueryRequest(query=complex_query, mode="exact"))
    assert len(res.matches) > 0
    assert res.matches[0].document_id == "notes/desirable_difficulties.md"

    # Empty query string
    res_empty = await projection.query(QueryRequest(query="", mode="exact"))
    assert len(res_empty.matches) == 0

    res_empty_hybrid = await projection.query(QueryRequest(query="   ", mode="hybrid"))
    assert len(res_empty_hybrid.matches) == 0


@pytest.mark.asyncio
async def test_rrf_scoring_and_top_k(tmp_path: Path):
    db_path = tmp_path / "hybrid.db"
    projection = HybridBaselineProjection(db_path, use_mock_embeddings=True)
    await projection.init()

    docs = [
        ParsedDocument(
            id=f"notes/doc_{i}.md",
            title=f"Doc {i}",
            domain="test",
            frontmatter=FrontmatterModel(title=f"Doc {i}", domain="test"),
            content=f"Knowledge representation topic {i} with semantic information and details.",
            wikilinks=[],
            content_hash=f"h_{i}",
            mtime=float(i),
        )
        for i in range(5)
    ]
    for doc in docs:
        await projection.index_document(doc)

    res = await projection.query(QueryRequest(query="Knowledge representation", mode="hybrid", top_k=2))
    assert len(res.matches) == 2
    # Verify score ordering (descending)
    assert res.matches[0].score >= res.matches[1].score
    assert res.matches[0].hop_count == 1
    assert res.matches[0].path == [res.matches[0].document_id]
