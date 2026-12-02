import { useEffect, useState } from 'react';
import { apiFetch } from '../api/client.js';
import { enqueue } from '../db/outbox.js';
import SyncBadge from '../components/SyncBadge.jsx';

const CATEGORIES = ['damage', 'trespass', 'equipment', 'other'];
const SEVERITIES = ['low', 'medium', 'high'];

function localNow() {
  const now = new Date();
  const offset = now.getTimezoneOffset() * 60000;
  return new Date(now.getTime() - offset).toISOString().slice(0, 16);
}

export default function NewIncidentScreen() {
  const [sites, setSites] = useState([]);
  const [siteId, setSiteId] = useState('');
  const [category, setCategory] = useState('damage');
  const [severity, setSeverity] = useState('medium');
  const [occurredAt, setOccurredAt] = useState(localNow);
  const [body, setBody] = useState('');
  const [error, setError] = useState(null);
  const [queued, setQueued] = useState(false);

  useEffect(() => {
    let alive = true;
    apiFetch('/sites')
      .then((list) => {
        if (!alive) return;
        const rows = list || [];
        setSites(rows);
        if (rows.length > 0) setSiteId(rows[0].id);
      })
      .catch((err) => {
        if (alive) setError(err.message || 'Could not load sites.');
      });
    return () => {
      alive = false;
    };
  }, []);

  async function onSubmit(event) {
    event.preventDefault();
    if (!body.trim() || !siteId) {
      setError('Describe what happened before submitting.');
      return;
    }
    setError(null);
    try {
      await enqueue('/incidents', 'POST', {
        site_id: siteId,
        category,
        severity,
        occurred_at: occurredAt,
        body: body.trim(),
      });
      setQueued(true);
    } catch (err) {
      setError(err.message || 'Could not queue the report.');
    }
  }

  return (
    <div className="stack">
      <SyncBadge />
      {error ? <p className="error" role="alert">{error}</p> : null}

      {queued ? (
        <div className="card">
          <h1>Report queued</h1>
          <p>Report queued — it will sync automatically</p>
          <button type="button" className="secondary" onClick={() => setQueued(false)}>Report another</button>
        </div>
      ) : (
        <form className="card stack" onSubmit={onSubmit}>
          <h1>New incident</h1>
          <div>
            <label htmlFor="incident-site">Site</label>
            <select id="incident-site" value={siteId} onChange={(event) => setSiteId(event.target.value)}>
              {sites.map((site) => <option key={site.id} value={site.id}>{site.name}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="incident-category">Category</label>
            <select id="incident-category" value={category} onChange={(event) => setCategory(event.target.value)}>
              {CATEGORIES.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="incident-severity">Severity</label>
            <select id="incident-severity" value={severity} onChange={(event) => setSeverity(event.target.value)}>
              {SEVERITIES.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="incident-occurred">Occurred at</label>
            <input
              id="incident-occurred"
              type="datetime-local"
              value={occurredAt}
              onChange={(event) => setOccurredAt(event.target.value)}
            />
          </div>
          <div>
            <label htmlFor="incident-body">What happened</label>
            <textarea id="incident-body" rows={4} value={body} onChange={(event) => setBody(event.target.value)} />
          </div>
          <button type="submit">Queue report</button>
        </form>
      )}
    </div>
  );
}
