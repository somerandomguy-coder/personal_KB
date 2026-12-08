"""Bring an existing vault up to date with the packaged template."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
import json
from pathlib import Path

from pkb.concepts import CONCEPTS_DIR, split_frontmatter, sync_level_tags, update_frontmatter
from pkb.parser import VaultParser

# Files the template owns: refreshed on upgrade. The learner's notes, pretests,
# sources and 00-index/log.md are never overwritten.
TEMPLATE_OWNED: tuple[str, ...] = (
    "AGENTS.md",
    "CLAUDE.md",
    ".mcp.json",
    ".claude/",
    "00-index/00-start-here.md",
    "00-index/index.md",
)

# Copied only when missing: the learner may customise them (Obsidian graph colours by level).
SEED_IF_MISSING: tuple[str, ...] = (".obsidian/graph.json",)

GRAPH_JSON = ".obsidian/graph.json"
# Graph filters pkb shipped before; a vault still using one gets the current default.
OLD_GRAPH_SEARCHES = ("path:30-concepts",)
KIND_TAG_QUERY = "tag:#kind/"

# The vault's .gitignore must contain these: the rebuildable index, and Obsidian's
# per-session UI state (it changes constantly and would flood the history).
GITIGNORE_LINES: tuple[str, ...] = (".pkb/", ".obsidian/workspace*.json", ".obsidian/cache")
VAULT_GITIGNORE = (
    "# pkb's search index and ledger: rebuildable from the notes\n.pkb/\n"
    "# Obsidian's window layout and cache: change on every click\n.obsidian/workspace*.json\n.obsidian/cache\n"
)

# Before December 2026, notes lived in domain subfolders here.
LEGACY_NOTES_DIR = "30-permanent-zettelkasten"


@dataclass
class UpgradeReport:
    updated: list[str] = field(default_factory=list)
    created_dirs: list[str] = field(default_factory=list)
    moved: list[tuple[str, str]] = field(default_factory=list)
    left_behind: list[str] = field(default_factory=list)
    tagged: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.updated or self.created_dirs or self.moved or self.tagged)


def _is_template_owned(rel: str) -> bool:
    return any(rel == owned or (owned.endswith("/") and rel.startswith(owned)) for owned in TEMPLATE_OWNED)


def upgrade_vault(vault: Path) -> UpgradeReport:
    vault = vault.resolve()
    report = UpgradeReport()
    template = resources.files("pkb") / "vault_template"

    with resources.as_file(template) as template_dir:
        for src in sorted(p for p in template_dir.rglob("*") if p.is_file()):
            rel = src.relative_to(template_dir).as_posix()
            if "__pycache__" in rel or rel.startswith(".pkb/"):
                continue
            dest = vault / rel
            if src.name == ".gitkeep":
                if not dest.parent.exists():
                    dest.parent.mkdir(parents=True)
                    dest.write_bytes(b"")
                    report.created_dirs.append(dest.parent.relative_to(vault).as_posix())
                continue
            if rel in SEED_IF_MISSING:
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(src.read_bytes())
                    report.updated.append(rel)
                elif rel == GRAPH_JSON and _merge_graph_settings(dest, src):
                    report.updated.append(rel)
                continue
            if not _is_template_owned(rel):
                continue
            new = src.read_bytes()
            if not dest.exists() or dest.read_bytes() != new:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(new)
                report.updated.append(rel)

    _migrate_legacy_notes(vault, report)
    if _ensure_gitignore(vault):
        report.updated.append(".gitignore")
    report.tagged = sync_level_tags(vault)
    return report


def _merge_graph_settings(dest: Path, template: Path) -> bool:
    """Add the language colour groups once, and update a filter the learner never changed.

    Colour groups the learner removed are not added back: the `kind/` groups are added
    only when the file has none of them.
    """
    try:
        mine = json.loads(dest.read_text(encoding="utf-8"))
        ours = json.loads(template.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(mine, dict):
        return False
    changed = False
    groups = mine.get("colorGroups", [])
    queries = [str(g.get("query", "")) for g in groups if isinstance(g, dict)]
    if not any(q.startswith(KIND_TAG_QUERY) for q in queries):
        new = [g for g in ours.get("colorGroups", []) if str(g.get("query", "")).startswith(KIND_TAG_QUERY)]
        if new:
            mine["colorGroups"] = groups + new
            changed = True
    if mine.get("search", "") in OLD_GRAPH_SEARCHES and mine.get("search") != ours.get("search"):
        mine["search"] = ours.get("search", "")
        changed = True
    if changed:
        dest.write_text(json.dumps(mine, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return changed


def _ensure_gitignore(vault: Path) -> bool:
    path = vault / ".gitignore"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    missing = [line for line in GITIGNORE_LINES if line not in text.splitlines()]
    if not missing:
        return False
    if text and not text.endswith("\n"):
        text += "\n"
    path.write_text(text + "\n".join(missing) + "\n", encoding="utf-8")
    return True


def _migrate_legacy_notes(vault: Path, report: UpgradeReport) -> None:
    """Move notes from 30-permanent-zettelkasten/<domain>/ into the flat 30-concepts/."""
    legacy = vault / LEGACY_NOTES_DIR
    if not legacy.is_dir():
        return
    target_dir = vault / CONCEPTS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    for note in sorted(legacy.rglob("*.md")):
        old_rel = note.relative_to(vault).as_posix()
        dest = target_dir / note.name
        n = 2
        while dest.exists():
            dest = target_dir / f"{note.stem}-{n}{note.suffix}"
            n += 1
        # The domain used to be inferred from the subfolder: write it down first.
        try:
            frontmatter, _ = split_frontmatter(note.read_text(encoding="utf-8"))
        except ValueError:
            frontmatter = {"domain": "invalid"}  # malformed YAML: leave the file as is
        if not frontmatter.get("domain"):
            inferred = VaultParser._infer_domain(old_rel)
            if inferred != "general":
                update_frontmatter(note, {"domain": inferred})
        note.rename(dest)
        report.moved.append((old_rel, dest.relative_to(vault).as_posix()))

    for keep in legacy.rglob(".gitkeep"):
        keep.unlink()
    for folder in sorted((p for p in legacy.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if not any(folder.iterdir()):
            folder.rmdir()
    if not any(legacy.iterdir()):
        legacy.rmdir()
    else:
        report.left_behind = sorted(p.relative_to(vault).as_posix() for p in legacy.rglob("*") if p.is_file())
