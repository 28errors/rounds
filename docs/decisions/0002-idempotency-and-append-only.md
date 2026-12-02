# ADR-0002: Idempotency and append-only writes

## Context

The phone client queues writes (scans, incidents, alarm acks) in a local outbox and
replays them when connectivity returns, possibly more than once, possibly out of order.
The server must never create duplicates from replays, and auditability requires that
history is never edited.

## Decision

- Every client write carries a client-generated UUID `client_id`. `scan.client_id` and
  `incident.client_id` are UNIQUE; replaying an idempotent request returns the
  **original** response body with an `Idempotent-Replay: true` header — no new row,
  no event, no error.
- Incidents and incident notes are append-only: no update/delete endpoints exist;
  `incident_note` has no `updated_at` by design.
- Alarm acknowledgement is first-write-wins: a conditional
  `UPDATE ... WHERE acknowledged_by IS NULL`. The loser gets 409 and an
  `alarm.ack_lost` audit row — never a second acknowledgement or a second event.
- Duplicate scans (same round + checkpoint within a 60-second window) are ignored,
  not stored: the point of a scan is presence, not count.

## Trade-offs

- A UNIQUE index per write table instead of a generic idempotency-key store: simpler,
  enforced at the storage layer, and each replay is one indexed lookup. Accepted.
- "Return the original body" instead of "return 200 with current state": lets the
  offline client reconcile by comparing bodies. Slightly more code, more useful.
