"""Tests for the concept map: parsing, frontmatter-only writes, tools, and lint."""

from __future__ import annotations

from pathlib import Path

import pytest

from pkb.concepts import CONCEPTS_DIR, ConceptGraph, link_target, parse_concept, slugify
from pkb.mcp_server import create_pkb_mcp_server

USER_BODY = (
    "# Docker\r\n\r\n## In my words\r\nPackages an app with its filesystem so it runs the same anywhere.\r\n"
    "\r\n## Mechanism\r\nIsolate a process with its own view of the system.\r\n"
)


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    v = tmp_path / "vault"
    (v / CONCEPTS_DIR).mkdir(parents=True)
    (v / "00-index").mkdir()
    (v / "AGENTS.md").write_text("# contract\n", encoding="utf-8")
    # A note the learner wrote by hand, CRLF line endings, with a custom frontmatter key
    (v / CONCEPTS_DIR / "docker.md").write_bytes(
        ("---\r\ntitle: Docker\r\ndomain: programming-ai\r\nmy_key: keep me\r\nlevel: 2\r\n---\r\n" + USER_BODY).encode()
    )
    return v


@pytest.fixture
def server(vault: Path):
    return create_pkb_mcp_server(vault_path=vault, mock_projections=True)


def test_helpers():
    assert link_target("[[Docker|containers]]") == "Docker"
    assert link_target("[[Docker#Layers]]") == "Docker"
    assert link_target("Docker") == "Docker"
    assert slugify("Japanese は vs が") == "japanese-は-vs-が"
    assert slugify("C++ / templates") == "c-templates"


def test_parse_concept_sections_and_links():
    c = parse_concept(
        "---\ntitle: Kubernetes\nrequires:\n  - '[[Docker]]'\n  - Linux\narea: '[[Deployment]]'\n---\n"
        "# Kubernetes\n## In my words\n<!-- placeholder -->\n## Mechanism\nA control loop.\n",
        "30-concepts/kubernetes.md",
    )
    assert c.id == "kubernetes"
    assert c.links["requires"] == ["Docker", "Linux"]
    assert c.links["area"] == ["Deployment"]
    assert c.in_my_words == ""  # placeholder comment only
    assert c.mechanism == "A control loop."
    assert c.level_int == 0 and c.status == "active"


@pytest.mark.asyncio
async def test_upsert_creates_stub_with_empty_sections(server, vault: Path):
    res = await server.pkb_upsert_concept(
        title="Kubernetes", reason="learner wants to learn it", domain="programming-ai",
        area=["Deployment"], requires=["Docker"], create_missing=True,
    )
    assert res["created"] is True
    assert res["created_stubs"] == [f"{CONCEPTS_DIR}/deployment.md"]

    text = (vault / CONCEPTS_DIR / "kubernetes.md").read_text(encoding="utf-8")
    assert "## In my words" in text and "## Mechanism" in text
    graph = ConceptGraph.load(vault)
    k = graph.get("Kubernetes")
    assert k.in_my_words == "" and k.level_int == 0
    assert [t for _, t in graph.targets(k, "requires")] == ["docker"]
    assert graph.get("Deployment").domain == "programming-ai"

    log = (vault / "00-index" / "log.md").read_text(encoding="utf-8")
    assert "concept.create" in log and "learner wants to learn it" in log


@pytest.mark.asyncio
async def test_writes_never_touch_the_learners_body(server, vault: Path):
    path = vault / CONCEPTS_DIR / "docker.md"
    await server.pkb_upsert_concept(title="Docker", reason="add alias", aliases=["containers"])
    await server.pkb_link("Docker", "related", "Virtual machines", reason="often compared", create_missing=True)
    await server.pkb_set_level("containers", 3, "verified", reason="wrote a working compose file")

    raw = path.read_bytes().decode("utf-8")
    assert raw.endswith(USER_BODY)          # body byte-for-byte, CRLF kept
    assert "my_key: keep me" in raw         # unknown keys kept
    c = ConceptGraph.load(vault).get("Docker")
    assert c.level == 3 and c.level_source == "verified"
    assert c.aliases == ["containers"]


@pytest.mark.asyncio
async def test_link_unlink_and_validation(server, vault: Path):
    await server.pkb_upsert_concept(title="Kubernetes", reason="r", domain="programming-ai")
    with pytest.raises(LookupError):
        await server.pkb_link("Kubernetes", "requires", "Helm", reason="r")
    with pytest.raises(ValueError):
        await server.pkb_link("Kubernetes", "depends", "Docker", reason="r")
    with pytest.raises(ValueError):
        await server.pkb_link("Kubernetes", "requires", "Kubernetes", reason="r")
    with pytest.raises(ValueError):
        await server.pkb_link("Kubernetes", "requires", "Docker", reason="  ")

    assert (await server.pkb_link("Kubernetes", "requires", "Docker", reason="r"))["changed"] is True
    assert (await server.pkb_link("Kubernetes", "requires", "[[Docker]]", reason="r"))["changed"] is False
    # Docker requires Kubernetes would close a cycle
    with pytest.raises(ValueError, match="cycle"):
        await server.pkb_link("Docker", "requires", "Kubernetes", reason="r")

    removed = await server.pkb_unlink("Kubernetes", "requires", "docker", reason="containerd works too")
    assert removed["removed"] == ["Docker"]
    assert ConceptGraph.load(vault).get("Kubernetes").links["requires"] == []
    with pytest.raises(LookupError):
        await server.pkb_unlink("Kubernetes", "requires", "Docker", reason="r")


@pytest.mark.asyncio
async def test_get_concept_reports_gaps_and_reverse_links(server):
    await server.pkb_upsert_concept(
        title="Kubernetes", reason="r", domain="programming-ai",
        area=["Deployment"], requires=["Docker", "Networking"], create_missing=True,
    )
    await server.pkb_set_level("Networking", 3, "claimed", reason="says so")

    k = await server.pkb_get_concept("[[Kubernetes]]")
    assert [p["title"] for p in k["prerequisites_not_yet_known"]] == []  # Docker 2, Networking 3
    await server.pkb_set_level("Docker", 1, "verified", reason="could not recall images")
    k = await server.pkb_get_concept("kubernetes")
    assert [p["title"] for p in k["prerequisites_not_yet_known"]] == ["Docker"]

    d = await server.pkb_get_concept("Docker")
    assert [x["title"] for x in d["required_by"]] == ["Kubernetes"]
    dep = await server.pkb_get_concept("Deployment")
    assert [x["title"] for x in dep["contains"]] == ["Kubernetes"]

    with pytest.raises(LookupError):
        await server.pkb_get_concept("Helm")


@pytest.mark.asyncio
async def test_concept_map_area_and_parked(server):
    await server.pkb_upsert_concept(title="Deployment", reason="r", domain="programming-ai")
    await server.pkb_upsert_concept(
        title="Kubernetes", reason="r", domain="programming-ai", area=["Deployment"], requires=["Docker"]
    )
    await server.pkb_upsert_concept(
        title="Helm", reason="r", domain="programming-ai", area=["Kubernetes"], status="parked"
    )
    await server.pkb_upsert_concept(title="Spacing effect", reason="r", domain="psychology-philosophy")

    m = await server.pkb_concept_map(area="Deployment")
    inside = {n["title"] for n in m["nodes"] if not n["external"]}
    external = {n["title"] for n in m["nodes"] if n["external"]}
    assert inside == {"Deployment", "Kubernetes"}       # Helm parked, Spacing effect elsewhere
    assert external == {"Docker"}                      # prerequisite outside the area
    assert {"source": "kubernetes", "relation": "requires", "target": "docker"} in m["edges"]

    full = await server.pkb_concept_map(include_parked=True)
    assert full["total"] == 5
    assert full["concepts_by_level"]["remember"] == 1   # Docker


@pytest.mark.asyncio
async def test_lint_reports_concept_problems(server, vault: Path):
    folder = vault / CONCEPTS_DIR
    (folder / "a.md").write_text("---\ntitle: A\ndomain: general\nrequires: ['[[B]]']\nlevel: 9\n---\n", encoding="utf-8")
    (folder / "b.md").write_text("---\ntitle: B\ndomain: general\nrequires: ['[[A]]', '[[Ghost]]']\nstatus: sleeping\n---\n", encoding="utf-8")
    (folder / "c.md").write_text("---\ntitle: C\ndomain: general\naliases: [docker]\n---\n", encoding="utf-8")

    messages = [i["message"] for i in (await server.pkb_lint_vault())["issues"]]
    assert any("level must be an integer 0-5" in m for m in messages)
    assert any("status must be one of" in m for m in messages)
    assert any("[[Ghost]] is not a concept" in m for m in messages)
    assert any("Prerequisite cycle" in m for m in messages)
    assert any("used by several concepts" in m for m in messages)


@pytest.mark.asyncio
async def test_concept_tools_over_mcp_protocol(server):
    names = {t.name for t in await server.list_tools()}
    assert {"pkb_get_concept", "pkb_upsert_concept", "pkb_link", "pkb_unlink",
            "pkb_set_level", "pkb_concept_map"} <= names

    result = await server.call_tool("pkb_get_concept", {"concept": "Docker"})
    assert not result.is_error
    assert result.structured_content["level"] == 2


@pytest.mark.asyncio
async def test_level_tags_follow_levels(server, vault: Path):
    """Concepts carry exactly one level/N tag (Obsidian graph colours), kept in step by the tools."""
    await server.pkb_upsert_concept(title="Kubernetes", reason="r")
    k = ConceptGraph.load(vault).get("Kubernetes")
    assert k.frontmatter["tags"] == ["level/0"]

    (vault / CONCEPTS_DIR / "kubernetes.md").write_text(
        (vault / CONCEPTS_DIR / "kubernetes.md").read_text(encoding="utf-8").replace(
            "tags:\n- level/0", "tags:\n- devops\n- level/0"), encoding="utf-8")
    await server.pkb_set_level("Kubernetes", 3, "claimed", reason="r")
    assert ConceptGraph.load(vault).get("Kubernetes").frontmatter["tags"] == ["devops", "level/3"]

    # docker.md (hand-written in the fixture) has no tag: lint says so, `pkb tags` fixes it
    messages = [i["message"] for i in (await server.pkb_lint_vault())["issues"]]
    assert any("level/2 missing" in m for m in messages)
    from pkb.concepts import sync_level_tags
    assert sync_level_tags(vault) == [f"{CONCEPTS_DIR}/docker.md"]
    assert (vault / CONCEPTS_DIR / "docker.md").read_bytes().decode().endswith(USER_BODY)
    assert sync_level_tags(vault) == []
