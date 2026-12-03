# Rounds: build status

What is verified, what is not, and the numbers behind both. A phase counts as done only
when its checks run green and anything still unproven is written down here.

## Where it stands

| Phase | Scope | State |
|---|---|---|
| 1 | API, database, auth | done. Suite green, compose stack runs live |
| 2 | Frontend PWA | done. 37 web tests and the offline e2e pass; camera path still needs a phone |
| 3 | Java alert-worker | done. 18 JUnit tests plus a two-replica demo with no duplicate alerts |
| 4 | CI/CD and security scanning | done. Four pipelines green, canary-proven |
| 5 | Kubernetes (kind) | done. Live install on k8s 1.34.0, 22/22 API checks in cluster |
| 6 | Monitoring (Prometheus, Grafana) | done. promtool clean, SLO-2 fired and delivered |
| 7 | Backup, recovery, HA | done. Restore drill, pod-kill, load test, all timed |
| 8 | OpenShift and AI assistant | done as documents. Neither was executed or shipped |

## Phase 1: api, database, auth

`pytest -q` in `api/` runs the suite green: health, login with refresh rotation and reuse
detection, login rate limiting, patrol rounds with scan validation and idempotency,
incidents, first-ack-wins alarms, the seed and QR scripts, and one cross-router journey
(login, round, scans, complete, incident, alarm ack, token rotation).

`alembic upgrade head` creates all 13 tables on a fresh SQLite file (12 from the initial
migration plus the notification table added in 0002), and `alembic check` reports no drift
between the models and the migration. `uvicorn app.main:app` serves the mounted routers.
Every push goes through the gitleaks guard first.

Coverage was measured on 2026-12-03 with `pytest --cov=app`: 96% of 839 statements,
35 missed, across 64 tests. `core/db.py` is the weakest file at 55% because it is engine
and session plumbing; every router is at 93% or better.

## Phase 2: frontend PWA

`npm test` runs 37 unit and component tests: the api client with single-flight silent
refresh, the outbox, the sync engine including a 50-scan mid-sync drop, the scan, login,
dashboard and guard screens, the sync badge, and dashboard polling.

`npx playwright test` runs the offline e2e against the real stack (uvicorn, SQLite, a
fakeredis TCP server, vite dev): login, go offline, take a manual-entry scan, confirm it
is queued in IndexedDB and absent from the server, reconnect, wait for sync, then confirm
exactly one scan row exists server-side and a reload is still logged in. `npm run build`
produces the bundle and service worker.

On the API side this phase brought the suite to 56 tests, adding the read models (active
round, rounds listing) and the scan-by-token endpoint, which shares the scan validation
path rather than duplicating it.

## Phase 3: Java alert-worker

The API suite reached 62 tests, including notifications, the internal-token endpoints and
the enriched `round.started` event. Migration 0002 adds the notification table.

The worker has 18 JUnit tests running against a fake clock: deadline tracking, escalation
levels, duplicate events, restart recovery. The fat jar builds.

`scripts/demo_alerts.py` is the full-stack demo: uvicorn, SQLite, a fakeredis TCP server
and two worker replicas. A round completed with a skipped checkpoint and a round left
overdue both produce a level-1 notification to the guard immediately, level 2 to the
supervisor inside the window, and level 3 to the admins after the next timeout. Across
both replicas each notification arrives exactly once.

One caveat, found by running the demo twice and seeing it pass then fail: round state
lives in memory inside each replica, while the consumer group is shared. If the group
hands one round's events to different replicas, the replica that sees `round.completed`
has no record of that round, returns nothing, and the missed-round escalation is skipped.
The demo is therefore flaky when two replicas are running, which is what happens roughly
one run in two. The chart runs a single worker replica by default and is not affected.
See the gaps section.

## Phase 4: CI/CD and security scanning

Four GitHub Actions workflows, all actions SHA-pinned:

- `api`: ruff, 62 pytest, pip-audit (no known vulnerabilities), image build, Trivy
  HIGH/CRITICAL gate, push to GHCR.
- `web`: eslint, 37 vitest, npm audit (clean), production build, Playwright offline e2e,
  image, Trivy, GHCR.
- `worker`: 18 JUnit, OWASP dependency-check failing at CVSS 7 or above, image, Trivy,
  GHCR.
- `security`: gitleaks over the full history on every push and pull request, about 13s.

Green runs take api 2m27s, web 1m44s, worker 6m11s (the first run includes the full NVD
download) and security 12s. The gates found real problems on the first run rather than
passing vacuously: CI failed on stale OS layers in the official base images (zlib
CVE-2026-85091 among others) and on netty and jackson CVEs inside the worker jar. The fix
was build-time OS upgrades in all three Dockerfiles plus jackson 2.21.7 and a netty-bom
4.1.137.Final pin.

The canary proof is pull request #1, closed unmerged. A random AKIA-style key planted on
the branch failed gitleaks in 11 seconds, a planted vulnerable dependency failed the web
audit gate, and the untouched pipelines stayed green around them. The parent run before
shipping had ruff clean, 62 plus 37 plus 18 tests green, actionlint clean on all four
workflows, npm audit at 0, the gitleaks guard clean and the local e2e passing.

## Phase 5 and 6: chart and monitoring artifacts

The Helm chart in `deploy/helm/rounds` passed `helm lint --strict` with 0 failures and
renders 13 resources: three deployments, five services, two PVCs, a configmap, a secret
and the optional ingress. Setting `secrets.existingSecret` drops the generated secret and
repoints everything at the existing one. The api initContainer runs `alembic upgrade head`
before uvicorn starts.

A child working on the chart caught something the earlier phases had missed: the api
Dockerfile shipped the package and app code but not `alembic.ini` or `migrations/`, so its
own initContainer would have failed on first boot. Both are in the image now. Redis runs
`appendonly` on a PVC so queued events survive a restart.

`/metrics` comes from prometheus-fastapi-instrumentator, is mounted in `create_app` and is
excluded from the OpenAPI schema. The suite is at 64 tests and pip-audit is still clean
with the new dependencies.

The monitoring artifacts are a scrape job for `rounds-api:8000` every 15s, two SLO rules
(availability below 99% for 10m as critical, P95 above 500ms for 10m as warning), a
Grafana dashboard, `docs/slo.md` and the alert-response runbook. At this point they were
shape-validated only, and the gaps were recorded rather than assumed away.

## Phase 5, 6 and 7: what the live cluster actually showed

Everything below ran on 2026-12-03 in WSL2 Ubuntu 26.04 with Docker 29.1.3
(cgroup=systemd, overlay2) running inside the distro, no Docker Desktop, against a real
kind cluster (kind 0.30.0, Kubernetes 1.34.0, one control-plane node). The numbers are
measurements from this machine, not estimates.

**Install.** `helm lint --strict` reported 0 failures, `helm template` rendered 13
resources, and `helm install` succeeded. The api initContainer ran `alembic upgrade head`
against real PostgreSQL, the log showing `Context impl PostgresqlImpl`, and then uvicorn
served while the kubelet probes got 200s from `/healthz` and `/readyz`. All five
application pods reached `Running 1/1`.

**Live API journey, 22 checks, all passing.** Driven through a NodePort, so requests went
node to kube-proxy to pod, against real Postgres and Redis:

- anonymous `GET /sites` returns 401, and a guard cannot reach the internal worker API
- login, sites, routes, start a round, three scans, complete with one checkpoint
  deliberately skipped: `status=completed` and no active round left behind
- the same `client_id` posted three times returns the same scan row each time
- a supervisor ack returns 200, a second ack returns 409, a guard ack returns 403
- the same incident `client_id` twice returns the same incident id
- the Java worker, reading the real Redis stream, escalated the skipped checkpoint and the
  `round_missed` notification was in `GET /notifications`

**Monitoring.** `promtool check rules` returned `SUCCESS: 2 rules found`, which was the
check deferred since phase 5. The scrape target reported `up`, both rules reported
`health=ok` and evaluated every 15s, and the API does emit the series the rules reference
(`http_requests_total{status="2xx"}` and `http_request_duration_seconds_bucket`). Under
load `SLO2_ApiLatencyP95` went inactive, then pending, then firing, which proves the alert
path on real data rather than on parsed YAML. Grafana 13.3.2 came up healthy with the
Prometheus datasource provisioned and the Rounds API dashboard imported into a Rounds
folder.

**Phase 7 drills.**

- Backup and restore: `pg_dump -Fc` took 2.0s and produced 28,803 bytes. Truncating every
  table left 0 rows. `pg_restore --data-only` took 0.7s and the counts came back to
  users=3, sites=2, checkpoints=8, routes=2. The only wart is a duplicate-key warning on
  `alembic_version`, which is expected when restoring data into an existing schema.
- Pod kill: deleting the api and worker pods had both recreated and Ready in 55s, and the
  worker rejoined the `rounds-worker` consumer group and kept consuming. No crash loop, no
  data loss.
- Load, using a stdlib HTTP/1.1 generator over the NodePort. The harness opens one TCP
  connection per request, so these are a floor: `/healthz` did 75 req/s at concurrency 5
  and 144 req/s at concurrency 50 (p50 317ms, p95 619ms, p99 704ms, all 200s). `/readyz`
  did 23 req/s at concurrency 20 (p50 861ms, p95 1163ms) because every request pings
  Postgres and Redis. No 5xx at any concurrency.
- Soak: 13 minutes at concurrency 20 on `/readyz` gave 30,404 requests, all 200, 39 req/s,
  p50 313ms, p95 1101ms, p99 1352ms, max 2608ms, with no pod restarts. This is the run
  that carried SLO-2 through its 10-minute window into firing.

**The second soak found a real bug.** It ran 48,012 attempts and 7,503 of them failed at
the connection level, 15.6%, while Prometheus recorded zero 5xx and SLO-1 stayed green.
The api pod had restarted: the chart's probes had no `timeoutSeconds`, so they inherited
the 1-second default, and under load three liveness timeouts killed a healthy container
(`Container api failed liveness probe, will be restarted`). Adding a 3s timeout and making
liveness patient (`periodSeconds: 30`, `failureThreshold: 5`) fixed it. The same 60
concurrency load then produced 0 restarts and 0.38% failed requests, 71 of 18,745, with
max latency 1.1s instead of 5.5s. Requests that never reach a handler are invisible to the
app's metrics, which is why the SLOs stayed green throughout. `docs/slo.md` explains what
those SLOs do and do not measure.

**One deviation worth naming.** The images were built locally in the distro and loaded
with `kind load` rather than pulled from GHCR, because the local `gh` token has `repo`,
`workflow`, `gist` and `read:org` but not `read:packages`. The chart is untouched: the
built images carry its exact refs (`ghcr.io/28errors/rounds-{api,web,worker}:main`, with
`pullPolicy: IfNotPresent`). Building them exercised the Dockerfiles for real, giving
images of 224MB, 78.7MB and 308MB.

The web image was also checked from outside: `GET /` returns 200 with the 509-byte shell,
the 306KB JS bundle loads, and `/sw.js` returns 200.

The Prometheus and Grafana manifests live outside this repo, in the orchestration
directory, and mount `deploy/monitoring/*.yml` through ConfigMaps so the committed files
stay the single source of truth. Committing a `deploy/monitoring/k8s/` manifest set is an
option, not something this repo claims.

## Phase 8: two documents, nothing running

`docs/openshift.md` is a deployment gap audit and says so in its first line. OpenShift's
default `restricted-v2` SCC gives containers an arbitrary UID, no capabilities and no
ability to bind ports below 1024, which breaks three things here: nginx listens on 80, the
official postgres and redis images expect to `chown` their volumes, and the api and worker
images set a fixed `USER` that OpenShift overrides. The document lists each gap with the
change it needs (unprivileged nginx on 8080, fsGroup or bitnami images, a Route instead of
an Ingress, a GHCR pull secret). Nothing in it ran against a cluster.

`docs/ai-assistant.md` is a measured evaluation of a local model, and no assistant ships.
`granite3.1-dense:2b` ran under Ollama (1.6GB download, 2.0GB resident, 100% GPU on the
4GB RTX 3050 Ti in this laptop, no account) against a read-only snapshot of the cluster.
It generated at 86.1 tok/s but took 83.2s for a 1,055-token prompt, so ingestion is the
cost and the design has to send an aggregate rather than a dump. It refused correctly on
an absent site, answering "not in data" in 0.9s. It also fabricated a join: it reported
round `d1e0fd05` as being at Northgate Plaza when the database shows both rounds belong to
Harborview Offices. Every id it printed was real, only the relationship was invented,
which is the failure that survives an id check.

Those findings set the requirements for any future attempt (pre-joined rows with
provenance, an id on every claim, the refusal instruction kept, server-side aggregation,
an eval harness before shipping). They are also why there is no assistant endpoint, no
prompt and no model anywhere in the application. The assistant stays read-only by design:
no AI path may write to the database.

## How to run it

API and data:

```bash
cp .env.example .env                      # set JWT_SECRET + WORKER_TOKEN
cd api
py -3.12 -m venv .venv
./.venv/Scripts/python.exe -m pip install -e ".[dev]"
DATABASE_URL=sqlite:///./dev.db ./.venv/Scripts/python.exe ../scripts/seed_data.py
./.venv/Scripts/python.exe -m uvicorn app.main:app --reload
```

Web, in a second terminal:

```bash
cd web
npm install
npm test                                   # 37 unit/component tests
npx playwright test                        # offline e2e (first run: npx playwright install chromium)
npm run dev                                # PWA dev server on http://localhost:5173
```

Worker, which needs JDK 21 and Maven:

```bash
export JAVA_HOME="/path/to/jdk-21"
export PATH="$JAVA_HOME/bin:$PATH"
cd alert-worker
mvn -q test                                      # 18 worker tests
cd ../api && ./.venv/Scripts/python.exe ../scripts/demo_alerts.py   # full-stack demo
```

## Known issues and honest gaps

Closed items stay listed, because closing them changed the code. `docs/failures.md` is the
full catalogue of every defect and dead end hit while building this, including the ones that
are closed, with the cause and the fix for each.

- Compose verification is closed. `docker compose up` now runs db, redis, a one-shot
  `migrate` service running alembic 0001 then 0002, the api and the worker. Running it for
  the first time found two bugs review had missed. The api inherited `DATABASE_URL` and
  `REDIS_URL` from `.env`, which point at `localhost`, with no override, so inside the
  container it would have talked to itself; the worker had always overridden its URLs,
  which is why nobody noticed. And there was no migration step at all, so `up` produced a
  healthy-looking API on an empty database. The fix was a `migrate` service with the api
  gated on `service_completed_successfully`, mirroring the chart, plus the api healthcheck
  this file had lacked and `worker: depends_on: api: service_healthy`. Verified with 12
  live checks and the compose worker raising `round_missed` over real Redis.
- Alertmanager is wired. The SLO rules used to fire into nothing.
  `deploy/monitoring/alertmanager.yml` adds a route and a webhook receiver with
  `send_resolved`, `prometheus.yml` gained the `alerting:` block pointing at
  `alertmanager:9093`, and Alertmanager runs in the cluster. `amtool check-config` reports
  SUCCESS with one receiver and Prometheus lists it as active. Delivery was proven rather
  than configured: a synthetic `DrillSynthetic` alert reached the sink pod as
  `WEBHOOK status=firing alerts=['DrillSynthetic']` and its resolution arrived as
  `status=resolved`.
- The whole chain was then captured in one run with a keep-alive generator at 100
  concurrent connections: 802s, 66,172 requests, all 200, 82 req/s, client-side p95 2.37s.
  Server-side p95 reached 1.0s, `SLO2_ApiLatencyP95` went pending then firing (active from
  17:22:07Z, firing from 17:32:07Z), Alertmanager showed it active, and the sink logged
  `WEBHOOK status=firing alerts=['SLO2_ApiLatencyP95']`. The earlier generator opened a
  connection per request, so its timing was mostly accept-queue wait (clients saw 700 to
  900ms against a 0.48s handler p95); holding connections open moved the number the alert
  is actually defined on.
- The receiver is a dev sink pod that logs webhook payloads. It proves delivery, it is not
  paging. There is no on-call routing, no inhibition rules and no notification templates;
  swapping `receivers[0].webhook_configs[0].url` for Slack, PagerDuty or Teams is the whole
  change.
- Real Redis is covered. Consumer group and dedupe behaviour was verified against a
  fakeredis TCP server, and both the compose stack and the kind cluster have since run the
  worker against real Redis. That holds for one replica.
- Worker round state is per replica and in memory. A round's events can be split across
  replicas by the shared consumer group, and the replica that sees `round.completed` without
  having seen `round.started` silently skips the missed-round escalation, because its
  tracker has no record of that round. The two-replica demo fails this way about half the
  time. The chart runs a single worker replica and is unaffected. Running more replicas
  would need round state moved into Redis (a hash per round) or the stream partitioned by
  round id.
- Multi-replica dedupe was proven in the phase 3 demo for the alarm path, and the same runs
  exposed the round-state split above. Inside the cluster only one worker replica has been
  exercised.
- GHCR pull was never exercised from a cluster. CI pushes images there, but the local token
  has no `read:packages` scope, so the cluster ran locally built images tagged with the
  chart's refs. Pulling the CI artifacts in-cluster is unverified.
- Unit and integration tests still run on SQLite with fakeredis, unchanged (ADR-0003).
  Compose is the dev path and the tests were never meant to need it.
- The restore drill used `--data-only` into an existing schema. A full
  `pg_restore --clean --create` against a wiped database is the production shape and was
  not executed.
- The kind cluster is not left running. The WSL2 VM on this host restarts unpredictably,
  so the cluster is a verification environment rather than a standing deployment.
  Recreating it takes about 20 minutes.
- Concurrent identical `client_id` requests are handled by replay on unique-index
  violation, but that path has not been tested under true parallelism.
- Alarm escalation at levels 2 and 3 is unit-tested and shares the round-missed ladder, but
  the live demo only exercised the round path.
- Camera scanning (getUserMedia plus BarcodeDetector, with an html5-qrcode fallback) is
  implemented, but only manual entry is automated. A physical device test is pending.
- The service-worker offline shell is build-verified but has not been exercised in a
  browser, because the dev-mode e2e runs without the SW active.
- The e2e boots the API with `COOKIE_SECURE=false` for plain-http localhost. Production
  keeps the default of true behind TLS.
- QR sheets render with a stdlib 1-bit PNG encoder instead of Pillow. They were checked in
  a browser, not printed on paper.
- OWASP dependency-check is live. The free NVD key is a repo secret named `NVD_API_KEY`,
  mapped explicitly into the step environment because Actions does not auto-inject
  secrets, and the job passed after the first full NVD download. Trivy's Java scan stays as
  the second gate, and it was the one that caught the jackson and netty findings before
  OWASP was keyed.
- The local gitleaks guard runs before every push from a binary outside the repo, and a CI
  lane scans the full history on every push and pull request.
- "Rounds" is a working name. The trademark and domain check is still open.
