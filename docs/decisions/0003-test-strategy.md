# ADR-0003: Test strategy, backend-agnostic models with SQLite and fakeredis

## Context

The dev machine currently cannot run Docker (virtualization disabled), but the project
must ship tested code continuously, and the same models must later run on PostgreSQL
in production layouts.

## Decision

- SQLModel models use only cross-backend types: `sa.Uuid`, `sa.DateTime(timezone=True)`,
  `sa.JSON`, plain `str` for role/status/level (validated by Pydantic at the boundary).
  No postgresql-specific column types anywhere.
- Unit/integration tests run against SQLite (in-memory, `StaticPool`) with
  `fakeredis` injected for Redis, so the full suite runs anywhere with no Docker,
  no network.
- The Alembic migration is kept provably in sync with the models via `alembic check`.
- The live `docker compose up` acceptance (real Postgres + Redis) is a **deferred,
  explicitly-flagged** gate, recorded in STATUS.md while virtualization was unavailable.
  Compose files exist and are review-verified, not executed.

## Trade-offs

- SQLite does not exercise PostgreSQL-specific behavior (concurrency, transaction
  isolation, `pg` extensions). The compose gate covers that once runnable; until then
  the gap is documented honestly rather than hidden.
- fakeredis verifies our calls to the stream API, not Redis itself. Consumer-group
  semantics get their real test in Phase 3 (Java worker) against the compose stack.

## Amendment, 2026-12-03

Virtualization was fixed on the dev machine, so the deferred gate ran. `docker compose up`
brings up the full stack now, and the same images run in a kind cluster. The first
execution found two real bugs (an api that dialled localhost instead of the db service, and
a stack with no migration step at all), both fixed.

The decision itself is unchanged. The suite still runs on SQLite with fakeredis and still
needs no Docker; that was the point.
