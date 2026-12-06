"""Which files in a vault count as notes."""

from __future__ import annotations

from collections.abc import Iterator
import os
from pathlib import Path

# Agent instruction files: part of the vault, but not knowledge, so never indexed,
# searched, or linted as notes.
SYSTEM_FILES: frozenset[str] = frozenset({"AGENTS.md", "CLAUDE.md"})


def is_note_file(file_name: str) -> bool:
    """True for a visible Markdown file that is not an agent instruction file."""
    return (
        not file_name.startswith(".")
        and file_name.lower().endswith(".md")
        and file_name not in SYSTEM_FILES
    )


def iter_note_files(vault_root: Path | str) -> Iterator[Path]:
    """Yield every note in the vault, skipping hidden folders such as .pkb, .git and .claude."""
    for current_root, dirs, files in os.walk(vault_root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for file_name in sorted(files):
            if is_note_file(file_name):
                yield Path(current_root) / file_name
