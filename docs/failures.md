# What went wrong

Every defect, environment failure and dead end hit while building this, with the cause and
what fixed it. The point is not to list mistakes but to show that each one was diagnosed
rather than worked around, and that the fix was verified afterwards.

Ordered by area. Anything still open says so.

## Environment and tooling

| What happened | Cause | Fix |
| --- | --- | --- |
| WSL2 would not start at all: `WSL_E_HYPERV_NOT_INSTALLED`, then `ERROR_INVALID_HANDLE` | Two separate faults. The virtualisation device `ROOT\VID\0000` was disabled in the registry (`ConfigFlags=0x1`, problem code 22), and the `HvHost` service was set to disabled (`START_TYPE=4`), so only the `PnpManager` stack was present | Cleared `ConfigFlags`, ran `pnputil /scan-devices`, then `Enable-PnpDevice`. Set `HvHost` to automatic. Verified with `wsl -d Ubuntu -- echo WSL-OK` and `hcsdiag processortopology` reporting 16 logical processors |
| `pnputil /enable-device` refused with "device is not connected" even though the device was present | The device had no function stack, so there was nothing for the enable call to bind to | Registry change plus `Enable-PnpDevice` instead of `pnputil` |
| Several other devices were disabled in the same tweak batch (HPET, RDPBUS, GS Wavetable), and `ExitLagPmService` fails at every boot | An earlier "debloat" pass by hand. The failing service is the likely original culprit | Documented as a known property of this machine. WSL and Docker now start reliably |
| `docker build` failed with "no POM in this directory (/src)" and "path /opt/rounds/api not found" | `/mnt/c` is not mounted between separate WSL sessions, so the build context silently did not exist | Mount C: inside every script, then assert the directory exists and fail loudly |
| Scripts sent with `wsl bash -s < script.sh` stopped halfway with no error | `docker compose exec` inside such a script consumes stdin, which is the script itself. Everything after that line is never read | Run scripts as files with `</dev/null` instead of piping them |
| No load generator: `hey` was unavailable (403 from S3, 404 on GitHub releases) | Distribution channel, not a local problem | Wrote a stdlib asyncio generator. First version opened a TCP connection per request, which later exposed a measurement bug (see below) |
| The worker could not be built on the host | No JDK or Maven on the Windows machine | Built the jar in `maven:3.9-eclipse-temurin-21`, later installed JDK 21 and Maven locally |
| Helm 4.x installed by default, but the chart assumes 3.x behaviour | Upstream default moved | Pinned 3.16.4 |
| 46 files of Maven build output were committed, and surefire reports carried the Windows username and the machine PATH | `.gitignore` did not cover `target/` | Untracked, ignored, and the whole history rewritten. `.git` went from 25 MB to 369 KB |

## Application defects found by verification

| What happened | Cause | Fix |
| --- | --- | --- |
| The compose stack could not have worked at all. The api would have talked to a database on itself | `.env` supplied `DATABASE_URL` and `REDIS_URL` as `localhost`, and compose passed them through unchanged, so inside the container `localhost` is the api container | Network-level URLs as compose overrides. Verified 12 of 12 journey checks across 3 users and 2 sites |
| The compose stack never ran migrations, so it started against an empty schema | There was no migration step, only an initContainer in the chart | Added a one-shot `migrate` service that the api waits for |
| The api reported healthy while the worker was still starting | No healthcheck, and no dependency ordering | api healthcheck plus `depends_on: service_healthy` for the worker |
| Kubernetes killed healthy pods under load. Client failures reached 15.6% | The probes set no `timeoutSeconds`, so the kubelet used its 1-second default and failed liveness checks on a busy but healthy container | Explicit 3-second timeout and a patient liveness threshold. Client failures fell to 0.38%, restarts to zero |
| Missed-round escalation can be silently skipped when more than one worker replica runs | Round state lives in a `HashMap` inside each replica, while the consumer group is shared. If one replica sees `round.started` and another sees `round.completed`, the second has no record of the round and returns null instead of escalating | Documented in STATUS and in the class. The chart runs a single replica. A real fix means moving round state into Redis or partitioning the stream by round id. Open |
| Alarm levels 2 and 3 are covered by unit tests but were never exercised live | The cluster demo only produced level 1 before it was shut down | Open, and listed as such |
| Concurrent identical `client_id` requests are handled by replay on unique-index violation, but that path has never been hit in parallel | No test drives two requests at once | Open |

## Measurement and observability

| What happened | Cause | Fix |
| --- | --- | --- |
| Prometheus said an alert was firing, but nothing was ever delivered | `prometheus.yml` had no `alerting:` block, so the rule evaluated and stopped there | Wired Alertmanager, validated with `amtool check-config`, proved with a synthetic alert and then with a real SLO-2 firing |
| The SLO reported p95 of 0.48s while the client measured 700 to 900ms | The instrumentation records handler time. Time spent in the accept queue before the handler runs is invisible to it | Not a bug to fix. Documented in `slo.md` as what the SLO does and does not measure, and the load generator was rewritten to keep connections alive so the two numbers are comparable |
| A soak of 48,012 attempts produced 7,503 connection failures (15.6%) with zero 5xx | The server was fine. Connections were refused or reset before a request existed, so no error rate moved | Documented as a property of the SLO: it describes handler behaviour, not user-perceived availability |
| The load generator's own p95 disagreed with the server's until it was rewritten | New TCP connection per request adds handshake time that the server never sees | Keep-alive generator, which is what finally moved the server-side measurement |
| The second worker replica would not join the group cleanly on restart | The consumer group already existed and the join path had never been exercised | Restart recovery test plus a second-replica start in the demo |

## CI and supply chain

| What happened | Cause | Fix |
| --- | --- | --- |
| The Trivy gate failed on first run | Base images were stale, Netty needed a pin, the nginx tag was not fixed, and the OWASP job wanted an NVD key it did not have | Fresh base images, Netty pinned, nginx on a stable tag, OWASP configured with the key optional |
| The OWASP step ran with no data | `NVD_API_KEY` was a repository secret but Actions does not inject secrets into a step environment automatically | Mapped the secret into the step env explicitly |
| The OWASP database refresh failed without a key | `autoUpdate` against NVD without credentials | Disabled autoUpdate until the key was wired |
| `scripts/` was never linted, so six dead `# noqa: E402` directives and an unclosed log handle lived there unnoticed | The workflow ran ruff on `app tests` only | Fixed both, and added `../scripts` to the workflow so the gap cannot reopen |

## Documentation

| What happened | Cause | Fix |
| --- | --- | --- |
| `STATUS.md` carried 391 emoji and 52 em dashes, and most bullets opened with a bold label | Written in assistant cadence rather than engineering prose | Rewritten in plain prose with every measurement kept. Zero emoji, zero em dashes. The docs carried about 50 more between them, all removed |
| The status file claimed JDK 1.8 and no Maven | True in phase 1, never revisited | Corrected |
| The status file said 12 tables | The count was taken from the initial migration and never updated after `0002` added notifications | Corrected to 13 |
| ADR-0003 claimed this machine could not run Docker | Written before the WSL fault was fixed | Amended with a retraction rather than edited, so the record shows the change of position |
| The README said "roundouts" | Typo | Fixed |
| Commit subjects were semicolon-chained dumps of every change in the commit | Written as change logs rather than messages | All 26 rewritten to short human subjects. Tree hash verified identical before and after, so content was untouched |

## The AI evaluation

| What happened | Cause | Fix |
| --- | --- | --- |
| Granite 2B invented a round-to-site link: real round id, real site id, wrong pair | The first snapshot had no `routes` array, so `route_id` pointed at nothing, and the model produced the relation anyway | Pre-joined the read model. Measured 4 of 8 relationship checks wrong before, 8 of 8 correct after |
| The wrong answer was stable across four seeds, always the same round | The model aligns the two arrays by position instead of matching identifiers: first round to first site. It is not sampling noise, so a seed sweep alone would never have caught it | Documented with the numbers. The structural fix is the same, pre-join and validate links against the database |
| The first evaluation draft said the run used the CPU | The hardware line was assumed rather than read | `ollama ps` reported `100% GPU` on the RTX 3050 Ti. Corrected in the doc |
| The first call took 83.2 seconds for 200 tokens of output | Prompt ingestion of a 1,055-token JSON blob dominates, not generation (86 tok/s) | The design consequence is to aggregate server-side and send a digest, not raw tables |

## What the pattern says

Three of these were found only because something was actually run: the compose stack that
dialled itself, the probe timeout that killed healthy pods, and the round state that splits
across replicas. None of them are visible in a test suite or a code review. They are the
argument for the drills in `STATUS.md`, and they are the reason the status file distinguishes
verified from assumed.
