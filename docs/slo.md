# Service-level objectives — Rounds API

Status: **live-verified on a real cluster** (2026-12-03, kind v1.34.0 in WSL2).
Every number below was measured from the running stack, not estimated. What was
*not* measured is listed under "Known gaps".

Pipeline: api `/metrics` → Prometheus scrape (target `rounds-api`, observed
**health = up**) → rules in `deploy/monitoring/alerts.yml` → Alertmanager
(`deploy/monitoring/alertmanager.yml`, wired via the `alerting:` block in
`prometheus.yml`) → webhook receiver. `promtool check rules` → **SUCCESS: 2 rules
found**; `amtool check-config` → **SUCCESS**, 1 receiver.

Measurement source for both SLOs: the api's Prometheus endpoint `/metrics`
(exposed by `prometheus-fastapi-instrumentator`, default counters and latency
histogram). Scrape job `rounds-api` targets `rounds-api:8000` every 15s
(`deploy/monitoring/prometheus.yml`).

## SLO-1 — API availability

| Field | Value |
| --- | --- |
| Target | 99% of requests non-5xx over a 30-day window (≤1% 5xx ratio) |
| Enforcement window | rolling 10m ratio; alert fires after 10m sustained |
| Query | `sum(rate(http_requests_total{status=~'5..'}[10m])) / sum(rate(http_requests_total[10m]))` |
| Alert | `SLO1_ApiAvailability` — breach when ratio > 0.01 for 10m, severity `critical` |
| File | `deploy/monitoring/alerts.yml` |

The 30-day figure is the intent; the wired alert only looks at the last 10
minutes, so short spikes page but a slow 30-day erosion will not. No recording
rule or error-budget burn-rate alert exists yet.

## SLO-2 — API latency

| Field | Value |
| --- | --- |
| Target | P95 request latency < 500ms over a 30-day window |
| Enforcement window | rolling 10m; alert fires after 10m sustained |
| Query | `histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[10m])) by (le))` |
| Alert | `SLO2_ApiLatencyP95` — breach when P95 > 0.5s for 10m, severity `warning` |
| File | `deploy/monitoring/alerts.yml` |

The P95 is aggregated across all handlers (no per-route split); a single slow
route is diluted by fast traffic. No latency SLO exists for the web app, the
worker, or the database.

Measured, in sequence: at rest P95 was **0.095s** (well inside the SLO); under
20-concurrency load on `/readyz` — which pings Postgres *and* Redis per request —
it rose to **0.93s** and the rule moved `inactive → pending`; after the 10-minute
`for:` window it went **`state=firing`** (active from 15:59:07Z); when the load
stopped and the window cleared it returned to `inactive`. The rule tracks the real
signal in both directions.

SLO-1 stayed `inactive` throughout because ~50 minutes of drills and load tests
produced **zero 5xx**; its query was still verified to return live series
(`http_requests_total` with `handler`/`method`/`status` labels).

**What this SLO actually measures (important).** Under a heavier follow-up run
(60 concurrent, one new TCP connection per request) clients observed **700–900 ms**
per call while this histogram's p95 stayed at **0.48 s** — i.e. under the 500 ms
threshold, so the alert correctly stayed `inactive`. The instrumentator times the
*handler*; time a request spends queued in the accept backlog before a worker picks
it up is not counted. So this SLO tracks server-side handler latency, not
user-perceived latency, and the two diverge under connection churn. Any capacity
claim must come from a keep-alive client measuring end to end.

**What the run that actually fired the alert looked like** (keep-alive, 100 concurrent
persistent connections, 802 s): **66,172 requests, 100% HTTP 200**, 82 req/s, client-side
p95 **2.37 s** against a server-side p95 of **1.0 s**. Even with connections reused the two
numbers differ by ~2×, because at 100 in-flight requests the queue still lives partly
outside the handler. The alert fired on the server-side number — which is the one it is
defined on — and the delivery chain was captured: `pending` → `firing` → Alertmanager
`active` → `WEBHOOK status=firing alerts=['SLO2_ApiLatencyP95']`.

**And it cannot see connection-level failures at all.** In a second 13-minute soak
(c=20) the client attempted 48,012 requests: **40,509 succeeded and 7,503 failed at
the connection level** — a **15.6% client-observed failure rate** — while Prometheus
recorded **zero 5xx** for the same period, so `SLO1` stayed green throughout. A request
that never reaches a handler is never counted as an error by the app.

That gap hid a real bug: the chart's probes had **no `timeoutSeconds`**, so they inherited
the 1-second default. Under load `/healthz` took longer than 1 s, three liveness failures
killed a perfectly healthy container (`Container api failed liveness probe, will be
restarted`), and clients saw resets. Fixing the probes (3 s timeout; liveness
`periodSeconds: 30`, `failureThreshold: 5`) eliminated the restarts, and the same 60-concurrent
load went from **15.6% failed requests to 0.38%** with max latency down from 5.5 s to 1.1 s.
The lesson holds either way: server-side metrics described a "healthy" service the whole
time it was dropping one in six client connections. User-facing availability needs a
client-side or ingress measurement, which this stack does not yet have.

## Known gaps (recorded honestly)

1. **The alert-worker exposes no metrics.** No Lettuce/JVM scrape job, no
   consumer-lag, retry, or escalation counters. Alert-pipeline health is
   therefore not covered by any SLO — a stuck worker shows up only as missed
   notifications, not as an alert.
2. **No on-call routing.** The receiver is a dev webhook sink pod that logs the
   payload — delivery is proven, paging is not. There are no inhibition rules, no
   notification templates, and no Slack/PagerDuty/Teams integration. Swapping
   `receivers[0].webhook_configs[0].url` is the whole change, but it has not been made.
3. **The 30-day windows are aspirational.** Only the 10-minute alerting windows are
   actually evaluated; there is no long-term storage, no recording rules, and no
   error-budget burn-rate multiwindow alerting.
4. **Grafana provisioning is not in the repo.** The dashboard was imported by
   provisioning a ConfigMap from `deploy/monitoring/grafana/rounds-api-dashboard.json`
   in-cluster (folder "Rounds", title "Rounds API", Grafana 13.3.2); the manifests that
   mount it live in the orchestration directory, not in this repository.
5. **Load numbers are harness-limited.** The generator opens one TCP connection per
   request and traffic went through a NodePort, so the recorded throughput is a floor,
   not a capacity figure.
