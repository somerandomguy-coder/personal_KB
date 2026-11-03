"""Base interface for pluggable PKB read projections."""

from __future__ import annotations

from abc import ABC, abstractmethod

from pkb.models import ParsedDocument, QueryRequest, QueryResponse


class IProjectionEngine(ABC):
    """Abstract interface defining the lifecycle and operations of a read projection."""

    @abstractmethod
    async def init(self) -> None:
        """Initialize projection resources, database tables, or embedding models."""
        pass

    @abstractmethod
    async def index_document(self, doc: ParsedDocument) -> None:
        """Incrementally index or update a single document in the projection."""
        pass

    @abstractmethod
    async def delete_document(self, doc_id: str) -> None:
        """Remove a document from the projection."""
        pass

    @abstractmethod
    async def query(self, request: QueryRequest) -> QueryResponse:
        """Execute a retrieval query against the projection."""
        pass

    @abstractmethod
    async def clear(self) -> None:
        """Wipe the projection for a fresh rebuild."""
        pass
