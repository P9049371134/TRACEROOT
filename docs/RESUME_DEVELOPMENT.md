# Resuming Development

1. Clone the public repo: `git clone https://github.com/P9049371134/TRACEROOT.git`
2. If restoring your private factory snapshot, download the encrypted release asset from `P9049371134/TRACEROOT-Backup`, decrypt with `gpg --decrypt`, and follow [RESTORE.md](./RESTORE.md).
3. Otherwise follow [SETUP.md](../SETUP.md) for a fresh Docker Compose installation with optional fictional sample data (`seed_commercial_scenario.py`).
4. Review [PROJECT_STATUS.md](../PROJECT_STATUS.md) and [ROADMAP.md](../ROADMAP.md) for next priorities.
5. Check baseline tests (`pytest -q` + `vitest run`) before starting new feature branches.
