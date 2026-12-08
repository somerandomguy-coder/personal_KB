"""Tests for the date-range wrap-up."""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import subprocess

import pytest
from click.testing import CliRunner

from pkb.cli import cli
from pkb.concepts import CONCEPTS_DIR
from pkb.mcp_server import create_pkb_mcp_server
from pkb.wrapup import period, render_markdown, wrapup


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


async def _a_week_of_learning(vault: Path):
    s = create_pkb_mcp_server(vault_path=vault, mock_projections=True)
    await s.pkb_upsert_concept("Kubernetes Service", reason="t", domain="programming-ai")
    await s.pkb_create_scratchpad("Service routing", "programming-ai", "I think it's DNS")
    path = vault / CONCEPTS_DIR / "kubernetes-service.md"
    text = path.read_text(encoding="utf-8")
    text = text.replace("## In my words\n", "## In my words\nA stable name in front of pods that come and go.\n")
    text = text.replace("## Open questions\n", "## Open questions\nHow does kube-proxy pick a pod?\n")
    path.write_text(text, encoding="utf-8")
    await s.pkb_set_level("Kubernetes Service", 2, "claimed", reason="explained it")  # commits my edit first
    await s.pkb_record_review("Kubernetes Service", 2, "Why not use pod IPs?", "they change", "good", "right")
    await s.pkb_record_review("Kubernetes Service", 3, "Where does traffic go?", "no idea", "again", "missed")
    await s.pkb_capture("我想买两个包子。", "Breakfast Dialogue", collect=["包子"])
    await s.pkb_record_language_review("包子", "cloze", "?", "包子", "good")
    return s


@pytest.mark.asyncio
async def test_wrapup_covers_the_period(vault: Path):
    s = await _a_week_of_learning(vault)
    today = date.today()
    r = wrapup(vault, today - timedelta(days=6), today)
    c = r["concepts"]
    assert c["new"] == ["Kubernetes Service"]
    assert c["explained"][0]["in_my_words"] == "A stable name in front of pods that come and go."
    assert any("Kubernetes Service" in x for x in c["levels_up"])
    assert r["pretests"] == ["service routing"]
    assert r["reviews"]["probes"] == 2 and r["reviews"]["grades"] == {"good": 1, "again": 1}
    assert r["reviews"]["missed"][0]["concept"] == "Kubernetes Service"
    assert r["open_questions"][0]["questions"] == "How does kube-proxy pick a pod?"
    zh = r["chinese"]
    assert zh["sentences_captured"] == [{"sentence": "我想买两个包子。", "source": "Breakfast Dialogue"}]
    assert [i["text"] for i in zh["items_collected"]] == ["包子"] and zh["reviews"]["probes"] == 1

    md = render_markdown(r)
    assert "## What I explained" in md and "A stable name in front of pods" in md
    assert "Missed: Kubernetes Service" in md and "「我想买两个包子。」 (Breakfast Dialogue)" in md

    assert await s.pkb_wrapup(format="json") == json.loads(json.dumps(r, ensure_ascii=False))


@pytest.mark.asyncio
async def test_an_earlier_period_is_empty(vault: Path):
    await _a_week_of_learning(vault)
    long_ago = date.today() - timedelta(days=60)
    r = wrapup(vault, long_ago, long_ago + timedelta(days=6))
    assert r["concepts"]["new"] == [] and r["reviews"]["probes"] == 0
    assert r["chinese"]["sentences_captured"] == [] and r["chinese"]["items_collected"] == []
    assert "Nothing recorded in this period." in render_markdown(r)


def test_period_rules():
    assert period("2026-12-01", "2026-12-07") == (date(2026, 12, 1), date(2026, 12, 7))
    start, end = period(None, "2026-12-07", days=7)
    assert start == date(2026, 12, 1)
    with pytest.raises(ValueError):
        period("2026-12-08", "2026-12-01")
    with pytest.raises(ValueError):
        period("last week")


@pytest.mark.asyncio
async def test_wrapup_cli(vault: Path, tmp_path: Path):
    await _a_week_of_learning(vault)
    out = tmp_path / "week.md"
    result = CliRunner().invoke(cli, ["--vault", str(vault), "wrapup", "--days", "7", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert out.read_text(encoding="utf-8").startswith("# Learning wrap-up:")
    result = CliRunner().invoke(cli, ["--vault", str(vault), "wrapup", "--format", "json"])
    assert json.loads(result.output)["reviews"]["probes"] == 2
    assert CliRunner().invoke(cli, ["--vault", str(vault), "wrapup", "--since", "nope"]).exit_code != 0
