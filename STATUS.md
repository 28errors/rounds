# Rounds — build status

Updated after every phase gate. A phase is done only when its checklist is green and
honestly reported.

| Phase | Scope | State |
|---|---|---|
| 1 | API, database, auth | 🚧 in progress |
| 2 | Frontend PWA | pending |
| 3 | Java alert-worker | pending — needs JDK 21 + Maven install first |
| 4 | CI/CD + security scanning | pending |
| 5 | Kubernetes (kind) | pending — needs Docker/virtualization |
| 6 | Monitoring (Prometheus/Grafana) | pending |
| 7 | Backup, recovery, HA | pending |
| 8 | Optional (OpenShift / AI assistant) | pending |

## How to run right now

- Tests: `cd api && ./.venv/Scripts/python.exe -m pytest -q` — SQLite + fakeredis, no
  Docker required.
- Live `docker compose -f deploy/compose/docker-compose.yml up` acceptance:
  **deferred** — virtualization is disabled on the dev machine (VM Platform enable is
  the owner's action). The compose files exist and are review-verified, but have not
  been executed against real Postgres/Redis yet. This flag is cleared here once that
  run passes.

## Known issues / honest gaps

- Compose live verification pending (above).
- Machine JDK is 1.8 and Maven is absent — Phase 3 requires Temurin JDK 21 + Maven
  (free; owner confirmation planned per project ground rules).
- gitleaks runs locally before every push (binary outside the repo at
  `../rounds-orchestration/bin/gitleaks.exe`) until CI has it (Phase 4).
- "Rounds" is a working name: trademark/domain check is the owner's open task.
