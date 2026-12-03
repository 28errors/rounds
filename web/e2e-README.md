# End-to-end test (Playwright)

One spec proving the offline-first story against the real stack, with no Docker needed:
the API runs on sqlite (fresh-seeded per run) with a fakeredis TCP server, and the web
app runs via vite dev.

## Run

```bash
cd web
npx playwright test
```

First time on a machine: `npx playwright install chromium`.

## What it proves

1. Login as the seeded guard works through the real UI.
2. Going offline shows the offline badge; a manual-entry scan (the fallback every
   guard can use when the camera cannot read a code) queues in the IndexedDB outbox
   and is **not** on the server.
3. Reconnecting flushes the outbox: the badge shows synced and the scan exists
   server-side with exactly one `client_id` (idempotency held).
4. The scan is visible in the round progress screen.
5. Reloading the page, and opening a brand-new page, keeps the guard logged in
   (silent refresh via the httpOnly cookie).

## Notes

- The API boots with `COOKIE_SECURE=false` because the local run is plain HTTP;
  production keeps the default `true` behind TLS.
- `e2e-boot.mjs` deletes and reseeds `api/e2e.db` on every run, starts a fakeredis
  TCP server on port 6390, and uvicorn on 8010 (port 8000 may be busy with another
  project on this dev machine).
