import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';

const POLL_MS = 15000;
const STALE = 'Could not reach the server — showing stale data';

function clock(value) {
  if (!value) return '';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function levelClass(level) {
  if (level === 'critical') return 'danger';
  if (level === 'warning') return 'warn';
  return 'ok';
}

function severityClass(severity) {
  if (severity === 'high') return 'danger';
  if (severity === 'medium') return 'warn';
  return 'ok';
}

export default function SupervisorDashboardScreen() {
  const { user, ready } = useAuth();
  const allowed = Boolean(user && (user.role === 'supervisor' || user.role === 'admin'));

  const [rounds, setRounds] = useState([]);
  const [alarms, setAlarms] = useState([]);
  const [incidents, setIncidents] = useState([]);
  const [loadError, setLoadError] = useState('');
  const [ackError, setAckError] = useState('');
  const [search, setSearch] = useState('');
  const [acking, setAcking] = useState('');

  const loadLive = useCallback(async () => {
    try {
      const [nextRounds, nextAlarms] = await Promise.all([
        apiFetch('/rounds?status=in_progress'),
        apiFetch('/alarms'),
      ]);
      setRounds(nextRounds || []);
      setAlarms(nextAlarms || []);
      setLoadError('');
    } catch {
      setLoadError(STALE);
    }
  }, []);

  useEffect(() => {
    if (!allowed) return undefined;
    // Deferred: keeps the effect body free of synchronous setState (cascading renders).
    queueMicrotask(loadLive);
    const timer = setInterval(loadLive, POLL_MS);
    return () => clearInterval(timer);
  }, [allowed, loadLive]);

  useEffect(() => {
    if (!allowed) return undefined;
    let active = true;
    apiFetch('/incidents')
      .then((list) => {
        if (active) setIncidents(list || []);
      })
      .catch(() => {
        if (active) setLoadError(STALE);
      });
    return () => {
      active = false;
    };
  }, [allowed]);

  if (!ready) return <div className="centered">loading…</div>;
  if (!allowed) return <div className="centered">Supervisor access only</div>;

  async function acknowledge(alarmId) {
    setAckError('');
    setAcking(alarmId);
    try {
      await apiFetch(`/alarms/${alarmId}/ack`, { method: 'POST' });
      await loadLive();
    } catch (err) {
      if (err && err.status === 409) {
        setAckError('Already acknowledged by someone else');
        await loadLive();
      } else {
        setAckError('Could not acknowledge — try again');
      }
    } finally {
      setAcking('');
    }
  }

  const term = search.trim().toLowerCase();
  const reports = term
    ? incidents.filter((incident) =>
        [incident.category, incident.severity, incident.body].some((field) =>
          String(field || '').toLowerCase().includes(term)
        )
      )
    : incidents;

  return (
    <div className="stack">
      <h1>Supervisor</h1>

      {loadError ? (
        <p className="error" role="alert">
          {loadError}
        </p>
      ) : null}

      <section>
        <h2>Live rounds</h2>
        {rounds.length === 0 ? (
          <p className="muted">No rounds in progress</p>
        ) : (
          rounds.map((round) => (
            <div className="card" key={round.id}>
              <strong>{round.guard_name}</strong>
              <p className="muted">Due {clock(round.due_by)}</p>
              <span className="badge">{round.scan_count} scans</span>
            </div>
          ))
        )}
      </section>

      <section>
        <h2>Alarms</h2>
        {ackError ? (
          <p className="error" role="alert">
            {ackError}
          </p>
        ) : null}
        {alarms.length === 0 ? (
          <p className="muted">No alarms</p>
        ) : (
          alarms.map((alarm) => (
            <div className="card" key={alarm.id}>
              <span className={`badge ${levelClass(alarm.level)}`}>{alarm.level}</span>{' '}
              <span className="muted">raised {clock(alarm.raised_at)}</span>
              {alarm.status === 'acknowledged' ? (
                <p>
                  <span className="badge ok">acknowledged</span>
                </p>
              ) : (
                <>
                  <p>{alarm.status}</p>
                  <button
                    type="button"
                    disabled={acking === alarm.id}
                    onClick={() => acknowledge(alarm.id)}
                  >
                    Acknowledge
                  </button>
                </>
              )}
            </div>
          ))
        )}
      </section>

      <section>
        <h2>Reports</h2>
        <label htmlFor="report-search">Search reports</label>
        <input
          id="report-search"
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        {reports.length === 0 ? (
          <p className="muted">No matching reports</p>
        ) : (
          reports.map((incident) => (
            <div className="card" key={incident.id}>
              <span className={`badge ${severityClass(incident.severity)}`}>{incident.severity}</span>{' '}
              <strong>{incident.category}</strong>
              <p className="muted">{clock(incident.occurred_at)}</p>
              <p>{incident.body}</p>
            </div>
          ))
        )}
      </section>
    </div>
  );
}
