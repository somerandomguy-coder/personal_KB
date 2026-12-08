"""Tests for the Chinese collection: dictionary, splitting, capture, collect, lookup, links."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
import subprocess

import pytest
from click.testing import CliRunner

from pkb.cedict import Dictionary, load_dictionary, pinyin_marks, plain_pinyin, segment
from pkb.cli import cli
from pkb.concepts import CONCEPTS_DIR, split_frontmatter
from pkb.language import LANG_DIR, SENTENCES_DIR, Collection, lookup
from pkb.mcp_server import create_pkb_mcp_server

# A few entries in CC-CEDICT's format, written for these tests.
DICT_LINES = """\
# test dictionary
包 包 [bao1] /to wrap/bag/package/
包子 包子 [bao1 zi5] /steamed stuffed bun/
麵包 面包 [mian4 bao1] /bread/
錢包 钱包 [qian2 bao1] /wallet/
飽 饱 [bao3] /full (after eating)/
飠 饣 [shi2] /food radical/
我 我 [wo3] /I/me/
想 想 [xiang3] /to want/to think/
買 买 [mai3] /to buy/
兩 两 [liang3] /two/
個 个 [ge4] /general classifier/
子 子 [zi5] /noun suffix/
吃 吃 [chi1] /to eat/
了 了 [le5] /completed action marker/
畫蛇添足 画蛇添足 [hua4 she2 tian1 zu2] /lit. to draw legs on a snake (idiom); fig. to overdo it/
女 女 [nu:3] /woman/
"""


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
        fh.write(DICT_LINES)
    git(v, "init", "-q")
    git(v, "add", "-A")
    git(v, "commit", "-q", "-m", "init")
    monkeypatch.setenv("PKB_ACTOR", "test-agent")
    return v


@pytest.fixture
def server(vault: Path):
    return create_pkb_mcp_server(vault_path=vault, mock_projections=True)


def fm(path: Path) -> dict:
    return split_frontmatter(path.read_text(encoding="utf-8"))[0]


# -- dictionary -----------------------------------------------------------------------

def test_pinyin_marks_and_plain():
    assert pinyin_marks("bao1 zi5") == "bāozi"
    assert pinyin_marks("nu:3") == "nǚ"
    assert pinyin_marks("hua4 she2 tian1 zu2") == "huàshétiānzú"
    assert pinyin_marks("liu4") == "liù" and pinyin_marks("gou3") == "gǒu"
    assert plain_pinyin("bāozi") == "baozi" and plain_pinyin("nǚ") == "nv"


def test_segment_prefers_longest_and_learner_items():
    d = Dictionary.parse(DICT_LINES.splitlines())
    assert segment("我想买两个包子。", d) == ["我", "想", "买", "两", "个", "包子", "。"]
    # An item the learner collected counts as a word even if the dictionary lacks it.
    assert segment("我想买两个", d, known={"两个"}) == ["我", "想", "买", "两个"]
    assert segment("OK吧", Dictionary()) == ["OK", "吧"]


def test_dictionary_cli_install_from_file(vault: Path, tmp_path: Path):
    src = tmp_path / "cedict.txt"
    src.write_text(DICT_LINES, encoding="utf-8")
    (vault / ".pkb" / "cedict.txt.gz").unlink()
    result = CliRunner().invoke(cli, ["--vault", str(vault), "dict", "download", "--file", str(src)])
    assert result.exit_code == 0, result.output
    assert "包子" in load_dictionary(vault / ".pkb")
    bad = tmp_path / "bad.txt"
    bad.write_text("not a dictionary\n", encoding="utf-8")
    assert CliRunner().invoke(cli, ["--vault", str(vault), "dict", "download", "--file", str(bad)]).exit_code != 0


# -- capture and collect --------------------------------------------------------------

@pytest.mark.asyncio
async def test_capture_saves_sentence_and_collects_only_chosen(server, vault: Path):
    r = await server.pkb_capture("我想买两个包子。", "Breakfast Dialogue", "I want two buns.", collect=["包子"])
    assert r["collected"] == ["包子"]
    words = {w["text"]: w for w in r["words"]}
    assert words["包子"]["collected"] and not words["买"]["collected"]
    assert words["买"]["pinyin"] == "mǎi"

    source = (vault / SENTENCES_DIR / "Breakfast Dialogue.md").read_text(encoding="utf-8")
    assert "- 我想买两个包子。 — I want two buns. ^s1" in source
    item = fm(vault / LANG_DIR / "包子.md")
    assert item["kind"] == "word" and item["pinyin"] == "bāozi" and item["status"] == "new"
    assert item["sources"] == ["[[Breakfast Dialogue]]"] and "kind/word" in item["tags"]
    assert not (vault / LANG_DIR / "买.md").exists()  # only chosen items are collected

    # A second sentence: block ids increase; the collected word gains the new source.
    r = await server.pkb_capture("包子吃了。", "Chat with Wei")
    assert r["source_added_to"] == ["包子"] and r["saved"].endswith("#^s1")
    await server.pkb_capture("我吃了两个包子。", "Breakfast Dialogue")
    assert "^s2" in (vault / SENTENCES_DIR / "Breakfast Dialogue.md").read_text(encoding="utf-8")
    assert fm(vault / LANG_DIR / "包子.md")["sources"] == ["[[Breakfast Dialogue]]", "[[Chat with Wei]]"]

    log = git(vault, "log", "--format=%s")
    assert "pkb: capture sentence into Breakfast Dialogue" in log
    assert "Pkb-Item: 包子" in git(vault, "log", "-1", "--format=%B", "--grep", "Chat with Wei")


@pytest.mark.asyncio
async def test_capture_rejects_items_not_in_sentence(server):
    with pytest.raises(ValueError):
        await server.pkb_capture("我想买包子。", "S", collect=["饱"])
    with pytest.raises(ValueError):
        await server.pkb_capture("hello", "S")


@pytest.mark.asyncio
async def test_collect_kinds_and_parts(server, vault: Path):
    r = await server.pkb_collect(["包子", "画蛇添足"])
    assert {c["kind"] for c in r["created"]} == {"word", "chengyu"}
    await server.pkb_collect(["包", "包子"])  # 包子 exists already
    assert fm(vault / LANG_DIR / "包.md")["kind"] == "hanzi"
    # Collecting a character links it from the words that contain it.
    assert fm(vault / LANG_DIR / "包子.md")["parts"] == ["[[包]]"]
    assert "parts" not in fm(vault / LANG_DIR / "包.md")


# -- lookup ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_lookup_shows_the_neighbourhood(server, vault: Path):
    await server.pkb_capture("我想买两个包子。", "Breakfast Dialogue", collect=["包子"])
    await server.pkb_capture("我想买面包。", "Bakery", collect=["面包"])
    await server.pkb_capture("我吃饱了。", "Bakery", collect=["饱"])
    await server.pkb_collect(["包"])
    await server.pkb_language_link("饱", "phonetic_comp", "包", reason="same sound family")
    await server.pkb_language_link("饱", "semantic_comp", "饣", reason="food radical")

    r = await server.pkb_lookup("包")
    assert r["collected"] and r["item"]["kind"] == "hanzi"
    assert {i["text"] for i in r["in_your_collection"]} == {"包子", "面包"}
    assert {i["text"] for i in r["family"]} == {"饱"}
    assert {s["source"] for s in r["sentences"]} == {"Breakfast Dialogue", "Bakery"}
    assert r["dictionary"][0]["pinyin"] == "bāo"

    r = await server.pkb_lookup("包子")
    assert [c["text"] for c in r["characters"]] == ["包", "子"]
    assert r["sentences"][0]["link"] == "[[Breakfast Dialogue#^s1]]"

    r = await server.pkb_lookup("饱")
    assert r["phonetic_comp"] == ["包"] and r["semantic_comp"] == ["饣"]
    assert (vault / LANG_DIR / "饣.md").exists()  # a missing target is collected

    assert {m["text"] for m in (await server.pkb_lookup("bao"))["matches"]} == {"包子", "包", "饱", "面包"}
    assert {m["text"] for m in (await server.pkb_lookup("bread"))["matches"]} == {"面包"}


@pytest.mark.asyncio
async def test_confusable_is_both_ways_and_status(server, vault: Path):
    await server.pkb_collect(["包", "饱"])
    await server.pkb_language_link("包", "confusable_with", "饱", reason="mixed them up in review")
    assert fm(vault / LANG_DIR / "饱.md")["confusable_with"] == ["[[包]]"]
    assert (await server.pkb_lookup("饱"))["confusable_with"] == ["包"]
    await server.pkb_language_link("包", "confusable_with", "饱", reason="no longer", remove=True)
    assert "confusable_with" not in fm(vault / LANG_DIR / "饱.md")

    r = await server.pkb_set_item_status("包", "known", reason="reads it easily")
    assert r["changed"] and fm(vault / LANG_DIR / "包.md")["status"] == "known"
    with pytest.raises(LookupError):
        await server.pkb_language_link("没有", "related", "包", reason="x")


@pytest.mark.asyncio
async def test_learner_notes_are_never_touched(server, vault: Path):
    await server.pkb_collect(["包子"])
    path = vault / LANG_DIR / "包子.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "## My notes\n", "## My notes\nLooks like a little package of food.\n"), encoding="utf-8")
    await server.pkb_capture("我想买两个包子。", "Breakfast Dialogue")
    await server.pkb_collect(["包"])
    assert "Looks like a little package of food." in path.read_text(encoding="utf-8")
    assert fm(path)["parts"] == ["[[包]]"]


def test_works_without_a_dictionary(vault: Path):
    (vault / ".pkb" / "cedict.txt.gz").unlink()
    r = lookup(vault, "包子", load_dictionary(vault / ".pkb"))
    assert "pkb dict download" in r["note"] and r["sentences"] == []


@pytest.mark.asyncio
async def test_lint_is_clean_and_concepts_unaffected(server, vault: Path):
    await server.pkb_capture("我想买两个包子。", "Breakfast Dialogue", collect=["包子", "包"])
    await server.pkb_language_link("包子", "related", "面包", reason="both bread-ish")
    lint = await server.pkb_lint_vault()
    ours = [i for i in lint["issues"] if not i["document_id"].startswith("00-index/")]  # test vault's bare log
    assert ours == [], ours
    assert (await server.pkb_concept_map())["total"] == 0
    assert Collection.load(vault).items.keys() == {"包子", "包", "面包"}


def test_lookup_cli(vault: Path):
    result = CliRunner().invoke(cli, ["--vault", str(vault), "lookup", "包子"])
    assert result.exit_code == 0
    assert json.loads(result.output)["dictionary"][0]["definitions"] == ["steamed stuffed bun"]


def test_upgrade_adds_language_folders_and_graph_colours(vault: Path):
    from pkb.upgrade import upgrade_vault

    graph = vault / ".obsidian" / "graph.json"
    graph.parent.mkdir()
    mine = {"colorGroups": [{"query": "tag:#mine", "color": {"a": 1, "rgb": 1}}],
            "search": "path:30-concepts", "showTags": True}
    graph.write_text(json.dumps(mine), encoding="utf-8")
    upgrade_vault(vault)
    merged = json.loads(graph.read_text(encoding="utf-8"))
    queries = [g["query"] for g in merged["colorGroups"]]
    assert queries[0] == "tag:#mine" and "tag:#kind/word" in queries and merged["showTags"] is True
    assert "path:35-language" in merged["search"]
    assert (vault / LANG_DIR).is_dir() and (vault / SENTENCES_DIR).is_dir()

    # A filter the learner changed is left alone.
    merged["search"] = "tag:#k8s"
    graph.write_text(json.dumps(merged), encoding="utf-8")
    upgrade_vault(vault)
    assert json.loads(graph.read_text(encoding="utf-8"))["search"] == "tag:#k8s"


# -- language reviews (L2) --------------------------------------------------------------

from datetime import datetime, timedelta, timezone  # noqa: E402

from pkb.concepts import update_frontmatter  # noqa: E402
from pkb.language_reviews import (  # noqa: E402
    BLANK,
    NEW_PER_DAY,
    LanguageReviewStore,
    build_language_session,
    confusions,
    record,
)


@pytest.mark.asyncio
async def test_review_session_includes_language_cloze_from_own_sentences(server, vault: Path):
    await server.pkb_capture("我想买两个包子。", "Breakfast Dialogue", collect=["包子"])
    await server.pkb_capture("我想买面包。", "Bakery", collect=["面包"])
    session = await server.pkb_review_session()
    lang = session["language"]["queue"]
    assert {q["item"] for q in lang} == {"包子", "面包"}
    baozi = next(q for q in lang if q["item"] == "包子")
    assert baozi["probe"] == "cloze" and BLANK * 2 in baozi["prompt"] and "包子" not in baozi["prompt"]
    assert baozi["answer"] == "包子" and baozi["sentence"]["source"] == "Breakfast Dialogue"
    assert "steamed stuffed bun" in baozi["prompt"]  # the meaning is the hint


@pytest.mark.asyncio
async def test_recording_moves_status_and_spots_confusions(server, vault: Path):
    await server.pkb_capture("我想买两个包子。", "Breakfast Dialogue", collect=["包子"])
    await server.pkb_collect(["面包"])
    r = await server.pkb_record_language_review("包子", "cloze", "Fill the gap", "包子", "good")
    assert r["previous_status"] == "new" and r["status"] == "learning" and r["next_due"]
    assert fm(vault / LANG_DIR / "包子.md")["status"] == "learning"
    assert (vault / "50-reviews" / "zh" / "包子.jsonl").exists()
    assert "pkb: review 包子: good" in git(vault, "log", "--format=%s")

    r = await server.pkb_record_language_review("包子", "cloze", "Fill the gap", "面包", "again")
    assert r["confused_with"] == {"item": "面包", "times": 1, "suggest_link": False}
    r = await server.pkb_record_language_review("包子", "cloze", "Fill the gap", "面包", "again")
    assert r["confused_with"]["suggest_link"] is True
    assert confusions(vault) == [("包子", "面包", 2)]
    assert (await server.pkb_lookup("包子"))["review"]["reviews"] == 3


def test_new_items_are_limited_and_theme_first(vault: Path):
    from pkb.cedict import load_dictionary
    from pkb.language import create_item

    d = load_dictionary(vault / ".pkb")
    for text in ["我", "想", "买", "两", "个", "吃"]:
        create_item(vault, text, d, source="Later Source")
    for text in ["包子", "面包"]:
        item = create_item(vault, text, d, source="First Source")
        update_frontmatter(vault / item.path, {"added": "2026-01-01"})
    queue = build_language_session(vault, 100)["queue"]
    assert len(queue) == NEW_PER_DAY
    assert [q["item"] for q in queue[:2]] == ["包子", "面包"]  # the older source first

    for q in queue:
        record(vault, q["item"], q["probe"], q["prompt"], q["answer"], "good")
    assert all(q["reason"] == "due for review" for q in build_language_session(vault, 100)["queue"])


def test_status_becomes_known_and_falls_back_on_a_miss(vault: Path):
    from pkb.cedict import load_dictionary
    from pkb.language import create_item

    create_item(vault, "包子", load_dictionary(vault / ".pkb"))
    store = LanguageReviewStore(vault)
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    statuses = []
    for _ in range(6):
        stats = store.stats("包子", t)
        t = stats.due if stats else t
        statuses.append(record(vault, "包子", "meaning", "?", "bāozi", "good", store=store, now=t)["status"])
    assert statuses[0] == "learning" and statuses[-1] == "known"
    r = record(vault, "包子", "meaning", "?", "", "again", store=store, now=t + timedelta(days=200))
    assert r["status"] == "learning"


@pytest.mark.asyncio
async def test_budget_is_shared_and_used_up(server, vault: Path):
    await server.pkb_capture("我想买两个包子。", "Breakfast Dialogue", collect=["包子"])
    for _ in range(30):
        await server.pkb_record_language_review("包子", "cloze", "?", "包子", "good", minutes=0.5)
    session = await server.pkb_review_session()
    assert session["queue"] == [] and "used up" in session["message"]
    session = await server.pkb_review_session(minutes=5)  # the learner asked for more
    assert "language" in session
