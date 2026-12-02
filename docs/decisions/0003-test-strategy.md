# ADR-0003: Test strategy — backend-agnostic models, SQLite + fakeredis

## Context

The dev machine currently cannot run Docker (virtualization disabled), but the project
must ship tested code continuously, and the same models must later run on PostgreSQL
in production layouts.

## Decision

- SQLModel models use only cross-backend types: `sa.Uuid`, `sa.DateTime(timezone=True)`,
  `sa.JSON`, plain `str` for role/status/level (validated by Pydantic at the boundary).
  No postgresql-specific column types anywhere.
- Unit/integration tests run against SQLite (in-memory, `StaticPool`) with
  `fakeredis` injected for Redis — the full suite runs anywhere, no Docker needed,
  no network.
- The Alembic migration is kept provably in sync with the models via `alembic check`.
- The live `docker compose up` acceptance (real Postgres + Redis) is a **deferred,
  explicitly-flagged** gate — recorded in STATUS.md until virtualization is enabled.
  Compose files exist and are review-verified, not executed.

## Trade-offs

- SQLite does not exercise PostgreSQL-specific behavior (concurrency, transaction
  isolation, `pg` extensions). The compose gate covers that once runnable; until then
  the gap is documented honestly rather than hidden.
- fakeredis verifies our calls to the stream API, not Redis itself. Consumer-group
  semantics get their real test in Phase 3 (Java worker) against the compose stack.
