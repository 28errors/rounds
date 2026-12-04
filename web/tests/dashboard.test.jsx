import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { apiFetch, auth } = vi.hoisted(() => ({
  apiFetch: vi.fn(),
  auth: { current: null },
}));

vi.mock('../src/api/client.js', () => ({ apiFetch }));

vi.mock('../src/auth/AuthContext.jsx', () => ({
  useAuth: () => auth.current,
}));

import SupervisorDashboardScreen from '../src/screens/SupervisorDashboardScreen.jsx';

const ROUNDS_PATH = '/rounds';

const rounds = [
  {
    id: 'r1',
    guard_name: 'Dana Whitfield',
    due_by: '2026-12-01T10:15:00Z',
    scan_count: 3,
    status: 'in_progress',
  },
  {
    id: 'r2',
    guard_name: 'Marcus Reed',
    due_by: '2026-12-01T09:00:00Z',
    completed_at: '2026-12-01T09:04:00Z',
    scan_count: 4,
    status: 'completed',
  },
];

const alarms = [
  { id: 'a1', level: 'critical', status: 'raised', raised_at: '2026-12-01T09:00:00Z' },
  { id: 'a2', level: 'info', status: 'acknowledged', raised_at: '2026-12-01T08:00:00Z' },
];

const incidents = [
  {
    id: 'i1',
    category: 'Door left open',
    severity: 'high',
    body: 'Side gate found unlocked after shift change',
    occurred_at: '2026-12-01T07:00:00Z',
  },
  {
    id: 'i2',
    category: 'Lighting',
    severity: 'low',
    body: 'Parking lot lamp flickering',
    occurred_at: '2026-12-01T06:00:00Z',
  },
];

let ackConflict;
let loadFails;

function stubApi() {
  apiFetch.mockImplementation((path) => {
    if (path === ROUNDS_PATH) {
      return loadFails ? Promise.reject(new Error('offline')) : Promise.resolve(rounds);
    }
    if (path === '/alarms') {
      return loadFails ? Promise.reject(new Error('offline')) : Promise.resolve(alarms);
    }
    if (path === '/incidents') return Promise.resolve(incidents);
    if (path.endsWith('/ack')) {
      return ackConflict
        ? Promise.reject(Object.assign(new Error('conflict'), { status: 409 }))
        : Promise.resolve({ id: path.split('/')[2], status: 'acknowledged' });
    }
    return Promise.reject(new Error(`unexpected path ${path}`));
  });
}

async function settle() {
  for (let i = 0; i < 6; i += 1) {
    await act(async () => {
      await Promise.resolve();
    });
  }
}

function callCount(path) {
  return apiFetch.mock.calls.filter(([called]) => called === path).length;
}

beforeEach(() => {
  vi.useFakeTimers();
  ackConflict = false;
  loadFails = false;
  auth.current = {
    user: { id: 's1', role: 'supervisor' },
    ready: true,
    login: vi.fn(),
    logout: vi.fn(),
  };
  apiFetch.mockReset();
  stubApi();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('SupervisorDashboardScreen', () => {
  it('renders live rounds, alarms, and reports', async () => {
    render(<SupervisorDashboardScreen />);
    await settle();

    expect(screen.getByRole('heading', { name: 'Live rounds' })).toBeInTheDocument();
    expect(screen.getByText('Dana Whitfield')).toBeInTheDocument();
    expect(screen.getByText('3 scans')).toBeInTheDocument();

    expect(screen.getByText('critical')).toBeInTheDocument();
    expect(screen.getByText('raised')).toBeInTheDocument();
    expect(screen.getByText('acknowledged')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Acknowledge' })).toBeInTheDocument();

    expect(screen.getByText('Door left open')).toBeInTheDocument();
    expect(screen.getByText('Parking lot lamp flickering')).toBeInTheDocument();
  });

  it('shows finished rounds, not just live ones', async () => {
    render(<SupervisorDashboardScreen />);
    await settle();

    expect(screen.getByRole('heading', { name: 'Recent rounds' })).toBeInTheDocument();
    expect(screen.getByText('Marcus Reed')).toBeInTheDocument();
    expect(screen.getByText('completed')).toBeInTheDocument();
  });

  it('acknowledges an alarm then reloads the alarm list', async () => {
    render(<SupervisorDashboardScreen />);
    await settle();

    fireEvent.click(screen.getByRole('button', { name: 'Acknowledge' }));
    await settle();

    expect(apiFetch).toHaveBeenCalledWith('/alarms/a1/ack', { method: 'POST' });
    expect(callCount('/alarms')).toBe(2);
  });

  it('reports a lost race when another supervisor acknowledged first', async () => {
    ackConflict = true;

    render(<SupervisorDashboardScreen />);
    await settle();

    fireEvent.click(screen.getByRole('button', { name: 'Acknowledge' }));
    await settle();

    expect(screen.getByText('Already acknowledged by someone else')).toBeInTheDocument();
    expect(callCount('/alarms')).toBe(2);
  });

  it('filters reports by a body substring', async () => {
    render(<SupervisorDashboardScreen />);
    await settle();

    fireEvent.change(screen.getByLabelText('Search reports'), { target: { value: 'parking' } });

    expect(screen.getByText('Lighting')).toBeInTheDocument();
    expect(screen.queryByText('Door left open')).toBeNull();

    fireEvent.change(screen.getByLabelText('Search reports'), { target: { value: 'door' } });

    expect(screen.getByText('Door left open')).toBeInTheDocument();
    expect(screen.queryByText('Lighting')).toBeNull();
  });

  it('polls live rounds every 15 seconds', async () => {
    render(<SupervisorDashboardScreen />);
    await settle();
    expect(callCount(ROUNDS_PATH)).toBe(1);

    await act(async () => {
      vi.advanceTimersByTime(14999);
    });
    await settle();
    expect(callCount(ROUNDS_PATH)).toBe(1);

    await act(async () => {
      vi.advanceTimersByTime(1);
    });
    await settle();
    expect(callCount(ROUNDS_PATH)).toBe(2);
  });

  it('keeps going with a stale-data warning when a load fails', async () => {
    loadFails = true;

    render(<SupervisorDashboardScreen />);
    await settle();

    expect(
      screen.getByText('Could not reach the server. Showing stale data')
    ).toBeInTheDocument();
  });

  it('refuses non-supervisor roles without calling the API', async () => {
    auth.current = { user: { id: 'g1', role: 'guard' }, ready: true, login: vi.fn(), logout: vi.fn() };

    render(<SupervisorDashboardScreen />);
    await settle();

    expect(screen.getByText('Supervisor access only')).toBeInTheDocument();
    expect(apiFetch).not.toHaveBeenCalled();
  });
});
