# Local tooling

Portable Pi and Antigravity setup for my workstations. Keep transcripts, credentials, and trusted-workspace lists out of this repo.

```sh
python3 scripts/apply-pi.py --dry-run
python3 scripts/apply-pi.py --apply
```

- `xresume` opens the unified session picker (Pi by default; press `→` for Antigravity, `←` back to Pi, `Enter` to resume and sync your shell CWD).
- `pi` / `pi -c` / `presume` for Pi; `agy` / `agy -c` / `aresume` / `async` for Antigravity (`agy -c` skips Pi-delegated workers).
- [Pi workstation](docs/pi-workstation.md) · [Antigravity workstation & bridge](docs/agy-workstation.md) · [Desktop handoff](docs/desktop-handoff.md) · [Private Pi session sync](docs/pi-sessions.md)

Run the Python tests with `python3 -m unittest discover -s tests -v` and the Pi extension tests with `node --test tests/*.test.mjs` (Node 22+).
