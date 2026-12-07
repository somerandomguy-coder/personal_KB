"""Command-Line Interface (CLI) Tooling for the AI-Native Personal Knowledge Base.

Provides vault inspection, projection synchronization, disaster recovery rebuilds,
YAML frontmatter & wikilink linting, and FastMCP / dashboard server hosting.
"""

from __future__ import annotations

import asyncio
from importlib import resources
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Optional

import click

from pkb.config import PKBConfig
from pkb.migration import MigrationEngine
from pkb.projections.registry import build_projections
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

    is_mock = mock or (os.environ.get("PKB_MOCK_PROJECTIONS") == "1")
    projections = build_projections(config, projections_dir, mock=is_mock)
    for proj in projections.values():
        await proj.init()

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
# Command: pkb init
# ==============================================================================

from pkb.upgrade import VAULT_GITIGNORE  # noqa: E402  (shared with `pkb upgrade`)


@cli.command("init")
@click.argument("path", type=click.Path(file_okay=False, path_type=Path))
@click.option("--no-git", is_flag=True, default=False, help="Do not create a git repository.")
def init(path: Path, no_git: bool) -> None:
    """Create a new learning vault at PATH, as its own git repository.

    The vault gets the folder layout, the agent contract (AGENTS.md / CLAUDE.md),
    the skills, and an .mcp.json that starts `pkb serve`.
    """
    target = path.resolve()
    if target.exists() and any(target.iterdir()):
        raise click.ClickException(f"{target} already exists and is not empty.")

    template = resources.files("pkb") / "vault_template"
    with resources.as_file(template) as template_dir:
        shutil.copytree(
            template_dir,
            target,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".pkb", "__pycache__"),
        )
    (target / ".gitignore").write_text(VAULT_GITIGNORE, encoding="utf-8")
    click.echo(f"Created vault at {target}")

    if not no_git:
        git = shutil.which("git")
        if git is None:
            click.echo("git not found: skipped creating the repository.", err=True)
        else:
            subprocess.run([git, "init", "-q"], cwd=target, check=True)
            if _git_commit_all(target, "Initialize learning vault from pkb template"):
                click.echo("Initialized git repository with the first commit.")

    click.echo("\nNext steps:")
    click.echo("  1. Make sure `pkb` is on your PATH, e.g. `uv tool install --editable <pkb repo>`")
    click.echo(f"  2. cd {target}")
    click.echo("  3. claude   (approve the 'pkb' MCP server when asked)")


def _git_commit_all(repo: Path, message: str) -> bool:
    """Stage everything in repo and commit. Returns True on success."""
    git = shutil.which("git")
    if git is None:
        click.echo("git not found: changes were not committed.", err=True)
        return False
    subprocess.run([git, "add", "-A"], cwd=repo, check=True)
    commit = subprocess.run(
        [git, "commit", "-q", "-m", message], cwd=repo, capture_output=True, text=True
    )
    if commit.returncode != 0:
        click.echo(
            "git commit failed (is git user.name/user.email set?): "
            f"{(commit.stderr or commit.stdout).strip()}",
            err=True,
        )
        return False
    return True


def _require_vault(vault_path: Path) -> None:
    """Refuse folders that are not vaults, so a wrong path never gets indexed or rewritten."""
    if not any((vault_path / marker).exists() for marker in ("AGENTS.md", ".pkb")):
        raise click.ClickException(
            f"{vault_path} is not a pkb vault (no AGENTS.md or .pkb/). "
            "Create one with `pkb init <path>` or pass --vault."
        )


# ==============================================================================
# Command: pkb upgrade
# ==============================================================================

@cli.command("upgrade")
@click.option("--commit", "do_commit", is_flag=True, default=False,
              help="Commit the result in the vault's git repository.")
@click.pass_context
def upgrade(ctx: click.Context, do_commit: bool) -> None:
    """Update a vault's agent files from the current template and migrate old layouts.

    Refreshes AGENTS.md, CLAUDE.md, .mcp.json, .claude/ and the 00-index guides.
    Moves notes from the old 30-permanent-zettelkasten/<domain>/ folders into the
    flat 30-concepts/ folder (writing the domain into frontmatter first). Your
    notes' text, pretests, sources and 00-index/log.md are not modified.
    """
    from pkb.upgrade import upgrade_vault

    vault_path: Path = ctx.obj["vault"]
    _require_vault(vault_path)
    report = upgrade_vault(vault_path)

    if not report.changed:
        click.echo("Vault is already up to date.")
        return
    for rel in report.updated:
        click.echo(f"updated  {rel}")
    for rel in report.created_dirs:
        click.echo(f"created  {rel}/")
    for old, new in report.moved:
        click.echo(f"moved    {old} -> {new}")
    for rel in report.left_behind:
        click.echo(f"left     {rel} (not a note; move it yourself)", err=True)
    if report.tagged:
        click.echo(f"tagged   {len(report.tagged)} concept(s) with level/N for Obsidian's graph")

    if do_commit:
        if _git_commit_all(vault_path, "Upgrade vault to the current pkb template"):
            click.echo("Committed.")
    else:
        click.echo("Review with `git diff`, then commit.")


# ==============================================================================
# Command: pkb tags
# ==============================================================================

@cli.command("tags")
@click.pass_context
def tags(ctx: click.Context) -> None:
    """Give every concept a level/N tag matching its level (for Obsidian's graph colours).

    Tools keep the tag in step; run this after editing levels by hand.
    """
    from pkb.concepts import sync_level_tags

    vault_path: Path = ctx.obj["vault"]
    _require_vault(vault_path)
    fixed = sync_level_tags(vault_path)
    for rel in fixed:
        click.echo(f"tagged   {rel}")
    click.echo(f"{len(fixed)} concept(s) updated." if fixed else "All level tags are up to date.")


# ==============================================================================
# Command: pkb import-roadmap
# ==============================================================================

@cli.command("import-roadmap")
@click.argument("source")
@click.option("--domain", default="programming-ai", show_default=True,
              help="Domain for the new concepts.")
@click.option("--area", "area_title", default=None,
              help="Area concept to put the roadmap under (default: the roadmap's title).")
@click.option("--commit", "do_commit", is_flag=True, default=False,
              help="Commit the result in the vault's git repository.")
@click.pass_context
def import_roadmap_cmd(ctx: click.Context, source: str, domain: str, area_title: str | None,
                       do_commit: bool) -> None:
    """Add a roadmap.sh roadmap to your concept map as empty stubs, for personal use.

    SOURCE is a roadmap name (docker, backend, ...) fetched from roadmap.sh, or a
    saved roadmap .json file. Only topic names and how they nest are imported, never
    text, and the roadmap's order is not turned into prerequisites. roadmap.sh's
    licence allows personal use only: keep the result in your private vault.
    """
    from pkb.migration import ALLOWED_DOMAINS
    from pkb.roadmap_import import import_roadmap, load, parse

    vault_path: Path = ctx.obj["vault"]
    _require_vault(vault_path)
    if domain not in ALLOWED_DOMAINS:
        raise click.ClickException(f"--domain must be one of {sorted(ALLOWED_DOMAINS)}")
    try:
        roadmap = parse(load(source))
        report = import_roadmap(vault_path, roadmap, domain=domain, area_title=area_title)
    except (OSError, ValueError, PermissionError) as exc:
        raise click.ClickException(str(exc)) from exc

    subtopics = sum(len(s) for _, s in roadmap.topics) + len(roadmap.loose)
    click.echo(f"{roadmap.title}: {len(roadmap.topics)} topics, {subtopics} subtopics "
               f"-> {len(report.created)} new concepts, {len(report.linked)} existing ones linked "
               f"under [[{report.area}]].")
    click.echo("Next: ask your agent to run placement on this area, and to add `requires` links "
               "where one topic truly depends on another.")
    if do_commit and _git_commit_all(vault_path, f"Import roadmap.sh {roadmap.slug} map (personal use)"):
        click.echo("Committed.")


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
    default=8787,
    help="Port for the local web dashboard (default: 8787; AnkiConnect uses 8765).",
)
@click.pass_context
def serve(ctx: click.Context, transport: str, port: int) -> None:
    """Start FastMCP server (stdio) or local web dashboard + SSE on specified port."""
    vault_path: Path = ctx.obj["vault"]
    mock: bool = ctx.obj.get("mock", False)

    # Resolving to the wrong folder (e.g. a home directory) would index every
    # Markdown file under it, so only serve folders that are recognisably vaults.
    _require_vault(vault_path)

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
