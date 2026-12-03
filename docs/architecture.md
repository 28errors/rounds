# Architecture

```
[React PWA] --HTTPS--> [api] (FastAPI) <--> [Postgres]
                          |
                          +-- XADD --> [Redis Streams] --> [alert-worker] (Java)
                          |
                          +-- /metrics --> [Prometheus] --> [Alertmanager] --> webhook
```

## Components

**api** is FastAPI with SQLModel and Alembic. It owns auth, sites, checkpoints, routes,
rounds, scans, incidents, alarms, notifications and the audit log. Routers are split by
domain (`auth`, `patrol`, `incidents`, `notifications`) and share the models in
`app/models`.

**alert-worker** is Java 21 with Lettuce. It joins a consumer group on the `rounds:events`
stream, tracks in-flight rounds against their deadlines, and escalates a missed round to
the guard, then the supervisor, then the admins. Notifications are written back through the
api's internal endpoints with a shared token.

**web** is a React PWA built with Vite. Guards scan checkpoints (camera or manual entry) and
file incidents. Writes go through an IndexedDB outbox and a sync engine, so the phone works
offline and replays when it reconnects.

**Postgres** holds all state. **Redis** carries the event stream and the login rate limiter.
Both run as ordinary containers in compose and as deployments in the chart.

## How a scan travels

1. The guard scans a checkpoint QR (or types the token). The screen enqueues the scan in
   the outbox, so it survives a reload or no signal.
2. The sync engine POSTs `/rounds/{id}/scans` with a client-generated `client_id`.
3. The api validates the checkpoint against the round's route, checks the duplicate window
   and clock skew, inserts the scan, and publishes `checkpoint.scanned` to Redis.
4. If the round completes with a checkpoint missing, or never completes, the worker detects
   it from its own state and publishes `round.missed`, which it turns into notifications.
5. Replaying the same `client_id` returns the original row instead of creating a second one.

## Deployment

`deploy/compose/docker-compose.yml` runs db, redis, a one-shot `migrate` service, the api
and the worker for local work. `deploy/helm/rounds` is the Kubernetes shape: three
deployments plus postgres and redis, two PVCs, services, a configmap and a secret, with an
initContainer that runs migrations before the api starts. It was installed on a kind
cluster (Kubernetes 1.34.0) and exercised there, which is where the measurements in
`STATUS.md` come from.

`deploy/monitoring` holds the Prometheus scrape config, the two SLO rules and the Grafana
dashboard. Alertmanager routing lives in `deploy/monitoring/alertmanager.yml`.

## Security boundaries

Access tokens are JWTs held in memory only, never in localStorage. The refresh token is an
opaque value in an httpOnly cookie scoped to `/auth`, rotated on every use, with reuse
revoking the whole session chain. Roles are `guard`, `supervisor` and `admin`; a guard only
sees their own rounds and incidents. `/internal/*` is for the worker and requires
`WORKER_TOKEN`. Everything user-supplied is validated by a Pydantic schema at the route
boundary, and queries go through the ORM.

## Where the rest lives

Decisions and their trade-offs are in `decisions/` (four ADRs). The threat model is
`threat-model.md`. What is verified, what is not, and the numbers behind both are in
`STATUS.md`.
