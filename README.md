# Rounds

[![api](https://github.com/28errors/rounds/actions/workflows/api.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/api.yml)
[![web](https://github.com/28errors/rounds/actions/workflows/web.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/web.yml)
[![worker](https://github.com/28errors/rounds/actions/workflows/worker.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/worker.yml)
[![security](https://github.com/28errors/rounds/actions/workflows/security.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/security.yml)

> Working name. The trademark and domain check is still open.

A patrol app for security teams. Guards scan checkpoints on their phone, including with no
signal, and file incident reports that sync later. Supervisors hear about it when a round is
missed. All sites, guards and incidents in here are invented; no real company or person
appears anywhere.

FastAPI, PostgreSQL and Redis Streams on the server, a Java worker for escalation, and a
React PWA for the phone. Ships as containers, runs on Kubernetes, exposes Prometheus
metrics and two SLOs.

## What works

- the API, database and auth, with rotating refresh tokens and idempotent writes (64 tests,
  96% line coverage)
- the offline-first PWA, with an IndexedDB outbox and a Playwright test that goes offline and
  comes back (37 unit tests)
- the Java worker, escalating missed rounds to guard, supervisor and admins without duplicate
  alerts (18 tests)
- four CI pipelines with lint, tests, pip-audit, npm audit, Trivy, OWASP and gitleaks
- a Helm chart that installs on a kind cluster and runs migrations before the api starts
- Prometheus scraping the api, two SLOs, alerts delivered through Alertmanager, and a Grafana
  dashboard
- a backup and restore drill, a pod kill, and load and soak runs


## Run it

Docker Compose starts the database, the cache, a one-shot migration, the api and the worker:

```bash
cp .env.example .env      # generate JWT_SECRET and WORKER_TOKEN
docker compose -f deploy/compose/docker-compose.yml up -d
curl -s localhost:8000/healthz
```

Seed some fake data into that database:

```bash
docker compose -f deploy/compose/docker-compose.yml \
  run --rm -v "$PWD/scripts:/scripts" --entrypoint python api /scripts/seed_data.py
```

The tests need no Docker. They run on SQLite with fakeredis:

```bash
cd api && ./.venv/Scripts/python.exe -m pytest -q
cd web && npm test
cd alert-worker && mvn -q test
```

## Not finished

Images were built locally rather than pulled from GHCR. The alert receiver is a dev sink, not
paging. The SLOs measure handler time rather than what a user feels. The camera scan path has
only been tried by hand. The incident drafting assistant was evaluated and left out.

