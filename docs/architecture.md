# Architecture

```
 [React PWA] --HTTPS--> [api] (FastAPI) --> [Postgres]
                          |
                          | publishes events (XADD)
                          v
                    [Redis Streams]
                          |
                          v
                   [alert-worker] (Java)
```

- **api** (FastAPI + SQLModel + Alembic): auth, sites, checkpoints, routes, rounds,
  scans, incidents, alarms, audit log. One codebase, clear modules.
- **alert-worker** (Java 21 + Lettuce): consumer group on the `rounds:events` stream;
  deadline tracking, escalation, dedupe (Phase 3).
- **web** (React PWA): guard and supervisor UI, offline outbox (Phase 2).

Design decisions and trade-offs: see `decisions/` (ADRs). Threat model: see
`threat-model.md` (completed with the Phase 1 security review).

Component documentation lands as each phase completes; this file stays current with
what is actually built and verified.
