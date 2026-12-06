"""Builds the set of active read projections from configuration."""

from __future__ import annotations

from pathlib import Path

from pkb.config import PKBConfig
from pkb.projections.base import IProjectionEngine
from pkb.projections.hipporag import HippoRAGProjection
from pkb.projections.hybrid_baseline import HybridBaselineProjection


def build_projections(
    config: PKBConfig,
    projections_dir: Path,
    mock: bool = False,
) -> dict[str, IProjectionEngine]:
    """Return the projections to keep in sync, keyed by name.

    'hybrid' (BM25 + dense vectors) is always on. 'hipporag' is experimental and only
    built when PKB_ENABLE_HIPPORAG is set: its rule-based triple extraction produces
    sentence fragments, and on natural notes it does not beat hybrid search yet.
    """
    projections: dict[str, IProjectionEngine] = {}
    if mock:
        projections["hybrid"] = HybridBaselineProjection(
            projections_dir / "hybrid.db", use_mock_embeddings=True
        )
    else:
        projections["hybrid"] = HybridBaselineProjection(
            projections_dir / "hybrid.db", embedding_model=config.embedding_model
        )

    if config.enable_hipporag:
        if mock:
            projections["hipporag"] = HippoRAGProjection(
                projections_dir / "hipporag.json",
                use_mock_embeddings=True,
                use_mock_extractor=True,
            )
        else:
            projections["hipporag"] = HippoRAGProjection(
                projections_dir / "hipporag.json", embedding_model=config.embedding_model
            )
    return projections
