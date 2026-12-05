---
name: agy-partner
description: Collaborate with Antigravity (agy) as an independent read-only cross-model partner via partner-mcp-agy for blind code reviews, architecture stress-testing, and literature review / research critiques.
---

# Antigravity (`agy`) Cross-Model Partner Protocol

Use the `partner-mcp-agy` MCP tools (`review_diff_with_agy`, `critique_with_agy`, `ask_agy`) for independent review and 2–3 rounds of cross-examination. In Pi the tools are prefixed `mcp__agy_partner__`; calls require interactive approval.

## Core Rules
- **Stay blind on Round 1:** Never lead `agy` toward your conclusions or paste defensive justifications on Round 1.
- **Verify locally before accepting:** Treat every finding from `agy` as a hypothesis until you verify it against actual code, tests, papers, or citations.
- **Cap debates at 3 rounds:** Reuse `conversation_id` via `ask_agy` to challenge or refine findings, and stop by Round 3 (when the tool includes a convergence note). Escalate unresolved tradeoffs directly to the user.
- **Read-only reviews:** `agy` uses plan mode for review, critique, and debate. Share only the files and diff scope needed; exclude untracked files unless the user wants them reviewed. You remain responsible for verification.

## Protocol 1: Code Review (Git Repositories)
1. **Round 1 — Blind Diff Review:**
   - Call `review_diff_with_agy(goal=..., cwd=..., ref=..., include_untracked=False, focus=...)`.
   - Provide only the concise `goal` and relevant `focus` areas (e.g., `["security", "edge-cases", "concurrency", "architecture"]`). Do not explain why you wrote the code that way.
2. **Local Verification:**
   - Inspect every file/line cited by `agy`. Separate confirmed defects from false positives or design tradeoffs.
3. **Rounds 2–3 — Targeted Debate (if needed):**
   - Call `ask_agy(prompt=..., cwd=..., conversation_id=<id>)` with concrete evidence (code snippets, invariants, test results) to push back on false positives or probe edge cases on real defects.
4. **Synthesize for the User:**
   - Fix confirmed issues (or propose fixes if in review-only mode).
   - Report: confirmed findings & resolutions, rejected false positives (briefly why), and any unresolved architectural tradeoffs needing the user's call.

## Protocol 2: Literature Review, Research & Technical Writing (Git or Non-Git Folders)
1. **Round 1 — Blind Critique:**
   - Call `critique_with_agy(objective=..., cwd=..., draft=..., files=[...], focus=..., enable_web_search=True)`.
   - Pass local PDFs, Markdown/LaTeX notes, or `.bib` files via `files` instead of pasting huge documents into `draft`.
   - Typical `focus` values: `["missing-literature", "unsupported-claims", "methodology-gaps", "counterarguments", "citation-accuracy"]`.
2. **Cross-Check Evidence:**
   - Verify suggested papers, citation claims, and methodology critiques against local notes and primary sources.
3. **Rounds 2–3 — Cross-Examination:**
   - Call `ask_agy(prompt=..., cwd=..., conversation_id=<id>, enable_web_search=True)` to test strongest counterarguments, check whether specific omitted works actually contradict the thesis, or refine methodological boundaries.
4. **Synthesize for the User:**
   - Present: **consensus points**, **verified literature/evidence gaps**, **unverified claims needing primary-source checks**, and **open disagreements** between models.

## Scoped delegation

Use `delegate_to_agy` only when explicitly asked to hand off a role (`orchestrator`, `explorer`, `coder`, or `verifier`). Give it the workspace and clear acceptance criteria. Coder and verifier mode can execute commands and change files. Inspect the resulting diff even on failure, verify tests independently, and record a short handoff summary with workspace-relative paths and next steps in the current session.
