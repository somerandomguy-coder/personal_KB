"""Tests for onboarding: area maps, adaptive placement, calibration, frontier, gaps, roadmap import."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from pkb.cli import cli
from pkb.concepts import CONCEPTS_DIR, ConceptGraph
from pkb.mcp_server import create_pkb_mcp_server
from pkb.onboarding import calibration
from pkb.reviews import REVIEWS_DIR, ReviewStore
from pkb.roadmap_import import import_roadmap, parse

DEPLOYMENT = [
    {"title": "Kubernetes", "requires": ["Docker"]},
    {"title": "Docker", "requires": ["Linux processes"], "aliases": ["containers"]},
    {"title": "Helm", "requires": ["Kubernetes"]},
    {"title": "CI pipelines", "requires": ["Git"]},
    {"title": "Git"},
]


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    v = tmp_path / "vault"
    (v / CONCEPTS_DIR).mkdir(parents=True)
    (v / "00-index").mkdir()
    (v / "AGENTS.md").write_text("# contract\n", encoding="utf-8")
    return v


@pytest.fixture
async def server(vault: Path):
    s = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    await s.pkb_map_area("Deployment", DEPLOYMENT, reason="learner wants to deploy apps", domain="programming-ai")
    return s


def lv(vault: Path, name: str) -> tuple[int, str]:
    c = ConceptGraph.load(vault).get(name)
    return c.level_int, c.level_source


@pytest.mark.asyncio
async def test_map_area_creates_reuses_and_rejects_cycles(server, vault: Path):
    g = ConceptGraph.load(vault)
    assert {c.title for c in g.concepts.values()} == {
        "Deployment", "Kubernetes", "Docker", "Helm", "CI pipelines", "Git", "Linux processes"}
    k = g.get("Kubernetes")
    assert [t for _, t in g.targets(k, "area")] == ["deployment"]
    assert [t for _, t in g.targets(k, "requires")] == ["docker"]
    assert g.get("Linux processes").links["area"] == []          # outside the area: no area link
    assert g.get("containers").id == "docker"

    # Mapping again reuses concepts and adds only new links
    res = await server.pkb_map_area(
        "Container tools", [{"title": "Docker", "related": ["Podman"]}, {"title": "Podman"}], reason="r")
    assert res["created"] == ["Container tools", "Podman"] and res["updated"] == ["Docker"]
    d = ConceptGraph.load(vault).get("Docker")
    assert d.links["area"] == ["Deployment", "Container tools"] and d.links["related"] == ["Podman"]

    before = sorted(p.name for p in (vault / CONCEPTS_DIR).iterdir())
    with pytest.raises(ValueError, match="cycle"):
        await server.pkb_map_area("Deployment", [{"title": "Linux processes", "requires": ["Helm"]},
                                                 {"title": "Brand new"}], reason="r")
    assert sorted(p.name for p in (vault / CONCEPTS_DIR).iterdir()) == before  # nothing written


@pytest.mark.asyncio
async def test_placement_asks_hubs_first_and_infers(server, vault: Path):
    first = await server.pkb_placement_next("Deployment")
    assert first["done"] is False and first["concept"] == "Deployment"     # the big picture first
    assert first["choices"][3] == "can use it"
    await server.pkb_placement_claim("Deployment", 2, area="Deployment")

    nxt = await server.pkb_placement_next("Deployment")
    assert nxt["concept"] in {"Docker", "Kubernetes"}                       # hubs before leaves

    res = await server.pkb_placement_claim("Kubernetes", 3, area="Deployment")
    assert set(res["inferred"]["remember"]) == {"Docker", "Linux processes"}
    assert lv(vault, "Docker") == (2, "inferred") and lv(vault, "Kubernetes") == (3, "claimed")
    assert "check_now" in res and res["check_now"]["probe_level"] == 3      # every 2nd claim checked

    res = await server.pkb_placement_claim("Git", 0, area="Deployment")
    assert res["inferred"] == {"unknown": ["CI pipelines"]}
    assert "check_now" not in res                                           # level 0 needs no check

    await server.pkb_placement_claim("Helm", 1, area="Deployment")
    done = await server.pkb_placement_next("Deployment")
    assert done["done"] is True and done["assessed"] == done["total"] == 7
    assert done["questions_asked"] == 4
    assert {c["title"] for c in done["ready_to_learn"]} == {"Git", "Helm"}

    # A claim never overrides a verified level
    await server.pkb_record_review("Kubernetes", 3, "q", "a", "good", "f")
    res = await server.pkb_placement_claim("Kubernetes", 5)
    assert res["changed"] is False and lv(vault, "Kubernetes") == (3, "verified")

    # The placement log is not mistaken for a concept's reviews
    assert (vault / REVIEWS_DIR / "_placement.jsonl").exists()
    assert "_placement" not in ReviewStore(vault).concept_ids()
    assert not [i for i in (await server.pkb_lint_vault())["issues"] if "_placement" in i["message"]]


@pytest.mark.asyncio
async def test_calibration_changes_how_often_claims_are_checked(server, vault: Path):
    for name in ("Git", "Docker", "Kubernetes"):
        await server.pkb_set_level(name, 3, "claimed", reason="says so")
        await server.pkb_record_review(name, 2, "q", "a", "again", "f")    # overclaims
    calib = calibration(ReviewStore(vault))
    assert calib["overclaimed"] == 3 and calib["check_every"] == 1

    res = await server.pkb_placement_claim("Helm", 2)
    assert "check_now" in res                                               # check every claim now


@pytest.mark.asyncio
async def test_frontier_ranks_goals_and_skips_parked(server, vault: Path):
    for name in ("Linux processes", "Docker", "Git"):
        await server.pkb_set_level(name, 3, "verified", reason="r")
    front = [c["title"] for c in (await server.pkb_frontier())["ready_to_learn"]]
    assert "Kubernetes" in front and "CI pipelines" in front and "Helm" not in front  # Helm needs Kubernetes

    await server.pkb_upsert_concept("Helm", reason="wants to ship charts", goal=True)
    front = (await server.pkb_frontier())["ready_to_learn"]
    assert front[0]["title"] == "Kubernetes" and "goal" in front[0]["why"]

    await server.pkb_upsert_concept("CI pipelines", reason="not now", status="parked")
    assert "CI pipelines" not in [c["title"] for c in (await server.pkb_frontier())["ready_to_learn"]]


@pytest.mark.asyncio
async def test_find_gaps(server, vault: Path):
    await server.pkb_set_level("Kubernetes", 3, "claimed", reason="r")           # Docker still 0
    await server.pkb_set_level("Helm", 3, "claimed", reason="r")
    await server.pkb_set_level("Git", 3, "claimed", reason="r")
    gaps = (await server.pkb_find_gaps("Deployment"))["gaps"]
    kinds = {(g["kind"], g["concept"]) for g in gaps}
    assert ("unchecked_foundation", "Kubernetes") in kinds  # Docker was never asked about
    assert ("sibling", "Docker") in kinds and ("sibling", "CI pipelines") in kinds
    # 3 of Deployment's 5 parts are known at level 3, the area itself isn't
    assert any(g["kind"] == "big_picture" and g["concept"] == "Deployment" and g["probe_level"] == 4
               for g in gaps)
    await server.pkb_set_level("Deployment", 3, "claimed", reason="r")
    gaps = (await server.pkb_find_gaps("Deployment"))["gaps"]
    assert not any(g["kind"] == "big_picture" for g in gaps)


# -- roadmap import (synthetic roadmap: no roadmap.sh content in this repo) -------

def fake_roadmap() -> dict:
    def node(i, kind, label, y):
        return {"id": i, "type": kind, "position": {"x": 0, "y": y}, "data": {"label": label}}

    def edge(src, dst, dashed):
        return {"source": src, "target": dst, "sourceHandle": "z2" if dashed else "x2",
                "style": {"strokeDasharray": "0.8 8" if dashed else "0"},
                "data": {"edgeStyle": "dashed" if dashed else "solid"}}

    return {
        "slug": "widgets", "title": {"card": "Widgets", "page": "Widgets Roadmap"},
        "nodes": [
            node("t0", "title", "Widgets", 0),
            node("a", "topic", "Introduction", 10), node("b", "topic", "Gears", 20),
            node("a1", "subtopic", "What is a widget?", 11), node("b1", "subtopic", "Cogs", 21),
            node("b2", "subtopic", "Sprockets", 22), node("x", "subtopic", "Loose part", 30),
            node("p", "paragraph", "Some text", 40),
        ],
        "edges": [edge("t0", "a", False), edge("a", "b", False), edge("a", "a1", True),
                  edge("b", "b1", True), edge("b2", "b", True)],
    }


def test_roadmap_parse_and_import(vault: Path):
    roadmap = parse(fake_roadmap())
    assert roadmap.title == "Widgets"
    assert roadmap.topics == [("Introduction", ["What is a widget?"]), ("Gears", ["Cogs", "Sprockets"])]
    assert roadmap.loose == ["Loose part"]

    (vault / CONCEPTS_DIR / "cogs.md").write_text("---\ntitle: Cogs\ndomain: general\n---\n# Cogs\nmine\n",
                                                   encoding="utf-8")
    report = import_roadmap(vault, roadmap)
    g = ConceptGraph.load(vault)
    assert "Introduction (Widgets)" in report.created                     # generic label qualified
    assert report.linked == ["Cogs"]                                       # existing note reused
    assert [t for _, t in g.targets(g.get("Cogs"), "area")] == ["gears"]
    assert (vault / CONCEPTS_DIR / "cogs.md").read_text(encoding="utf-8").endswith("# Cogs\nmine\n")
    gears = g.get("Gears")
    assert [t for _, t in g.targets(gears, "area")] == ["widgets"]
    assert gears.frontmatter["source"] == "https://roadmap.sh/widgets"
    assert all(not c.links["requires"] for c in g.concepts.values())       # order is not prerequisites

    again = import_roadmap(vault, roadmap)
    assert again.created == [] and again.linked == []


def test_roadmap_import_refuses_the_code_repo(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / "vault").mkdir(parents=True)
    (repo / "pyproject.toml").write_text('[project]\nname = "pkb"\n', encoding="utf-8")
    with pytest.raises(PermissionError):
        import_roadmap(repo / "vault", parse(fake_roadmap()))


def test_cli_import_roadmap_from_file(vault: Path, tmp_path: Path):
    path = tmp_path / "widgets.json"
    path.write_text(json.dumps(fake_roadmap()), encoding="utf-8")
    result = CliRunner().invoke(cli, ["--vault", str(vault), "import-roadmap", str(path)])
    assert result.exit_code == 0, result.output
    assert "2 topics, 4 subtopics" in result.output
    assert ConceptGraph.load(vault).resolve("Sprockets") is not None
