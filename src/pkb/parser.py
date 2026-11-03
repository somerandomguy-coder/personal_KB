from __future__ import annotations

import hashlib
from pathlib import Path
import re
from typing import Any, Optional
import yaml

from pkb.models import FrontmatterModel, ParsedDocument


class VaultParser:
    """Parser for Obsidian-compatible Markdown notes with YAML frontmatter and AST extraction."""

    FRONTMATTER_REGEX = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)
    WIKILINK_REGEX = re.compile(r"\[\[\s*([^\]\|\#]+?)(?:\#[^\]\|]+)?(?:\|[^\]]+)?\s*\]\]")
    CRITIQUE_HEADER = "## Socratic Critique & Missing Links"

    @classmethod
    def extract_wikilinks(cls, text: str) -> list[str]:
        """Extract unique target note titles from [[wikilinks]], preserving appearance order."""
        matches = cls.WIKILINK_REGEX.findall(text)
        targets: list[str] = []
        for match in matches:
            cleaned = match.strip()
            if cleaned and cleaned not in targets:
                targets.append(cleaned)
        return targets

    @classmethod
    def _infer_domain(cls, doc_id: str, default: str = "general") -> str:
        """Infer domain category based on note file path."""
        lower_id = doc_id.lower()
        if "programming-ai" in lower_id:
            return "programming-ai"
        elif "psychology-philosophy" in lower_id:
            return "psychology-philosophy"
        elif "languages" in lower_id:
            return "languages"
        elif "raw-sources" in lower_id:
            return "raw-sources"
        return default

    @classmethod
    def _infer_title(cls, body: str, doc_id: str) -> str:
        """Infer title from the first Markdown level-1 heading or file stem."""
        heading_match = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
        if heading_match:
            return heading_match.group(1).strip()
        stem = Path(doc_id).stem
        return stem if stem else "Untitled"

    @classmethod
    def _normalize_list(cls, val: Any) -> list[str]:
        """Normalize frontmatter string or list into list[str]."""
        if isinstance(val, list):
            return [str(item).strip() for item in val if item is not None and str(item).strip()]
        if isinstance(val, str):
            val = val.strip()
            if not val:
                return []
            if "," in val:
                return [part.strip() for part in val.split(",") if part.strip()]
            return [val]
        return []

    @classmethod
    def parse_text(
        cls,
        content: str,
        doc_id: str = "untitled.md",
        mtime: float = 0.0,
    ) -> ParsedDocument:
        """Parse raw markdown text into a ParsedDocument."""
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

        fm_dict: dict[str, Any] = {}
        body = content

        fm_match = cls.FRONTMATTER_REGEX.match(content)
        if fm_match:
            raw_fm = fm_match.group(1)
            body = content[fm_match.end():]
            try:
                loaded = yaml.safe_load(raw_fm)
                if isinstance(loaded, dict):
                    fm_dict = loaded
            except yaml.YAMLError:
                fm_dict = {}

        # Resolve title
        title = ""
        if fm_dict.get("title"):
            title = str(fm_dict["title"]).strip()
        if not title:
            title = cls._infer_title(body, doc_id)

        # Resolve domain
        domain = ""
        if fm_dict.get("domain"):
            domain = str(fm_dict["domain"]).strip()
        if not domain:
            domain = cls._infer_domain(doc_id, default="general")

        # Normalize tags & aliases
        tags = cls._normalize_list(fm_dict.get("tags"))
        aliases = cls._normalize_list(fm_dict.get("aliases"))
        created_at = fm_dict.get("created_at")
        if created_at is not None:
            try:
                created_at = float(created_at)
            except (ValueError, TypeError):
                created_at = None

        frontmatter = FrontmatterModel(
            title=title,
            domain=domain,
            tags=tags,
            aliases=aliases,
            created_at=created_at,
        )

        wikilinks = cls.extract_wikilinks(body)

        return ParsedDocument(
            id=doc_id,
            title=title,
            domain=domain,
            frontmatter=frontmatter,
            content=body,
            wikilinks=wikilinks,
            content_hash=content_hash,
            mtime=mtime,
        )

    @classmethod
    def parse_file(
        cls,
        path: Path | str,
        vault_root: Optional[Path | str] = None,
    ) -> ParsedDocument:
        """Parse a markdown file from disk into a ParsedDocument."""
        path_obj = Path(path)
        if vault_root is not None:
            root_obj = Path(vault_root)
            try:
                doc_id = path_obj.resolve().relative_to(root_obj.resolve()).as_posix()
            except ValueError:
                try:
                    doc_id = path_obj.relative_to(root_obj).as_posix()
                except ValueError:
                    doc_id = path_obj.name
        else:
            doc_id = path_obj.name

        content = path_obj.read_text(encoding="utf-8")
        try:
            mtime = path_obj.stat().st_mtime
        except OSError:
            mtime = 0.0

        return cls.parse_text(content, doc_id=doc_id, mtime=mtime)

    @classmethod
    def append_critique(cls, original: str, critique: str) -> str:
        """Safely append a Socratic critique block to note text without modifying user content."""
        critique_clean = critique.strip()
        if not critique_clean:
            return original

        header = cls.CRITIQUE_HEADER
        if header in original:
            header_idx = original.find(header)
            next_heading_idx = original.find("\n## ", header_idx + len(header))
            critique_block = f"\n\n{critique_clean}\n"
            if next_heading_idx != -1:
                return (
                    original[:next_heading_idx].rstrip()
                    + critique_block
                    + original[next_heading_idx:].lstrip("\r\n")
                )
            else:
                return original.rstrip() + critique_block
        else:
            critique_block = f"\n\n{header}\n\n{critique_clean}\n"
            return original.rstrip() + critique_block

    @classmethod
    def serialize(cls, doc: ParsedDocument) -> str:
        """Serialize a ParsedDocument into canonical Obsidian-compatible Markdown with YAML frontmatter."""
        fm_data = doc.frontmatter.model_dump(exclude_none=True)
        yaml_str = yaml.safe_dump(
            fm_data,
            sort_keys=False,
            allow_unicode=True,
            default_flow_style=False,
        )
        body = doc.content
        if body and not body.startswith("\n"):
            return f"---\n{yaml_str}---\n{body}"
        return f"---\n{yaml_str}---\n{body.lstrip(chr(10)) if body else ''}"
