"""Cleanup proposals for the map and the Chinese collection, and merging duplicates.

`proposals()` only reads. Each proposal names the tool call that would apply it,
so an agent can show the list, let the learner choose, and apply the chosen ones
(one commit each, undoable with pkb_restore). Nothing merges the learner's text:
a merged duplicate keeps its file, marked `merged_into`, for the learner to fold
into the note that stays.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Optional

from pkb.concepts import RELATIONS, Concept, ConceptGraph, as_link, update_frontmatter
from pkb.history import History
from pkb.language import Collection
from pkb.language_reviews import confusions
from pkb.reviews import ReviewStore

STALE_DAYS = 60
SIMILAR_TOKENS = 0.75
_WORD = re.compile(r"[a-z0-9]+")


def _norm_tokens(title: str) -> list[str]:
    words = [w for w in _WORD.findall(title.lower()) if w not in ("the", "a", "an", "of", "in")]
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words]


def _similar(a: Concept, b: Concept) -> Optional[str]:
    names_a = {a.title.lower(), *(x.lower() for x in a.aliases)}
    names_b = {b.title.lower(), *(x.lower() for x in b.aliases)}
    if names_a & names_b:
        return "they share a name or alias"
    ta, tb = _norm_tokens(a.title), _norm_tokens(b.title)
    if ta and ta == tb:
        return "their titles differ only in form"
    sa, sb = set(ta), set(tb)
    if len(sa | sb) >= 2 and len(sa & sb) / len(sa | sb) >= SIMILAR_TOKENS:
        return "their titles are nearly the same"
    return None


def _weight(graph: ConceptGraph, c: Concept) -> tuple[int, int, int]:
    links = sum(len(c.links.get(r, [])) + len(graph.sources(c.id, r)) for r in RELATIONS)
    return (c.level_int, len(c.in_my_words), links)


def _first_seen(hist: History, c: Concept) -> Optional[datetime]:
    if not hist.enabled:
        return None
    # Not --follow: empty stubs are near-identical, so git would "follow" one into another.
    proc = hist._run("log", "--diff-filter=A", "--format=%aI", "--", c.path, check=False)
    dates = proc.stdout.split()
    return datetime.fromisoformat(dates[-1]) if dates else None


def proposals(vault: Path, hist: Optional[History] = None, area: Optional[str] = None,
              now: Optional[datetime] = None) -> list[dict[str, Any]]:
    hist = hist or History(vault, enabled=False)
    now = now or datetime.now(timezone.utc)
    graph = ConceptGraph.load(vault)
    scope = set(graph.concepts)
    if area:
        root = graph.resolve(area)
        if root is None:
            raise LookupError(f"Unknown area '{area}'")
        scope = graph.descendants(root) | {root}
    concepts = [graph.concepts[i] for i in sorted(scope)]
    out: list[dict[str, Any]] = []

    # 1. Duplicates.
    for i, a in enumerate(concepts):
        for b in concepts[i + 1:]:
            why = _similar(a, b)
            if why:
                keep, merge = (a, b) if _weight(graph, a) >= _weight(graph, b) else (b, a)
                out.append({
                    "type": "duplicate", "items": [keep.title, merge.title],
                    "why": f"'{a.title}' and '{b.title}': {why}.",
                    "suggestion": f"Keep '{keep.title}' and merge '{merge.title}' into it (it becomes an alias). "
                                  "The learner then folds any text from the merged note into the kept one.",
                    "apply": {"tool": "pkb_merge_concepts",
                              "args": {"keep": keep.title, "merge": merge.title,
                                       "reason": f"duplicate: {why}"}},
                })

    # 2. Concepts filed under no area, where their neighbours agree on one.
    for c in concepts:
        if c.links.get("area") or graph.sources(c.id, "area") or c.status == "parked":
            continue
        votes: Counter[str] = Counter()
        neighbours = {t for r in ("requires", "related", "contrasts") for _, t in graph.targets(c, r) if t}
        neighbours |= {s for r in ("requires", "related", "contrasts") for s in graph.sources(c.id, r)}
        for n in neighbours:
            for _, t in graph.targets(graph.concepts[n], "area"):
                if t and t != c.id:
                    votes[t] += 1
        if votes:
            best, n = votes.most_common(1)[0]
            title = graph.concepts[best].title
            out.append({
                "type": "unfiled", "items": [c.title, title],
                "why": f"'{c.title}' has no area; {n} of its linked concepts are under '{title}'.",
                "suggestion": f"File '{c.title}' under '{title}'.",
                "apply": {"tool": "pkb_link", "args": {"source": c.title, "relation": "area", "target": title,
                                                       "reason": f"its neighbours are under {title}"}},
            })

    # 3. Stale stubs: never explained, never reviewed, untouched for a long time.
    store = ReviewStore(vault)
    for c in concepts:
        if (c.level_int > 0 or c.in_my_words.strip() or c.mechanism.strip() or c.status == "parked"
                or c.frontmatter.get("goal") or graph.sources(c.id, "area") or store.events(c.id)):
            continue
        seen = _first_seen(hist, c)
        if seen is None or (now - seen).days < STALE_DAYS:
            continue
        out.append({
            "type": "stale", "items": [c.title],
            "why": f"'{c.title}' is an empty stub, added {(now - seen).days} days ago and never reviewed.",
            "suggestion": "Park it (it stays, out of suggestions), or start on it.",
            "apply": {"tool": "pkb_upsert_concept",
                      "args": {"title": c.title, "status": "parked", "reason": "stale stub"}},
        })

    # 4. Prerequisites the learner's record contradicts.
    for c in concepts:
        if c.level_int < 3 or c.level_source != "verified":
            continue
        for _, t in graph.targets(c, "requires"):
            if t and graph.concepts[t].level_int <= 1:
                p = graph.concepts[t]
                out.append({
                    "type": "prerequisite_doubt", "items": [c.title, p.title],
                    "why": f"'{c.title}' is verified at level {c.level_int}, but its prerequisite "
                           f"'{p.title}' is at level {p.level_int}.",
                    "suggestion": f"Either '{p.title}' is better known than recorded (probe it), or "
                                  f"'{c.title}' doesn't really require it (unlink).",
                    "apply": {"tool": "pkb_unlink", "args": {"source": c.title, "relation": "requires",
                                                             "target": p.title, "reason": "not a real prerequisite"}},
                })

    # 5. Chinese items the learner keeps mixing up.
    if area is None:
        col = Collection.load(vault)
        for item, other, times in confusions(vault):
            if times < 2 or item not in col.items or other not in col.items:
                continue
            if other in col.items[item].links("confusable_with"):
                continue
            out.append({
                "type": "confusable", "items": [item, other],
                "why": f"Asked for {item}, answered {other} {times} times.",
                "suggestion": f"Link them as confusable, and ask the learner for one line in My notes on "
                              f"how {item} and {other} differ.",
                "apply": {"tool": "pkb_language_link",
                          "args": {"item": item, "relation": "confusable_with", "target": other,
                                   "reason": f"mixed up {times} times in reviews"}},
            })
    return out


def merge_concepts(vault: Path, keep: str, merge: str) -> dict[str, Any]:
    """Fold `merge` into `keep`: links, aliases, level and reviews. The merged file stays."""
    graph = ConceptGraph.load(vault)
    k, m = graph.get(keep), graph.get(merge)
    if k.id == m.id:
        raise ValueError("Those are the same concept.")
    keep_link = as_link(k.title)

    # Everyone pointing at the merged concept now points at the kept one.
    redirected = []
    for c in graph.concepts.values():
        if c.id in (k.id, m.id):
            continue
        updates = {}
        for rel in RELATIONS:
            raw = c.frontmatter.get(rel)
            values = raw if isinstance(raw, list) else ([raw] if raw else [])
            targets = graph.targets(c, rel)
            if not any(t == m.id for _, t in targets):
                continue
            new, seen = [], set()
            for value, (_, t) in zip(values, targets):
                tid = k.id if t == m.id else t
                if tid in seen:
                    continue
                seen.add(tid)
                new.append(keep_link if t == m.id else value)
            updates[rel] = new
        if updates:
            update_frontmatter(vault / c.path, updates)
            redirected.append(c.title)

    # The kept concept takes the merged one's names and links, and the higher level.
    k_updates: dict[str, Any] = {}
    aliases = list(dict.fromkeys(k.aliases + [m.title] + m.aliases))
    k_updates["aliases"] = [a for a in aliases if a != k.title]
    for rel in RELATIONS:
        mine = [(v, t) for v, t in zip(_list(k.frontmatter.get(rel)), graph.targets(k, rel))]
        theirs = [(v, t) for v, t in zip(_list(m.frontmatter.get(rel)), graph.targets(m, rel))]
        ids = {t[1] for _, t in mine}
        added = [v for v, (_, tid) in theirs if tid not in ids and tid not in (k.id, m.id)]
        if added:
            k_updates[rel] = [v for v, (_, tid) in mine if tid != m.id] + added
    if m.level_int > k.level_int:
        k_updates.update({"level": m.level_int, "level_source": m.level_source})
    update_frontmatter(vault / k.path, k_updates)
    update_frontmatter(vault / m.path, {"merged_into": keep_link, "status": "parked"})

    # Review histories become one, in time order.
    store = ReviewStore(vault)
    moved = 0
    if store.path(m.id).exists():
        events = store.events(k.id) + store.events(m.id)
        events.sort(key=lambda e: e["ts"])
        store.path(k.id).parent.mkdir(parents=True, exist_ok=True)
        store.path(k.id).write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events),
                                    encoding="utf-8", newline="\n")
        moved = len(store.events(m.id))
        store.path(m.id).unlink()
    if k_updates.get("level") is not None:
        from pkb.concepts import sync_level_tags
        sync_level_tags(vault)
    return {"kept": k.title, "merged": m.title, "kept_id": k.id, "merged_id": m.id, "redirected": redirected, "reviews_moved": moved,
            "merged_note": m.path,
            "next": f"Ask the learner to fold anything worth keeping from {m.path} into "
                    f"'{k.title}' in their own words; then they can delete the old file."}


def _list(value: Any) -> list[str]:
    if value is None:
        return []
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def register_tidy_tools(mcp: Any, vault_dir: Path, history: Optional[History] = None) -> dict[str, Any]:
    from pkb.concepts import append_log

    hist = history or History(vault_dir, enabled=False)

    @mcp.tool()
    async def pkb_tidy(area: Optional[str] = None) -> dict[str, Any]:
        """Cleanup proposals for the map and the Chinese collection. Changes nothing.

        Finds likely duplicate concepts, concepts with no area whose neighbours agree on
        one, stale empty stubs, prerequisites the learner's record contradicts, and
        Chinese items the learner keeps mixing up. Each proposal has `apply`: the tool
        call that would carry it out. Show the list, let the learner choose, then apply
        only the chosen ones.

        Args:
            area: Limit to one area and everything under it.
        """
        found = proposals(vault_dir, hist, area)
        return {"proposals": found, "count": len(found),
                "how_to_use": "Show these as a short list. Apply only what the learner accepts; "
                              "each applied change is one commit and can be undone with pkb_restore."}

    @mcp.tool()
    async def pkb_merge_concepts(keep: str, merge: str, reason: str) -> dict[str, Any]:
        """Merge a duplicate concept into another. Ask the learner first.

        Links to `merge` now point to `keep`; `keep` gains its aliases, links, the higher
        level and its review history. The merged note keeps its file, marked merged_into,
        so the learner can fold their text into the kept note themselves.

        Args:
            keep: The concept that stays.
            merge: The duplicate.
            reason: Why they are the same thing.
        """
        hist.begin()
        result = merge_concepts(vault_dir, keep, merge)
        append_log(vault_dir, "concept.merge", f"{as_link(result['merged'])} → {as_link(result['kept'])}", reason)
        hist.commit("concept.merge", f"merge {result['merged']} into {result['kept']}", reason,
                    [result["kept_id"], result["merged_id"]])
        return result

    return {"pkb_tidy": pkb_tidy, "pkb_merge_concepts": pkb_merge_concepts}
