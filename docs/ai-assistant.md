# AI assistant — evaluation (Phase 8)

**Status: evaluated, NOT shipped.** There is no assistant endpoint, no prompt in the
request path, and no model in any deployment. This document records what was actually
measured, what went wrong, and what would have to be true before shipping one.

**Hard constraint from the project plan:** an assistant must never write to the database.
Everything below is read-only by construction — the design takes a pre-computed JSON
snapshot and returns text. Human approval was required before any DB write; no such write
exists to approve.

## What was evaluated

Can a small local model turn a read-only snapshot of operational state into something a
supervisor would actually use — a shift summary of missed rounds?

Harness: Ollama inside the WSL2 distro, model `granite3.1-dense:2b` (IBM Granite, 1.6 GB
download, **2.0 GB resident**), `temperature=0`, `seed=42`, no network calls other than the
local inference socket. Context was a JSON snapshot pulled from the live kind cluster's
PostgreSQL (2 sites, 2 rounds, 6 `round_missed` notifications — all invented data).

## Measured

| Metric | Value |
| --- | --- |
| Output rate (generation only) | **86.1 tok/s** |
| Call 1 wall clock | **83.2 s** for 1,055 prompt tokens + 200 output tokens |
| Call 2 (short prompt) wall clock | **0.9 s** |
| Resident memory | 2.0 GB |
| Hardware | Ryzen 7 5800H + NVIDIA GeForce RTX 3050 Ti Laptop (4 GB VRAM); Ollama reported `100% GPU` for the run |
| Account / cost | none — fully local and free |

**Latency is dominated by prompt ingestion, not generation.** Generation produced 200
tokens in ~2.3 s; the remaining ~80 s was reading a 1,055-token JSON blob. Any design that
dumps raw tables into the prompt is unusable interactively, no matter how fast the model
generates.

## Quality — one success, one failure, both instructive

**Success (refusal).** Asked how many missed rounds "Riverside Depot" had — a site absent
from the snapshot — it answered in 0.9 s:

> The JSON data does not contain information about 'Riverside Depot'. Therefore, the number
> of missed rounds for 'Riverside Depot' is not in data.

The explicit "write `not in data`" instruction held. That is the single most important
behaviour for an operations tool, and it is cheap to get.

**Failure (fabricated relationship).** For the summary it produced real round ids and real
site ids:

> Round "d1e0fd05-6f0a-413c-babf-257a9d9b3e9f" at **Northgate Plaza** (bb1954d7-…) was
> completed on time at 16:05:49.

The database says otherwise:

```
d1e0fd05-6f0a-413c-babf-257a9d9b3e9f|Day Check|Harborview Offices
c39e6787-e06c-4bf8-9646-0f0b95d786b1|Day Check|Harborview Offices
```

Both rounds belong to Harborview Offices. The snapshot carried `sites` and `rounds` as
separate arrays with no site↔round link, so the model **invented the join**. It did not
invent an identifier — every id it printed exists — which is exactly what makes this
failure mode dangerous: the output looks verifiable and is verifiable, and still wrong.

## What that forces on any real design

1. **Send pre-joined, provenance-tagged rows, never raw tables.** The snapshot must already
   carry `site → route → round → notification` on one line per event. A model given a
   relational puzzle will solve it by guessing.
2. **Every claim must carry an id, and the UI must render it as a link.** The fabricated
   join was caught in one SQL query because ids were printed. Output without ids is
   unreviewable, and unreviewable output cannot be trusted with an operational decision.
3. **Keep the "not in data" instruction and test it.** It is the cheapest hallucination
   guard available and it demonstrably works at this model size.
4. **Aggregate server-side, then prompt.** Send a digest (counts, ids, timestamps), not the
   dump — it is the difference between 0.9 s and 83 s.
5. **An eval harness precedes the feature.** Minimum scoring: id-citation accuracy,
   refusal accuracy on absent entities, and a relationship-accuracy check that reconciles
   every stated link against the database.

## Options considered

| Option | Latency | Cost | Data | Fit |
| --- | --- | --- | --- | --- |
| **Ollama + granite3.1-dense:2b** (evaluated here) | 0.9 s warm; 83 s on a 1k-token prompt | free | never leaves the machine | good for offline/dev; prompt-size sensitive |
| **OpenShift AI / RHOAI serving Granite** | cluster-dependent, GPU-backed | cluster cost | stays in-cluster | the production path for an on-prem deployment (see `docs/openshift.md`) |
| **Hosted API** (any vendor) | ~1–3 s | per-token billing | leaves the cluster | fastest to build, worst for a security-operations data set |

## Decision

**Not shipped.** The evaluation shows a 2B model can refuse correctly and quote real ids,
and also shows it will confidently invent a join the data implies but does not contain.
Shipping it would require items 1–5 above (a read model, an eval harness, id-linkable
output, prompt-size discipline, and audit logging of every prompt) — that is a phase of its
own, not an afternoon, and it must never gain write access.
