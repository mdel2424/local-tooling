# Local tooling

Portable Pi and Antigravity setup for my workstations. Keep transcripts, credentials, and trusted-workspace lists out of this repo.

```sh
python3 scripts/apply-pi.py --dry-run
python3 scripts/apply-pi.py --apply
```

- `pi` starts a session here; `pi -c` continues the latest one here.
- `presume` searches sessions across projects.
- [Workstation setup](docs/pi-workstation.md) · [Desktop handoff](docs/desktop-handoff.md) · [Private session sync and recovery](docs/pi-sessions.md)

Run the Python tests with `python3 -m unittest discover -s tests -v` and the Pi extension tests with `node --test tests/*.test.mjs` (Node 22+).
