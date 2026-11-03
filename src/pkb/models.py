from typing import Any, Optional
from pydantic import BaseModel, Field


class FrontmatterModel(BaseModel):
    """YAML frontmatter schema for canonical markdown notes."""

    title: str
    domain: str = "general"
    tags: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    created_at: Optional[float] = None


class ParsedDocument(BaseModel):
    """Canonical parsed representation of a markdown note."""

    id: str
    title: str
    domain: str
    frontmatter: FrontmatterModel
    content: str
    wikilinks: list[str] = Field(default_factory=list)
    content_hash: str
    mtime: float


class SearchMatch(BaseModel):
    """A single search match returned from a projection or query router."""

    document_id: str
    title: str
    score: float
    snippet: str = ""
    hop_count: int = 1
    path: list[str] = Field(default_factory=list)


# Alias for backward/spec compatibility
SearchResult = SearchMatch


class QueryRequest(BaseModel):
    """Retriever query payload."""

    query: str
    mode: str = "associative"
    top_k: int = 5
    domain_filter: Optional[str] = None


class QueryResponse(BaseModel):
    """Unified query response with ranked matches and graph bridges."""

    matches: list[SearchMatch] = Field(default_factory=list)
    associative_bridges: list[dict[str, Any]] = Field(default_factory=list)
    query_time_ms: float = 0.0


# Alias for backward/spec compatibility
QueryResult = QueryResponse


class FlashcardDraft(BaseModel):
    """Draft flashcard extracted from permanent note for Anki FSRS export."""

    front: str
    back: str
    card_type: str = "recognition"
    source_note: str


class LintIssue(BaseModel):
    """Linter finding on knowledge base notes."""

    severity: str
    message: str
    document_id: Optional[str] = None

