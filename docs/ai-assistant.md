# AI assistant: evaluation, not a shipped feature

There is no assistant endpoint, no prompt in the request path and no model in any
deployment. This document records what was measured, what went wrong, and what would have
to be true before shipping one.

The project rule is that an AI path may not write to the database. The design below is
read only by construction: it takes a JSON snapshot and returns text, so there is no write
path to approve.

## The question

Can a small local model turn a read-only snapshot of operational state into something a
supervisor would use, in this case a shift summary of missed rounds?

Setup: Ollama inside WSL2, model `granite3.1-dense:2b` (1.6GB download, 2.0GB resident),
`temperature=0`, `seed=42`, and the only network traffic is the local inference socket.
The context was a JSON snapshot pulled from the live kind cluster's PostgreSQL, holding 2
sites, 2 rounds and 6 `round_missed` notifications, all of it invented data.

## Measurements

| Metric | Value |
| --- | --- |
| Generation rate | 86.1 tok/s |
| First call, wall clock | 83.2s for 1,055 prompt tokens plus 200 generated |
| Second call, wall clock | 0.9s |
| Resident memory | 2.0GB |
| Hardware | Ryzen 7 5800H, RTX 3050 Ti laptop GPU with 4GB VRAM; Ollama reported 100% GPU |
| Cost | none, local and free |

Latency is dominated by reading the prompt, not writing the answer. Generation produced
200 tokens in about 2.3 seconds; the other 80 seconds went on a 1,055 token JSON blob. A
design that dumps raw tables into the prompt is unusable interactively no matter how fast
the model generates.

## Two results, one good and one that changes the design

**The refusal worked.** Asked how many missed rounds "Riverside Depot" had, a site that is
not in the snapshot, it answered in 0.9s:

> The JSON data does not contain information about 'Riverside Depot'. Therefore, the number
> of missed rounds for 'Riverside Depot' is not in data.

The explicit "write not in data" instruction held. That behaviour matters most for an
operations tool and it costs one sentence of prompt.

**The join was invented.** For the summary it produced real round ids and real site ids:

> Round "d1e0fd05-6f0a-413c-babf-257a9d9b3e9f" at Northgate Plaza (bb1954d7-...) was
> completed on time at 16:05:49.

The database disagrees:

```
d1e0fd05-6f0a-413c-babf-257a9d9b3e9f|Day Check|Harborview Offices
c39e6787-e06c-4bf8-9646-0f0b95d786b1|Day Check|Harborview Offices
```

Both rounds belong to Harborview Offices. The snapshot carried `sites` and `rounds` as
separate arrays with no link between them, so the model made one up. It invented a
relationship, not an identifier. Every id it printed exists. That is what makes this
failure dangerous: the output looks checkable and passes a check.

## Whether the join can be fixed

Yes, and the fix is in the read model rather than the model. The question was asked again
with the join supplied two ways, at `temperature=0` and `seed=42`, against the rows in the
live cluster. The original run is included for comparison.

| Context given | Result |
| --- | --- |
| original run: `sites`, `rounds`, `notifications`, no `routes` | invented the link outright, round `d1e0fd05` at Northgate Plaza |
| re-run: the same arrays plus `routes`, so the join is derivable in two hops | still wrong on one of the two rounds, `c39e6787` at Northgate Plaza, and the sentence claims the `route_id` says so |
| re-run: one row per round carrying `site_id` and `site_name` | both rounds correct, nothing inferred |

Across four seeds the separate-array context scored 4 of 8 relationship checks, and the
pre-joined context scored 8 of 8. More revealing than the rate: on all four seeds the same
round was wrong. `c39e6787` is the first round in the array and Northgate Plaza is the first
site, and the model bound them to each other while getting the second pair right. It is not
guessing at random. It is aligning the two arrays by position and presenting that as an
identifier match.

The first snapshot had no `routes` array at all, so `route_id` pointed at nothing in the
context. That is the worst case: the relation is absent. Adding routes makes it derivable,
but the model has to match two UUIDs across three arrays, and it got one of two wrong.
Putting the site on the row turns the task into copying, and copying was correct.

So pre-joining removes this class of error, costs one join in SQL that already exists, and
shortens the prompt from 2,159 to 1,972 tokens, which is also where the latency lives. It is
also less data rather than more: four arrays and 3,192 characters become two arrays and 2,908
characters, because `sites` and `routes` disappear and each round gains `route_name`,
`site_id` and `site_name`. What it does not remove is the general risk: the validator in the
next section is still required, because a model that copies a field can still pick the wrong
row.

## What that forces on any real design

1. Send pre-joined rows with provenance, one line per event carrying site, route, round and
   notification. A model handed a relational puzzle will solve it by guessing.
2. Put an id on every claim and make it linkable in the UI. The invented join was caught in
   one SQL query because the ids were printed. Output without ids cannot be reviewed.
3. Keep the "not in data" instruction and test it. It is the cheapest guard available and it
   works at this model size.
4. Aggregate server-side and prompt with the digest. That is the difference between 0.9s and
   83 seconds.
5. Build the eval harness before the feature. Minimum scoring: id citation accuracy, refusal
   accuracy on absent entities, and a relationship check that reconciles every stated link
   against the database.

## Options

| Option | Latency | Cost | Data | Fit |
| --- | --- | --- | --- | --- |
| Ollama with granite3.1-dense:2b (this evaluation) | 0.9s warm, 83s on a 1k token prompt | free | stays on the machine | fine for offline work, sensitive to prompt size |
| OpenShift AI serving Granite | depends on the cluster and GPU | cluster cost | stays in cluster | the production path for an on-prem install, see `docs/openshift.md` |
| Hosted API | 1 to 3s | per token | leaves the cluster | fastest to build, worst fit for security operations data |

## Decision

Not shipped. The evaluation shows a 2.5B model can refuse correctly and quote real ids, and
also shows it will confidently invent a join that the data implies but does not contain.
Shipping it would need everything in the previous section: a read model, an eval harness,
id-linkable output, prompt size discipline and audit logging of every prompt. That is a
phase of its own, and it must never gain write access.
