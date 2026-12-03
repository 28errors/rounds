# Rounds — build status

Updated after every phase gate. A phase is done only when its checklist is green and
honestly reported.

| Phase | Scope | State |
|---|---|---|
| 1 | API, database, auth | ✅ done — suite green; **compose stack live-verified** (db, redis, migrate, api, worker) |
| 2 | Frontend PWA | ✅ done — 37 web tests + offline e2e green; camera path device-test pending |
| 3 | Java alert-worker | ✅ done — 18 worker tests + full-stack demo green (two replicas, no double alerts) |
| 4 | CI/CD + security scanning | ✅ done — all four pipelines green on main (api 2m27s, web 1m44s, worker incl. OWASP/NVD 6m11s, security 12s) |
| 5 | Kubernetes (kind) | ✅ done — kind v1.34.0 live install; chart 13 resources; alembic initContainer ran against real Postgres; **22/22 live API checks** in-cluster |
| 6 | Monitoring (Prometheus/Grafana) | ✅ done — promtool 0 errors; scrape target `up`; both SLO rules evaluating; **SLO-2 fired** under sustained load; Grafana 13.3.2 with the dashboard auto-imported |
| 7 | Backup, recovery, HA | ✅ done — pg_dump/pg_restore drill (2.0 s / 0.7 s, row counts verified), pod-kill recovery 55 s, load test with real numbers |
| 8 | Optional (OpenShift / AI assistant) | ✅ done — `docs/openshift.md` deployment-gap audit (analysis only, not executed); `docs/ai-assistant.md` with a **measured** local evaluation (granite3.1-dense:2b) that found a fabricated-join failure; assistant deliberately NOT shipped |

## Phase 1 — what is verified

- `cd api && ./.venv/Scripts/python.exe -m pytest -q` — full suite green: health,
  auth + refresh rotation + reuse detection + rate limiting, patrol + scan validation
  + idempotency, incidents + alarms (first-ack-wins), seed + QR sheets, and a
  cross-router integration journey (login → round → scans → complete → incident →
  alarm ack → refresh rotation).
- `alembic upgrade head` on a fresh SQLite db creates all 12 tables; `alembic check`
  reports no drift between models and the migration.
- `uvicorn app.main:app` serves the mounted auth/patrol/incidents routers.
- gitleaks guard runs before every push (scans exactly what git commits).
- Coverage (measured 2026-12-03): `pytest --cov=app` → **96%** of 839 statements
  (35 missed) across the 64 tests. Weakest file is `core/db.py` at 55% (engine/session
  plumbing); every router is ≥93%.

## Phase 2 — what is verified

- `cd web && npm test` — 37 unit/component tests green: api client with single-flight
  silent refresh, outbox, sync engine (incl. the 50-scan mid-sync-drop simulation),
  scan/login/dashboard/guard screens, sync badge, dashboard polling.
- `npx playwright test` — the offline e2e passes against the real stack
  (uvicorn + sqlite + fakeredis TCP + vite dev): login → offline → manual-entry scan
  (queued in IndexedDB, absent on server) → reconnect → synced → exactly one scan
  row server-side → reload and fresh page still logged in.
- `npm run build` — production bundle + service worker generated.
- API side: 56 tests green, including the new read models (active round, rounds
  listing) and the scan-by-token endpoint sharing the scan validation path.

## Phase 3 — what is verified

- API: **62 tests** green, including notifications + internal-token endpoints and
  the enriched `round.started` event; `alembic upgrade head` creates the
  notification table (0002).
- Worker: **18 JUnit tests** green (`mvn -q test`) with a fake clock — deadline
  tracking, escalation levels, duplicate events, restart recovery; fat jar builds.
- **Full-stack demo (parent-run, `scripts/demo_alerts.py`)**: uvicorn + sqlite +
  fakeredis TCP + TWO worker replicas — a round completed with a skipped
  checkpoint AND a round left overdue both produce level-1 (guard) immediately,
  level-2 (supervisor) inside the window, level-3 (admin) after the next timeout —
  with exactly ONE notification per user per level per round across both replicas.
- Worker boots survive a shared consumer group (second replica joins with the group
  already existing).

## Phase 4 — what is verified

- Four GitHub Actions workflows (SHA-pinned actions), parent-verified green on
  `main` (api, web, security; worker 6m11s including the first full NVD
  database download — later runs reuse the cached database):
  - `api` — ruff, 62 pytest, pip-audit (0 known vulns), image build → Trivy
    HIGH/CRITICAL gate → GHCR.
  - `web` — eslint, 37 vitest tests, npm audit (0 vulnerabilities), production
    build, Playwright offline e2e → image → Trivy → GHCR.
  - `worker` — 18 JUnit tests, OWASP dependency-check (fail CVSS ≥ 7) → image →
    Trivy → GHCR.
  - `security` — gitleaks over the full history on every push/PR (13s).
- The gates bite for real: the first CI round failed on genuine findings — stale
  OS layers in the official base tags (zlib CVE-2026-85091 et al.) plus netty and
  jackson CVEs inside the worker jar — fixed with build-time OS upgrades in all
  three Dockerfiles, jackson 2.21.7, and a netty-bom 4.1.137.Final pin, then
  re-verified green.
- Canary proof (PR #1, closed unmerged): a planted random AKIA-style key failed
  gitleaks in 11s and a planted vulnerable dependency failed the web audit gate,
  while the untouched pipelines passed around them.
- Parent-run before ship: ruff clean, 62 + 37 + 18 tests green, actionlint clean
  on all four workflows, npm audit 0, gitleaks guard clean, local e2e green.

## Phase 5/6 prep — what is verified

- **Helm chart** (`deploy/helm/rounds`, 16 files): `helm lint --strict` → 0
  failures; `helm template` renders 13 resources (api/web/worker deployments,
  5 services, 2 PVCs, configmap, secret, ingress); `--set
  secrets.existingSecret=...` correctly drops the generated Secret and
  repoints the refs. api initContainer runs `alembic upgrade head`; the
  **api Dockerfile now ships `alembic.ini` + `migrations/`** (the chart slice
  caught that they were missing — the initContainer would have failed).
  Redis runs `appendonly` with a PVC so queued events survive restarts.
- **Metrics**: `/metrics` via prometheus-fastapi-instrumentator, mounted in
  `create_app` (parent), excluded from the OpenAPI schema; api suite now
  **64 tests green**; pip-audit: no known vulnerabilities (new deps included).
- **Monitoring artifacts**: prometheus scrape job (rounds-api:8000, 15s) +
  `SLO1_ApiAvailability` (5xx > 1% for 10m, critical) + `SLO2_ApiLatencyP95`
  (P95 > 500ms for 10m, warning) + Grafana dashboard JSON — all parsed as
  valid YAML/JSON; `docs/slo.md` and `docs/runbooks/alert-response.md` record
  every gap (worker has no metrics; promtool/prometheus evaluation, dashboard
  import, and all kubectl steps deferred to the kind phase).

## Phase 5/6/7 — live verification on a real cluster (2026-12-03)

Run on WSL2 Ubuntu 26.04 with Docker 29.1.3 (cgroup=systemd, overlay2) inside the
distro — no Docker Desktop — and a real `kind` cluster (**v0.30.0, Kubernetes
v1.34.0**, single control-plane). Every number below is measured on this machine.

**Install.** `helm lint --strict` → 0 failed; `helm template` → 13 resources;
`helm install` succeeded and the api **initContainer ran `alembic upgrade head`
against real PostgreSQL** (`alembic.runtime.migration Context impl PostgresqlImpl`),
then uvicorn served while `/healthz` and `/readyz` both returned 200 to the kubelet
probes. All five app pods reached `Running 1/1`.

**Live API journey (parent-run, 22/22 checks).** Against the api through a NodePort
(node → kube-proxy → pod), backed by real Postgres and Redis:
- auth boundary: anonymous `GET /sites` → 401; guard cannot use the internal worker API
- login → sites → routes → **start round → 3 scans → complete with one checkpoint
  deliberately skipped** → `status=completed`, no active round left
- **idempotency**: the same `client_id` posted 3× returns the *same* scan row
- **first-ack-wins**: supervisor ack → 200, second ack → **409**; guard ack → 403
- **incident idempotency**: same `client_id` twice → same incident id
- **Java worker over the real Redis stream** escalated the skipped checkpoint:
  `round_missed` notification present in `GET /notifications`

**Monitoring.** `promtool check rules /etc/prometheus/alerts.yml` → **SUCCESS: 2 rules
found** (the check deferred since Phase 5). Scrape target `rounds-api` = **health `up`**.
Both rules `health=ok` and evaluating every 15 s. The API does emit the exact series
the alerts reference (`http_requests_total{status="2xx"}`, `http_request_duration_seconds_bucket`).
Under sustained load **`SLO2_ApiLatencyP95` transitioned inactive → pending → firing**
(active since 15:59:07Z), i.e. the alert path is proven end to end on real data, not
just parsed. Grafana 13.3.2 healthy, Prometheus datasource auto-provisioned, and the
`Rounds API` dashboard imported automatically into the `Rounds` folder.

**Phase 7 drills (all measured).**
- **Backup/restore**: `pg_dump -Fc` → **2.0 s**, 28,803-byte dump; `TRUNCATE` of every
  table verified 0 rows; `pg_restore --data-only` → **0.7 s**, row counts back to
  `users=3 sites=2 checkpoints=8 routes=2`. RTO on this dataset is sub-second; the only
  wart is a `alembic_version` duplicate-key warning (data-only restore into an existing
  schema) — the rows all come back.
- **Pod-kill**: deleted the api and worker pods; both recreated by their ReplicaSets and
  Ready in **55 s**, worker rejoined the `rounds-worker` consumer group and kept
  consuming. No crashloop, no data loss.
- **Load** (stdlib HTTP/1.1 generator over NodePort; note the harness opens **one TCP
  connection per request**, so these are a floor, not a ceiling):
  `/healthz` — 75 req/s @ c=5, **144 req/s @ c=50** (p50 317 ms, p95 619 ms, p99 704 ms,
  100% 200s); `/readyz` — 23 req/s @ c=20 (p50 861 ms, p95 1163 ms) because every
  request pings Postgres **and** Redis. Zero 5xx at any concurrency.
- **Sustained soak**: 13 minutes at c=20 on `/readyz` — **30,404 requests, 100% HTTP 200,
  39 req/s average**, p50 313 ms, p95 1101 ms, p99 1352 ms, max 2608 ms. No pod restarts,
  no 5xx, no connection errors; this is the run that carried `SLO2_ApiLatencyP95` across
  its 10-minute `for:` window into `state=firing`.
- **A second soak exposed the limits of both SLOs, and then a real chart bug** (13 min,
  c=20): 48,012 attempts → **40,509 OK but 7,503 client-side connection failures (15.6%)**,
  while Prometheus recorded **zero 5xx** and SLO-1 stayed green. Root cause: the api
  chart's probes had **no `timeoutSeconds`**, inheriting the 1-second default, so under
  load three liveness timeouts **killed a healthy container** (`Container api failed
  liveness probe, will be restarted`). Fixed in the chart (3 s probe timeout, liveness
  `periodSeconds: 30` / `failureThreshold: 5`); the same 60-concurrency load then produced
  **0 restarts and 0.38% failed requests** (71/18,745) with max latency 1.1 s instead of
  5.5 s. Requests that never reach a handler are invisible to the app's metrics — the SLOs
  describe handler behaviour, not user-perceived availability. Detail in `docs/slo.md`.

**Deployment deviation (honest).** The three images were **built locally in the distro**
and `kind load`ed instead of pulled from GHCR: the installed `gh` token carries
`repo, workflow, gist, read:org` but **not `read:packages`**, so a private-package pull
is not possible without a PAT. The chart was left untouched (built images are tagged
with its exact refs, `ghcr.io/28errors/rounds-{api,web,worker}:main`, and
`pullPolicy: IfNotPresent`). Dockerfiles were also exercised for real as a side effect
(api pip install, web `npm ci` + build, worker maven shade → 224 MB / 78.7 MB / 308 MB).

**Also verified:** the web image serves the built SPA from nginx — `GET /` → 200
(509-byte shell, `id="root"`), `/assets/index-*.js` → 200 (306 KB), `/sw.js` → 200.

**Where the Prometheus/Grafana manifests live.** The monitoring stack was deployed from
`deploy/monitoring/prometheus.yml`, `alerts.yml` and the dashboard JSON mounted into
pods via ConfigMaps generated directly from those files (single source of truth), driven
by manifests kept **outside the repo** in the orchestration directory. Committing a
`deploy/monitoring/k8s/` manifest set is an open option, not a claim.

## Phase 8 — OpenShift audit + local assistant evaluation

Both deliverables are documented and neither pretends to be more than it is.

**`docs/openshift.md` — deployment-gap audit, analysis only (not executed).** OpenShift's
default `restricted-v2` SCC runs containers as an arbitrary UID with no capabilities and no
ports below 1024, which collides with three things here: nginx listening on :80
(`nginx:stable-alpine`), the official postgres/redis images that expect to `chown` their
volumes, and fixed-`USER` images whose UID is overridden. The doc lists each gap with the
specific change (unprivileged nginx on 8080, fsGroup/bitnami images, `Route` instead of
`Ingress`, GHCR pull secret) and states plainly that nothing in it was run on a cluster.

**`docs/ai-assistant.md` — measured evaluation, assistant not shipped.** Ran
`granite3.1-dense:2b` locally (Ollama, 1.6 GB download, 2.0 GB resident, `100% GPU` on a
4 GB RTX 3050 Ti laptop, no
account) against a read-only snapshot of this cluster's data:

- **86.1 tok/s** generation, but **83.2 s** wall clock for a 1,055-token prompt — cost is
  prompt ingestion, so the design must send an aggregate, not a dump;
- it **refused correctly** on an absent site ("not in data") in 0.9 s;
- it **fabricated a join**: it reported round `d1e0fd05…` as being at Northgate Plaza,
  when the database shows both rounds belong to Harborview Offices. Every id it printed
  was real — only the *relationship* was invented, which is the failure mode that looks
  verifiable and isn't.

That single failure is the phase's useful output: it fixes the design requirements
(pre-joined provenance-tagged rows, id-citation on every claim, refusal instruction kept,
server-side aggregation, an eval harness before shipping) and it is why no assistant
endpoint, prompt, or model exists in the application. The assistant remains read-only by
design — per the standing rule, no AI path may write to the database.

## How to run right now

API + data:

```bash
cp .env.example .env                      # set JWT_SECRET + WORKER_TOKEN
cd api
py -3.12 -m venv .venv
./.venv/Scripts/python.exe -m pip install -e ".[dev]"
DATABASE_URL=sqlite:///./dev.db ./.venv/Scripts/python.exe ../scripts/seed_data.py
./.venv/Scripts/python.exe -m uvicorn app.main:app --reload
```

Web (separate terminal):

```bash
cd web
npm install
npm test                                   # 37 unit/component tests
npx playwright test                        # offline e2e (first time: npx playwright install chromium)
npm run dev                                # PWA dev server on http://localhost:5173
```

Worker (Java 21 + Maven, dev-machine setup):

```bash
export JAVA_HOME="/path/to/jdk-21"                # JDK 21 anywhere; Maven wrapper in opt/bin on this dev box
export PATH="$JAVA_HOME/bin:$PATH"
cd alert-worker
mvn -q test                                      # 18 worker tests
cd ../api && ./.venv/Scripts/python.exe ../scripts/demo_alerts.py   # full-stack demo
```

## Known issues / honest gaps

- ✅ **Compose live verification CLOSED (2026-12-03).** `docker compose up` now runs the
  full stack — db, redis, a one-shot `migrate` (alembic `0001 → 0002`), api, worker.
  It had never been executed, and running it found **two real bugs** that review could
  not:
  1. **api dialled the wrong host.** The service inherited `DATABASE_URL`/`REDIS_URL`
     from `.env` (`localhost:5432`, `localhost:6379`) with no override, so inside the
     container it would have talked to *itself*. The worker had always overrode its
     URLs, which is why nobody noticed the api did not.
  2. **No migration step.** The api image's CMD is uvicorn only, so `up` produced a
     healthy-looking API against an **empty database**. Added a `migrate` service
     (same build, `alembic upgrade head`) with `api` gated on
     `service_completed_successfully`, mirroring the chart's initContainer.
  Also added the api healthcheck that this file never had (and STATUS had flagged),
  and switched `worker` to `depends_on: api: service_healthy`. Verified: 12/12 live
  checks (login → round → 3 scans → complete with a skipped checkpoint) and the
  compose Java worker raised `round_missed` over real Redis.
- Unit/integration coverage still runs on SQLite + fakeredis (ADR-0003) — unchanged;
  compose is the dev path, the tests were never meant to need it.
- **GHCR pull path not exercised**: CI pushes images to GHCR, but the local `gh` token has
  no `read:packages` scope, so the cluster run used locally built images tagged with the
  chart's refs (`kind load`). Pulling the CI artifacts in-cluster is unverified.
- ✅ **Alertmanager wired (2026-12-03).** Previously the SLO rules fired into nothing.
  Added `deploy/monitoring/alertmanager.yml` (route + webhook receiver, `send_resolved`),
  an `alerting:` block in `prometheus.yml` pointing at `alertmanager:9093`, and deployed
  Alertmanager in-cluster. `amtool check-config` → SUCCESS (1 receiver); Prometheus
  `/api/v1/alertmanagers` lists it as **active**. Delivery is proven, not just configured:
  a synthetic `DrillSynthetic` alert pushed through Alertmanager arrived at a webhook sink
  pod (`WEBHOOK status=firing alerts=['DrillSynthetic']`) and its resolution was delivered
  too (`status=resolved`), which proves routing + `send_resolved` independent of rule
  timing. The rule path was separately observed going `inactive → pending → firing` in
  Prometheus under load (activeAt 15:59:07Z), *before* Alertmanager existed.
- ✅ **The full chain is now captured in one run** (keep-alive generator, 100 concurrent
  persistent connections; 802 s, **66,172 requests, 100% HTTP 200**, 82 req/s, client-side
  p95 2.37 s): server-side handler p95 rose to **1.0 s**, `SLO2_ApiLatencyP95`
  went `pending` → **`firing`** (activeAt 17:22:07Z, firing from 17:32:07Z), Alertmanager
  showed it `active` ("SLO-2 breach: P95 latency above 500ms over 10m"), and the receiver
  logged `WEBHOOK status=firing alerts=['SLO2_ApiLatencyP95']`.
  Why it took a second harness: the earlier generator opened **one TCP connection per
  request**, so its time was dominated by accept-queue waits the instrumentator never sees
  (clients 700–900 ms vs a 0.48 s handler p95). Holding connections open moved the SLO's
  own measurement, which is what the alert is defined on.
- The receiver URL (`http://alert-sink:8080/alerts`) points at a **dev sink pod** that
  logs webhook payloads — it is the delivery proof, not a paging system. Production swaps
  `receivers[0].webhook_configs[0].url` for Slack/PagerDuty/Teams; nothing else changes.
  There is still no on-call routing, no inhibition rules, and no notification templates.
- **Restore drill used `--data-only`**: restoring into an existing (truncated) schema
  returns every row but emits an `alembic_version` duplicate-key warning. A full
  `pg_restore --clean --create` against a wiped database is the production shape and was
  not executed.
- **The kind cluster is not left running**: the WSL2 VM on this host restarts
  unpredictably (post-repair virtualization on a laptop with a game optimizer installed),
  so the cluster is a verification environment, not a standing deployment. Recreating it
  takes ~20 minutes (see the handoff).
- Multi-replica worker dedupe was proven in the Phase 3 full-stack demo, not re-proven
  in-cluster (the chart runs one worker replica by default).
- Concurrent identical `client_id` requests are handled by replay on unique-index
  violation; not tested under true parallel load.
- Machine JDK is 1.8 and Maven is absent — Phase 3 requires Temurin JDK 21 + Maven
  (free; owner confirmation planned per project ground rules).
- gitleaks: local guard runs before every push (binary outside the repo at
  `../rounds-orchestration/bin/gitleaks.exe`) AND a CI lane now scans every
  push/PR over the full history (Phase 4).
- "Rounds" is a working name: trademark/domain check is the owner's open task.
- QR sheets render without Pillow (stdlib 1-bit PNG encoder); verified in a browser,
  not yet printed on paper.
- Phase 2: camera scanning (getUserMedia + BarcodeDetector with an html5-qrcode
  fallback) is implemented, but only the manual-entry path is automated — a
  physical-device scan test is pending.
- The service-worker offline shell is build-verified but not yet exercised in a
  browser (the dev-mode e2e runs without the SW active).
- The e2e boots the API with COOKIE_SECURE=false (plain-http localhost only);
  production keeps the default true behind TLS.
- OWASP dependency-check is fully live: the free NVD API key (repo secret
  `NVD_API_KEY`, mapped explicitly into the step env — Actions does not
  auto-inject secrets) completed the first full NVD download and the job passed
  (20:55:48Z). Trivy's Java scan remains the redundant second gate (it caught
  the jackson/netty findings before OWASP was keyed).
- ✅ Phase 3: consumer-group + dedupe semantics were verified against a fakeredis TCP
  server; **both** the compose stack and the kind cluster have since run the worker
  against real Redis (and the worker image is built in both paths), so this is closed
  for the single-replica case. Multi-replica dedupe in a cluster is still only proven by
  the Phase 3 demo.
- Phase 3: alarm escalation (levels 2/3 for unacknowledged alarms) is unit-tested
  and shares the round-missed ladder code, but was not exercised in the live demo.
- ✅ The compose worker `depends_on` is now `api: service_healthy`, and the api has a
  healthcheck (both added with the compose fix above) — no longer an open item.
