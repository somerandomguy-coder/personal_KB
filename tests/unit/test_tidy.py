"""Tests for cleanup proposals and merging duplicate concepts."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest

from pkb.concepts import CONCEPTS_DIR, ConceptGraph, split_frontmatter, update_frontmatter
from pkb.language import create_item
from pkb.cedict import Dictionary
from pkb.language_reviews import record
from pkb.mcp_server import create_pkb_mcp_server
from pkb.reviews import ReviewStore


def git(repo: Path, *args: str, env: dict | None = None) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo,
                          capture_output=True, text=True, encoding="utf-8", check=True,
                          env={**os.environ, **(env or {})}).stdout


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


def fm(vault: Path, stem: str) -> dict:
    return split_frontmatter((vault / CONCEPTS_DIR / f"{stem}.md").read_text(encoding="utf-8"))[0]


def by_type(result: dict, kind: str) -> list[dict]:
    return [p for p in result["proposals"] if p["type"] == kind]


@pytest.mark.asyncio
async def test_duplicates_are_proposed_and_merged(server, vault: Path):
    await server.pkb_upsert_concept("Kubernetes Pod", reason="t", domain="programming-ai")
    await server.pkb_upsert_concept("Kubernetes Pods", reason="t", domain="programming-ai",
                                    related=["Container"], create_missing=True)
    await server.pkb_upsert_concept("Deployment", reason="t", domain="programming-ai",
                                    requires=["Kubernetes Pods"])
    await server.pkb_set_level("Kubernetes Pods", 2, "claimed", reason="t")
    ReviewStore(vault).append("kubernetes-pods", {"ts": "2026-01-01T00:00:00+00:00", "kind": "probe",
                                                  "level": 2, "grade": "good"})

    dup = by_type(await server.pkb_tidy(), "duplicate")
    assert len(dup) == 1 and set(dup[0]["items"]) == {"Kubernetes Pod", "Kubernetes Pods"}
    args = dup[0]["apply"]["args"]
    assert args["keep"] == "Kubernetes Pods"  # the one with the higher level stays

    path = vault / CONCEPTS_DIR / "kubernetes-pod.md"
    path.write_text(path.read_text(encoding="utf-8") + "My own words about pods.\n", encoding="utf-8")
    r = await server.pkb_merge_concepts("Kubernetes Pod", "Kubernetes Pods", reason="same thing")
    assert r["redirected"] == ["Deployment"] and r["reviews_moved"] == 1

    graph = ConceptGraph.load(vault)
    assert "kubernetes-pods" not in graph.concepts
    assert graph.resolve("Kubernetes Pods") == "kubernetes-pod"  # now an alias
    assert fm(vault, "deployment")["requires"] == ["[[Kubernetes Pod]]"]
    kept = fm(vault, "kubernetes-pod")
    assert kept["level"] == 2 and kept["related"] == ["[[Container]]"] and "level/2" in kept["tags"]
    assert fm(vault, "kubernetes-pods")["merged_into"] == "[[Kubernetes Pod]]"
    assert "My own words about pods." in path.read_text(encoding="utf-8")
    assert len(ReviewStore(vault).events("kubernetes-pod")) == 1
    assert not (vault / "50-reviews" / "kubernetes-pods.jsonl").exists()
    assert git(vault, "log", "-1", "--format=%s").strip() == "pkb: merge Kubernetes Pods into Kubernetes Pod"
    assert by_type(await server.pkb_tidy(), "duplicate") == []
    lint = await server.pkb_lint_vault()
    assert not [i for i in lint["issues"] if "mbiguous" in i["message"]]


@pytest.mark.asyncio
async def test_unfiled_concept_gets_its_neighbours_area(server, vault: Path):
    await server.pkb_map_area("Kubernetes", [{"title": "Pod"}, {"title": "Service"}], reason="t",
                              domain="programming-ai")
    await server.pkb_upsert_concept("Ingress", reason="t", domain="programming-ai", related=["Pod", "Service"])
    unfiled = by_type(await server.pkb_tidy(), "unfiled")
    assert [p["items"] for p in unfiled] == [["Ingress", "Kubernetes"]]
    assert unfiled[0]["apply"] == {"tool": "pkb_link", "args": {
        "source": "Ingress", "relation": "area", "target": "Kubernetes",
        "reason": "its neighbours are under Kubernetes"}}


@pytest.mark.asyncio
async def test_stale_stubs_and_prerequisite_doubts(server, vault: Path):
    await server.pkb_upsert_concept("Etcd", reason="t", domain="programming-ai")
    await server.pkb_upsert_concept("Fresh Stub", reason="t", domain="programming-ai")
    # Rewrite history so Etcd was added long ago.
    stamp = {"GIT_AUTHOR_DATE": "2025-01-01T00:00:00+00:00", "GIT_COMMITTER_DATE": "2025-01-01T00:00:00+00:00"}
    update_frontmatter(vault / CONCEPTS_DIR / "etcd.md", {"aliases": ["etcd store"]})
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "old", env=stamp)
    git(vault, "filter-branch", "-f", "--env-filter",
        "if git diff-tree --no-commit-id --name-only -r $GIT_COMMIT | grep -q etcd; then "
        "export GIT_AUTHOR_DATE='2025-01-01T00:00:00+00:00'; fi", "HEAD", env={"FILTER_BRANCH_SQUELCH_WARNING": "1"})
    server2 = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    stale = by_type(await server2.pkb_tidy(), "stale")
    assert [p["items"] for p in stale] == [["Etcd"]]

    await server2.pkb_upsert_concept("Scheduler", reason="t", domain="programming-ai", requires=["Etcd"])
    update_frontmatter(vault / CONCEPTS_DIR / "scheduler.md", {"level": 3, "level_source": "verified"})
    doubt = by_type(await server2.pkb_tidy(), "prerequisite_doubt")
    assert [p["items"] for p in doubt] == [["Scheduler", "Etcd"]]


@pytest.mark.asyncio
async def test_confusions_become_proposals(server, vault: Path):
    d = Dictionary()
    create_item(vault, "包", d)
    create_item(vault, "饱", d)
    for _ in range(2):
        record(vault, "饱", "cloze", "?", "包", "again")
    conf = by_type(await server.pkb_tidy(), "confusable")
    assert [p["items"] for p in conf] == [["饱", "包"]]
    assert conf[0]["apply"]["tool"] == "pkb_language_link"
