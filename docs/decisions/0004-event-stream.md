# ADR-0004: One Redis stream for all domain events

## Context

The API must publish domain events (round started/scanned/completed, incident created,
alarm raised/acknowledged) for the Java alert-worker to consume. Streams per event
type vs a single stream was an open choice.

## Decision

One stream, `rounds:events`. Each entry: field `event` (event name), field `payload`
(JSON string), field `at` (UTC ISO timestamp). The worker (Phase 3) will create a
consumer group on this stream, so extra replicas share work and each entry is handled
once, deduped by a Redis key.

## Trade-offs

- One stream means one consumer group sees everything, the simplest possible consumer
  wiring, and ordering across event types is preserved globally.
- Filtering happens in the consumer; with six event types and one worker that is
  trivial. If a second consumer with different needs appears, split streams then,
  not before a consumer exists (no speculative infrastructure).
