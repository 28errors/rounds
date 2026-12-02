import { useEffect, useState } from 'react';
import { apiFetch } from '../api/client.js';
import SyncBadge from '../components/SyncBadge.jsx';

const SEVERITY_CLASS = { high: 'badge danger', medium: 'badge warn', low: 'badge ok' };

export default function MyReportsScreen() {
  const [incidents, setIncidents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let alive = true;
    apiFetch('/incidents')
      .then((list) => {
        if (alive) setIncidents(list || []);
      })
      .catch((err) => {
        if (alive) setError(err.message || 'Could not load your reports.');
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <div className="stack">
      <SyncBadge />
      <h1>My reports</h1>
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      {loading ? <p className="muted">Loading…</p> : null}
      {!loading && !error && incidents.length === 0 ? (
        <p className="centered">No reports yet</p>
      ) : null}
      {incidents.map((incident) => (
        <div className="card" key={incident.id}>
          <div>
            <strong>{incident.category}</strong>{' '}
            <span className={SEVERITY_CLASS[incident.severity] || 'badge'}>{incident.severity}</span>
          </div>
          <p className="muted">
            {incident.created_at ? new Date(incident.created_at).toLocaleString() : ''}
          </p>
          <p>{incident.body}</p>
        </div>
      ))}
    </div>
  );
}
