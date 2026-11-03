from pathlib import Path
from pkb.config import PKBConfig
from pkb.models import (
    FrontmatterModel,
    ParsedDocument,
    SearchMatch,
    QueryRequest,
    QueryResponse,
    FlashcardDraft,
    LintIssue,
)


def test_default_config(tmp_path: Path):
    vault = tmp_path / "vault"
    cfg = PKBConfig(vault_path=vault)
    assert cfg.vault_path == vault
    assert cfg.internal_dir == vault / ".pkb"
    assert cfg.embedding_model == "BAAI/bge-small-en-v1.5"
    assert cfg.llm_provider == "local"


def test_config_env_override(monkeypatch, tmp_path: Path):
    custom_vault = tmp_path / "custom_vault"
    monkeypatch.setenv("PKB_VAULT_PATH", str(custom_vault))
    monkeypatch.setenv("PKB_EMBEDDING_MODEL", "custom-model")
    monkeypatch.setenv("PKB_LLM_PROVIDER", "ollama")

    cfg = PKBConfig()
    assert cfg.vault_path == custom_vault
    assert cfg.internal_dir == custom_vault / ".pkb"
    assert cfg.embedding_model == "custom-model"
    assert cfg.llm_provider == "ollama"


def test_frontmatter_model_validation():
    data = {
        "title": "Attention Mechanism",
        "domain": "programming-ai",
        "tags": ["deep-learning", "transformers"],
        "aliases": ["Self-Attention"],
    }
    fm = FrontmatterModel(**data)
    assert fm.title == "Attention Mechanism"
    assert fm.domain == "programming-ai"
    assert "transformers" in fm.tags
    assert "Self-Attention" in fm.aliases
    assert fm.created_at is None


def test_parsed_document_structure():
    fm = FrontmatterModel(title="Attention Mechanism", domain="programming-ai")
    doc = ParsedDocument(
        id="30-permanent-zettelkasten/31-programming-ai/attention.md",
        title="Attention Mechanism",
        domain="programming-ai",
        frontmatter=fm,
        content="# Attention Mechanism\nCore concepts...",
        wikilinks=["Softmax", "Transformers"],
        content_hash="abc123hash",
        mtime=1700000000.0,
    )
    assert doc.wikilinks == ["Softmax", "Transformers"]
    assert doc.id.startswith("30-permanent")
    assert doc.content_hash == "abc123hash"
    assert doc.mtime == 1700000000.0


def test_search_and_query_models():
    match = SearchMatch(
        document_id="doc-1",
        title="Doc 1",
        score=0.95,
        snippet="Snippet here",
        hop_count=2,
        path=["doc-1", "doc-2"],
    )
    assert match.score == 0.95
    assert match.hop_count == 2
    assert match.path == ["doc-1", "doc-2"]

    req = QueryRequest(query="attention", mode="associative", top_k=3, domain_filter="programming-ai")
    assert req.query == "attention"
    assert req.top_k == 3
    assert req.domain_filter == "programming-ai"

    res = QueryResponse(matches=[match], associative_bridges=[{"bridge": "test"}], query_time_ms=12.5)
    assert len(res.matches) == 1
    assert res.query_time_ms == 12.5
    assert res.associative_bridges == [{"bridge": "test"}]


def test_flashcard_and_lint_models():
    card = FlashcardDraft(
        front="What is self-attention?",
        back="A mechanism relating different positions of a single sequence.",
        card_type="recognition",
        source_note="attention.md",
    )
    assert card.card_type == "recognition"
    assert card.source_note == "attention.md"

    issue = LintIssue(severity="warning", message="Broken wikilink [[Nonexistent]]", document_id="attention.md")
    assert issue.severity == "warning"
    assert issue.document_id == "attention.md"

