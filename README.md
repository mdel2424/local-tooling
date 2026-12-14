# Local tooling

Portable Pi and Antigravity setup for my workstations. Keep transcripts, credentials, and trusted-workspace lists out of this repo.

```sh
python3 scripts/apply-pi.py --dry-run
python3 scripts/apply-pi.py --apply
```

- `pi` starts a session here; `pi -c` continues the latest one here; `presume` searches Pi/Codex sessions across projects.
- `agy` starts Antigravity here; `agy -c` continues the latest human session here (skipping Pi-delegated workers); `aresume` searches Antigravity sessions across projects; `async` syncs human Antigravity sessions to a private repo.
- [Pi workstation](docs/pi-workstation.md) · [Antigravity workstation & bridge](docs/agy-workstation.md) · [Desktop handoff](docs/desktop-handoff.md) · [Private Pi session sync](docs/pi-sessions.md)

Run the Python tests with `python3 -m unittest discover -s tests -v` and the Pi extension tests with `node --test tests/*.test.mjs` (Node 22+).
