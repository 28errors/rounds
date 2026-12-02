# Rounds — build status

Updated after every phase gate. A phase is done only when its checklist is green and
honestly reported.

| Phase | Scope | State |
|---|---|---|
| 1 | API, database, auth | ✅ done — suite green; live compose check deferred (below) |
| 2 | Frontend PWA | ✅ done — 37 web tests + offline e2e green; camera path device-test pending |
| 3 | Java alert-worker | ✅ done — 18 worker tests + full-stack demo green (two replicas, no double alerts) |
| 4 | CI/CD + security scanning | ✅ done — all four pipelines green on main (api 2m27s, web 1m44s, worker incl. OWASP/NVD 6m11s, security 12s) |
| 5 | Kubernetes (kind) | 🧱 prep shipped — Helm chart (lint + template green, 13 resources); live install deferred (needs Docker/virtualization) |
| 6 | Monitoring (Prometheus/Grafana) | 🧱 prep shipped — scrape config, 2 SLO alert rules, dashboard, slo.md + runbook; live eval deferred (kind) |
| 7 | Backup, recovery, HA | pending |
| 8 | Optional (OpenShift / AI assistant) | pending |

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
export JAVA_HOME='/home/user/opt/jdk-21'      # parent-installed user-dir zips
export PATH="/home/user/opt/bin:$PATH"       # mvn wrapper (stock mvn is broken in git-bash here)
cd alert-worker
mvn -q test                                      # 18 worker tests
cd ../api && ./.venv/Scripts/python.exe ../scripts/demo_alerts.py   # full-stack demo
```

## Known issues / honest gaps

- **Compose live verification deferred**: virtualization is disabled on the dev
  machine, so `docker compose up` (real Postgres + Redis) has not been executed; the
  compose files + Dockerfile are review-verified only. Unit/integration coverage runs
  on SQLite + fakeredis (ADR-0003). This flag clears when the compose gate passes.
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
- Phase 3: consumer-group + dedupe semantics were verified against a fakeredis TCP
  server; the real-Redis/compose run (and the worker image build) remains deferred
  with virtualization.
- Phase 3: alarm escalation (levels 2/3 for unacknowledged alarms) is unit-tested
  and shares the round-missed ladder code, but was not exercised in the live demo.
- The compose worker service uses `depends_on: api: service_started` (the api
  service has no healthcheck yet); revisit when compose is first executed.
