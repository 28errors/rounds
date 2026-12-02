import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '../api/client.js';
import SyncBadge from '../components/SyncBadge.jsx';

function describe(value) {
  return value ? new Date(value).toLocaleString() : '';
}

export default function RoundProgressScreen({ roundId }) {
  const [round, setRound] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const fetchRound = useCallback(async () => {
    if (roundId) return apiFetch(`/rounds/${roundId}`);
    const data = await apiFetch('/rounds/active');
    return data && data.round ? data.round : null;
  }, [roundId]);

  useEffect(() => {
    let alive = true;
    fetchRound()
      .then((data) => {
        if (alive) setRound(data);
      })
      .catch((err) => {
        if (alive) setError(err.message || 'Could not load this round.');
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [fetchRound]);

  async function onComplete() {
    if (!round) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/rounds/${round.id}/complete`, { method: 'POST' });
      setRound(await fetchRound());
    } catch (err) {
      if (err && err.status === 409) {
        setError('Round already completed.');
      } else {
        setError(err && err.message ? err.message : 'Could not complete the round.');
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <SyncBadge />
      {error ? <p className="error" role="alert">{error}</p> : null}
      {loading ? <p className="muted">Loading…</p> : null}
      {!loading && !round ? <p className="centered">No active round.</p> : null}

      {round ? (
        <>
          <h1>Round progress</h1>
          <div className="card stack">
            <p className="muted">Due by {describe(round.due_by)}</p>
            <p><span className="badge">{round.status}</span></p>
            {round.scans && round.scans.length > 0 ? (
              <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
                {round.scans.map((scan) => (
                  <li key={scan.id} style={{ padding: '8px 0', borderBottom: '1px solid var(--surface-2)' }}>
                    <div>{scan.checkpoint_id}</div>
                    <div className="muted">{describe(scan.scanned_at)}</div>
                    {(scan.flags || []).map((flag) => (
                      <span key={flag} className="badge warn" style={{ marginRight: 4 }}>{flag}</span>
                    ))}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">No checkpoints scanned yet.</p>
            )}
          </div>
          <button type="button" onClick={onComplete} disabled={busy || round.status !== 'in_progress'}>
            Complete round
          </button>
        </>
      ) : null}
    </div>
  );
}
