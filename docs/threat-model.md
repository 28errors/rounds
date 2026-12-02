# Threat model (stub)

Completed with the Phase 1 security review. Will list: main threats, mitigations, and
an honest "not covered" section. Until then, security-relevant facts:

- Auth: argon2 password hashing, 15-minute JWT access tokens, 30-day rotating opaque
  refresh tokens (httpOnly cookie), reuse detection revokes the session chain.
- Every write endpoint validates input via Pydantic; ORM-only queries.
- Rate limiting on login (Redis fixed window).
