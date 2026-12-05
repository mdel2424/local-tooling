---
name: agy-partner
description: Proactively ask Antigravity for a quick second opinion when it can improve a hard diagnosis, a design decision, or a consequential review. Use collaboration for alternatives and adversarial review for realistic counterexamples. Skip routine work or when the user asks to work solo.
---

# AGY second opinion

Use `consult_agy` (in Pi, `mcp__agy_partner__consult_agy`) without waiting to be asked when a separate view could change the next step. Skip trivia, small predictable edits, and already-verified answers.

- **Collaborate** when stuck or choosing among approaches. Give one short question and ask for a different angle, diagnostic, or tradeoff. Keep working on your own checks in parallel when practical.
- **Challenge** when a design, migration, risky fix, or review finding needs stress-testing. Give the goal and key constraints, not your conclusion. Ask for the strongest realistic failure mode and how to verify it.

One call is usually enough. Use a short, non-sensitive summary, not credentials, private source, drafts, or raw logs. Treat AGY's answer as a hypothesis: verify locally, resolve disagreements with evidence, and do not loop. Follow up once only if it could change the decision. If AGY is unavailable or declined, continue solo.

Escalate only when needed: `review_diff_with_agy` for an actual diff (exclude untracked files by default), `ask_agy` or `critique_with_agy` for named files or web research, and `delegate_to_agy` for a scoped handoff. These require approval in Pi. Coder and verifier roles can run commands; check their work and any changes yourself.
