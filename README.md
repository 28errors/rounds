# Rounds

[![api](https://github.com/28errors/rounds/actions/workflows/api.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/api.yml)
[![web](https://github.com/28errors/rounds/actions/workflows/web.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/web.yml)
[![worker](https://github.com/28errors/rounds/actions/workflows/worker.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/worker.yml)
[![security](https://github.com/28errors/rounds/actions/workflows/security.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/security.yml)

> Working name — trademark/domain check pending.

Patrol and incident app for security teams. Guards scan patrol checkpoints and file
incident reports from their phones, even offline; supervisors get alerts when a round
is missed. Portfolio project, cloud-native stack, **fake data only** (invented sites,
checkpoints, guards, incidents).

## Stack

FastAPI (Python) · alert-worker (Java) · React PWA · PostgreSQL · Redis Streams

## Status

Phase 1 (API, database, auth) — **done** (suite green; live Docker Compose check deferred — see [`STATUS.md`](STATUS.md)).
Phase 2 (frontend PWA) — **done** (37 web tests + offline e2e green; camera path device-test pending — see [`STATUS.md`](STATUS.md)).
Phase 3 (Java alert-worker) — **done** (18 JUnit tests + full-stack demo: skipped/overdue rounds escalate guard → supervisors → admins; two replicas, no double alerts).
Phase 4 (CI/CD + security scanning) — **done** (four SHA-pinned pipelines: tests, lint, e2e, pip-audit, npm audit, gitleaks, Trivy image gates, OWASP dependency-check; canary-proven — see [`STATUS.md`](STATUS.md)).
Phase 5/6 prep (Helm chart, Prometheus/Grafana configs, SLOs + runbook) — **artifacts shipped** (helm lint/template green, `/metrics` live with 64 api tests; the live kind-cluster run is deferred until virtualization is enabled — see [`STATUS.md`](STATUS.md)).

## Run locally

```bash
cp .env.example .env                      # fill in values
docker compose -f deploy/compose/docker-compose.yml up -d   # requires Docker
cd api
py -3.12 -m venv .venv
./.venv/Scripts/python.exe -m pip install -e ".[dev]"
./.venv/Scripts/python.exe -m alembic upgrade head
./.venv/Scripts/python.exe -m uvicorn app.main:app --reload
```

Tests (no Docker needed — SQLite + fakeredis):

```bash
cd api && ./.venv/Scripts/python.exe -m pytest -q
```

## Honest state

`STATUS.md` records what is verified, what is deferred, and what is not covered.
Currently: the test suite runs everywhere; the live `docker compose up` acceptance is
deferred until virtualization is enabled on the dev machine.
