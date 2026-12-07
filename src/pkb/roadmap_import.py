"""Import a roadmap.sh roadmap into a private vault as concept stubs.

roadmap.sh's licence allows personal use but forbids republishing or redistributing
its content. So this importer only writes into the learner's own vault, refuses to
write into the pkb code repository, and nothing it produces belongs in this repo.

Only the map is imported: topic and subtopic names and how they nest. No text. Each
stub links back to the roadmap. Topics become parts of the roadmap's area; subtopics
become parts of their topic. The roadmap's suggested order is not imported as
prerequisites: a reading order is not a dependency, and the learner's path stays theirs.

Format (roadmap.sh API, https://roadmap.sh/api/v1-official-roadmap/<slug>): a React
Flow document with `nodes` ({id, type, data.label}) and `edges` ({source, target,
sourceHandle, data.edgeStyle}). Topic -> subtopic edges are dashed.
"""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from pkb.concepts import ConceptGraph, append_log, as_link, create_stub, update_frontmatter

API_URL = "https://roadmap.sh/api/v1-official-roadmap/{slug}"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

# Labels that mean nothing outside their roadmap get the roadmap's name added.
GENERIC_LABELS = frozenset({
    "introduction", "basics", "fundamentals", "overview", "getting started", "advanced topics",
    "best practices", "tools", "resources", "next steps", "learn the basics", "more", "others",
})


@dataclass
class Roadmap:
    slug: str
    title: str
    topics: list[tuple[str, list[str]]]  # (topic label, subtopic labels)
    loose: list[str] = field(default_factory=list)  # subtopics with no topic

    @property
    def url(self) -> str:
        return f"https://roadmap.sh/{self.slug}"


@dataclass
class ImportReport:
    area: str
    created: list[str] = field(default_factory=list)
    linked: list[str] = field(default_factory=list)


def fetch(slug: str, timeout: float = 30.0) -> dict[str, Any]:
    if not SLUG_RE.match(slug):
        raise ValueError(f"'{slug}' is not a roadmap name (e.g. docker, backend)")
    request = urllib.request.Request(API_URL.format(slug=slug), headers={"User-Agent": "pkb-roadmap-import"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (fixed https host)
        return json.loads(response.read().decode("utf-8"))


def load(source: str) -> dict[str, Any]:
    """A roadmap document from a local .json file, or fetched by roadmap name."""
    path = Path(source)
    if path.suffix == ".json" or path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return fetch(source)


def _label(node: dict[str, Any]) -> str:
    return " ".join(str((node.get("data") or {}).get("label") or "").split())


def _is_dashed(edge: dict[str, Any]) -> bool:
    data = edge.get("data") or {}
    if data.get("edgeStyle"):
        return data["edgeStyle"] == "dashed"
    dash = str((edge.get("style") or {}).get("strokeDasharray") or "0").strip()
    return dash not in ("", "0")


def parse(doc: dict[str, Any]) -> Roadmap:
    slug = str(doc.get("slug") or "").strip()
    title_field = doc.get("title")
    title = (title_field.get("card") or title_field.get("page")) if isinstance(title_field, dict) else title_field
    title = str(title or slug).strip()
    if not slug or not title:
        raise ValueError("Not a roadmap document: missing slug or title")

    nodes = {n["id"]: n for n in doc.get("nodes") or [] if isinstance(n, dict) and "id" in n}
    topics = [n for n in nodes.values() if n.get("type") == "topic" and _label(n)]
    subtopics = {n["id"] for n in nodes.values() if n.get("type") == "subtopic" and _label(n)}

    parts: dict[str, list[str]] = {t["id"]: [] for t in topics}
    placed: set[str] = set()
    for e in doc.get("edges") or []:
        src, dst = e.get("source"), e.get("target")
        # A subtopic hangs off its topic with a dashed edge (either direction in practice).
        for parent, child in ((src, dst), (dst, src)):
            if parent in parts and child in subtopics and child not in placed and _is_dashed(e):
                parts[parent].append(child)
                placed.add(child)

    def pos(n: dict[str, Any]) -> tuple[float, float]:
        p = n.get("position") or {}
        return (float(p.get("y") or 0), float(p.get("x") or 0))

    ordered = sorted(topics, key=pos)
    return Roadmap(
        slug=slug,
        title=title,
        topics=[(_label(t), [_label(nodes[c]) for c in sorted(parts[t["id"]], key=lambda c: pos(nodes[c]))])
                for t in ordered],
        loose=[_label(nodes[s]) for s in sorted(subtopics - placed, key=lambda s: pos(nodes[s]))],
    )


def refuse_code_repo(vault: Path) -> None:
    """roadmap.sh content may never land in the pkb code repository."""
    for folder in (vault.resolve(), *vault.resolve().parents):
        pyproject = folder / "pyproject.toml"
        if pyproject.exists() and re.search(r'^name\s*=\s*"pkb"', pyproject.read_text(encoding="utf-8"), re.M):
            raise PermissionError(
                f"{vault} is inside the pkb code repository. roadmap.sh content is for personal use "
                "only and must not be committed there; import into your private vault."
            )


def import_roadmap(vault: Path, roadmap: Roadmap, domain: str = "programming-ai",
                   area_title: Optional[str] = None) -> ImportReport:
    refuse_code_repo(vault)
    area = (area_title or roadmap.title).strip()
    report = ImportReport(area=area)
    source = {"source": roadmap.url}

    def qualified(label: str) -> str:
        return f"{label} ({roadmap.title})" if label.lower() in GENERIC_LABELS else label

    def ensure(title: str, parent: Optional[str]) -> None:
        graph = ConceptGraph.load(vault)
        cid = graph.resolve(title)
        if cid is None:
            extra = {"area": [as_link(parent)], **source} if parent else dict(source)
            create_stub(vault, title, domain, extra)
            report.created.append(title)
            return
        if parent is None:
            return
        c = graph.concepts[cid]
        parent_id = graph.resolve(parent)
        if any(t == parent_id for _, t in graph.targets(c, "area")) or parent_id == cid:
            return
        update_frontmatter(vault / c.path, {"area": [as_link(r) for r in c.links["area"]] + [as_link(parent)]})
        report.linked.append(c.title)

    ensure(area, None)
    for topic, subs in roadmap.topics:
        topic_title = qualified(topic)
        ensure(topic_title, area)
        for sub in subs:
            ensure(qualified(sub), topic_title)
    for sub in roadmap.loose:
        ensure(qualified(sub), area)

    append_log(
        vault, "import.roadmap",
        f"{as_link(area)} from {roadmap.url}: {len(report.created)} created, {len(report.linked)} linked",
        "personal use; roadmap.sh content stays in this private vault",
    )
    return report
