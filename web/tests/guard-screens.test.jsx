import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { apiFetch } from '../src/api/client.js';
import { enqueue } from '../src/db/outbox.js';
import { subscribeSync } from '../src/sync/syncEngine.js';
import SyncBadge from '../src/components/SyncBadge.jsx';
import RoundProgressScreen from '../src/screens/RoundProgressScreen.jsx';
import NewIncidentScreen from '../src/screens/NewIncidentScreen.jsx';
import MyReportsScreen from '../src/screens/MyReportsScreen.jsx';

vi.mock('../src/api/client.js', () => ({ apiFetch: vi.fn(), ApiError: class extends Error {} }));
vi.mock('../src/db/outbox.js', () => ({ enqueue: vi.fn() }));
vi.mock('../src/sync/syncEngine.js', () => ({ subscribeSync: vi.fn(() => () => {}) }));

const SCANS = [{ id: 'scan-1', checkpoint_id: 'cp-north-gate', scanned_at: '2026-12-01T09:05:00Z', flags: ['out_of_order'] }];
const ROUND = { id: 'round-1', route_id: 'route-1', status: 'in_progress', due_by: '2026-12-01T10:00:00Z', scans: SCANS };

describe('RoundProgressScreen', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    subscribeSync.mockImplementation(() => () => {});
  });

  it('renders the round, its scans and flags', async () => {
    apiFetch.mockResolvedValue(ROUND);

    render(<RoundProgressScreen roundId="round-1" />);

    expect(await screen.findByText('cp-north-gate')).toBeInTheDocument();
    expect(screen.getByText('in_progress')).toBeInTheDocument();
    expect(screen.getByText('out_of_order')).toBeInTheDocument();
    expect(apiFetch).toHaveBeenCalledWith('/rounds/round-1');
  });

  it('posts the completion and reloads the round', async () => {
    apiFetch.mockResolvedValue(ROUND);

    render(<RoundProgressScreen roundId="round-1" />);
    await screen.findByText('cp-north-gate');

    fireEvent.click(screen.getByRole('button', { name: 'Complete round' }));

    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/rounds/round-1/complete', { method: 'POST' }));
    await waitFor(() => expect(apiFetch.mock.calls.filter((call) => call[0] === '/rounds/round-1')).toHaveLength(2));
  });

  it('explains a 409 from the API', async () => {
    const conflict = Object.assign(new Error('round_not_active'), { status: 409 });
    apiFetch.mockResolvedValueOnce(ROUND).mockRejectedValueOnce(conflict);

    render(<RoundProgressScreen roundId="round-1" />);
    await screen.findByText('cp-north-gate');

    fireEvent.click(screen.getByRole('button', { name: 'Complete round' }));

    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/already completed/i));
  });
});

describe('NewIncidentScreen', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    subscribeSync.mockImplementation(() => () => {});
    enqueue.mockResolvedValue('client-id');
    apiFetch.mockResolvedValue([{ id: 'site-1', name: 'Riverside Depot' }]);
  });

  it('does not queue a report without a description', async () => {
    render(<NewIncidentScreen />);
    await screen.findByLabelText('Site');

    fireEvent.click(screen.getByRole('button', { name: 'Queue report' }));

    await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument());
    expect(enqueue).not.toHaveBeenCalled();
  });

  it('queues the five report fields through the outbox', async () => {
    render(<NewIncidentScreen />);
    await screen.findByLabelText('Site');

    fireEvent.change(screen.getByLabelText('Category'), { target: { value: 'trespass' } });
    fireEvent.change(screen.getByLabelText('Severity'), { target: { value: 'high' } });
    fireEvent.change(screen.getByLabelText('What happened'), { target: { value: 'Gate left unlocked' } });
    fireEvent.click(screen.getByRole('button', { name: 'Queue report' }));

    await waitFor(() => expect(enqueue).toHaveBeenCalledTimes(1));
    const [endpoint, method, body] = enqueue.mock.calls[0];
    expect(endpoint).toBe('/incidents');
    expect(method).toBe('POST');
    expect(body.site_id).toBe('site-1');
    expect(body.category).toBe('trespass');
    expect(body.severity).toBe('high');
    expect(typeof body.occurred_at).toBe('string');
    expect(body.body).toBe('Gate left unlocked');
    expect(body).not.toHaveProperty('client_id');
    expect(await screen.findByText(/Report queued — it will sync automatically/)).toBeInTheDocument();
  });
});

describe('MyReportsScreen', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    subscribeSync.mockImplementation(() => () => {});
  });

  it('lists incidents with a severity badge', async () => {
    apiFetch.mockResolvedValue([
      {
        id: 'incident-1', site_id: 'site-1', category: 'damage', severity: 'high',
        occurred_at: '2026-12-01T08:00:00Z', body: 'Fence panel bent', created_at: '2026-12-01T08:02:00Z',
      },
    ]);

    render(<MyReportsScreen />);

    expect(await screen.findByText('Fence panel bent')).toBeInTheDocument();
    expect(screen.getByText('damage')).toBeInTheDocument();
    expect(screen.getByText('high')).toHaveClass('badge', 'danger');
  });

  it('shows the empty state', async () => {
    apiFetch.mockResolvedValue([]);

    render(<MyReportsScreen />);

    expect(await screen.findByText('No reports yet')).toBeInTheDocument();
  });
});

describe('SyncBadge', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows offline', () => {
    subscribeSync.mockImplementation((cb) => {
      cb({ online: false, queued: 0, sending: false, lastSyncAt: null, lastError: null });
      return () => {};
    });

    render(<SyncBadge />);

    expect(screen.getByText('offline')).toHaveClass('badge', 'danger');
  });

  it('shows the queued count', () => {
    subscribeSync.mockImplementation((cb) => {
      cb({ online: true, queued: 3, sending: false, lastSyncAt: null, lastError: null });
      return () => {};
    });

    render(<SyncBadge />);

    expect(screen.getByText('3 queued')).toHaveClass('badge', 'warn');
  });
});
