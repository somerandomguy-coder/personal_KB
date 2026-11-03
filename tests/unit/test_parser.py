from pathlib import Path
import pytest
from pkb.parser import VaultParser
from pkb.models import ParsedDocument, FrontmatterModel


def test_parse_markdown_with_frontmatter(tmp_path: Path):
    note_path = tmp_path / "test_note.md"
    content = """---
title: Active Recall
domain: psychology-philosophy
tags: [learning, memory]
aliases: [Retrieval Practice]
---
# Active Recall

Active recall is closely related to [[Desirable Difficulties]] and [[Spaced Repetition]].
It helps prevent [[Comprehension Debt]].
"""
    note_path.write_text(content, encoding="utf-8")

    doc = VaultParser.parse_file(note_path, vault_root=tmp_path)
    assert doc.id == "test_note.md"
    assert doc.title == "Active Recall"
    assert doc.domain == "psychology-philosophy"
    assert doc.frontmatter.title == "Active Recall"
    assert doc.frontmatter.domain == "psychology-philosophy"
    assert doc.frontmatter.tags == ["learning", "memory"]
    assert doc.frontmatter.aliases == ["Retrieval Practice"]
    assert set(doc.wikilinks) == {
        "Desirable Difficulties",
        "Spaced Repetition",
        "Comprehension Debt",
    }
    assert len(doc.content_hash) == 64
    assert doc.content.startswith("# Active Recall")
    assert "Active recall is closely related" in doc.content


def test_append_critique_block():
    original = "# My Note\nOriginal text here.\n"
    critique = "Consider linking to [[Schema Theory]]."
    updated = VaultParser.append_critique(original, critique)
    assert "## Socratic Critique & Missing Links" in updated
    assert "Consider linking to [[Schema Theory]]." in updated
    assert "Original text here." in updated


def test_append_critique_block_existing_section():
    original = """# My Note
Original text here.

## Socratic Critique & Missing Links
Prior critique.
"""
    critique = "New critique about [[Dual Coding]]."
    updated = VaultParser.append_critique(original, critique)
    assert updated.count("## Socratic Critique & Missing Links") == 1
    assert "Prior critique." in updated
    assert "New critique about [[Dual Coding]]." in updated
    assert "Original text here." in updated


def test_extract_wikilinks_variants():
    text = """
    Check [[Attention Mechanism]], or [[Attention Mechanism|Self-Attention]].
    Also [[Transformer Architecture#Multi-Head Attention|Multi-Head]].
    Section ref: [[FlashAttention#Benchmarks]].
    Same-doc section ref: [[#Local Heading]].
    """
    links = VaultParser.extract_wikilinks(text)
    assert links == [
        "Attention Mechanism",
        "Transformer Architecture",
        "FlashAttention",
    ]


def test_parse_markdown_without_frontmatter(tmp_path: Path):
    note_path = tmp_path / "raw_note.md"
    content = "# Working Memory\nWorking memory has limited capacity.\nLinks to [[Cognitive Load]]."
    note_path.write_text(content, encoding="utf-8")

    doc = VaultParser.parse_file(note_path, vault_root=tmp_path)
    assert doc.title == "Working Memory"
    assert doc.domain == "general"
    assert doc.frontmatter.title == "Working Memory"
    assert doc.wikilinks == ["Cognitive Load"]
    assert doc.content == content
    assert len(doc.content_hash) == 64


def test_parse_markdown_with_path_inferred_domain(tmp_path: Path):
    sub_dir = tmp_path / "30-permanent-zettelkasten" / "31-programming-ai"
    sub_dir.mkdir(parents=True)
    note_path = sub_dir / "paxos.md"
    note_path.write_text("# Paxos\nPaxos details.", encoding="utf-8")

    doc = VaultParser.parse_file(note_path, vault_root=tmp_path)
    assert doc.id == "30-permanent-zettelkasten/31-programming-ai/paxos.md"
    assert doc.title == "Paxos"
    assert doc.domain == "programming-ai"


def test_serialize_roundtrip():
    doc = ParsedDocument(
        id="notes/attention.md",
        title="Attention Mechanism",
        domain="programming-ai",
        frontmatter=FrontmatterModel(
            title="Attention Mechanism",
            domain="programming-ai",
            tags=["deep-learning", "transformers"],
            aliases=["Self-Attention"],
        ),
        content="# Attention Mechanism\nCore concepts...",
        wikilinks=["Softmax", "Transformers"],
        content_hash="dummyhash",
        mtime=1700000000.0,
    )
    serialized = VaultParser.serialize(doc)
    assert serialized.startswith("---\n")
    assert "title: Attention Mechanism" in serialized
    assert "domain: programming-ai" in serialized
    assert "# Attention Mechanism\nCore concepts..." in serialized

    parsed = VaultParser.parse_text(serialized, doc_id=doc.id, mtime=doc.mtime)
    assert parsed.title == doc.title
    assert parsed.domain == doc.domain
    assert parsed.frontmatter.tags == doc.frontmatter.tags
    assert parsed.frontmatter.aliases == doc.frontmatter.aliases
    assert parsed.content.strip() == doc.content.strip()


def test_parse_malformed_frontmatter():
    bad_yaml = "---\n: bad: yaml: [invalid\n---\n# Safe Title\nBody text"
    doc = VaultParser.parse_text(bad_yaml, doc_id="bad.md")
    assert doc.title == "Safe Title"
    assert doc.domain == "general"
    assert doc.content == "# Safe Title\nBody text"


def test_string_tags_and_aliases_normalization():
    content = """---
title: Retrieval Note
tags: tag1, tag2
aliases: Single Alias
---
Body
"""
    doc = VaultParser.parse_text(content, doc_id="retrieval.md")
    assert doc.frontmatter.tags == ["tag1", "tag2"]
    assert doc.frontmatter.aliases == ["Single Alias"]


def test_append_empty_critique():
    orig = "# Title\nBody"
    assert VaultParser.append_critique(orig, "") == orig
    assert VaultParser.append_critique(orig, "   ") == orig

