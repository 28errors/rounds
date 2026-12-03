# Service level objectives for the Rounds API

Both SLOs were measured on a real cluster on 2026-12-03 (kind, Kubernetes 1.34.0 in WSL2).
Numbers below come from that run. What was not measured is in the gaps section.

The data path is: the api exposes `/metrics` through prometheus-fastapi-instrumentator,
Prometheus scrapes `rounds-api:8000` every 15s, the rules in `deploy/monitoring/alerts.yml`
evaluate, Alertmanager reads `deploy/monitoring/alertmanager.yml` (wired through the
`alerting:` block in `prometheus.yml`) and delivers to a webhook receiver.
`promtool check rules` reports SUCCESS with 2 rules and `amtool check-config` reports
SUCCESS with 1 receiver.

## SLO-1: availability

Target is 99% of requests non-5xx over 30 days, so a 5xx ratio at or below 1%. The wired
alert only looks at a rolling 10 minute window and fires after 10 minutes of breach, at
critical severity.

```
sum(rate(http_requests_total{status=~'5..'}[10m])) / sum(rate(http_requests_total[10m])) > 0.01
```

Alert name `SLO1_ApiAvailability`, file `deploy/monitoring/alerts.yml`.

The 30 day figure is the intent, not something this system measures. There are no
recording rules and no error budget burn rate alert, so a slow erosion over a month would
never page anyone.

Measured: about 50 minutes of drills and load tests, more than 30,000 requests, zero 5xx.
The alert stayed inactive, which is correct. The query was confirmed to return live series
(`http_requests_total` carrying `handler`, `method` and `status` labels).

## SLO-2: latency

Target is P95 under 500ms over 30 days. The alert uses a rolling 10 minute window and
fires after 10 minutes of breach at warning severity.

```
histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[10m])) by (le)) > 0.5
```

Alert name `SLO2_ApiLatencyP95`.

The P95 is aggregated across all handlers, so one slow route is diluted by fast traffic.
There is no latency SLO for the web app, the worker or the database.

What happened when it was measured: at rest P95 was 0.095s, well inside the target. Under
20 concurrent requests on `/readyz`, which pings Postgres and Redis per request, it rose
to 0.93s and the rule went from inactive to pending. Ten minutes later it was firing,
active from 15:59:07Z. When the load stopped the window cleared and it returned to
inactive. The rule tracks the real signal in both directions.

## What these SLOs actually measure

This matters more than the thresholds.

The instrumentator times the handler. Time a request spends queued in the accept backlog
before a worker picks it up is not counted. Under 60 concurrent load with a fresh TCP
connection per request, clients measured 700 to 900ms per call while this histogram's P95
read 0.48s, which is under the threshold, so the alert correctly stayed quiet. The alert
is telling the truth about the handler and nothing about the user.

Reusing connections moves the server-side number closer to reality but not all the way. The
run that eventually fired the alert was keep-alive with 100 concurrent connections over
802 seconds: 66,172 requests, all 200, 82 req/s, client-side P95 2.37s against a
server-side P95 of 1.0s. Even with connections held open the two differ by roughly a
factor of two, because with 100 requests in flight part of the queue still sits outside the
handler. That run took the rule from pending to firing, Alertmanager showed it active, and
the receiver logged `WEBHOOK status=firing alerts=['SLO2_ApiLatencyP95']`.

Any capacity claim needs a keep-alive client measuring end to end. These SLOs cannot
support one on their own.

## What they cannot see at all

Connection level failures never reach a handler, so they never appear in these metrics. In
a second 13 minute soak at concurrency 20 the client made 48,012 attempts: 40,509 succeeded
and 7,503 failed before a handler ran, which is 15.6%. Prometheus recorded zero 5xx for the
same period and SLO-1 stayed green.

The cause was a real bug. The api chart set probes without `timeoutSeconds`, so they used
the 1 second default, and under load three liveness timeouts killed a healthy container.
The Kubernetes event said so directly: `Container api failed liveness probe, will be
restarted`. Raising the probe timeout to 3s and making liveness patient (`periodSeconds:
30`, `failureThreshold: 5`) fixed it. The same 60 concurrency load then produced 0 restarts
and 0.38% failed requests, 71 of 18,745, with max latency 1.1s instead of 5.5s.

The lesson holds either way: the api reported itself healthy through all of it. An
availability number that describes the user has to be measured at the client or at an
ingress, and this stack has neither yet.

## Gaps

1. The worker exposes no metrics. No Lettuce or JVM scrape job, no consumer lag, retry or
   escalation counters. Alert pipeline health is not covered by any SLO, so a stuck worker
   shows up as missing notifications rather than as an alert.
2. No on-call routing. The receiver is a dev sink pod that logs payloads. There are no
   inhibition rules, no notification templates and no Slack, PagerDuty or Teams
   integration. Swapping `receivers[0].webhook_configs[0].url` is the whole change.
3. The 30 day windows are aspirational. Only the 10 minute alerting windows are evaluated.
   There is no long term storage, no recording rules and no multiwindow burn rate alerting.
4. Grafana provisioning is not in the repo. The dashboard was imported by provisioning a
   ConfigMap from `deploy/monitoring/grafana/rounds-api-dashboard.json` in the cluster. The
   manifests that mount it live in the orchestration directory.
5. The load numbers are harness limited. The generator opens one TCP connection per
   request unless stated otherwise, and traffic went through a NodePort, so the recorded
   throughput is a floor rather than a capacity figure.
