# Service-level objectives — Rounds API

Status: **config-only**. No cluster exists on this machine yet, so none of the
PromQL below has been evaluated against live series. The Prometheus scrape job,
the alert rules, and the Grafana dashboard are written and YAML/JSON-shape
validated; `promtool check rules` is deferred to the kind phase.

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

## Known gaps (recorded honestly)

1. **The alert-worker exposes no metrics.** No Lettuce/JVM scrape job, no
   consumer-lag, retry, or escalation counters. Alert-pipeline health is
   therefore not covered by any SLO — a stuck worker shows up only as missed
   notifications, not as an alert.
2. **`promtool check rules` is deferred.** promtool is not installed here, so
   the rule file was parsed as YAML only; label-name validity, PromQL syntax,
   and rule evaluation are unverified until the kind cluster phase.
3. **Nothing has been scraped or rendered.** The Grafana dashboard
   (`deploy/monitoring/grafana/rounds-api-dashboard.json`) has never been
   imported; its panels are JSON-valid but their queries have never returned
   data. The instrumentator wiring is a sibling slice (`api/app/core/metrics.py`);
   at the time of writing `main.py` does not call it in this tree, so `/metrics`
   was not reachable here — no metric names or label values were observed.
4. **No ingestion of these alerts.** There is no Alertmanager config, no
   routing to the notification pipeline, and no test that a firing alert
   reaches a person. The SLOs stop at "Prometheus would evaluate them".
