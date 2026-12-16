import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useAppStore } from '@shared/stores/useAppStore';
import { useAuth } from './useAuth';

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  useAppStore.setState({ user: null });
});

const apiUser = { user_id: 'u1', email: 'a@example.com', display_name: 'A' };
const user = { id: 'u1', email: 'a@example.com', displayName: 'A' };

function stubFetch(body: unknown, status = 200) {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json(body, { status })));
}

it('stores the user the API returns on login', async () => {
  stubFetch({ access_token: 't', token_type: 'bearer', user: apiUser });
  const { result } = renderHook(() => useAuth());

  await act(() => result.current.login('a@example.com', 'pw'));

  expect(result.current.user).toEqual(user);
  expect(localStorage.getItem('token')).toBe('t');
});

it('restores the same user from a saved token', async () => {
  localStorage.setItem('token', 't');
  stubFetch(apiUser);
  const { result } = renderHook(() => useAuth());

  await act(() => result.current.restore());

  expect(result.current.user).toEqual(user);
});

it('drops a saved token the API rejects', async () => {
  localStorage.setItem('token', 'expired');
  stubFetch({ error: 'Invalid token' }, 401);
  const { result } = renderHook(() => useAuth());

  await act(() => result.current.restore());

  expect(result.current.isAuthenticated).toBe(false);
  expect(localStorage.getItem('token')).toBeNull();
});
