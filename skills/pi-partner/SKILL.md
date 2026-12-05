---
name: pi-partner
description: Ask Pi's configured model for an independent code, architecture, or document review from Antigravity via partner-mcp-pi.
---

Use `pi-partner` rather than `codex-partner` when the user asks for their Pi partner. Obtain approval before sending private drafts, code, or diffs to the model configured in Pi. Never send credentials or include unrelated files.

1. Start blind: use `review_diff_with_pi` with the goal, ref, and desired focus (exclude untracked by default); `critique_with_pi` with an inline draft or explicit UTF-8 files; or `ask_pi` for a narrowly framed second opinion. Do not give Pi your own conclusions first.
2. Verify each claim locally. Pi gets only the supplied evidence and cannot inspect the filesystem, run checks, or browse. Extract PDF/Office text locally if it is needed.
3. Use `ask_pi` with the returned `session_id` and the original `cwd` for rounds 2–3. Provide the exact evidence for disagreements. Report confirmed findings and open tradeoffs, not unverified claims.

This uses the provider and model selected in Pi's settings (or the server's operator-configured model override). Debate IDs are temporary and are lost when the MCP server restarts. For independent web search, use AGY's search or the tool the user has approved for that job.
