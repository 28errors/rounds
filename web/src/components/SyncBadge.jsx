import { useEffect, useState } from 'react';
import { subscribeSync } from '../sync/syncEngine.js';

export default function SyncBadge() {
  const [state, setState] = useState({ online: true, queued: 0, lastError: null });

  useEffect(() => subscribeSync((snapshot) => setState(snapshot)), []);

  let className = 'badge ok';
  let text = 'synced';
  if (!state.online) {
    className = 'badge danger';
    text = 'offline';
  } else if (state.queued > 0) {
    className = 'badge warn';
    text = `${state.queued} queued`;
  }

  return (
    <span className={className} aria-live="polite" title={state.lastError ? String(state.lastError) : 'all changes synced'}>
      {text}
    </span>
  );
}
