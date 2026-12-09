"""Writing into concept notes on the learner's behalf, and scaffolding from outside.

Two tools, two kinds of text, never mixed:

- pkb_write_my_words: the learner's own words, said in chat, written into their
  sections (In my words, Mechanism, ...). The agent guides with questions and types
  for them; it never supplies the content. Recorded with `Pkb-Author: learner`.
- pkb_scaffold: material from outside (the agent's knowledge or a source), so the
  learner can see what else exists. It goes into stubs marked `origin: external` and
  a section titled "From outside (not my words)", never into the learner's sections.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
import re
from typing import Any, Optional

from pkb.concepts import (
    SECTIONS,
    ConceptGraph,
    append_log,
    as_link,
    create_stub,
    update_frontmatter,
    write_level,
)
from pkb.history import History

LEARNER_SECTIONS = tuple(h for h, _ in SECTIONS)
EXTERNAL_SECTION = "From outside (not my words)"
EXTERNAL_TAG = "origin/external"
SCAFFOLD_RELATIONS = ("area", "sibling", "related", "contrasts", "prerequisite")
MAX_SCAFFOLD = 12

_HEADING_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def set_section(text: str, heading: str, content: str, mode: str = "replace",
                before: Optional[str] = None) -> str:
    """Return text with the `## heading` section set to content (or content appended).
    The placeholder comment goes; other sections are untouched. A missing section is
    added before `## before` if given and present, else at the end."""
    nl = "\r\n" if "\r\n" in text else "\n"
    content = content.strip().replace("\r\n", "\n").replace("\n", nl)
    matches = list(_HEADING_RE.finditer(text))
    for i, m in enumerate(matches):
        if m.group(1).strip() != heading:
            continue
        start, end = m.end(), (matches[i + 1].start() if i + 1 < len(matches) else len(text))
        old = _COMMENT_RE.sub("", text[start:end]).strip()
        new = f"{old}{nl}{nl}{content}" if mode == "append" and old else content
        return text[:start] + f"{nl}{new}{nl}{nl}" + text[end:].lstrip("\r\n")
    block = f"## {heading}{nl}{content}{nl}{nl}"
    if before:
        for m in matches:
            if m.group(1).strip() == before:
                return text[:m.start()] + block + text[m.start():]
    return text.rstrip() + f"{nl}{nl}" + block


def empty_sections(c: Any) -> list[str]:
    return [h for h in LEARNER_SECTIONS if not c.sections.get(h, "").strip()]


def coverage(graph: ConceptGraph, area_id: str) -> dict[str, Any]:
    """What the learner has met under an area, and what is there from outside only."""
    parts = [graph.concepts[i] for i in graph.sources(area_id, "area")]
    met = sorted(c.title for c in parts if c.level_int >= 1)
    not_yet = sorted(c.title for c in parts if c.level_int < 1)
    return {"area": graph.concepts[area_id].title, "met": met, "not_met_yet": not_yet,
            "summary": f"You've met {len(met)} of {len(parts)} under {graph.concepts[area_id].title}."}


def register_note_tools(mcp: Any, vault_dir: Path, history: Optional[History] = None) -> dict[str, Any]:
    hist = history or History(vault_dir, enabled=False)

    @mcp.tool()
    async def pkb_write_my_words(concept: str, section: str, text: str, learner_confirmed: bool,
                                 reason: str = "", mode: str = "replace") -> dict[str, Any]:
        """Write the learner's own words, said in chat, into one of their sections of a
        concept note, so they don't have to open the note themselves.

        Only their words: guide with questions, let them answer, keep their phrasing
        (fix typos only), read it back, and call this once they say yes. Never write your
        own explanation here. Use pkb_scaffold for outside material.

        A concept at level 0 becomes level 1 ("met"): they've now explained it once.

        Args:
            concept: Concept title, alias, or [[link]].
            section: In my words, Mechanism, Where I've used it, or Open questions.
            text: Their words.
            learner_confirmed: True once the learner has approved the read-back.
            reason: Optional context, e.g. "after a review on rolling updates".
            mode: replace (default) or append (keep what's there, add below).
        """
        if section not in LEARNER_SECTIONS:
            raise ValueError(f"section must be one of {list(LEARNER_SECTIONS)}")
        if mode not in ("replace", "append"):
            raise ValueError("mode must be replace or append")
        if not learner_confirmed:
            raise ValueError("Read the text back to the learner and write it only after they approve it.")
        if not text.strip():
            raise ValueError("text is empty")
        hist.begin()
        graph = ConceptGraph.load(vault_dir)
        c = graph.get(concept)
        path = vault_dir / c.path
        before = c.sections.get(section, "")
        path.write_text(set_section(path.read_text(encoding="utf-8"), section, text, mode,
                                    before=EXTERNAL_SECTION), encoding="utf-8")
        leveled = None
        if c.level_int == 0:
            write_level(vault_dir, c, 1, "inferred", "level.met",
                        f"explained it in their own words ({section})")
            leveled = 1
        append_log(vault_dir, "note.learner_words", f"{as_link(c.title)} · {section} ({mode})",
                   reason or "the learner's words, from chat")
        hist.commit("note.learner_words", f"{c.title}: {section} in the learner's words",
                    reason or "the learner's words, from chat", [c.id], extra=[("Pkb-Author", "learner")])
        c = ConceptGraph.load(vault_dir).get(c.id)
        return {"concept": c.title, "section": section, "mode": mode, "replaced": bool(before) and mode == "replace",
                "previous": before or None, "now": c.sections.get(section, ""),
                "level": c.level_int, "level_changed_to": leveled,
                "still_empty": empty_sections(c)}

    @mcp.tool()
    async def pkb_scaffold(anchor: str, items: list[dict[str, Any]], relation: str, reason: str,
                           source: str = "") -> dict[str, Any]:
        """Add outside material around what the learner knows, clearly marked as not
        theirs: e.g. they learned rolling and blue-green updates, so add canary,
        recreate and shadow as the other strategies that exist.

        Each item becomes a concept stub (level 0) tagged origin/external, with a short
        summary under "From outside (not my words)". Existing concepts just get that
        section (or an addition to it) and the link. The learner's sections stay empty
        for them to fill. Ask before adding more than a handful; don't teach them here.

        Args:
            anchor: The concept the items attach to.
            items: [{"title": ..., "summary": one or two plain sentences, "source": optional URL or book}].
            relation: area (items belong to anchor), sibling (items share anchor's area),
                related, contrasts, or prerequisite (anchor requires the item).
            reason: Why the learner should know these exist.
            source: Where the material comes from when the same for all items; default
                "agent's general knowledge".
        """
        if relation not in SCAFFOLD_RELATIONS:
            raise ValueError(f"relation must be one of {list(SCAFFOLD_RELATIONS)}")
        if not items or len(items) > MAX_SCAFFOLD:
            raise ValueError(f"give 1 to {MAX_SCAFFOLD} items")
        if not reason.strip():
            raise ValueError("reason is required")
        hist.begin()
        graph = ConceptGraph.load(vault_dir)
        a = graph.get(anchor)
        if relation == "sibling":
            areas = [graph.concepts[t].title for _, t in graph.targets(a, "area") if t]
            if not areas:
                raise ValueError(f"{a.title} has no area, so it has no siblings yet. "
                                 "Give it an area first, or scaffold with relation='area' on that area.")
        created, extended, touched = [], [], [a.id]
        for it in items:
            title = str(it.get("title", "")).strip().strip("[]").strip()
            summary = str(it.get("summary", "")).strip()
            if not title or not summary:
                raise ValueError("each item needs a title and a summary")
            src = str(it.get("source") or source or "agent's general knowledge").strip()
            block = f"{summary}\n\n_Source: {src}. Added {date.today().isoformat()} as extra material, not yet learned._"
            cid = graph.resolve(title)
            if cid is None:
                rel = create_stub(vault_dir, title, a.domain, {"origin": "external", "tags": [EXTERNAL_TAG]})
                cid = Path(rel).stem
                created.append(title)
            else:
                extended.append(graph.concepts[cid].title)
            if cid == a.id:
                raise ValueError(f"{title} is the anchor itself")
            path = vault_dir / ConceptGraph.load(vault_dir).concepts[cid].path
            path.write_text(set_section(path.read_text(encoding="utf-8"), EXTERNAL_SECTION, block, "append"),
                            encoding="utf-8")
            graph = ConceptGraph.load(vault_dir)
            c = graph.concepts[cid]
            if relation == "prerequisite":
                src_c, rel, tgt_titles = a, "requires", [c.title]
            elif relation == "sibling":
                src_c, rel, tgt_titles = c, "area", areas
            else:
                src_c, rel, tgt_titles = c, relation, [a.title]
            current = [as_link(r) for r in src_c.links[rel]]
            have = {graph.resolve(r) for r in src_c.links[rel]}
            add = [as_link(t) for t in tgt_titles if graph.resolve(t) not in have]
            if add:
                update_frontmatter(vault_dir / src_c.path, {rel: current + add})
                graph = ConceptGraph.load(vault_dir)
            touched.append(cid)
        append_log(vault_dir, "scaffold", f"{as_link(a.title)} ({relation}): {', '.join(created + extended)}", reason)
        hist.commit("concept.scaffold", f"scaffold around {a.title}: {', '.join(created + extended)}", reason,
                    list(dict.fromkeys(touched)), extra=[("Pkb-Origin", "external")])
        graph = ConceptGraph.load(vault_dir)
        area_ids = ([a.id] if relation == "area" else
                    [graph.resolve(t) for t in areas] if relation == "sibling" else [])
        return {"anchor": a.title, "relation": relation, "created": created, "extended": extended,
                "coverage": [coverage(graph, i) for i in area_ids if i],
                "note": "Tell the learner these are outside material (tagged origin/external), "
                        "not something they've learned."}

    return {"pkb_write_my_words": pkb_write_my_words, "pkb_scaffold": pkb_scaffold}
