# ADR-0001: Token design, short JWT access with rotating opaque refresh

## Context

Guards must stay logged in for ~30 days without re-typing passwords, while the API stays
a single FastAPI service for now. The refresh credential must be revocable (theft/loss
of a phone should end the session) and must not be readable by client JavaScript.

## Decision

- Access token: JWT, HS256, 15 minutes, claims `sub` (user id) + `role`. Sent as a
  Bearer header; the frontend silently renews it.
- Refresh token: opaque 256-bit secret (`secrets.token_urlsafe(32)`), stored **hashed**
  (SHA-256) in `refresh_session`; delivered in an httpOnly, Secure, SameSite=Lax cookie
  scoped to `/auth`. Rotated on every use: the old row is marked `consumed_at`, a new
  row continues the same `session_id` chain.
- Reuse detection: presenting a consumed or revoked token revokes **every** row in that
  session chain, so a stolen-cookie replay kills the attacker and the victim's session
  alike, which is the safe failure mode.

## Trade-offs

- Opaque + DB row instead of a JWT refresh: revocable at rest, no second key to
  manage; costs one SELECT + UPDATE per renewal. Accepted.
- HS256 instead of RS256: one service signs and verifies today. When a second service
  must verify tokens (alert-worker, phase 3), revisit RS256 or shared-secret policy.
- Cookie scoped to `/auth` so the browser never sends it to patrol/scan endpoints.
