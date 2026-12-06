@AGENTS.md

## Claude Code wiring

- The `pkb` MCP server is declared in `.mcp.json`; its tools appear as `mcp__pkb__<tool>`.
- Skills live in `.claude/skills/`.
- `.claude/settings.json` enforces the access policy above: edits to `10-raw-sources/` are denied, edits to `20-scratchpad-pretests/`, `30-permanent-zettelkasten/` and the contract files ask first.
