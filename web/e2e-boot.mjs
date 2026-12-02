// Boot helper for the e2e API server: fresh sqlite db -> seed -> uvicorn + fakeredis TCP.
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const apiDir = path.resolve(here, '../api');
// Windows venv layout vs POSIX; the CI e2e job creates api/.venv the same way.
const python = process.platform === 'win32'
  ? path.join(apiDir, '.venv', 'Scripts', 'python.exe')
  : path.join(apiDir, '.venv', 'bin', 'python');

const env = {
  ...process.env,
  // Fresh random signing key per e2e boot (the db is reseeded each run anyway).
  JWT_SECRET: crypto.randomUUID().replace(/-/g, '') + crypto.randomUUID().replace(/-/g, ''),
  DATABASE_URL: 'sqlite:///./e2e.db',
  REDIS_URL: 'redis://127.0.0.1:6390/0',
  CORS_ORIGINS: 'http://localhost:5173',
  COOKIE_SECURE: 'false',
};

for (const suffix of ['', '-journal', '-wal', '-shm']) {
  fs.rmSync(path.join(apiDir, `e2e.db${suffix}`), { force: true });
}

execFileSync(python, [path.resolve(here, '../scripts/seed_data.py')], { cwd: apiDir, env, stdio: 'inherit' });

// No Redis daemon on this machine: fakeredis serves the RESP protocol on 6390 and the
// API keeps using the real redis client. Port 8000 is occupied by another project.
const bootstrap = `
import threading
import uvicorn
from fakeredis import TcpFakeServer

server = TcpFakeServer(("127.0.0.1", 6390), server_type="redis")
threading.Thread(target=server.serve_forever, daemon=True).start()
uvicorn.run("app.main:app", host="127.0.0.1", port=8010, log_level="warning")
`;

const child = spawn(python, ['-c', bootstrap], { cwd: apiDir, env, stdio: 'inherit' });
child.on('exit', (code) => process.exit(code ?? 0));
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => child.kill());
}
