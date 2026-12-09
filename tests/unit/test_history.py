"""Tests for the vault's git history: commit per change, outside edits, queries, undo."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from pkb.concepts import CONCEPTS_DIR, ConceptGraph
from pkb.history import History, HistoryError
from pkb.mcp_server import create_pkb_mcp_server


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
    await s.pkb_upsert_concept("Kubernetes", reason="learning k8s", domain="programming-ai",
                               requires=["Docker"], create_missing=True)
    return s


def subjects(vault: Path) -> list[str]:
    return git(vault, "log", "--format=%s").splitlines()


@pytest.mark.asyncio
async def test_each_tool_change_is_one_commit_with_trailers(server, vault: Path):
    await server.pkb_set_level("Docker", 2, "claimed", reason="says so")
    await server.pkb_unlink("Kubernetes", "requires", "Docker", reason="containerd works directly")
    log = subjects(vault)
    assert log[:3] == [
        "pkb: remove edge kubernetes -requires-> docker",
        "pkb: set level docker 0 -> 2 (claimed)",
        "pkb: create concept kubernetes (domain, requires)",
    ]
    body = git(vault, "log", "-1", "--format=%B")
    assert "Reason: containerd works directly" in body
    assert "Pkb-Actor: test-agent" in body and "Pkb-Op: edge.remove" in body
    assert "Pkb-Concept: kubernetes" in body and "Pkb-Concept: docker" in body
    assert "Pkb-Edge: kubernetes requires docker" in body
    assert git(vault, "status", "--porcelain") == ""       # everything the tool wrote is committed


@pytest.mark.asyncio
async def test_outside_edits_get_their_own_commit(server, vault: Path):
    path = vault / CONCEPTS_DIR / "docker.md"
    path.write_text(path.read_text(encoding="utf-8").replace("## In my words\n", "## In my words\nShips apps.\n"),
                    encoding="utf-8")
    await server.pkb_set_level("Docker", 2, "claimed", reason="r")
    log = subjects(vault)
    assert log[0].startswith("pkb: set level docker")
    assert log[1] == "pkb: outside edits to 1 file"
    outside = git(vault, "log", "-1", "--skip=1", "--format=%B")
    assert "Pkb-Op: outside.edit" in outside and "Pkb-Concept: docker" in outside
    assert git(vault, "show", "--stat", "--format=", "HEAD").count("|") == 2   # docker.md + log.md only


@pytest.mark.asyncio
async def test_history_and_edge_history(server, vault: Path):
    await server.pkb_unlink("Kubernetes", "requires", "Docker", reason="containerd works directly")
    await server.pkb_link("Kubernetes", "related", "Docker", reason="still close")
    await server.pkb_set_level("Kubernetes", 3, "claimed", reason="uses it at work")

    h = await server.pkb_history("Kubernetes")
    assert [e["op"] for e in h["history"]] == ["level.set", "edge.add", "edge.remove", "concept.create"]
    assert "-requires [[Docker]]" in h["history"][2]["changes"]
    assert h["history"][2]["actor"] == "test-agent"
    assert h["history"][0]["changes"] == ["level 0 (unassessed) → 3 (use, claimed)"]

    levels = await server.pkb_history("Kubernetes", levels_only=True)
    assert [e["op"] for e in levels["history"]] == ["level.set"]

    # Docker's own file was never edited by the unlink, but the trailer finds it
    d = await server.pkb_history("Docker")
    assert "edge.remove" in [e["op"] for e in d["history"]]

    e = await server.pkb_edge_history("Docker", "Kubernetes")
    assert [(x["change"], x["edge"]) for x in e["events"]] == [
        ("added", "Kubernetes requires Docker"),
        ("removed", "Kubernetes requires Docker"),
        ("added", "Kubernetes related Docker"),
    ]
    assert e["events"][1]["reason"] == "containerd works directly"
    assert e["linked_now"] == ["Kubernetes related Docker"]


@pytest.mark.asyncio
async def test_restore_undoes_one_change(server, vault: Path):
    await server.pkb_unlink("Kubernetes", "requires", "Docker", reason="agent thought so")
    removal = (await server.pkb_edge_history("Kubernetes", "Docker"))["events"][-1]["commit"]
    await server.pkb_set_level("Docker", 2, "claimed", reason="later change elsewhere")

    res = await server.pkb_restore(removal, reason="Docker is a real prerequisite for me")
    assert res["restored"] and subjects(vault)[0] == "pkb: undo remove edge kubernetes -requires-> docker"
    g = ConceptGraph.load(vault)
    assert g.get("Kubernetes").links["requires"] == ["Docker"]
    assert g.get("Docker").level_int == 2                              # the later change is kept
    log = (vault / "00-index" / "log.md").read_text(encoding="utf-8")
    assert "link.remove.requires" in log and "`restore`" in log         # the log only grows

    with pytest.raises(HistoryError, match="not made by pkb"):
        await server.pkb_restore(git(vault, "rev-list", "--max-parents=0", "HEAD").strip(), reason="r")


@pytest.mark.asyncio
async def test_restore_refuses_when_later_changes_overlap(server, vault: Path):
    await server.pkb_set_level("Docker", 2, "claimed", reason="first")
    first = git(vault, "rev-parse", "HEAD").strip()
    await server.pkb_set_level("Docker", 3, "claimed", reason="second")
    head = git(vault, "rev-parse", "HEAD").strip()
    with pytest.raises(HistoryError, match="Later changes"):
        await server.pkb_restore(first, reason="r")
    assert git(vault, "rev-parse", "HEAD").strip() == head and git(vault, "status", "--porcelain") == ""


@pytest.mark.asyncio
async def test_changes_digest(server, vault: Path):
    await server.pkb_set_level("Docker", 3, "claimed", reason="r")
    await server.pkb_unlink("Kubernetes", "requires", "Docker", reason="r")
    await server.pkb_upsert_concept("Kubernetes", reason="not now", status="parked")
    d = await server.pkb_changes(days=1)
    assert set(d["new_concepts"]) == {"Kubernetes", "Docker"}
    assert d["levels_up"] == ["Docker 0 → 3"]
    assert d["links_removed"] == ["Kubernetes requires Docker"]
    assert d["parked"] == ["Kubernetes"]
    assert d["by_actor"]["test-agent"] == 4      # plus the test's own "init" commit, credited to its author


def test_no_history_inside_another_repository(tmp_path: Path):
    outer = tmp_path / "outer"
    (outer / "vault").mkdir(parents=True)
    git(outer, "init", "-q")
    assert History(outer / "vault").enabled is False
    assert History(outer / "vault").commit("x", "y") is None


@pytest.mark.asyncio
async def test_server_start_commits_pending_outside_edits(vault: Path):
    (vault / CONCEPTS_DIR / "git.md").write_text("---\ntitle: Git\n---\n# Git\n", encoding="utf-8")
    create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    assert subjects(vault)[0] == "pkb: outside edits to 1 file"


@pytest.mark.asyncio
async def test_review_commits_name_inferred_concepts(server, vault: Path):
    await server.pkb_set_level("Kubernetes", 2, "verified", reason="r")
    await server.pkb_record_review("Kubernetes", 3, "Deploy two replicas", "A Deployment", "good", "ok")
    body = git(vault, "log", "-1", "--format=%B")
    assert "Pkb-Op: review.probe" in body and "Pkb-Concept: docker" in body   # inferred to level 2
    assert "50-reviews/kubernetes.jsonl" in git(vault, "show", "--stat", "--format=", "HEAD")


@pytest.mark.asyncio
async def test_concept_map_at_a_past_commit(server, vault: Path):
    from pkb.concept_view import concept_map_data, timeline
    await server.pkb_set_level("Docker", 3, "claimed", reason="r")
    await server.pkb_upsert_concept("Helm", reason="r", requires=["Kubernetes"])
    stops = timeline(History(vault))
    assert [s["subject"] for s in stops][-3:] == [
        "pkb: create concept kubernetes (domain, requires)",
        "pkb: set level docker 0 -> 3 (claimed)",
        "pkb: create concept helm (requires)",
    ]
    then = concept_map_data(vault, History(vault), at=stops[-3]["commit"])
    assert {n["title"]: n["level"] for n in then["nodes"]} == {"Kubernetes": 0, "Docker": 0}
    assert then["summary"]["due_today"] is None
    now = concept_map_data(vault, History(vault))
    assert {n["title"]: n["level"] for n in now["nodes"]}["Docker"] == 3 and len(now["nodes"]) == 3
