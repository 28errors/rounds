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

Phases 1 to 8 are done and the status file stays honest about the rest. In short:

- the API, database and auth, with rotating refresh tokens and idempotent writes (64 tests,
  96% line coverage)
- the offline-first PWA, with an IndexedDB outbox and an e2e that goes offline and back
  (37 tests plus Playwright)
- the Java worker, escalating missed rounds to guard, supervisor and admins without
  duplicate alerts (18 tests, proven with two replicas, with the caveat noted in
  `STATUS.md`)
- four CI pipelines with lint, tests, pip-audit, npm audit, Trivy, OWASP and gitleaks, all
  canary-proven
- a Helm chart that installs on a real kind cluster, running migrations from an
  initContainer before the api starts
- Prometheus scraping the api, two SLO rules that were observed firing, Alertmanager
  delivering them to a webhook receiver, and a Grafana dashboard
- a backup and restore drill, a pod kill, and load and soak tests with the numbers recorded

`STATUS.md` has the measurements, including the parts that failed.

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

## Docs

- `STATUS.md`: what is verified, what is not, with the numbers
- `docs/architecture.md`: components and data flow
- `docs/decisions/`: four ADRs covering tokens, idempotency, test strategy and the event
  stream
- `docs/threat-model.md`: assets, actors, mitigations
- `docs/slo.md`: the two SLOs and what they do not measure
- `docs/runbooks/alert-response.md`: what to do when one fires
- `docs/openshift.md`: what would change on OpenShift (analysis, not executed)
- `docs/ai-assistant.md`: a local model evaluated, and why it was not shipped
- `docs/failures.md`: every defect and dead end, with its cause and fix

## Honest state

The gaps are listed in `STATUS.md` rather than here, because the list keeps changing. The
short version: images were built locally rather than pulled from GHCR, the alert receiver is
a dev sink rather than paging, the SLOs measure handler time rather than what a user feels,
the OpenShift work is a document, the assistant is an evaluation, and the camera scan path
has only been tried by hand.
