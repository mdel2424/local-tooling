# Local tooling playbook

This is the workstation setup for Pi and Antigravity. Follow [the workstation guide](docs/pi-workstation.md).

- Never commit transcripts, auth files, trusted workspaces, or machine-specific paths. Keep session sync in a [separate private repository](docs/pi-sessions.md).
- Preview `python3 scripts/apply-pi.py --dry-run` before applying. Preserve existing user settings and unrelated links.
- Edit shared scripts, extensions, and skills here; installed copies are symlinks. Verify with `python3 -m unittest discover -s tests -v` and `node --test tests/*.test.mjs`.
