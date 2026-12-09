"""Tests for writing the learner's words, outside scaffolding, and level 1 ("met")."""

from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from pkb import concepts
from pkb.concepts import CONCEPTS_DIR, ConceptGraph
from pkb.mcp_server import create_pkb_mcp_server
from pkb.notes_tools import EXTERNAL_SECTION, set_section
from pkb.reviews import ReviewStore, build_session, level_outcome
from pkb.wrapup import period, wrapup


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo,
                          capture_output=True, text=True, encoding="utf-8", check=True).stdout


@pytest.fixture
def vault(tmp_path: Path, monkeypatch) -> Path:
    v = tmp_path / "vault"
    (v / CONCEPTS_DIR).mkdir(parents=True)
    (v / "00-index").mkdir()
    (v / "AGENTS.md").write_text("# contract\n", encoding="utf-8")
    (v / ".gitignore").write_text(".pkb/\n", encoding="utf-8")
    git(v, "init", "-q")
    git(v, "add", "-A")
    git(v, "commit", "-q", "-m", "init")
    monkeypatch.setenv("PKB_ACTOR", "test-agent")
    return v


@pytest.fixture
async def server(vault: Path):
    s = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    await s.pkb_map_area("Deployment strategies", [{"title": "Rolling update"}, {"title": "Blue-green deployment"}],
                         reason="t", domain="programming-ai")
    return s


def body(vault: Path, stem: str) -> str:
    return (vault / CONCEPTS_DIR / f"{stem}.md").read_text(encoding="utf-8")


def test_set_section_keeps_the_rest():
    text = "---\ntitle: X\n---\n# X\n## In my words\n<!-- hint -->\n\n## Mechanism\nmine\n"
    out = set_section(text, "In my words", "Replaces pods a few at a time.")
    assert "## In my words\nReplaces pods a few at a time.\n\n## Mechanism\nmine\n" in out
    assert "<!--" not in out
    out = set_section(out, "In my words", "Second thought.", "append")
    assert "Replaces pods a few at a time.\n\nSecond thought." in out
    out = set_section(out, "From outside", "extra")
    assert out.rstrip().endswith("## From outside\nextra")


@pytest.mark.asyncio
async def test_write_my_words(server, vault: Path):
    with pytest.raises(ValueError, match="approve"):
        await server.pkb_write_my_words("Rolling update", "In my words", "x", learner_confirmed=False)
    with pytest.raises(ValueError, match="section"):
        await server.pkb_write_my_words("Rolling update", "Tutor notes", "x", learner_confirmed=True)

    r = await server.pkb_write_my_words("Rolling update", "In my words",
                                        "Swap old pods for new ones a few at a time, so the app stays up.",
                                        learner_confirmed=True)
    assert r["level"] == 1 and r["level_changed_to"] == 1
    assert r["still_empty"] == ["Mechanism", "Where I've used it", "Open questions"]
    c = ConceptGraph.load(vault).get("Rolling update")
    assert c.in_my_words.startswith("Swap old pods") and c.frontmatter["met_on"] == concepts.today()
    log = git(vault, "log", "-1", "--format=%B")
    assert "Pkb-Op: note.learner_words" in log and "Pkb-Author: learner" in log

    r = await server.pkb_write_my_words("Rolling update", "Mechanism", "A counter of how many may be down.",
                                        learner_confirmed=True)
    assert r["level_changed_to"] is None and r["level"] == 1
    assert "Swap old pods" in body(vault, "rolling-update")


@pytest.mark.asyncio
async def test_scaffold_marks_outside_material(server, vault: Path):
    r = await server.pkb_scaffold("Rolling update", [
        {"title": "Canary release", "summary": "Send a small share of traffic to the new version first."},
        {"title": "Recreate strategy", "summary": "Stop all old pods, then start new ones; brief downtime.",
         "source": "https://kubernetes.io/docs/concepts/workloads/controllers/deployment/"},
        {"title": "Blue-green deployment", "summary": "Two full environments; switch traffic at once."},
    ], relation="sibling", reason="there are more than two strategies")
    assert r["created"] == ["Canary release", "Recreate strategy"] and r["extended"] == ["Blue-green deployment"]
    cov = r["coverage"][0]
    assert cov["area"] == "Deployment strategies" and len(cov["not_met_yet"]) == 4

    graph = ConceptGraph.load(vault)
    canary = graph.get("Canary release")
    assert canary.external and canary.level_int == 0 and "origin/external" in canary.frontmatter["tags"]
    assert canary.in_my_words == ""  # their section stays theirs
    assert "Send a small share" in canary.sections[EXTERNAL_SECTION]
    assert "agent's general knowledge" in canary.sections[EXTERNAL_SECTION]
    assert "kubernetes.io" in graph.get("Recreate strategy").sections[EXTERNAL_SECTION]
    bg = graph.get("Blue-green deployment")
    assert not bg.external and "Two full environments" in bg.sections[EXTERNAL_SECTION]
    assert [graph.concepts[t].title for _, t in graph.targets(canary, "area")] == ["Deployment strategies"]
    assert "Pkb-Origin: external" in git(vault, "log", "-1", "--format=%B")

    got = await server.pkb_get_concept("Rolling update")
    others = {o["title"]: o for o in got["same_area"][0]["others"]}
    assert others["Canary release"]["origin"] == "external" and "origin" not in others["Blue-green deployment"]
    assert got["empty_sections"][0] == "In my words"

    # Writing their own words keeps the outside section apart.
    await server.pkb_write_my_words("Canary release", "In my words", "Try it on a few users first.",
                                    learner_confirmed=True)
    canary = ConceptGraph.load(vault).get("Canary release")
    assert canary.in_my_words == "Try it on a few users first."
    assert "Send a small share" in canary.sections[EXTERNAL_SECTION]

    rep = wrapup(vault, *period(days=1))
    assert "Canary release" in rep["concepts"]["extra_material"] and "Canary release" not in rep["concepts"]["new"]

    with pytest.raises(ValueError, match="no area"):
        await server.pkb_scaffold("Deployment strategies", [{"title": "A", "summary": "b"}], "sibling", "r")


def test_level_one_is_met():
    # Recall right after learning stays at level 1; a miss on an unknown concept means it's now met.
    assert level_outcome(0, "claimed", 2, "good", None, fresh=True)[:2] == (1, "verified")
    assert level_outcome(1, "inferred", 3, "easy", None, fresh=True)[:2] == (1, "verified")
    assert level_outcome(0, "claimed", 2, "again", None, fresh=True)[:2] == (1, "inferred")
    assert level_outcome(0, "claimed", 2, "again", None)[:2] == (1, "inferred")
    # Known from before, or met on an earlier day: the probed level counts.
    assert level_outcome(0, "claimed", 2, "good", None)[:2] == (2, "verified")
    assert level_outcome(1, "inferred", 2, "good", None)[:2] == (2, "verified")


@pytest.mark.asyncio
async def test_learn_then_test_reaches_two_only_on_a_later_day(server, vault: Path, monkeypatch):
    r = await server.pkb_record_review("Rolling update", 2, "What is it?", "Pods replaced gradually", "good", "ok")
    assert (r["new_level"], r["new_source"]) == (1, "verified") and "another day" in r["level_change"]
    r = await server.pkb_record_review("Blue-green deployment", 2, "What is it?", "Two envs", "good", "ok",
                                       knew_before=True)
    assert r["new_level"] == 2

    graph = ConceptGraph.load(vault)
    assert graph.get("Rolling update").met_today
    s = build_session(graph, ReviewStore(vault), minutes=30)
    assert not any(it["concept"] == "Rolling update" and it["kind"] == "level_up" for it in s["queue"])

    # Tomorrow: written about but never probed concepts come up for a first recall.
    await server.pkb_write_my_words("Deployment strategies", "In my words", "Ways to ship a new version.",
                                    learner_confirmed=True)
    monkeypatch.setattr(concepts, "today", lambda: "2999-01-01")
    graph = ConceptGraph.load(vault)
    s = build_session(graph, ReviewStore(vault), minutes=30)
    first = [it for it in s["queue"] if it["kind"] == "first_recall"]
    assert [it["concept"] for it in first] == ["Deployment strategies"] and first[0]["probe_level"] == 2
    r = await server.pkb_record_review("Deployment strategies", 2, "What are they?", "Ways to ship", "good", "ok")
    assert r["new_level"] == 2
