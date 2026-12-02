import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { login, navigate } = vi.hoisted(() => ({ login: vi.fn(), navigate: vi.fn() }));

vi.mock('../src/auth/AuthContext.jsx', () => ({
  useAuth: () => ({ user: null, ready: true, login, logout: vi.fn() }),
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, useNavigate: () => navigate };
});

import LoginScreen from '../src/screens/LoginScreen.jsx';

function renderScreen() {
  return render(
    <MemoryRouter>
      <LoginScreen />
    </MemoryRouter>
  );
}

function submit(email, password) {
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: password } });
  fireEvent.click(screen.getByRole('button', { name: 'Log in' }));
}

describe('LoginScreen', () => {
  beforeEach(() => {
    login.mockReset();
    navigate.mockReset();
  });

  it('submits the typed credentials and navigates home', async () => {
    login.mockResolvedValueOnce({ id: 'u1', role: 'guard' });

    renderScreen();
    submit('dana@example.test', 'hunter-two');

    expect(screen.getByLabelText('Email')).toHaveAttribute('type', 'email');
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password');

    await waitFor(() => expect(login).toHaveBeenCalledWith('dana@example.test', 'hunter-two'));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/'));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows a 401 as invalid credentials', async () => {
    login.mockRejectedValueOnce(Object.assign(new Error('unauthorized'), { status: 401 }));

    renderScreen();
    submit('dana@example.test', 'wrong');

    expect(await screen.findByText('Invalid email or password')).toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
  });

  it('shows a 429 as a rate-limit message', async () => {
    login.mockRejectedValueOnce(Object.assign(new Error('slow down'), { status: 429 }));

    renderScreen();
    submit('dana@example.test', 'wrong');

    expect(
      await screen.findByText('Too many attempts — wait a minute and try again')
    ).toBeInTheDocument();
  });

  it('falls back to a generic message and clears it on resubmit', async () => {
    login
      .mockRejectedValueOnce(Object.assign(new Error('down'), { status: 500 }))
      .mockResolvedValueOnce({ id: 'u1' });

    renderScreen();
    submit('dana@example.test', 'hunter-two');

    expect(await screen.findByText('Login failed — try again')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Log in' }));

    await waitFor(() => expect(login).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
  });
});
