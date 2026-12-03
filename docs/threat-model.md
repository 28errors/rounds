# Threat model

Reviewed with the Phase 1 security pass (parent-reviewed over the diff; the
implementing children did not judge their own code). Scope: the Phase 1 API surface
(auth, patrol, incidents, alarms).

## Main threats and mitigations

| Threat | Mitigation |
|---|---|
| Password guessing / brute force | argon2 hashing; Redis fixed-window rate limit (default 5/min per email+IP) → 429; every attempt audited |
| Stolen refresh cookie (XSS exfiltration) | httpOnly + Secure + SameSite=Lax cookie scoped to `/auth`; opaque tokens stored only as SHA-256 hashes; rotation on every use |
| Refresh-token replay / theft | Reuse of a consumed or revoked token revokes the entire session chain, so attacker and victim both have to log in again |
| Privilege escalation via stale token | Role is read from the DB row on every request, never trusted from the JWT claim |
| Cross-guard data access | Guards see only their own rounds and incidents; others' rows return 404 (no existence leak) |
| Duplicate writes from offline replay | UNIQUE(client_id) on scans and incidents; replay returns the original response; a concurrent race falls back to replay on unique-index violation |
| SQL injection | ORM-only queries; no string-formatted SQL anywhere |
| Account enumeration | Identical 401 `invalid_credentials` for unknown email and wrong password |
| Oversized/garbage input | Pydantic bounds on every field, including `client_id` (8–64) and alarm `level` (≤50) |
| Secret leakage into git/logs | `.env` gitignored with `.env.example` placeholders; gitleaks guard before every push; tokens and passwords never logged |

## Not covered (honest)

- No CSRF token layer on cookie endpoints yet. SameSite=Lax plus POST-only JSON
  endpoints mitigate; revisit before the PWA ships (Phase 2).
- No TLS in dev (plain HTTP); TLS terminates at the ingress in the deployment phases.
- Rate limiting is a single Redis window. That is fine for one instance, revisit with
  replicas (Phase 7).
- No account lockout, 2FA, or password-reset flow yet.
- Kubernetes hardening (NetworkPolicy, Secrets, non-root contexts) lands with
  Phase 5 and extends this model there.
- DoS resilience beyond login rate limiting relies on server defaults for body size.
