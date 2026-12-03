# Runbook: SLO alert response

Audience: whoever is on call when Prometheus fires `SLO1_ApiAvailability` or
`SLO2_ApiLatencyP95`.

**Nothing here has been run.** No cluster exists yet, so the `kubectl`/`helm`
commands are the intended kind-phase procedure, not verified steps. Assume the
monitoring stack is installed in namespace `monitoring` and Rounds in `rounds`.

Common entry points:

```bash
kubectl -n monitoring port-forward svc/prometheus 9090:9090
kubectl -n monitoring port-forward svc/grafana 3000:80
kubectl -n rounds port-forward svc/rounds-api 8000:8000
```

Useful first look in the Prometheus UI (`http://localhost:9090`): the **Alerts**
tab shows which rules are firing, **Graph** accepts the SLO query verbatim.

## SLO1_ApiAvailability (critical)

Summary: `SLO-1 breach: 5xx ratio above 1% over 10m`.

**Symptom.** More than 1% of api responses have been 5xx for at least 10
minutes. Guards see failed scans/acks; supervisors see failed fetches.

**First checks.**

1. Confirm the ratio is real and not a scrape gap:
   `sum(rate(http_requests_total{status=~'5..'}[10m])) / sum(rate(http_requests_total[10m]))`
   and `sum by (status) (rate(http_requests_total[10m]))`.
2. Which routes and statuses:
   `sum by (handler, status) (rate(http_requests_total{status=~'5..'}[10m]))`.
3. Api logs for tracebacks (pod logs):
   `kubectl -n rounds logs deploy/rounds-api --tail=200`.
4. Dependencies: `kubectl -n rounds get pods` and check Postgres/Redis pods;
   `kubectl -n rounds port-forward svc/rounds-api 8000:8000` then
   `GET /readyz` (200 = db+redis ok, 503 means one of them is failing and the body says which).
5. Recent change? Auth failures returning 500 usually mean a config/secret
   regression; DB connection exhaustion shows as 500 on write routes.

**Likely causes.** Postgres down or connection pool exhausted; Redis unreachable
(scan/ack paths depend on it); a bad deploy; unhandled exception on a hot route
(auth, scans).

**Clear condition.** The 10m 5xx ratio is back under 1% and stays there for the
full `for: 10m`, so the alert resolves in Prometheus. If the ratio recovered but
the alert is still firing, check the rule state and the evaluation timestamp.

## SLO2_ApiLatencyP95 (warning)

Summary: `SLO-2 breach: P95 latency above 500ms over 10m`.

**Symptom.** The 95th percentile of api request duration has exceeded 500ms for
10 minutes. Typically first seen as slow supervisor dashboards; guards on
mobile may time out and fall back to the outbox.

**First checks.**

1. Confirm and see the shape:
   `histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[10m])) by (le))`
   then the same query with `by (handler, le)` to find the slow route.
2. Compare with request rate. A burst of traffic can push P95 up without any
   single slow query.
3. Postgres: slow queries / lock waits on the incidents and rounds tables;
   check `kubectl -n rounds logs statefulset/rounds-postgres --tail=100`.
4. Redis: latency or blocked calls (stream reads), same for the api pods.
5. Node pressure: `kubectl -n rounds top pods` (needs metrics-server).

**Likely causes.** Missing index on a growing table; a single expensive route
(report/export style read); DB or Redis latency; CPU throttling of the api pod;
cold start after a rollout.

**Clear condition.** P95 under 0.5s for 10 consecutive minutes, at which point
Prometheus resolves the alert.

## What is NOT covered yet

- **No worker metrics.** The alert-worker exposes nothing to scrape: no
  consumer lag, retry, escalation, or dead-letter counters. A worker outage does
  not fire any SLO alert; it surfaces as missed notifications. If you are
  responding to "alarms didn't go out", check `kubectl -n rounds logs
  deploy/rounds-worker` manually, because there is no dashboard panel for it.
- **No Alertmanager.** These rules have no receiver; firing alerts are visible
  in the Prometheus UI / Grafana only. Nobody is paged.
- **No live verification.** Dashboard import, scrape success, rule evaluation,
  and every command above are untested until the kind cluster phase. `promtool
  check rules` has not run either.
- **No per-route or per-tenant SLOs**, no error-budget burn-rate alerts, and no
  web-app or database SLOs.
