@AGENTS.md

## Claude Code wiring

- The `pkb` MCP server is declared in `.mcp.json`; its tools appear as `mcp__pkb__<tool>`.
- Skills live in `.claude/skills/`.
- `.mcp.json` sets `PKB_ACTOR=claude-code`, so history credits Claude Code's changes to it.
- `.claude/settings.json` enforces the access policy above: edits to `10-raw-sources/` and `50-reviews/` are denied (reviews are written only through the review tools), hand edits to `20-scratchpad-pretests/`, `30-concepts/` and the contract files ask first. The concept tools change only frontmatter and run without a prompt.
