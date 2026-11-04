"""Migration & Disaster Recovery Rebuild Engine for the AI-Native Personal Knowledge Base."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional
import yaml

from pkb.models import LintIssue, ParsedDocument
from pkb.parser import VaultParser
from pkb.projections.base import IProjectionEngine
from pkb.sync_ledger import SyncLedger

ALLOWED_DOMAINS: set[str] = {
    "programming-ai",
    "psychology-philosophy",
    "languages",
    "general",
}

SYSTEM_FILES: set[str] = {
    "AGENTS.md",
    "CLAUDE.md",
}


class MigrationEngine:
    """Coordinates vault synchronization, projection rebuilding, and vault schema linting."""

    def __init__(
        self,
        vault_root: Path | str,
        ledger: SyncLedger,
        projections: dict[str, IProjectionEngine],
    ) -> None:
        self.vault_root = Path(vault_root).resolve()
        self.ledger = ledger
        self.projections = projections

    def _collect_vault_files(self) -> list[Path]:
        """Scan vault_root recursively for markdown notes, ignoring hidden folders and .pkb."""
        if not self.vault_root.exists():
            return []

        files: list[Path] = []
        for current_root, dirs, filenames in os.walk(self.vault_root):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != ".pkb"]
            for f in filenames:
                if not f.startswith(".") and f.lower().endswith(".md"):
                    files.append(Path(current_root) / f)
        files.sort()
        return files

    async def sync_all(self) -> dict[str, int]:
        """Perform an incremental scan-and-diff across the vault and sync all projections."""
        added, modified, deleted = self.ledger.scan_and_diff(self.vault_root)
        proj_names = list(self.projections.keys())

        for doc in added:
            for proj in self.projections.values():
                await proj.index_document(doc)
            self.ledger.record_sync(doc, projection_names=proj_names, status="synced")

        for doc in modified:
            for proj in self.projections.values():
                await proj.index_document(doc)
            self.ledger.record_sync(doc, projection_names=proj_names, status="synced")

        for doc_id in deleted:
            for proj in self.projections.values():
                await proj.delete_document(doc_id)
            self.ledger.record_delete(doc_id)

        return {
            "added": len(added),
            "modified": len(modified),
            "deleted": len(deleted),
        }

    async def rebuild_projection(self, projection_name: str) -> int:
        """Clear specified projection(s) and re-index all canonical Markdown notes from scratch.

        Args:
            projection_name: The name of the projection to rebuild, or "all" to rebuild all.

        Returns:
            The number of documents re-indexed.
        """
        if projection_name != "all" and projection_name not in self.projections:
            raise ValueError(
                f"Unknown projection: '{projection_name}'. Available: {list(self.projections.keys())}"
            )

        if projection_name == "all":
            targets = list(self.projections.items())
        else:
            targets = [(projection_name, self.projections[projection_name])]

        # 1. Clear projections & ledger projection status
        for name, proj in targets:
            await proj.clear()
            self.ledger.clear_projection_status(name)

        # 2. Re-parse and index every document from vault_root
        files = self._collect_vault_files()
        target_names = [name for name, _ in targets]
        seen_doc_ids: set[str] = set()

        for file_path in files:
            doc = VaultParser.parse_file(file_path, vault_root=self.vault_root)
            seen_doc_ids.add(doc.id)
            for _, proj in targets:
                await proj.index_document(doc)
            self.ledger.record_sync(doc, projection_names=target_names, status="synced")

        # Clean up stale ledger records if rebuilding all
        if projection_name == "all":
            tracked = self.ledger.get_all_documents()
            for item in tracked:
                if item["id"] not in seen_doc_ids:
                    self.ledger.record_delete(item["id"])

        return len(files)

    async def full_rebuild(self) -> int:
        """Rebuild all registered projections from canonical Markdown."""
        return await self.rebuild_projection("all")

    def validate_vault(self) -> list[LintIssue]:
        """Validate YAML frontmatter schemas and check for broken wikilinks across the vault.

        Returns:
            A list of LintIssue findings.
        """
        files = self._collect_vault_files()
        if not files:
            return []

        issues: list[LintIssue] = []
        valid_targets: set[str] = set()
        valid_targets_lower: set[str] = set()

        file_data: list[tuple[Path, str, str, Optional[dict[str, Any]]]] = []

        # Phase 1: parse frontmatter and populate valid link targets
        for file_path in files:
            try:
                doc_id = file_path.resolve().relative_to(self.vault_root).as_posix()
            except ValueError:
                doc_id = file_path.relative_to(self.vault_root).as_posix()

            content = file_path.read_text(encoding="utf-8")

            # Register file-level targets
            stem = file_path.stem
            valid_targets.add(doc_id)
            valid_targets.add(stem)
            valid_targets.add(file_path.name)
            if doc_id.lower().endswith(".md"):
                valid_targets.add(doc_id[:-3])

            fm_dict: Optional[dict[str, Any]] = None
            fm_match = VaultParser.FRONTMATTER_REGEX.match(content)
            if fm_match:
                raw_fm = fm_match.group(1)
                try:
                    loaded = yaml.safe_load(raw_fm)
                    if isinstance(loaded, dict):
                        fm_dict = loaded
                        title = loaded.get("title")
                        if title and str(title).strip():
                            valid_targets.add(str(title).strip())
                        aliases = loaded.get("aliases")
                        if aliases:
                            if isinstance(aliases, list):
                                for alias in aliases:
                                    if alias and str(alias).strip():
                                        valid_targets.add(str(alias).strip())
                            elif isinstance(aliases, str) and aliases.strip():
                                valid_targets.add(aliases.strip())
                except Exception:
                    pass

            file_data.append((file_path, doc_id, content, fm_dict))

        for t in valid_targets:
            valid_targets_lower.add(t.lower())

        # Phase 2: validate frontmatter schema and wikilinks
        for file_path, doc_id, content, fm_dict in file_data:
            if file_path.name in SYSTEM_FILES:
                # System instructions/contracts are exempt from note frontmatter requirements
                continue

            fm_match = VaultParser.FRONTMATTER_REGEX.match(content)
            if not fm_match:
                issues.append(
                    LintIssue(
                        severity="error",
                        message="Missing YAML frontmatter block",
                        document_id=doc_id,
                    )
                )
                issues.append(
                    LintIssue(
                        severity="error",
                        message="Missing required frontmatter field: 'title'",
                        document_id=doc_id,
                    )
                )
                issues.append(
                    LintIssue(
                        severity="error",
                        message="Missing required frontmatter field: 'domain'",
                        document_id=doc_id,
                    )
                )
            else:
                raw_fm = fm_match.group(1)
                try:
                    loaded = yaml.safe_load(raw_fm)
                except Exception as e:
                    issues.append(
                        LintIssue(
                            severity="error",
                            message=f"Malformed YAML frontmatter: {e}",
                            document_id=doc_id,
                        )
                    )
                    loaded = None

                if loaded is not None:
                    if not isinstance(loaded, dict):
                        issues.append(
                            LintIssue(
                                severity="error",
                                message="YAML frontmatter must be a dictionary/mapping",
                                document_id=doc_id,
                            )
                        )
                    else:
                        title = loaded.get("title")
                        if title is None or not str(title).strip():
                            issues.append(
                                LintIssue(
                                    severity="error",
                                    message="Missing required frontmatter field: 'title'",
                                    document_id=doc_id,
                                )
                            )

                        domain = loaded.get("domain")
                        if domain is None or not str(domain).strip():
                            issues.append(
                                LintIssue(
                                    severity="error",
                                    message="Missing required frontmatter field: 'domain'",
                                    document_id=doc_id,
                                )
                            )
                        else:
                            dom_str = str(domain).strip()
                            if dom_str not in ALLOWED_DOMAINS:
                                issues.append(
                                    LintIssue(
                                        severity="error",
                                        message=(
                                            f"Invalid domain '{dom_str}'. Allowed domains: "
                                            f"{', '.join(sorted(ALLOWED_DOMAINS))}"
                                        ),
                                        document_id=doc_id,
                                    )
                                )

            # Validate wikilinks
            wikilinks = VaultParser.extract_wikilinks(content)
            for link in wikilinks:
                target = link.strip()
                if target not in valid_targets and target.lower() not in valid_targets_lower:
                    issues.append(
                        LintIssue(
                            severity="warning",
                            message=f"Broken wikilink [[{target}]]",
                            document_id=doc_id,
                        )
                    )

        return issues
