# Running Rounds on OpenShift

**Status: analysis only. Not executed.** Nothing in this document was run against an
OpenShift cluster. It is a deployment-gap audit of the existing Helm chart against
OpenShift's default security model, written so the work is a checklist rather than a
discovery exercise. Treat every item as "expected to be required", not "verified".

The chart itself is unchanged by this document; it still passes `helm lint --strict` and
renders 13 resources for a plain Kubernetes target.

## What is different about OpenShift

OpenShift's default `restricted-v2` SCC runs every container:

- as an **arbitrary UID** allocated from the namespace range (not the image's `USER`),
- always in **group 0**, with root filesystem expectations of a non-root process,
- with **all Linux capabilities dropped** and no privilege escalation,
- and therefore **unable to bind ports below 1024**.

That collides with three things in this repo.

## Gap audit

| Component | Current state | What breaks on OpenShift | Change needed |
| --- | --- | --- | --- |
| **web** (nginx) | `nginx:stable-alpine`, `listen 80;` in `web/nginx.conf`, runs as root master | cannot bind :80 as non-root; `/var/cache/nginx` and `/var/run` are not writable by the arbitrary UID | switch the image to `nginxinc/nginx-unprivileged`, `listen 8080`, `EXPOSE 8080`, and point the Service `targetPort` at 8080 |
| **api** | `USER rounds` (uid 10001) from the Dockerfile | the `USER` directive is replaced by the namespace UID; `/home/rounds` may not exist and must not be needed | ensure nothing writes outside `/tmp` (`PYTHONDONTWRITEBYTECODE=1` is already set), mount an `emptyDir` at `/tmp`, set `readOnlyRootFilesystem: true` and `allowPrivilegeEscalation: false` |
| **worker** | `USER worker` (system user, no fixed uid) | same as api: arbitrary UID, no home | same hardening; it only reads its jar and talks to Redis/API, so no writable volume is needed |
| **migrate** (initContainer) | runs `alembic upgrade head` as the api user | fine under arbitrary UID (it writes only to Postgres) | none, but it inherits the api image's uid constraints |
| **postgres** | official `postgres:16-alpine`, expects to own `PGDATA` | the official entrypoint runs as root to `chown` the volume, which `restricted-v2` forbids | either an initContainer that fixes ownership with `fsGroup`, or (simpler, boring) swap to `bitnami/postgresql` which supports arbitrary UIDs, or apply a targeted SCC that allows the fixed uid, which is a deliberate and auditable decision either way |
| **redis** | official `redis:7-alpine`, writes AOF to `/data` | same ownership problem as postgres | `fsGroup` + writable volume, or `bitnami/redis` |
| **ingress** | `ingress.enabled: false`; chart can emit an Ingress | OpenShift prefers `Route`; its Ingress controller does translate Ingress, but Routes are the native object | keep `ingress.enabled=false` in-cluster and `oc expose svc/rounds-web` (or `oc create route edge --service=rounds-web` for TLS termination) |
| **image source** | `ghcr.io/28errors/rounds-*:main`, private | the namespace has no pull permission; Pods will ImagePullBackOff | create a `docker-registry` secret and reference it as `imagePullSecrets`, or mirror the images into the internal registry with an ImageStream import and let the build pipeline push there |
| **secrets** | chart generates `JWT_SECRET`/`WORKER_TOKEN` unless `existingSecret` is set | acceptable in a dev project, and OpenShift's `Secret` is fine here | prefer `existingSecret` in OpenShift and create it from a sealed/ESO source |

Nothing in the chart needs a privileged or host-networked pod, so no SCC beyond the
default should be necessary once the images are non-root-friendly.

## Target sequence (planned, unverified)

```bash
oc new-project rounds
oc create secret docker-registry ghcr-pull \
  --docker-server=ghcr.io --docker-username=28errors --docker-password="$GHCR_TOKEN"

# render with the OpenShift-shaped overrides once the images are rebuilt non-root
helm template rounds deploy/helm/rounds \
  --set web.image.repository=ghcr.io/28errors/rounds-web-unpriv \
  --set secrets.existingSecret=rounds-secret \
  > rounds-openshift.yaml
oc apply -f rounds-openshift.yaml
oc expose svc/rounds-web          # or: oc create route edge --service=rounds-web
```

## Free tier reality (confirm the terms before relying on them)

- **Red Hat Developer Sandbox** is a free shared OpenShift instance with no credit card,
  but it is time-limited (currently ~30 days, renewable), quota-limited (small CPU/RAM
  ceilings; this stack requests ~0.5 CPU / ~1.5 Gi across six pods), and it grants no
  cluster-admin, so cluster-scoped objects (AggregateClusterRole, some SCC changes) are
  out of reach.
- The paid **OpenShift Container Platform** self-managed trial is a different product from
  the sandbox; do not assume sandbox limits describe it.
- Terms change; read them at signup. Nothing here is a commitment to spend money.

## How this relates to Phase 8's AI assistant

The enterprise story for the assistant is **OpenShift AI / RHOAI** serving an IBM Granite
model, which keeps prompts and operational data inside the cluster. That path is recorded
in `docs/ai-assistant.md` as the hosted-on-cluster option; the local evaluation there uses
Ollama instead because it needs no cluster and no account.
