"""Tests for foundations: mapping them, saying when they're missing, misconceptions, unassessed stubs."""

from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from pkb.concepts import CONCEPTS_DIR, ConceptGraph, split_frontmatter
from pkb.mcp_server import create_pkb_mcp_server
from pkb.onboarding import calibration
from pkb.reviews import ReviewStore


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
def server(vault: Path):
    return create_pkb_mcp_server(vault_path=vault, mock_projections=True)


K8S = [{"title": "Pod"}, {"title": "Service", "requires": ["Pod"]}, {"title": "Deployment", "requires": ["Pod"]}]


@pytest.mark.asyncio
async def test_no_foundations_is_said_out_loud(server, vault: Path):
    r = await server.pkb_map_area("Kubernetes", K8S, reason="t", domain="programming-ai")
    assert r["foundations"] == [] and "requires nothing outside itself" in r["foundations_warning"]

    gaps = await server.pkb_find_gaps("Kubernetes")
    assert gaps["gaps"] == []
    assert gaps["foundations"]["mapped"] is False and "can't be checked" in gaps["foundations"]["warning"]
    assert "only because" in gaps["message"]
    everything = await server.pkb_find_gaps()
    assert everything["areas_without_foundations"] == ["Kubernetes"]


@pytest.mark.asyncio
async def test_mapped_foundations_are_checked(server, vault: Path):
    r = await server.pkb_map_area("Kubernetes", K8S, reason="t", domain="programming-ai",
                                  foundations=["Docker", "Linux networking", "YAML"])
    assert "foundations_warning" not in r
    assert r["foundations"] == ["Docker", "Linux networking", "YAML"]
    graph = ConceptGraph.load(vault)
    k8s = graph.get("Kubernetes")
    assert [graph.concepts[t].title for _, t in graph.targets(k8s, "requires")] == ["Docker", "Linux networking", "YAML"]
    assert not list(graph.targets(graph.get("Docker"), "area"))  # foundations stay outside the area

    # Mapping again with more foundations keeps the old ones.
    await server.pkb_map_area("Kubernetes", [], reason="t", foundations=["Containers"])
    graph = ConceptGraph.load(vault)
    assert len(list(graph.targets(graph.get("Kubernetes"), "requires"))) == 4

    await server.pkb_set_level("Kubernetes", 2, "claimed", reason="says so")
    gaps = await server.pkb_find_gaps("Kubernetes")
    unchecked = {g["prerequisite"] for g in gaps["gaps"] if g["kind"] == "unchecked_foundation"}
    assert unchecked == {"Docker", "Linux networking", "YAML", "Containers"}
    assert gaps["foundations"]["mapped"] and "warning" not in gaps


@pytest.mark.asyncio
async def test_misconception_on_a_partial_answer_checks_the_foundation(server, vault: Path):
    await server.pkb_map_area("Kubernetes", K8S, reason="t", domain="programming-ai")
    await server.pkb_upsert_concept("Docker", reason="t", domain="programming-ai")
    await server.pkb_set_level("Pod", 1, "inferred", reason="taught")
    r = await server.pkb_record_review("Pod", 2, "What is a pod?", "a pod is simply a docker container",
                                       "hard", "Pods wrap one or more containers with shared network",
                                       misconception_about=["Docker", "Container networking"])
    assert r["misconception_about"] == ["Docker", "Container networking"]
    assert r["check_prerequisites"][0]["concept"] == "Docker" and r["check_prerequisites"][0]["misconception"]
    links = {x["target"]: x for x in r["suggest_links"]}
    assert links["Docker"]["exists"] and not links["Container networking"]["exists"]
    assert "Docker" in r["next"]
    notes = [e for e in ReviewStore(vault).events("pod") if e["kind"] == "note"]
    assert notes[0]["misconception_about"] == ["Docker", "Container networking"]

    # A plain "hard" lists the mapped prerequisites too, not only a total miss.
    r = await server.pkb_record_review("Service", 2, "What is a service?", "a name for pods, I think", "hard", "ok")
    assert [x["concept"] for x in r["check_prerequisites"]] == ["Pod"]


@pytest.mark.asyncio
async def test_stubs_are_unassessed_and_dont_skew_calibration(server, vault: Path):
    await server.pkb_upsert_concept("Etcd", reason="t", domain="programming-ai")
    fm = split_frontmatter((vault / CONCEPTS_DIR / "etcd.md").read_text(encoding="utf-8"))[0]
    assert (fm["level"], fm["level_source"]) == (0, "unassessed")

    # A stub from before "unassessed" existed reads as unassessed too.
    (vault / CONCEPTS_DIR / "old.md").write_text(
        "---\ntitle: Old\nlevel: 0\nlevel_source: claimed\n---\n# Old\n", encoding="utf-8")
    assert ConceptGraph.load(vault).get("Old").level_source == "unassessed"

    await server.pkb_record_review("Etcd", 2, "What is etcd?", "a key-value store", "good", "ok", knew_before=True)
    # An old-style event: claimed level 0 on an untouched stub.
    ReviewStore(vault).append("old", {"ts": "2026-12-01T00:00:00+00:00", "kind": "probe", "level": 2,
                                      "grade": "good", "prior_level": 0, "prior_source": "claimed"})
    cal = calibration(ReviewStore(vault))
    assert cal["underclaimed"] == 0 and cal["checked_claims"] == 0

    # A real claim still counts.
    await server.pkb_set_level("Etcd", 2, "claimed", reason="says so")
    await server.pkb_record_review("Etcd", 3, "Use it?", "watch keys for config", "good", "ok")
    assert calibration(ReviewStore(vault))["underclaimed"] == 1
