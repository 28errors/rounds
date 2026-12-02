import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { apiFetch } from '../src/api/client.js';
import { enqueue } from '../src/db/outbox.js';
import ScanScreen from '../src/screens/ScanScreen.jsx';

vi.mock('../src/api/client.js', () => ({ apiFetch: vi.fn(), ApiError: class extends Error {} }));
vi.mock('../src/db/outbox.js', () => ({ enqueue: vi.fn() }));
vi.mock('../src/sync/syncEngine.js', () => ({ subscribeSync: vi.fn(() => () => {}) }));

const TOKEN = 'abcdefghijklmnopqrstuvwx';
const ROUND = { round: { id: 'round-1', due_by: '2026-12-01T10:00:00Z', status: 'in_progress', scans: [] } };

describe('ScanScreen', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    enqueue.mockResolvedValue('client-id');
  });

  it('shows the site and route pickers when no round is active', async () => {
    apiFetch.mockImplementation((path) => {
      if (path === '/rounds/active') return Promise.resolve({ round: null });
      if (path === '/sites') return Promise.resolve([{ id: 'site-1', name: 'Riverside Depot' }]);
      if (path === '/sites/site-1/routes') {
        return Promise.resolve([{ id: 'route-1', name: 'Perimeter loop', interval_minutes: 60, grace_minutes: 10, checkpoints: [] }]);
      }
      return Promise.resolve(null);
    });

    render(<ScanScreen />);

    await waitFor(() => expect(screen.getByLabelText('Route')).toBeInTheDocument());
    expect(screen.getByLabelText('Site')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Start round' })).toBeInTheDocument();
    expect(enqueue).not.toHaveBeenCalled();
  });

  it('starts a round from the pickers and switches to scanning', async () => {
    apiFetch.mockImplementation((path, options) => {
      if (path === '/rounds/active') return Promise.resolve({ round: null });
      if (path === '/sites') return Promise.resolve([{ id: 'site-1', name: 'Riverside Depot' }]);
      if (path === '/sites/site-1/routes') return Promise.resolve([{ id: 'route-1', name: 'Perimeter loop', checkpoints: [] }]);
      if (path === '/rounds' && options.method === 'POST') return Promise.resolve({ id: 'round-2', due_by: null, scans: [] });
      return Promise.resolve(null);
    });

    render(<ScanScreen />);
    await screen.findByLabelText('Route');

    fireEvent.click(screen.getByRole('button', { name: 'Start round' }));

    await waitFor(() => expect(screen.getByLabelText('Checkpoint code')).toBeInTheDocument());
    expect(apiFetch).toHaveBeenCalledWith('/rounds', { method: 'POST', body: { route_id: 'route-1' } });
  });

  it('goes straight to scanning when a round is active', async () => {
    apiFetch.mockResolvedValue(ROUND);

    render(<ScanScreen />);

    await waitFor(() => expect(screen.getByLabelText('Checkpoint code')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'Scan' })).toBeInTheDocument();
    expect(screen.queryByLabelText('Site')).not.toBeInTheDocument();
  });

  it('queues a valid code through the outbox without a client_id', async () => {
    apiFetch.mockResolvedValue(ROUND);

    render(<ScanScreen />);
    const input = await screen.findByLabelText('Checkpoint code');

    fireEvent.change(input, { target: { value: TOKEN } });
    fireEvent.click(screen.getByRole('button', { name: 'Scan' }));

    await waitFor(() => expect(enqueue).toHaveBeenCalledTimes(1));
    const [endpoint, method, body] = enqueue.mock.calls[0];
    expect(endpoint).toBe('/rounds/round-1/scan-token');
    expect(method).toBe('POST');
    expect(body.qr_token).toBe(TOKEN);
    expect(typeof body.scanned_at).toBe('string');
    expect(body).not.toHaveProperty('client_id');
    expect(input).toHaveValue('');
    expect(screen.getByText(TOKEN)).toBeInTheDocument();
  });

  it('rejects a short code without queuing anything', async () => {
    apiFetch.mockResolvedValue(ROUND);

    render(<ScanScreen />);
    const input = await screen.findByLabelText('Checkpoint code');

    fireEvent.change(input, { target: { value: 'abc' } });
    fireEvent.click(screen.getByRole('button', { name: 'Scan' }));

    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/not a valid checkpoint code/i));
    expect(enqueue).not.toHaveBeenCalled();
  });
});
