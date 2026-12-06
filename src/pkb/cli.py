"""Command-Line Interface (CLI) Tooling for the AI-Native Personal Knowledge Base.

Provides vault inspection, projection synchronization, disaster recovery rebuilds,
YAML frontmatter & wikilink linting, and FastMCP / dashboard server hosting.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys
from typing import Any, Optional

import click

from pkb.config import PKBConfig
from pkb.migration import MigrationEngine
from pkb.projections.hipporag import HippoRAGProjection
from pkb.projections.hybrid_baseline import HybridBaselineProjection
from pkb.sync_ledger import SyncLedger


def _resolve_vault_path(vault_arg: Optional[str]) -> Path:
    """Resolve vault path: --vault, then PKB_VAULT_PATH, then CLAUDE_PROJECT_DIR, then cwd.

    Claude Code sets CLAUDE_PROJECT_DIR in the environment of MCP servers it launches
    from a project .mcp.json, which locates the vault without relying on the cwd.
    """
    if vault_arg:
        return Path(vault_arg).resolve()
    for env_name in ("PKB_VAULT_PATH", "CLAUDE_PROJECT_DIR"):
        env_vault = os.environ.get(env_name)
        if env_vault:
            return Path(env_vault).resolve()
    return Path.cwd().resolve()


async def _init_migration_engine(
    vault_path: Path,
    mock: bool = False,
) -> tuple[SyncLedger, MigrationEngine]:
    """Initialize SyncLedger and active projections for CLI operations."""
    vault_dir = vault_path.resolve()
    config = PKBConfig(vault_path=vault_dir)

    internal_dir = (config.internal_dir or (vault_dir / ".pkb")).resolve()
    internal_dir.mkdir(parents=True, exist_ok=True)
    projections_dir = internal_dir / "projections"
    projections_dir.mkdir(parents=True, exist_ok=True)

    ledger_path = internal_dir / "sync_ledger.db"
    ledger = SyncLedger(ledger_path)

    hybrid_path = projections_dir / "hybrid.db"
    hippo_path = projections_dir / "hipporag.json"

    is_mock = mock or (os.environ.get("PKB_MOCK_PROJECTIONS") == "1")

    if is_mock:
        hybrid = HybridBaselineProjection(
            hybrid_path,
            use_mock_embeddings=True,
        )
        hippo = HippoRAGProjection(
            hippo_path,
            use_mock_embeddings=True,
            use_mock_extractor=True,
        )
    else:
        hybrid = HybridBaselineProjection(
            hybrid_path,
            embedding_model=config.embedding_model,
        )
        hippo = HippoRAGProjection(
            hippo_path,
            embedding_model=config.embedding_model,
        )

    await hybrid.init()
    await hippo.init()

    projections = {
        "hybrid": hybrid,
        "hipporag": hippo,
    }

    migrator = MigrationEngine(
        vault_root=vault_dir,
        ledger=ledger,
        projections=projections,
    )
    return ledger, migrator


@click.group()
@click.option(
    "--vault",
    "-v",
    type=click.Path(file_okay=False, dir_okay=True, readable=True),
    default=None,
    help="Path to Obsidian vault directory (defaults to current dir or PKB_VAULT_PATH).",
)
@click.option(
    "--mock",
    is_flag=True,
    default=False,
    help="Use mock embeddings for deterministic and fast testing.",
)
@click.pass_context
def cli(ctx: click.Context, vault: Optional[str], mock: bool) -> None:
    """PKB: AI-Native Personal Knowledge Base CLI tool."""
    ctx.ensure_object(dict)
    ctx.obj["vault"] = _resolve_vault_path(vault)
    ctx.obj["mock"] = mock


# ==============================================================================
# Command: pkb status
# ==============================================================================

@cli.command("status")
@click.pass_context
def status(ctx: click.Context) -> None:
    """Print vault sync status, domain breakdown, and projection statistics."""
    vault_path: Path = ctx.obj["vault"]
    mock: bool = ctx.obj.get("mock", False)

    internal_dir = vault_path / ".pkb"
    ledger_path = internal_dir / "sync_ledger.db"

    click.echo(f"Vault: {vault_path}")

    if not ledger_path.exists():
        click.echo("Sync Ledger: Not initialized yet. (Run 'pkb index' to index vault)")
        click.echo("Total Documents: 0")
        click.echo("Synced Documents: 0")
        click.echo("Pending Documents: 0")
        return

    ledger = SyncLedger(ledger_path)
    stats = ledger.get_stats()

    click.echo(f"Total Documents: {stats['total_documents']}")
    click.echo(f"Synced Documents: {stats['synced_documents']}")
    click.echo(f"Pending Documents: {stats['pending_documents']}")

    click.echo("\nDomains:")
    if stats["domains"]:
        for dom, cnt in sorted(stats["domains"].items()):
            click.echo(f"  - {dom}: {cnt}")
    else:
        click.echo("  (no documents indexed)")

    # Projection summary
    with ledger._connect() as conn:
        cursor = conn.execute(
            "SELECT projection_name, COUNT(*) FROM projection_status GROUP BY projection_name"
        )
        proj_counts = {row[0]: row[1] for row in cursor.fetchall()}

    click.echo("\nProjection Status:")
    if proj_counts:
        for name, cnt in sorted(proj_counts.items()):
            click.echo(f"  - {name}: {cnt} documents synced")
    else:
        click.echo("  (no active projection statuses recorded)")


# ==============================================================================
# Command: pkb index
# ==============================================================================

@cli.command("index")
@click.option(
    "--full",
    is_flag=True,
    default=False,
    help="Force full index rebuild across all projections.",
)
@click.pass_context
def index(ctx: click.Context, full: bool) -> None:
    """Run incremental or full index scan across vault and active projections."""
    vault_path: Path = ctx.obj["vault"]
    mock: bool = ctx.obj.get("mock", False)

    async def _run():
        ledger, migrator = await _init_migration_engine(vault_path, mock=mock)
        if full:
            count = await migrator.full_rebuild()
            click.echo(
                f"Full index completed: {count} documents re-indexed (added={count}, modified=0, deleted=0)."
            )
        else:
            counts = await migrator.sync_all()
            click.echo(
                f"Indexed vault: added={counts['added']}, modified={counts['modified']}, deleted={counts['deleted']}."
            )

    asyncio.run(_run())


# ==============================================================================
# Command: pkb rebuild-projection
# ==============================================================================

@cli.command("rebuild-projection")
@click.argument("projection_name")
@click.pass_context
def rebuild_projection(ctx: click.Context, projection_name: str) -> None:
    """Rebuild a specific projection ('hybrid', 'hipporag', or 'all')."""
    vault_path: Path = ctx.obj["vault"]
    mock: bool = ctx.obj.get("mock", False)

    async def _run():
        ledger, migrator = await _init_migration_engine(vault_path, mock=mock)
        try:
            count = await migrator.rebuild_projection(projection_name)
            click.echo(f"Rebuilt projection '{projection_name}': {count} documents re-indexed.")
        except ValueError as err:
            click.echo(f"Error: {err}", err=True)
            ctx.exit(1)

    asyncio.run(_run())


# ==============================================================================
# Command: pkb lint
# ==============================================================================

@cli.command("lint")
@click.pass_context
def lint(ctx: click.Context) -> None:
    """Validate YAML frontmatter schemas and check for broken wikilinks."""
    vault_path: Path = ctx.obj["vault"]
    mock: bool = ctx.obj.get("mock", False)

    async def _run():
        ledger, migrator = await _init_migration_engine(vault_path, mock=mock)
        issues = migrator.validate_vault()

        if not issues:
            click.echo("Vault is clean! 0 issues found.")
            return

        click.echo(f"Found {len(issues)} issue(s):\n")
        for issue in issues:
            doc = issue.document_id or "vault"
            click.echo(f"  [{issue.severity.upper()}] {doc}: {issue.message}")

        ctx.exit(1)

    asyncio.run(_run())


# ==============================================================================
# Command: pkb serve
# ==============================================================================

@cli.command("serve")
@click.option(
    "--transport",
    type=click.Choice(["stdio", "sse"], case_sensitive=False),
    default="stdio",
    help="Server transport mode: stdio (FastMCP) or sse (FastAPI dashboard + SSE).",
)
@click.option(
    "--port",
    type=int,
    default=8765,
    help="Port for local web dashboard and SSE server (default: 8765).",
)
@click.pass_context
def serve(ctx: click.Context, transport: str, port: int) -> None:
    """Start FastMCP server (stdio) or local web dashboard + SSE on specified port."""
    vault_path: Path = ctx.obj["vault"]
    mock: bool = ctx.obj.get("mock", False)

    if transport.lower() == "stdio":
        from pkb.mcp_server import create_pkb_mcp_server

        server = create_pkb_mcp_server(
            vault_path=vault_path,
            mock_projections=mock or (os.environ.get("PKB_MOCK_PROJECTIONS") == "1"),
        )
        server.run(transport="stdio")
    else:
        import uvicorn
        from pkb.dashboard import create_dashboard_app

        app = create_dashboard_app(vault_path=vault_path)
        click.echo(f"Starting PKB Dashboard & SSE server at http://127.0.0.1:{port}")
        uvicorn.run(app, host="127.0.0.1", port=port)


# Alias main to cli for pyproject entrypoint compatibility
main = cli

if __name__ == "__main__":
    cli()
