# Local tooling playbook

This is the workstation setup for Pi and Antigravity. Follow [the workstation guide](docs/pi-workstation.md).

- Never commit transcripts, auth files, trusted workspaces, or machine-specific paths. Keep session sync in a [separate private repository](docs/pi-sessions.md).
- Commit and push small, low-risk changes meant to be shared across laptop and desktop after verifying them. No need to ask first. Keep unrelated changes out of the commit, never force-push, and ask first if the scope or impact is unclear.
- Preview `python3 scripts/apply-pi.py --dry-run` before applying. Preserve existing user settings and unrelated links.
- Edit shared scripts, extensions, and skills here; installed copies are symlinks. Verify with `python3 -m unittest discover -s tests -v` and `node --test tests/*.test.mjs`.
