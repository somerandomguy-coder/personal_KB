from pathlib import Path
import re
import yaml
from pkb.parser import VaultParser
from pkb.sync_ledger import SyncLedger

TEMPLATE = Path(__file__).resolve().parents[2] / "src" / "pkb" / "vault_template"


def test_vault_structure_exists():
    vault = TEMPLATE
    assert vault.is_dir(), "vault template directory must exist"

    required_dirs = [
        vault / "00-index",
        vault / "10-raw-sources",
        vault / "10-raw-sources" / "assets",
        vault / "20-scratchpad-pretests",
        vault / "30-permanent-zettelkasten",
        vault / "30-permanent-zettelkasten" / "31-programming-ai",
        vault / "30-permanent-zettelkasten" / "32-psychology-philosophy",
        vault / "30-permanent-zettelkasten" / "33-languages",
        vault / "40-syntheses-and-reviews",
    ]
    for d in required_dirs:
        assert d.is_dir(), f"Required directory {d} does not exist"

    required_gitkeeps = [
        vault / "10-raw-sources" / "assets" / ".gitkeep",
        vault / "20-scratchpad-pretests" / ".gitkeep",
        vault / "30-permanent-zettelkasten" / "31-programming-ai" / ".gitkeep",
        vault / "30-permanent-zettelkasten" / "32-psychology-philosophy" / ".gitkeep",
        vault / "30-permanent-zettelkasten" / "33-languages" / ".gitkeep",
        vault / "40-syntheses-and-reviews" / ".gitkeep",
    ]
    for gk in required_gitkeeps:
        assert gk.is_file(), f"Required .gitkeep file {gk} does not exist"


def test_root_pedagogical_contracts():
    vault = TEMPLATE
    agents_md = vault / "AGENTS.md"
    claude_md = vault / "CLAUDE.md"

    assert agents_md.is_file(), "template AGENTS.md must exist"
    assert claude_md.is_file(), "template CLAUDE.md must exist"

    agents_content = agents_md.read_text(encoding="utf-8")
    claude_content = claude_md.read_text(encoding="utf-8")

    # CLAUDE.md must import AGENTS.md (single source of truth) rather than duplicate it
    assert re.search(r"^@AGENTS\.md\s*$", claude_content, re.MULTILINE), (
        "CLAUDE.md must import the contract with an '@AGENTS.md' line"
    )

    for name, content in [("AGENTS.md", agents_content)]:
        # Socratic tutoring & Inverted LLM Wiki Rule
        assert "Inverted LLM Wiki Rule" in content, f"{name} must state Inverted LLM Wiki Rule"
        assert "30-permanent-zettelkasten" in content, f"{name} must reference 30-permanent-zettelkasten"
        assert "Socratic" in content, f"{name} must enforce Socratic tutoring"

        # Phase 1 & 2 scaffolding
        assert "20-scratchpad-pretests" in content, f"{name} must reference 20-scratchpad-pretests"
        assert "Contrasting Cases" in content or "contrasting cases" in content.lower(), f"{name} must mention contrasting cases"
        assert "Wharton" in content or "Level 1" in content or "L1-L3" in content, f"{name} must specify Wharton progressive hints"

        # Domain contracts
        assert "programming-ai" in content or "Programming & AI" in content, f"{name} must specify programming-ai domain"
        assert "psychology-philosophy" in content or "Psychology & Philosophy" in content, f"{name} must specify psychology-philosophy domain"
        assert "languages" in content or "Language Learning" in content, f"{name} must specify language learning domain"
        assert "CAAM" in content or "Argument Map" in content, f"{name} must mention CAAM / Argument Mapping"
        assert "Nation" in content or "Four Strands" in content or "4 Strands" in content, f"{name} must mention Paul Nation's 4 strands"

        # Cognitive access control policies
        assert "Access Policies" in content or "Permission" in content, f"{name} must include access policies"
        assert "10-raw-sources" in content, f"{name} must include 10-raw-sources policy"
        assert "40-syntheses-and-reviews" in content, f"{name} must include 40-syntheses-and-reviews policy"


def test_starter_index_files():
    vault = TEMPLATE
    start_here = vault / "00-index" / "00-start-here.md"
    index_md = vault / "00-index" / "index.md"
    log_md = vault / "00-index" / "log.md"

    assert start_here.is_file(), "00-start-here.md must exist"
    assert index_md.is_file(), "index.md must exist"
    assert log_md.is_file(), "log.md must exist"

    start_text = start_here.read_text(encoding="utf-8")
    assert "start-here" in start_text.lower() or "welcome" in start_text.lower() or "master" in start_text.lower()
    assert "31-programming-ai" in start_text
    assert "32-psychology-philosophy" in start_text
    assert "33-languages" in start_text

    index_text = index_md.read_text(encoding="utf-8")
    assert "programming-ai" in index_text.lower() or "programming" in index_text.lower()
    assert "psychology" in index_text.lower() or "philosophy" in index_text.lower()
    assert "language" in index_text.lower()

    log_text = log_md.read_text(encoding="utf-8")
    assert "timeline" in log_text.lower() or "log" in log_text.lower() or "audit" in log_text.lower()


def test_skills_exist_and_conform_to_spec():
    skills_dir = TEMPLATE / ".claude" / "skills"
    assert skills_dir.is_dir(), "template .claude/skills directory must exist"

    skills = {
        "bridge-concept": [
            "Structure-Mapping",
            "systematicity",
            "base domain",
            "target domain",
            "pkb_bridge_concept",
        ],
        "contrasting-cases": [
            "contrasting cases",
            "20-scratchpad-pretests",
            "hypothesis",
            "minimal variation",
        ],
        "argument-map-audit": [
            "CAAM",
            "co-premise",
            "rebuttal",
            "enthymeme",
        ],
        "language-i-plus-1": [
            "Four Strands",
            "i+1",
            "comprehensible input",
            "Swain",
            "output",
        ],
    }

    frontmatter_re = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)

    for skill_name, required_keywords in skills.items():
        skill_file = skills_dir / skill_name / "SKILL.md"
        assert skill_file.is_file(), f"Skill file {skill_file} must exist"

        content = skill_file.read_text(encoding="utf-8")

        # Verify YAML frontmatter
        fm_match = frontmatter_re.match(content)
        assert fm_match is not None, f"Skill {skill_name}/SKILL.md must have YAML frontmatter"

        fm_data = yaml.safe_load(fm_match.group(1))
        assert isinstance(fm_data, dict), f"Frontmatter in {skill_name} must parse to a dict"
        assert "name" in fm_data, f"Skill {skill_name} frontmatter must have 'name'"
        assert "description" in fm_data, f"Skill {skill_name} frontmatter must have 'description'"
        assert fm_data["name"] == skill_name, f"Skill name in frontmatter must match '{skill_name}'"

        # Check for required conceptual keywords
        content_lower = content.lower()
        for kw in required_keywords:
            assert kw.lower() in content_lower, (
                f"Skill {skill_name}/SKILL.md must contain keyword '{kw}'"
            )


def test_vault_scaffold_parser_and_ledger_integration(tmp_path: Path):
    vault = TEMPLATE
    start_here = vault / "00-index" / "00-start-here.md"

    # VaultParser handles starter files
    doc = VaultParser.parse_file(start_here, vault_root=vault)
    assert doc.id.replace("\\", "/") == "00-index/00-start-here.md"
    assert doc.title != ""

    # Sync ledger scans the vault cleanly
    ledger = SyncLedger(tmp_path / "ledger.db")
    added, modified, deleted = ledger.scan_and_diff(vault)
    # The starter files (00-start-here.md, index.md, log.md) should be detected as added
    added_ids = [d.id.replace("\\", "/") for d in added]
    assert "00-index/00-start-here.md" in added_ids
    assert "00-index/index.md" in added_ids
    assert "00-index/log.md" in added_ids
