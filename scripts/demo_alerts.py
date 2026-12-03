"""Phase 3 acceptance demo: the full stack, no Docker.

Boots the API (uvicorn + sqlite, freshly seeded), a fakeredis TCP server, and TWO
alert-worker replicas. Then proves:

  A. a round completed with a skipped checkpoint produces a level-1 notification to
     the guard immediately and a level-2 supervisor notification within the
     escalation window;
  B. a round that never completes (zero interval/grace) is detected as overdue and
     escalates the same way;
  C. with two worker replicas running the whole time, every notification is sent
     exactly ONCE (escalation + per-level Redis dedupe gates).

Run:  cd api && ./.venv/Scripts/python.exe ../scripts/demo_alerts.py
"""
import os
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "api"
WORKER_DIR = ROOT / "alert-worker"
PY = API / ".venv" / "Scripts" / "python.exe"
if not PY.exists():  # non-Windows / POSIX venv layout
    PY = API / ".venv" / "bin" / "python"

_java_home = os.environ.get("JAVA_HOME")
JAVA = (Path(_java_home) / "bin" / ("java.exe" if os.name == "nt" else "java")) if _java_home else Path("java")
DB = API / "demo.db"
API_PORT, REDIS_PORT = 8010, 6390
ESCALATION_S = 8
API_BASE = f"http://127.0.0.1:{API_PORT}"

proc_api = None
workers = []


def sql(query, params=()):
    con = sqlite3.connect(DB)
    try:
        return con.execute(query, params).fetchall()
    finally:
        con.close()


def main() -> int:
    global proc_api
    os.environ.setdefault("JWT_SECRET", "demo-" + secrets.token_urlsafe(32))
    worker_token = "wk-" + secrets.token_urlsafe(32)

    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(DB) + suffix).unlink(missing_ok=True)

    env = {
        **os.environ,
        "DATABASE_URL": "sqlite:///./demo.db",
        "REDIS_URL": f"redis://127.0.0.1:{REDIS_PORT}/0",
        "CORS_ORIGINS": "http://localhost:5173",
        "COOKIE_SECURE": "false",
        "WORKER_TOKEN": worker_token,
    }

    from fakeredis import TcpFakeServer

    redis_server = TcpFakeServer(("127.0.0.1", REDIS_PORT), server_type="redis")
    threading.Thread(target=redis_server.serve_forever, daemon=True).start()

    subprocess.run(
        [str(PY), str(ROOT / "scripts" / "seed_data.py")],
        cwd=API, env=env, check=True, capture_output=True,
    )
    sprint = uuid.uuid4().hex  # sa.Uuid stores 32-char hex (no dashes) on sqlite
    site_id = sql("select id from site order by name limit 1")[0][0]
    con = sqlite3.connect(DB)
    now = "2026-01-01 00:00:00+00:00"
    con.execute(
        "insert into route (id, site_id, name, interval_minutes, grace_minutes,"
        " created_at, updated_at) values (?,?,?,?,?,?,?)",
        (sprint, site_id, "Sprint Route", 0, 0, now, now),
    )
    for pos, row in enumerate(
        con.execute("select id from checkpoint where site_id=? order by name", (site_id,)),
        start=1,
    ):
        con.execute(
            "insert into route_checkpoint (id, route_id, checkpoint_id, position,"
            " created_at, updated_at) values (?,?,?,?,?,?)",
            (uuid.uuid4().hex, sprint, row[0], pos, now, now),
        )
    con.commit()
    con.close()

    proc_api = subprocess.Popen(
        [str(PY), "-m", "uvicorn", "app.main:app", "--port", str(API_PORT), "--log-level", "warning"],
        cwd=API, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(60):
        try:
            if httpx.get(f"{API_BASE}/healthz", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.5)
    else:
        print("FAIL: API did not become healthy")
        return 1

    worker_env = {
        **os.environ,
        "REDIS_URL": f"redis://127.0.0.1:{REDIS_PORT}/0",
        "API_BASE": API_BASE,
        "WORKER_TOKEN": worker_token,
        "ESCALATION_TIMEOUT_SECONDS": str(ESCALATION_S),
        "ALARM_TIMEOUT_SECONDS": str(ESCALATION_S),
    }
    scratch = Path(os.environ.get("TMPDIR") or str(ROOT))
    log_paths = []
    for name in ("demo-worker-1", "demo-worker-2"):
        log_path = scratch / f"rounds-demo-{name}.log"
        log_paths.append(log_path)
        with open(log_path, "w") as log:
            workers.append(
                subprocess.Popen(
                    [str(JAVA), "-jar", "target/alert-worker.jar"],
                    cwd=WORKER_DIR,
                    env={**worker_env, "CONSUMER_NAME": name},
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
            )
    time.sleep(2)
    for worker, log_path in zip(workers, log_paths):
        if worker.poll() is not None:
            print(f"FAIL: worker died at boot - tail of {log_path.name}:")
            print("".join(log_path.read_text(errors="replace").splitlines(keepends=True)[-15:]))
            return 1

    login = httpx.post(
        f"{API_BASE}/auth/login",
        json={"email": "guard@demo.invalid", "password": "Guard!Demo1"},
        timeout=10,
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    guard_id = sql("select id from user where email='guard@demo.invalid'")[0][0]
    supervisor_id = sql("select id from user where email='supervisor@demo.invalid'")[0][0]

    # Flow A: complete a round but skip one of its four checkpoints.
    day_check = sql("select id from route where name='Day Check'")[0][0]
    round_a = httpx.post(
        f"{API_BASE}/rounds", json={"route_id": day_check}, headers=headers, timeout=10
    ).json()["id"]
    tokens = [
        row[0]
        for row in sql(
            "select c.qr_token from checkpoint c join route_checkpoint rc"
            " on rc.checkpoint_id=c.id where rc.route_id=? order by rc.position",
            (day_check,),
        )
    ]
    for token in tokens[:3]:
        httpx.post(
            f"{API_BASE}/rounds/{round_a}/scan-token",
            json={"qr_token": token, "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
                  "client_id": str(uuid.uuid4())},
            headers=headers, timeout=10,
        )
    httpx.post(f"{API_BASE}/rounds/{round_a}/complete", headers=headers, timeout=10)

    # Flow B: start a zero-interval round and never complete it -> overdue.
    round_b = httpx.post(
        f"{API_BASE}/rounds", json={"route_id": sprint}, headers=headers, timeout=10
    ).json()["id"]

    # sa.Uuid stores 32-char hex on sqlite; API responses carry dashed UUIDs.
    round_a_hex, round_b_hex = round_a.replace("-", ""), round_b.replace("-", "")

    deadline = time.time() + (2 * ESCALATION_S) + 20
    guard_rows = supervisor_rows = 0
    while time.time() < deadline:
        guard_rows = sql(
            "select count(*) from notification where user_id=? and kind='round_missed'"
            " and entity_id in (?,?)", (guard_id, round_a_hex, round_b_hex),
        )[0][0]
        supervisor_rows = sql(
            "select count(*) from notification where user_id=? and kind='round_missed'"
            " and body like '%level 2%' and entity_id in (?,?)",
            (supervisor_id, round_a_hex, round_b_hex),
        )[0][0]
        if guard_rows >= 2 and supervisor_rows >= 2:
            break
        time.sleep(1)

    guard_rows = sql(
        "select count(*) from notification where user_id=? and kind='round_missed'"
        " and entity_id in (?,?)", (guard_id, round_a_hex, round_b_hex),
    )[0][0]
    supervisor_rows = sql(
        "select count(*) from notification where user_id=? and kind='round_missed'"
        " and body like '%level 2%' and entity_id in (?,?)",
        (supervisor_id, round_a_hex, round_b_hex),
    )[0][0]

    print(f"guard level-1 notifications (2 missed rounds): {guard_rows}")
    print(f"supervisor level-2 notifications:              {supervisor_rows}")
    for kind, entity_id in (("skipped", round_a_hex), ("overdue", round_b_hex)):
        body = sql("select body from notification where kind='round_missed' and entity_id=?", (entity_id,))
        print(f"round {kind} level-1 body: {body[0][0] if body else 'MISSING'}")

    alive = all(w.poll() is None for w in workers)
    ok = guard_rows == 2 and supervisor_rows == 2 and alive
    print(f"workers alive: {alive}")
    if not ok:
        for log_path in log_paths:
            tail = "".join(log_path.read_text(errors="replace").splitlines(keepends=True)[-15:])
            print(f"--- {log_path.name} tail ---\n{tail}")
    print("DEMO PASS" if ok else "DEMO FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    finally:
        for worker in workers:
            worker.terminate()
        if proc_api:
            proc_api.terminate()
        time.sleep(1)
        for worker in workers:
            if worker.poll() is None:
                worker.kill()
        if proc_api and proc_api.poll() is None:
            proc_api.kill()
        if code == 0:
            for suffix in ("", "-journal", "-wal", "-shm"):
                Path(str(DB) + suffix).unlink(missing_ok=True)
    sys.exit(code)
