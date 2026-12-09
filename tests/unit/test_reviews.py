"""Tests for the review loop: records, FSRS replay, level rules, credit, overrides, sessions."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from pkb import concepts, reviews
from pkb.concepts import CONCEPTS_DIR, ConceptGraph
from pkb.mcp_server import create_pkb_mcp_server
from pkb.reviews import REVIEWS_DIR, ReviewStore, build_session, level_outcome

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, start: datetime):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, days: float) -> None:
        self.now += timedelta(days=days)


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock(T0)
    monkeypatch.setattr(reviews, "now_utc", c)
    monkeypatch.setattr(concepts, "today", lambda: c.now.astimezone().date().isoformat())
    return c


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
    await s.pkb_upsert_concept(title="Deployment", reason="r", domain="programming-ai")
    await s.pkb_upsert_concept(
        title="Kubernetes", reason="r", domain="programming-ai",
        area=["Deployment"], requires=["Docker", "Linux processes"], create_missing=True,
    )
    return s


def level(vault: Path, name: str) -> tuple[int, str]:
    c = ConceptGraph.load(vault).get(name)
    return c.level_int, c.level_source


def test_level_rules():
    # pass above: level up, verified
    assert level_outcome(2, "verified", 3, "good", 0.9)[:2] == (3, "verified")
    # pass at the level: confirmed
    assert level_outcome(3, "claimed", 3, "hard", None)[:2] == (3, "verified")
    # fail an unverified claim: drop below the failed level
    assert level_outcome(4, "claimed", 2, "again", None)[:2] == (1, "inferred")
    # fail a verified, well-kept level: one miss is tolerated
    assert level_outcome(3, "verified", 3, "again", 0.8)[:2] == (3, "verified")
    # fail a verified but rusty level: one step down
    assert level_outcome(4, "verified", 2, "again", 0.3)[:2] == (3, "inferred")
    # fail above the level: nothing changes
    assert level_outcome(2, "verified", 4, "again", 0.9)[:2] == (2, "verified")


@pytest.mark.asyncio
async def test_record_review_levels_up_and_schedules(server, vault: Path, clock: Clock):
    await server.pkb_set_level("Docker", 2, "claimed", reason="says so")
    res = await server.pkb_record_review(
        "Docker", 3, "Your app needs Postgres locally. What do you run?",
        "docker run -e POSTGRES_PASSWORD=x -p 5432:5432 postgres", "good", "Right; add a volume.",
    )
    assert (res["previous_level"], res["new_level"], res["new_source"]) == (2, 3, "verified")
    assert datetime.fromisoformat(res["next_due"]) > T0 + timedelta(days=1)

    lines = [json.loads(x) for x in (vault / REVIEWS_DIR / "docker.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [x["kind"] for x in lines] == ["probe", "outcome"]
    assert lines[0]["answer"].startswith("docker run") and lines[0]["prior_level"] == 2
    assert level(vault, "Docker") == (3, "verified")
    assert "review.level" in (vault / "00-index" / "log.md").read_text(encoding="utf-8")

    with pytest.raises(ValueError):
        await server.pkb_record_review("Docker", 3, "q", "a", "perfect", "f")
    with pytest.raises(ValueError):
        await server.pkb_record_review("Docker", 1, "q", "a", "good", "f")


@pytest.mark.asyncio
async def test_confident_error_and_prerequisite_check(server, vault: Path, clock: Clock):
    await server.pkb_set_level("Kubernetes", 3, "claimed", reason="says so")
    res = await server.pkb_record_review(
        "Kubernetes", 3, "Deploy two replicas of an app. What do you write?",
        "A docker-compose file with replicas: 2", "again", "That's Compose, not Kubernetes.", confident=True,
    )
    assert "confident_error" in res
    assert (res["new_level"], res["new_source"]) == (2, "inferred")   # claim not confirmed
    assert {p["concept"] for p in res["check_prerequisites"]} == {"Docker", "Linux processes"}


@pytest.mark.asyncio
async def test_implicit_credit_flows_to_prerequisites(server, vault: Path, clock: Clock):
    await server.pkb_record_review("Docker", 2, "What is an image?", "A layered filesystem snapshot", "good", "ok",
                                   knew_before=True)
    store = ReviewStore(vault)
    first_due = store.stats("docker").due

    clock.advance(10)  # Docker is now due-ish
    assert ReviewStore(vault).retention("docker") < reviews.IMPLICIT_CREDIT_BELOW
    await server.pkb_set_level("Kubernetes", 2, "verified", reason="r")
    res = await server.pkb_record_review(
        "Kubernetes", 3, "Deploy two replicas.", "A Deployment with replicas: 2, image from my registry", "good", "ok"
    )
    assert res["implicit_credit"] == ["Docker"]
    # Linux processes had level 0: passing a level-3 probe that uses it implies level 2
    assert level(vault, "Linux processes") == (2, "inferred")
    assert res["inferred"][0]["concept"] == "linux-processes"

    docker = ReviewStore(vault).stats("docker")
    assert docker.reviews == 2 and docker.due > first_due


@pytest.mark.asyncio
async def test_override_undoes_and_reapplies(server, vault: Path, clock: Clock):
    await server.pkb_record_review("Docker", 2, "What is an image?", "A snapshot", "good", "ok", knew_before=True)
    clock.advance(10)
    await server.pkb_set_level("Kubernetes", 2, "verified", reason="r")
    res = await server.pkb_record_review("Kubernetes", 3, "Deploy two replicas.", "A Deployment", "good", "ok")
    rid = res["review_id"]
    assert level(vault, "Kubernetes") == (3, "verified")

    # The learner says they actually needed lots of help: fail it
    over = await server.pkb_override_review("Kubernetes", rid, "again", reason="I looked it up")
    assert over["changed"] and set(over["undone"]) == {"Kubernetes", "Linux processes"}
    assert level(vault, "Kubernetes") == (2, "verified")          # failed above the restored level: unchanged
    assert level(vault, "Linux processes") == (0, "claimed")      # inference undone
    assert ReviewStore(vault).stats("docker").reviews == 1       # implicit credit no longer counts

    # Back to good: credit counts again without a duplicate event
    await server.pkb_override_review("Kubernetes", rid, "good", reason="actually fine")
    assert level(vault, "Kubernetes") == (3, "verified")
    events = ReviewStore(vault).events("docker")
    assert sum(e["kind"] == "implicit" for e in events) == 1
    assert ReviewStore(vault).stats("docker").reviews == 2

    await server.pkb_record_review("Kubernetes", 3, "Again?", "Yes", "good", "ok")
    with pytest.raises(ValueError, match="most recent"):
        await server.pkb_override_review("Kubernetes", rid, "hard", reason="r")

    history = await server.pkb_review_history("Kubernetes")
    assert [h["grade"] for h in history["history"]] == ["good", "good"]
    assert history["history"][1]["overridden"]["reason"] == "actually fine"
    assert history["schedule"]["reviews"] == 2


@pytest.mark.asyncio
async def test_session_ranks_due_verifies_claims_and_levels_up(server, vault: Path, clock: Clock):
    await server.pkb_upsert_concept(title="Spacing effect", reason="r", domain="psychology-philosophy")
    await server.pkb_upsert_concept(title="Helm", reason="r", domain="programming-ai", status="parked")
    await server.pkb_set_level("Spacing effect", 3, "claimed", reason="says so")
    await server.pkb_set_level("Helm", 2, "claimed", reason="says so")
    await server.pkb_set_level("Linux processes", 2, "verified", reason="r")
    await server.pkb_record_review("Docker", 2, "What is an image?", "A snapshot", "good", "ok", knew_before=True)
    await server.pkb_record_review("Deployment", 2, "What is deployment?", "Shipping code", "easy", "ok", knew_before=True)

    clock.advance(1)
    s = build_session(ConceptGraph.load(vault), ReviewStore(vault), minutes=15)
    kinds = {(it["kind"], it["concept"]) for it in s["queue"]}
    assert ("verify", "Spacing effect") in kinds                 # claimed, never checked
    assert ("verify", "Linux processes") in kinds                 # set by hand, never reviewed
    assert not any(it["concept"] == "Helm" for it in s["queue"])  # parked: no new checks
    assert any(it["kind"] == "level_up" for it in s["queue"])     # Docker or Deployment are well kept
    up = next(it for it in s["queue"] if it["kind"] == "level_up")
    assert up["probe_level"] == 3 and up["probe_guide"]
    assert s["est_minutes"] <= 15 and s["how_to_run"]

    clock.advance(60)
    s = build_session(ConceptGraph.load(vault), ReviewStore(vault), minutes=15)
    due = [it for it in s["queue"] if it["kind"] == "review"]
    assert {it["concept"] for it in due} == {"Docker", "Deployment"}
    # Docker is required by Kubernetes, so it ranks before Deployment at similar retention
    assert s["due_total"] == 2

    tiny = build_session(ConceptGraph.load(vault), ReviewStore(vault), minutes=2)
    assert len(tiny["queue"]) == 1 and tiny["queue"][0]["kind"] in ("review", "verify")


def test_bridge_pairs_similar_mechanisms_across_domains(vault: Path):
    def note(stem, title, domain, mechanism, extra=""):
        (vault / CONCEPTS_DIR / f"{stem}.md").write_text(
            f"---\ntitle: {title}\ndomain: {domain}\nlevel: 3\nlevel_source: verified\n{extra}---\n"
            f"# {title}\n## Mechanism\n{mechanism}\n", encoding="utf-8")

    note("git", "Git commits", "programming-ai", "Content addressed snapshots identified by hash of their content")
    note("docker-layers", "Docker layers", "programming-ai", "Content addressed layers identified by hash, reused when unchanged",
         "related: ['[[Git commits]]']\n")
    note("memory", "Memory consolidation", "psychology-philosophy", "Repeated retrieval strengthens traces identified by content")
    note("spacing", "Spacing effect", "psychology-philosophy", "Retrieval after forgetting starts strengthens memory more")

    b = reviews.find_bridge(ConceptGraph.load(vault), ReviewStore(vault), T0)
    assert b is not None
    # Git and Docker layers are already linked; spacing/memory share a domain but no area, so allowed
    assert set(b["concept_ids"]) != {"git", "docker-layers"}

    # A recorded bridge puts that pair on cooldown
    store = ReviewStore(vault)
    first = set(b["concept_ids"])
    a, c = sorted(first)
    store.append(a, {"ts": T0.isoformat(), "kind": "bridge", "concept": a, "with": c, "grade": "good", "minutes": 3})
    again = reviews.find_bridge(ConceptGraph.load(vault), ReviewStore(vault), T0 + timedelta(days=1))
    assert again is None or set(again["concept_ids"]) != first

    # With an embedder, similarity comes from vectors
    calls = []
    def embed(text):
        calls.append(text)
        return [1.0, 0.0] if "Content" in text else [0.0, 1.0]
    reviews.find_bridge(ConceptGraph.load(vault), ReviewStore(vault), T0, embed=embed)
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_record_bridge_and_daily_budget(server, vault: Path):
    await server.pkb_set_level("Docker", 3, "verified", reason="r")
    res = await server.pkb_record_bridge("Docker", "Kubernetes", "What do layers and pods share?", "Not much", "good", "ok")
    assert "pkb_link" in res["suggest"]
    assert ReviewStore(vault).events("docker")[0]["with"] == "kubernetes"

    for _ in range(5):
        await server.pkb_record_review("Docker", 3, "q", "a", "good", "f")  # 3 min each, today
    s = await server.pkb_review_session()
    assert s["queue"] == [] and "budget" in s["message"]
    more = await server.pkb_review_session(minutes=10)
    assert "queue" in more and "message" not in more


@pytest.mark.asyncio
async def test_concept_views_and_lint_include_reviews(server, vault: Path, clock: Clock):
    await server.pkb_record_review("Docker", 2, "What is an image?", "A snapshot", "good", "ok", knew_before=True)
    d = await server.pkb_get_concept("Docker")
    assert d["review"]["reviews"] == 1 and d["review"]["retention"] == 1.0
    m = await server.pkb_concept_map()
    assert next(n for n in m["nodes"] if n["id"] == "docker")["retention"] == 1.0

    (vault / REVIEWS_DIR / "ghost.jsonl").write_text("", encoding="utf-8")
    messages = [i["message"] for i in (await server.pkb_lint_vault())["issues"]]
    assert any("'ghost'" in m for m in messages)


@pytest.mark.asyncio
async def test_review_tools_over_mcp_protocol(server):
    names = {t.name for t in await server.list_tools()}
    assert {"pkb_review_session", "pkb_record_review", "pkb_override_review",
            "pkb_record_bridge", "pkb_review_history"} <= names
    result = await server.call_tool("pkb_review_session", {"minutes": 5})
    assert not result.is_error
