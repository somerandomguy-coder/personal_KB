"""Concept notes: the learning tree.

A concept is one Markdown file in ``30-concepts/``. Its frontmatter is the map
(links, level, status), maintained by agents through pkb tools. Its body is the
learner's own explanation, which tools never modify.

Frontmatter fields:

    title: Docker
    domain: programming-ai
    aliases: [containers]
    area: ["[[Deployment]]"]          # the bigger picture it belongs to
    requires: ["[[Linux processes]]"] # prerequisites
    related: ["[[Kubernetes]]"]
    contrasts: ["[[Virtual machines]]"]
    level: 3                          # 0-5, see LEVELS
    level_source: verified            # claimed | inferred | verified
    status: active                    # active | parked

Link values are Obsidian wikilinks, so Obsidian's graph view shows the tree.
Plain names ("Docker") are accepted too.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any, Optional

import yaml

from pkb.models import LintIssue
from pkb.vault import is_note_file

CONCEPTS_DIR = "30-concepts"

RELATIONS: tuple[str, ...] = ("requires", "area", "related", "contrasts")

LEVELS: dict[int, str] = {
    0: "unknown",
    1: "heard of",
    2: "remember",
    3: "use",
    4: "know why",
    5: "deep",
}
# unassessed: never asked about (a new stub). claimed: the learner said so.
LEVEL_SOURCES: tuple[str, ...] = ("unassessed", "claimed", "inferred", "verified")
STATUSES: tuple[str, ...] = ("active", "parked")

# Body sections a new concept starts with. Only the learner writes in them.
SECTIONS: tuple[tuple[str, str], ...] = (
    ("In my words", "Yours only: what it is and the problem it solves. One sentence is fine at first."),
    ("Mechanism", "Yours: one sentence, no domain words. How it works underneath."),
    ("Where I've used it", "Links to projects, exercises, notes."),
    ("Open questions", ""),
)

_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(\r?\n|\Z)", re.DOTALL)
_LINK_RE = re.compile(r"^\[\[\s*([^\]\|#]+?)(?:#[^\]\|]*)?(?:\|[^\]]*)?\s*\]\]$")
_SECTION_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
LOG_FILE = "00-index/log.md"


# ------------------------------------------------------------------------------
# Small helpers
# ------------------------------------------------------------------------------

def link_target(value: str) -> str:
    """'[[Docker|containers]]' -> 'Docker'; plain names pass through."""
    value = str(value).strip()
    match = _LINK_RE.match(value)
    return match.group(1).strip() if match else value


def as_link(title: str) -> str:
    return f"[[{title}]]"


def slugify(title: str) -> str:
    """File stem for a concept title. Keeps non-ASCII letters (e.g. Japanese)."""
    slug = re.sub(r"[^\w]+", "-", title.strip().lower(), flags=re.UNICODE).strip("-_")
    return slug or "concept"


def _valid_level(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value in LEVELS


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if v is not None and str(v).strip()]
    text = str(value).strip()
    return [text] if text else []


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Return (frontmatter dict, body). The body is returned byte-for-byte."""
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    try:
        loaded = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        raise ValueError(f"Malformed YAML frontmatter: {exc}") from exc
    if loaded is None:
        loaded = {}
    if not isinstance(loaded, dict):
        raise ValueError("YAML frontmatter must be a mapping")
    return loaded, text[match.end():]


def render_frontmatter(data: dict[str, Any], newline: str = "\n") -> str:
    dumped = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False)
    block = f"---\n{dumped}---\n"
    return block.replace("\n", newline) if newline != "\n" else block


def parse_sections(body: str) -> dict[str, str]:
    """Map each '## Heading' to its text, with HTML comments (placeholders) removed."""
    sections: dict[str, str] = {}
    matches = list(_SECTION_RE.finditer(body))
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        text = _COMMENT_RE.sub("", body[match.end():end]).strip()
        sections[match.group(1).strip()] = text
    return sections


# ------------------------------------------------------------------------------
# Model
# ------------------------------------------------------------------------------

@dataclass
class Concept:
    id: str                      # file stem, unique within 30-concepts/
    path: str                    # vault-relative posix path
    title: str
    domain: str
    aliases: list[str]
    links: dict[str, list[str]]  # relation -> raw targets (link syntax stripped)
    level: Any
    level_source: Any
    status: Any
    sections: dict[str, str]
    frontmatter: dict[str, Any] = field(repr=False)

    @property
    def level_int(self) -> int:
        return self.level if _valid_level(self.level) else 0

    @property
    def mechanism(self) -> str:
        return self.sections.get("Mechanism", "")

    @property
    def in_my_words(self) -> str:
        return self.sections.get("In my words", "")

    @property
    def met_today(self) -> bool:
        return str(self.frontmatter.get("met_on") or "") == today()

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "path": self.path,
            "domain": self.domain,
            "level": self.level_int,
            "level_name": LEVELS[self.level_int],
            "level_source": self.level_source,
            "status": self.status,
            **({"origin": "external"} if self.external else {}),
        }

    @property
    def external(self) -> bool:
        """Added from outside material (pkb_scaffold), not something the learner brought."""
        return str(self.frontmatter.get("origin", "")).strip() == "external"


def _level_source(frontmatter: dict[str, Any], level: Any) -> Any:
    """The stored source, except that an untouched level-0 stub from before "unassessed"
    existed (claimed, never updated) reads as unassessed: nobody claimed anything."""
    source = frontmatter.get("level_source", "claimed")
    if source == "claimed" and level in (0, None) and "level_updated" not in frontmatter:
        return "unassessed"
    return source


def parse_concept(text: str, rel_path: str) -> Concept:
    frontmatter, body = split_frontmatter(text)
    stem = Path(rel_path).stem
    level = frontmatter.get("level", 0)
    if isinstance(level, str) and level.strip().isdigit():
        level = int(level.strip())
    return Concept(
        id=stem,
        path=rel_path,
        title=str(frontmatter.get("title") or stem).strip(),
        domain=str(frontmatter.get("domain") or "general").strip(),
        aliases=_as_list(frontmatter.get("aliases")),
        links={rel: [link_target(v) for v in _as_list(frontmatter.get(rel))] for rel in RELATIONS},
        level=level,
        level_source=_level_source(frontmatter, level),
        status=frontmatter.get("status", "active"),
        sections=parse_sections(body),
        frontmatter=frontmatter,
    )


class ConceptGraph:
    """All concepts in a vault, with name resolution and reverse links."""

    def __init__(self, vault_root: Path, concepts: list[Concept], errors: list[LintIssue]):
        self.vault_root = vault_root
        self.concepts: dict[str, Concept] = {c.id: c for c in concepts}
        self.errors = errors
        self._keys: dict[str, set[str]] = {}
        for c in concepts:
            for key in {c.id, c.title, *c.aliases}:
                self._keys.setdefault(key.strip().lower(), set()).add(c.id)
        # (relation, target id) -> ids of concepts linking to it
        self._reverse: dict[tuple[str, str], set[str]] = {}
        for c in concepts:
            for relation in RELATIONS:
                for raw in c.links[relation]:
                    target = self.resolve(raw)
                    if target is not None:
                        self._reverse.setdefault((relation, target), set()).add(c.id)

    @classmethod
    def load(cls, vault_root: Path | str) -> "ConceptGraph":
        root = Path(vault_root).resolve()
        folder = root / CONCEPTS_DIR
        concepts: list[Concept] = []
        errors: list[LintIssue] = []
        if folder.is_dir():
            for path in sorted(folder.rglob("*.md")):
                if not is_note_file(path.name) or any(p.startswith(".") for p in path.relative_to(root).parts):
                    continue
                rel = path.relative_to(root).as_posix()
                try:
                    concept = parse_concept(path.read_text(encoding="utf-8"), rel)
                    # A merged duplicate keeps its file (the learner's text) but leaves the map.
                    if not concept.frontmatter.get("merged_into"):
                        concepts.append(concept)
                except ValueError as exc:
                    errors.append(LintIssue(severity="error", message=str(exc), document_id=rel))
        return cls(root, concepts, errors)

    # -- lookup ---------------------------------------------------------------

    def resolve(self, name: str) -> Optional[str]:
        """Concept id for an id, title, alias, or [[link]]; None if unknown or ambiguous."""
        ids = self._keys.get(link_target(name).lower(), set())
        return next(iter(ids)) if len(ids) == 1 else None

    def get(self, name: str) -> Concept:
        concept_id = self.resolve(name)
        if concept_id is None:
            ids = self._keys.get(link_target(name).lower(), set())
            if len(ids) > 1:
                raise LookupError(f"'{name}' is ambiguous: {sorted(ids)}")
            raise LookupError(f"No concept named '{name}'. Create it with pkb_upsert_concept.")
        return self.concepts[concept_id]

    def targets(self, concept: Concept, relation: str) -> list[tuple[str, Optional[str]]]:
        """[(raw target, resolved id or None)] for one relation."""
        return [(raw, self.resolve(raw)) for raw in concept.links.get(relation, [])]

    def sources(self, concept_id: str, relation: str) -> list[str]:
        """Ids of concepts that point at concept_id through relation."""
        return sorted(self._reverse.get((relation, concept_id), set()))

    def descendants(self, concept_id: str) -> set[str]:
        """Concepts under concept_id through 'area', at any depth."""
        found: set[str] = set()
        stack = [concept_id]
        while stack:
            for child in self.sources(stack.pop(), "area"):
                if child not in found and child != concept_id:
                    found.add(child)
                    stack.append(child)
        return found

    def prerequisites(self, concept_id: str) -> set[str]:
        """Everything concept_id requires, directly or indirectly."""
        found: set[str] = set()
        stack = [concept_id]
        while stack:
            for _, t in self.targets(self.concepts[stack.pop()], "requires"):
                if t is not None and t not in found and t != concept_id:
                    found.add(t)
                    stack.append(t)
        return found

    def dependents(self, concept_id: str) -> set[str]:
        """Everything that requires concept_id, directly or indirectly."""
        found: set[str] = set()
        stack = [concept_id]
        while stack:
            for s in self.sources(stack.pop(), "requires"):
                if s not in found and s != concept_id:
                    found.add(s)
                    stack.append(s)
        return found

    # -- validation -----------------------------------------------------------

    def lint(self) -> list[LintIssue]:
        issues = list(self.errors)
        for c in self.concepts.values():
            def issue(severity: str, message: str) -> None:
                issues.append(LintIssue(severity=severity, message=message, document_id=c.path))

            if not _valid_level(c.level):
                issue("error", f"level must be an integer 0-5, got {c.level!r}")
            if c.level_source not in LEVEL_SOURCES:
                issue("error", f"level_source must be one of {', '.join(LEVEL_SOURCES)}, got {c.level_source!r}")
            if c.status not in STATUSES:
                issue("error", f"status must be one of {', '.join(STATUSES)}, got {c.status!r}")
            for relation in RELATIONS:
                for raw, target in self.targets(c, relation):
                    if target is None:
                        issue("warning", f"{relation}: [[{raw}]] is not a concept (missing or ambiguous)")
                    elif target == c.id:
                        issue("warning", f"{relation}: links to itself")
            if c.level_int >= 4 and not c.mechanism:
                issue("info", "level 4+ but the Mechanism section is empty")
            if _valid_level(c.level) and not has_level_tag(c.frontmatter.get("tags"), c.level_int):
                issue("info", f"tag level/{c.level_int} missing or stale (Obsidian graph colours); run `pkb tags`")

        for key, ids in self._keys.items():
            if len(ids) > 1:
                issues.append(LintIssue(
                    severity="warning",
                    message=f"Name '{key}' is used by several concepts: {sorted(ids)}",
                ))

        for cycle in self._requires_cycles():
            issues.append(LintIssue(
                severity="warning",
                message="Prerequisite cycle: " + " -> ".join(cycle),
                document_id=self.concepts[cycle[0]].path,
            ))
        return issues

    def _requires_cycles(self) -> list[list[str]]:
        cycles: list[list[str]] = []
        state: dict[str, int] = {}  # 1 = on stack, 2 = done

        def visit(node: str, stack: list[str]) -> None:
            state[node] = 1
            stack.append(node)
            for _, target in self.targets(self.concepts[node], "requires"):
                if target is None or target == node:
                    continue
                if state.get(target) == 1:
                    cycles.append(stack[stack.index(target):] + [target])
                elif target not in state:
                    visit(target, stack)
            stack.pop()
            state[node] = 2

        for node in sorted(self.concepts):
            if node not in state:
                visit(node, [])
        return cycles


# ------------------------------------------------------------------------------
# Writing (frontmatter only)
# ------------------------------------------------------------------------------

def update_frontmatter(path: Path, updates: dict[str, Any]) -> None:
    """Set or remove frontmatter keys (value None removes) without touching the body."""
    raw = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    frontmatter, body = split_frontmatter(raw)
    for key, value in updates.items():
        if value is None:
            frontmatter.pop(key, None)
        else:
            frontmatter[key] = value
    path.write_bytes((render_frontmatter(frontmatter, newline) + body).encode("utf-8"))


def new_concept_text(title: str, frontmatter: dict[str, Any]) -> str:
    lines = [render_frontmatter(frontmatter), f"# {title}", ""]
    for heading, hint in SECTIONS:
        lines.append(f"## {heading}")
        if hint:
            lines.append(f"<!-- {hint} -->")
        lines.append("")
    return "\n".join(lines)


LEVEL_TAG_PREFIX = "level/"


def _tag_list(tags: Any) -> list[str]:
    if isinstance(tags, str):
        tags = re.split(r"[,\s]+", tags)
    return [str(t).strip().lstrip("#") for t in (tags or []) if str(t).strip()]


def tags_with_level(tags: Any, level: int) -> list[str]:
    """The note's tags with exactly one level/N tag, so Obsidian's graph can colour by level."""
    kept = [t for t in _tag_list(tags) if not t.startswith(LEVEL_TAG_PREFIX)]
    return kept + [f"{LEVEL_TAG_PREFIX}{level}"]


def has_level_tag(tags: Any, level: int) -> bool:
    return [t for t in _tag_list(tags) if t.startswith(LEVEL_TAG_PREFIX)] == [f"{LEVEL_TAG_PREFIX}{level}"]


def sync_level_tags(vault_root: Path) -> list[str]:
    """Fix the level/N tag on every concept whose tag is missing or stale. Returns their paths."""
    fixed = []
    for c in ConceptGraph.load(vault_root).concepts.values():
        if _valid_level(c.level) and not has_level_tag(c.frontmatter.get("tags"), c.level_int):
            update_frontmatter(vault_root / c.path, {"tags": tags_with_level(c.frontmatter.get("tags"), c.level_int)})
            fixed.append(c.path)
    return fixed


def create_stub(vault_root: Path, title: str, domain: str, extra: Optional[dict[str, Any]] = None) -> str:
    """Create an empty concept note (level 0) and return its vault-relative path."""
    folder = vault_root / CONCEPTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    stem = slugify(title)
    path = folder / f"{stem}.md"
    n = 2
    while path.exists():
        path = folder / f"{stem}-{n}.md"
        n += 1
    frontmatter: dict[str, Any] = {
        "title": title,
        "domain": domain,
        "level": 0,
        "level_source": "unassessed",
        "status": "active",
    }
    frontmatter.update(extra or {})
    frontmatter["tags"] = tags_with_level(frontmatter.get("tags"), frontmatter["level"])
    with open(path, "x", encoding="utf-8", newline="\n") as fh:
        fh.write(new_concept_text(title, frontmatter))
    return path.relative_to(vault_root).as_posix()


def today() -> str:
    """Today's local date, ISO. One place, so tests can move the clock."""
    return datetime.now().date().isoformat()


def write_level(vault_root: Path, concept: "Concept", level: int, source: str, action: str, reason: str) -> None:
    """Set a concept's level and source in its frontmatter and log the change.
    The first time a concept reaches level 1 or more, `met_on` records the day."""
    day = today()
    updates: dict[str, Any] = {
        "level": level,
        "level_source": source,
        "level_updated": day,
        "tags": tags_with_level(concept.frontmatter.get("tags"), level),
    }
    if level >= 1 and not concept.frontmatter.get("met_on"):
        updates["met_on"] = day
    update_frontmatter(vault_root / concept.path, updates)
    append_log(
        vault_root, action,
        f"{as_link(concept.title)} {concept.level_int} ({concept.level_source}) → {level} ({LEVELS[level]}, {source})",
        reason,
    )


def append_log(vault_root: Path, action: str, detail: str, reason: str) -> None:
    """Record an agent change in 00-index/log.md (append-only)."""
    log = vault_root / LOG_FILE
    log.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    line = f"- {stamp} · `{action}` · {detail}"
    if reason.strip():
        line += f" — {reason.strip()}"
    existing = log.read_text(encoding="utf-8") if log.exists() else "# Vault Activity & Audit Log\n"
    if not existing.endswith("\n"):
        existing += "\n"
    log.write_text(existing + line + "\n", encoding="utf-8")
