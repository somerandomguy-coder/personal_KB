"""Tests for review cards, the phone review page and self-grades."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
import subprocess

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from pkb.cards import deck, export, record_self_grade
from pkb.cli import cli
from pkb.concepts import CONCEPTS_DIR, ConceptGraph
from pkb.dashboard import create_dashboard_app
from pkb.mcp_server import create_pkb_mcp_server
from pkb.reviews import ReviewStore

DICT = "包子 包子 [bao1 zi5] /steamed stuffed bun/\n買 买 [mai3] /to buy/\n"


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
    (v / ".pkb").mkdir()
    with gzip.open(v / ".pkb" / "cedict.txt.gz", "wt", encoding="utf-8") as fh:
        fh.write(DICT)
    git(v, "init", "-q")
    git(v, "add", "-A")
    git(v, "commit", "-q", "-m", "init")
    monkeypatch.setenv("PKB_ACTOR", "test-agent")
    monkeypatch.setenv("PKB_MOCK_PROJECTIONS", "1")
    return v


def explain(vault: Path, stem: str, words: str, mechanism: str = "") -> None:
    path = vault / CONCEPTS_DIR / f"{stem}.md"
    text = path.read_text(encoding="utf-8").replace("## In my words\n", f"## In my words\n{words}\n")
    if mechanism:
        text = text.replace("## Mechanism\n", f"## Mechanism\n{mechanism}\n")
    path.write_text(text, encoding="utf-8")


@pytest.fixture
async def learned(vault: Path) -> Path:
    s = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    await s.pkb_upsert_concept("Service", reason="t", domain="programming-ai", requires=["Pod"],
                               contrasts=["Ingress"], create_missing=True)
    explain(vault, "service", "A stable name in front of changing pods.", "A forwarding table kept up to date.")
    explain(vault, "ingress", "One door for many services, by URL.")
    await s.pkb_set_level("Service", 2, "claimed", reason="t")
    await s.pkb_record_review("Service", 2, "Why not pod IPs?", "they change", "good", "right")
    await s.pkb_capture("我想买两个包子。", "Breakfast", collect=["包子"])
    return vault


@pytest.mark.asyncio
async def test_export_builds_cards_from_the_learners_own_material(learned: Path):
    data = export(learned)
    by_type = {c["type"]: c for c in data["cards"] if c.get("kind") == "concept" and c["subject"] == "Service"}
    assert set(by_type) == {"explain", "prerequisites", "contrast", "past_probe"}
    assert "A stable name in front of changing pods." in by_type["explain"]["back"]
    assert "Mechanism: A forwarding table" in by_type["explain"]["back"]
    assert by_type["prerequisites"]["back"] == "- Pod"
    assert "One door for many services" in by_type["contrast"]["back"]
    assert by_type["past_probe"]["front"] == "Why not pod IPs?" and "they change" in by_type["past_probe"]["back"]
    assert "Pod" in by_type["explain"]["neighbours"]
    zh = [c for c in data["cards"] if c["kind"] == "language"]
    assert {c["type"] for c in zh} >= {"cloze"} and all(c["key"] == "包子" for c in zh)
    cloze = next(c for c in zh if c["type"] == "cloze")
    assert "包子" not in cloze["front"] and "bāozi" in cloze["back"] and "Breakfast" in cloze["back"]


@pytest.mark.asyncio
async def test_deck_has_new_cards_and_self_grades_never_change_levels(learned: Path):
    d = deck(learned)
    subjects = [c["subject"] for c in d["cards"]]
    assert "Ingress" in subjects and "包子" in subjects  # never reviewed; new Chinese item

    before = ConceptGraph.load(learned).get("Service").level_int
    r = record_self_grade(learned, "concept", "Service", "explain", "Explain Service", "easy")
    assert r["next_due"]
    assert ConceptGraph.load(learned).get("Service").level_int == before
    assert ReviewStore(learned).probes("service")[-1]["self_graded"] is True

    r = record_self_grade(learned, "language", "包子", "cloze", "Fill the gap", "good")
    assert r["status"] == "learning"
    with pytest.raises(ValueError):
        record_self_grade(learned, "concept", "Service", "explain", "x", "great")


@pytest.mark.asyncio
async def test_phone_page_and_api(learned: Path):
    client = TestClient(create_dashboard_app(vault_path=learned))
    page = client.get("/review")
    assert page.status_code == 200 and "Show answer" in page.text
    cards = client.get("/api/deck").json()["cards"]
    card = next(c for c in cards if c["kind"] == "concept")
    body = {"kind": card["kind"], "key": card["key"], "type": card["type"], "front": card["front"], "grade": "good"}

    r = client.post("/api/review", json=body)
    assert r.status_code == 200, r.text
    assert git(learned, "log", "-1", "--format=%s").startswith("pkb: self-review ")
    assert "Pkb-Op: review.self" in git(learned, "log", "-1", "--format=%B")

    assert client.post("/api/review", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/review", content=json.dumps(body),
                       headers={"Content-Type": "text/plain"}).status_code == 415
    assert client.post("/api/review", json={**body, "grade": "meh"}).status_code == 400
    assert client.post("/api/review", json={"kind": "concept"}).status_code == 400
    assert len(client.get("/api/cards").json()["cards"]) > len(cards) - 1


def test_export_cards_cli(learned: Path, tmp_path: Path):
    out = tmp_path / "cards.json"
    result = CliRunner().invoke(cli, ["--vault", str(learned), "export-cards", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text(encoding="utf-8"))["count"] > 0
    today = CliRunner().invoke(cli, ["--vault", str(learned), "export-cards", "--today"])
    assert json.loads(today.output)["cards"]
