import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../api/client.js';
import { enqueue } from '../db/outbox.js';
import SyncBadge from '../components/SyncBadge.jsx';
import { createFallbackScanner, detectOnce, extractToken, isBarcodeDetectorSupported } from '../scanning/qr.js';

export default function ScanScreen() {
  const [mode, setMode] = useState('loading');
  const [round, setRound] = useState(null);
  const [sites, setSites] = useState([]);
  const [routes, setRoutes] = useState([]);
  const [siteId, setSiteId] = useState('');
  const [routeId, setRouteId] = useState('');
  const [tokenInput, setTokenInput] = useState('');
  const [recent, setRecent] = useState([]);
  const [error, setError] = useState(null);
  const [devBusy, setDevBusy] = useState(false);
  const videoRef = useRef(null);
  const devTools = import.meta.env.DEV || import.meta.env.VITE_DEV_TOOLS === '1';

  useEffect(() => {
    let alive = true;
    apiFetch('/rounds/active')
      .then((data) => {
        if (!alive) return null;
        if (data && data.round) {
          setRound(data.round);
          setMode('scan');
          return null;
        }
        setMode('setup');
        return apiFetch('/sites').then((list) => {
          if (!alive) return;
          const rows = list || [];
          setSites(rows);
          if (rows.length > 0) setSiteId(rows[0].id);
        });
      })
      .catch((err) => {
        if (!alive) return;
        setError(err.message || 'Could not load your round.');
        setMode('setup');
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!siteId) return undefined;
    let alive = true;
    apiFetch(`/sites/${siteId}/routes`)
      .then((list) => {
        if (!alive) return;
        const rows = list || [];
        setRoutes(rows);
        if (rows.length > 0) setRouteId(rows[0].id);
      })
      .catch((err) => {
        if (alive) setError(err.message || 'Could not load routes.');
      });
    return () => {
      alive = false;
    };
  }, [siteId]);

  const submitToken = useCallback(
    async (token) => {
      if (!round) return;
      try {
        await enqueue(`/rounds/${round.id}/scan-token`, 'POST', {
          qr_token: token,
          scanned_at: new Date().toISOString(),
        });
        setRecent((prev) => [{ token, at: new Date().toISOString() }, ...prev].slice(0, 5));
        setTokenInput('');
        setError(null);
      } catch (err) {
        setError(err.message || 'Could not queue that scan.');
      }
    },
    [round],
  );

  useEffect(() => {
    if (mode !== 'scan') return undefined;
    let cancelled = false;
    let stream = null;
    let timer = null;
    let fallback = null;

    const release = () => {
      if (timer) clearInterval(timer);
      if (stream) stream.getTracks().forEach((track) => track.stop());
      if (fallback) fallback.stop().catch(() => {});
    };

    const onDecoded = (text) => {
      const token = extractToken(text);
      if (token) submitToken(token);
    };

    const startFallback = async () => {
      try {
        const scanner = await createFallbackScanner('qr-reader', onDecoded);
        if (cancelled) return scanner.stop().catch(() => {});
        await scanner.start();
        fallback = scanner;
      } catch {
        // no camera scanner here; manual entry still works
      }
    };

    const start = async () => {
      const media = typeof navigator === 'undefined' ? null : navigator.mediaDevices;
      if (!media || !media.getUserMedia) return;
      if (!isBarcodeDetectorSupported()) return startFallback();
      try {
        stream = await media.getUserMedia({ video: { facingMode: 'environment' } });
        const video = videoRef.current;
        if (cancelled || !video) return startFallback();
        video.srcObject = stream;
        await video.play().catch(() => {});
        timer = setInterval(async () => {
          try {
            const raw = await detectOnce(videoRef.current);
            if (raw) onDecoded(raw);
          } catch {
            // frame not decodable, keep going
          }
        }, 500);
      } catch {
        if (!cancelled) await startFallback();
      }
    };

    start();
    return () => {
      cancelled = true;
      release();
    };
  }, [mode, submitToken]);

  function onSiteChange(id) {
    if (id === siteId) return;
    setSiteId(id);
    setRoutes([]);
    setRouteId('');
  }

  async function onStartRound(event) {
    event.preventDefault();
    if (!routeId) return;
    setError(null);
    try {
      setRound(await apiFetch('/rounds', { method: 'POST', body: { route_id: routeId } }));
      setMode('scan');
    } catch (err) {
      setError(err.message || 'Could not start the round.');
    }
  }

  async function onSimulateScan() {
    if (!round) return;
    setDevBusy(true);
    setError(null);
    try {
      const list = await apiFetch(`/dev/rounds/${round.id}/tokens`);
      const queued = new Set(recent.map((entry) => entry.token));
      const next = (list || []).find((cp) => !cp.scanned && !queued.has(cp.qr_token));
      if (!next) {
        setError('every checkpoint on this round is already scanned');
        return;
      }
      await submitToken(next.qr_token);
    } catch (err) {
      setError(err.message || 'The simulate button needs DEV_SCAN_HELPERS=1 on the api.');
    } finally {
      setDevBusy(false);
    }
  }

  function onManualScan(event) {
    event.preventDefault();
    const token = extractToken(tokenInput);
    if (!token) {
      setError('That is not a valid checkpoint code.');
      return;
    }
    submitToken(token);
  }

  return (
    <div className="stack">
      <SyncBadge />
      {error ? <p className="error" role="alert">{error}</p> : null}
      {mode === 'loading' ? <p className="muted">Loading…</p> : null}

      {mode === 'scan' && round ? (
        <>
          <h1>Scan</h1>
          {round.due_by ? <p className="muted">Due by {new Date(round.due_by).toLocaleTimeString()}</p> : null}
          <div className="card">
            <video ref={videoRef} muted playsInline style={{ width: '100%', borderRadius: 8 }} />
            <div id="qr-reader" />
          </div>
          <form className="card" onSubmit={onManualScan}>
            <label htmlFor="checkpoint-code">Checkpoint code</label>
            <input
              id="checkpoint-code"
              value={tokenInput}
              onChange={(event) => setTokenInput(event.target.value)}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck="false"
            />
            <button type="submit" style={{ marginTop: 12 }}>Scan</button>
          </form>
          {devTools ? (
            <div className="card">
              <p className="muted">Test helper</p>
              <button type="button" onClick={onSimulateScan} disabled={devBusy}>
                {devBusy ? 'Scanning…' : 'Simulate scan'}
              </button>
            </div>
          ) : null}
          {recent.length > 0 ? (
            <div>
              <p className="muted">Recent scans</p>
              {recent.map((entry) => (
                <span key={entry.at} className="badge ok" style={{ marginRight: 6 }}>{entry.token}</span>
              ))}
            </div>
          ) : null}
        </>
      ) : null}

      {mode === 'setup' ? (
        <form className="card stack" onSubmit={onStartRound}>
          <h1>Start a round</h1>
          <div>
            <label htmlFor="site">Site</label>
            <select id="site" value={siteId} onChange={(event) => onSiteChange(event.target.value)}>
              {sites.map((site) => <option key={site.id} value={site.id}>{site.name}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="route">Route</label>
            <select id="route" value={routeId} onChange={(event) => setRouteId(event.target.value)}>
              {routes.map((route) => <option key={route.id} value={route.id}>{route.name}</option>)}
            </select>
          </div>
          <button type="submit" disabled={!routeId}>Start round</button>
        </form>
      ) : null}
    </div>
  );
}
