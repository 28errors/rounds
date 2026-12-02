# Rounds — build status

Updated after every phase gate. A phase is done only when its checklist is green and
honestly reported.

| Phase | Scope | State |
|---|---|---|
| 1 | API, database, auth | ✅ done — suite green; live compose check deferred (below) |
| 2 | Frontend PWA | ✅ done — 37 web tests + offline e2e green; camera path device-test pending |
| 3 | Java alert-worker | ✅ done — 18 worker tests + full-stack demo green (two replicas, no double alerts) |
| 4 | CI/CD + security scanning | pending |
| 5 | Kubernetes (kind) | pending — needs Docker/virtualization |
| 6 | Monitoring (Prometheus/Grafana) | pending |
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
export JAVA_HOME='C:/Users/onfoe/opt/jdk-21'      # parent-installed user-dir zips
export PATH="/c/Users/onfoe/opt/bin:$PATH"       # mvn wrapper (stock mvn is broken in git-bash here)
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
- gitleaks runs locally before every push (binary outside the repo at
  `../rounds-orchestration/bin/gitleaks.exe`) until CI has it (Phase 4).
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
- npm audit: remaining findings are dev/build-time only (vitest/tinypool and the
  workbox-build chain); the vitest major bump is scheduled with the Phase 4 CI
  audit step.
- Phase 3: consumer-group + dedupe semantics were verified against a fakeredis TCP
  server; the real-Redis/compose run (and the worker image build) remains deferred
  with virtualization.
- Phase 3: alarm escalation (levels 2/3 for unacknowledged alarms) is unit-tested
  and shares the round-missed ladder code, but was not exercised in the live demo.
- The compose worker service uses `depends_on: api: service_started` (the api
  service has no healthcheck yet); revisit when compose is first executed.
