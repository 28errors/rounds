# Rounds

[![api](https://github.com/28errors/rounds/actions/workflows/api.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/api.yml)
[![web](https://github.com/28errors/rounds/actions/workflows/web.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/web.yml)
[![worker](https://github.com/28errors/rounds/actions/workflows/worker.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/worker.yml)
[![security](https://github.com/28errors/rounds/actions/workflows/security.yml/badge.svg)](https://github.com/28errors/rounds/actions/workflows/security.yml)

> Working name - trademark/domain check pending.

Patrol and incident app for security teams. Guards scan patrol checkpoints and file
incident reports from their phones, **even offline**; supervisors get alerts when a round
is missed. Portfolio project, cloud-native stack, **fake data only** (invented sites,
checkpoints, guards, incidents - no real company, client, or employer appears anywhere).

## Stack

FastAPI (Python) - alert-worker (Java 21) - React PWA - PostgreSQL - Redis Streams
Kubernetes (Helm) - Prometheus + Alertmanager + Grafana - GitHub Actions

## Status - phases 1-8 done, verified on a live cluster

Not just "tests pass". The whole stack was installed on a real `kind` cluster
(Kubernetes v1.34.0) and exercised end to end on 2026-12-03:

| Phase | What shipped | Evidence |
| --- | --- | --- |
| 1 API, DB, auth | FastAPI + SQLModel + Alembic, argon2, rotating refresh tokens with reuse detection, idempotent writes | 64 api tests; `docker compose up` live (migrate -> api -> worker) |
| 2 PWA | Offline-first React PWA: IndexedDB outbox, background sync, QR + manual scan entry | 37 web tests + Playwright offline e2e |
| 3 Alert-worker | Java 21 worker on Redis Streams: missed/overdue rounds escalate guard -> supervisor -> admin | 18 JUnit tests; live in-cluster, raised `round_missed` over real Redis |
| 4 CI/CD | Four SHA-pinned pipelines with Trivy/OWASP/pip-audit/npm-audit/gitleaks gates | All green, canary-proven (planted secrets and CVEs failed as designed) |
| 5 Kubernetes | Helm chart, 13 resources, alembic initContainer, non-root images | `helm lint --strict` clean; live install; **22/22 API checks** in-cluster |
| 6 Monitoring | `/metrics`, scrape config, two SLO alert rules, Alertmanager, Grafana dashboard | `promtool` 2 rules SUCCESS; **SLO-2 fired end to end** under load and reached the receiver |
| 7 Backup / HA | Restore drill, pod-kill recovery, load test with real numbers | dump 2.0 s / restore 0.7 s; pod-kill recovery 55 s; 144 req/s @ c=50 |
| 8 OpenShift + AI | OpenShift deployment-gap audit; local LLM evaluation (Granite 2B) | Analysis only (not executed); assistant evaluated, **deliberately not shipped** |

Full detail, including every gap and every number that is *not* yet proven, is in
[`STATUS.md`](STATUS.md).

## Docs

- [`STATUS.md`](STATUS.md) - what is verified vs deferred, per phase, with measurements
- [`docs/architecture.md`](docs/architecture.md) - components, data flow, trust boundaries
- [`docs/decisions/`](docs/decisions/) - ADRs (token design, idempotency, test strategy, ...)
- [`docs/threat-model.md`](docs/threat-model.md) - assets, actors, mitigations
- [`docs/slo.md`](docs/slo.md) - SLO definitions and what they actually measure
- [`docs/runbooks/`](docs/runbooks/) - alert response runbooks
- [`docs/openshift.md`](docs/openshift.md) - running this on OpenShift (audit, unexecuted)
- [`docs/ai-assistant.md`](docs/ai-assistant.md) - local model evaluation and why it is not shipped

## Run locally

```bash
cp .env.example .env                      # generate JWT_SECRET / WORKER_TOKEN
docker compose -f deploy/compose/docker-compose.yml up -d
# db + redis come up, a one-shot `migrate` runs alembic, then api (healthchecked) and worker
curl -s localhost:8000/healthz            # {"status":"ok"}
```

Seed demo data (fake users/sites/checkpoints/routes) into the compose database:

```bash
docker compose -f deploy/compose/docker-compose.yml \
  run --rm -v "$PWD/scripts:/scripts" --entrypoint python api /scripts/seed_data.py
```

Tests need no Docker (SQLite + fakeredis):

```bash
cd api && ./.venv/Scripts/python.exe -m pytest -q     # 64 tests
cd web && npm test                                    # 37 tests
cd alert-worker && mvn -q test                        # 18 tests
```

## Kubernetes

```bash
helm lint deploy/helm/rounds --strict
helm install rounds deploy/helm/rounds -n rounds --create-namespace
kubectl -n rounds get pods
```

## Honest state

`STATUS.md` is the source of truth for what is and is not proven. The current gaps, in
short: the GHCR pull path was never exercised from a cluster (images were built locally),
there is no Alertmanager paging integration, SLO measurements are handler-side (not
user-perceived), the OpenShift work is documentation only, the assistant is an evaluation
rather than a feature, and the camera scan path has only been tested by hand.
