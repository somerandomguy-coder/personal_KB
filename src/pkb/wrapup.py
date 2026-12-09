"""What the learner did between two dates: for a weekly look back, or a report to a mentor.

Built from records that carry dates: the vault's git history (concepts, levels, links,
explanations written, sentences captured), the review files (every probe and its
grade), and the collection (items added). `render_markdown` turns it into a page a
person can read; `pkb wrapup` prints either form for scripts and scheduled tasks.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta
from pathlib import Path
import re
from typing import Any, Optional

from pkb.concepts import CONCEPTS_DIR, ConceptGraph
from pkb.history import History, changes_between
from pkb.language import Collection
from pkb.language_reviews import LanguageReviewStore
from pkb.reviews import ReviewStore, _parse_ts

PRETESTS_DIR = "20-scratchpad-pretests"
EXCERPT = 280


def parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"Dates are YYYY-MM-DD, got '{value}'") from exc


def period(since: Optional[str] = None, until: Optional[str] = None, days: int = 7) -> tuple[date, date]:
    """Inclusive local dates. Default: the last `days` days, ending today."""
    end = parse_day(until) if until else date.today()
    start = parse_day(since) if since else end - timedelta(days=days - 1)
    if start > end:
        raise ValueError("since is after until")
    return start, end


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    tz = datetime.now().astimezone().tzinfo
    return (datetime.combine(start, time.min, tz), datetime.combine(end + timedelta(days=1), time.min, tz))


def _in(ts: str, lo: datetime, hi: datetime) -> bool:
    t = _parse_ts(ts)
    return lo <= t < hi


def _excerpt(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= EXCERPT else text[: EXCERPT - 1].rstrip() + "…"


def wrapup(vault: Path, start: date, end: date, hist: Optional[History] = None) -> dict[str, Any]:
    hist = hist or History(vault)
    lo, hi = _bounds(start, end)
    graph = ConceptGraph.load(vault)
    report: dict[str, Any] = {"from": start.isoformat(), "to": end.isoformat()}

    # -- the tree (git) ------------------------------------------------------------
    digest = changes_between(hist, lo, hi) if hist.enabled else {}
    titles = {c.title: c for c in graph.concepts.values()}
    explained = []
    for title in digest.get("explanations_edited", []):
        c = titles.get(title)
        if c is not None and c.in_my_words.strip():
            explained.append({"concept": title, "in_my_words": _excerpt(c.in_my_words),
                              "mechanism": _excerpt(c.mechanism)})
    new_titles = digest.get("new_concepts", [])
    report["concepts"] = {
        "new": [t for t in new_titles if not (t in titles and titles[t].external)],
        "extra_material": [t for t in new_titles if t in titles and titles[t].external],
        "levels_up": digest.get("levels_up", []),
        "levels_down": digest.get("levels_down", []),
        "explained": explained,
        "links_added": digest.get("links_added", []),
        "parked": digest.get("parked", []),
    }
    report["history_available"] = hist.enabled

    # Open questions on concepts touched in the period.
    touched = set(digest.get("new_concepts", [])) | {e["concept"] for e in explained}
    report["open_questions"] = [
        {"concept": t, "questions": _excerpt(titles[t].sections.get("Open questions", ""))}
        for t in sorted(touched) if t in titles and titles[t].sections.get("Open questions", "").strip()
    ]

    # Pretests started (the learner's predictions before being taught).
    pretests = []
    folder = vault / PRETESTS_DIR
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        m = re.match(r"(\d{4}-\d{2}-\d{2})-", path.name)
        if m and start <= date.fromisoformat(m.group(1)) <= end:
            pretests.append(path.stem[11:].replace("-", " "))
    report["pretests"] = pretests

    # -- reviews (event files) --------------------------------------------------------
    store = ReviewStore(vault)
    grades: Counter[str] = Counter()
    minutes = 0.0
    missed, bridges, reviewed = [], [], set()
    for cid in store.concept_ids():
        name = graph.concepts[cid].title if cid in graph.concepts else cid
        for p in store.probes(cid):
            if not _in(p["ts"], lo, hi):
                continue
            grades[p.get("grade", "?")] += 1
            minutes += float(p.get("minutes") or 0)
            reviewed.add(name)
            if p.get("grade") == "again":
                missed.append({"concept": name, "probe": p.get("probe", ""), "answer": _excerpt(p.get("answer", ""))})
        for e in store.events(cid):
            if e["kind"] == "bridge" and _in(e["ts"], lo, hi):
                minutes += float(e.get("minutes") or 0)
                other = graph.concepts[e["with"]].title if e.get("with") in graph.concepts else e.get("with")
                bridges.append({"between": [name, other], "answer": _excerpt(e.get("answer", "")),
                                "grade": e.get("grade")})
    report["reviews"] = {"probes": sum(grades.values()), "minutes": round(minutes, 1),
                         "grades": dict(grades), "concepts": sorted(reviewed), "missed": missed,
                         "bridges": bridges}

    # -- Chinese ------------------------------------------------------------------------
    col = Collection.load(vault)
    collected = [i.summary() for i in col.items.values()
                 if str(i.frontmatter.get("added", "")) and start <= parse_day(str(i.frontmatter["added"])) <= end]
    lstore = LanguageReviewStore(vault)
    lgrades: Counter[str] = Counter()
    lminutes = 0.0
    confusions = []
    for name in lstore.item_ids():
        for e in lstore.events(name):
            if e["kind"] == "probe" and _in(e["ts"], lo, hi):
                lgrades[e.get("grade", "?")] += 1
                lminutes += float(e.get("minutes") or 0)
                if e.get("confused_with"):
                    confusions.append(f"{name} ↔ {e['confused_with']}")
    sentences = []
    if hist.enabled:
        for c in reversed(hist.log(f"--since={lo.isoformat()}", f"--until={hi.isoformat()}")):
            if c.op == "language.capture":
                source = c.subject.removeprefix("pkb: capture sentence into ").strip()
                sentences.append({"sentence": c.reason, "source": source})
    report["chinese"] = {
        "sentences_captured": sentences,
        "items_collected": collected,
        "known_now": sorted(i.text for i in col.items.values() if i.status == "known"),
        "reviews": {"probes": sum(lgrades.values()), "minutes": round(lminutes, 1), "grades": dict(lgrades)},
        "confusions": sorted(set(confusions)),
    }
    report["total_review_minutes"] = round(minutes + lminutes, 1)
    return report


def render_markdown(r: dict[str, Any], vault_name: str = "") -> str:
    """The report as a page for a person (the learner, or their mentor)."""
    out = [f"# Learning wrap-up: {r['from']} to {r['to']}", ""]
    if vault_name:
        out += [f"_Vault: {vault_name}_", ""]
    c, rv, zh = r["concepts"], r["reviews"], r["chinese"]

    def section(title: str, lines: list[str]) -> None:
        if lines:
            out.extend([f"## {title}", "", *lines, ""])

    summary = []
    if c["new"]:
        summary.append(f"- {len(c['new'])} new concepts")
    if c["explained"]:
        summary.append(f"- {len(c['explained'])} concepts explained in my own words")
    if c["levels_up"]:
        summary.append(f"- {len(c['levels_up'])} levels up")
    if rv["probes"] or zh["reviews"]["probes"]:
        summary.append(f"- {rv['probes'] + zh['reviews']['probes']} review questions, "
                       f"{r['total_review_minutes']:g} minutes")
    if zh["sentences_captured"] or zh["items_collected"]:
        summary.append(f"- Chinese: {len(zh['sentences_captured'])} sentences captured, "
                       f"{len(zh['items_collected'])} items collected")
    section("Summary", summary or ["- Nothing recorded in this period."])

    section("What I explained", [
        f"- **{e['concept']}**: {e['in_my_words']}" + (f"\n  - Mechanism: {e['mechanism']}" if e["mechanism"] else "")
        for e in c["explained"]])
    section("New concepts", [f"- {t}" for t in c["new"]])
    section("Added as outside material (not learned yet)", [f"- {t}" for t in c.get("extra_material", [])])
    section("Level changes", [f"- ↑ {x}" for x in c["levels_up"]] + [f"- ↓ {x}" for x in c["levels_down"]])
    section("Predictions made before learning", [f"- {p}" for p in r["pretests"]])
    if rv["probes"]:
        g = ", ".join(f"{k} {v}" for k, v in sorted(rv["grades"].items()))
        lines = [f"- {rv['probes']} questions on {len(rv['concepts'])} concepts ({g})"]
        lines += [f"- Missed: {m['concept']}" for m in rv["missed"]]
        lines += [f"- Bridge {b['between'][0]} ↔ {b['between'][1]}: {b['answer']}" for b in rv["bridges"]]
        section("Reviews", lines)
    zh_lines = [f"- 「{s['sentence']}」 ({s['source']})" for s in zh["sentences_captured"]]
    if zh["items_collected"]:
        zh_lines.append("- Collected: " + ", ".join(
            f"{i['text']} ({i['pinyin']})" if i.get("pinyin") else i["text"] for i in zh["items_collected"]))
    if zh["confusions"]:
        zh_lines.append("- Mixed up: " + ", ".join(zh["confusions"]))
    section("Chinese", zh_lines)
    section("Open questions", [f"- **{q['concept']}**: {q['questions']}" for q in r["open_questions"]])
    if not r.get("history_available", True):
        out += ["_The vault has no git history, so concept changes are not included._", ""]
    return "\n".join(out).rstrip() + "\n"


def register_wrapup_tools(mcp: Any, vault_dir: Path, history: Optional[History] = None) -> dict[str, Any]:
    hist = history or History(vault_dir)

    @mcp.tool()
    async def pkb_wrapup(since: Optional[str] = None, until: Optional[str] = None, days: int = 7,
                         format: str = "markdown") -> Any:
        """What the learner did between two dates: concepts explained in their own words,
        new concepts, level changes, pretests, reviews (with misses and bridges), Chinese
        sentences and items, and open questions.

        Use it for a weekly look back or a report to a mentor. Summarise from it; quote the
        learner's own words as theirs, and don't add claims it doesn't support.

        Args:
            since: First day, YYYY-MM-DD (inclusive). Default: `days` days before `until`.
            until: Last day, YYYY-MM-DD (inclusive). Default: today.
            days: Length of the period when `since` is not given.
            format: 'markdown' (a page to read or send) or 'json'.
        """
        start, end = period(since, until, max(1, days))
        report = wrapup(vault_dir, start, end, hist)
        return render_markdown(report, vault_dir.name) if format == "markdown" else report

    return {"pkb_wrapup": pkb_wrapup}
